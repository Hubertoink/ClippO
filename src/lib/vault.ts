import { invoke } from "@tauri-apps/api/core";
import { native } from "./types";

const endpoint = "https://vault.dashbohub.de/v1/";
export const vaultAvailable = native || location.origin === "http://127.0.0.1:1420" || location.origin === new URL(endpoint).origin;
export const sessionChanges = !native && vaultAvailable ? new BroadcastChannel("clippo-vault-session") : undefined;
const chunkSize = 1_000_000;
const maxFile = 100_000_000;
const encoder = new TextEncoder();
const decoder = new TextDecoder();
type Session = { device: string; key: CryptoKey; owner: boolean };
type Draft = Session & { fingerprint: string };
export type VaultItem = { id: string; name: string; preview?: string; size: number; expires: number };
type RemoteItem = { id: string; size: number; expires: number; meta: string };
type Pending = { device: string; meta: string; bytes: Blob };
type Source = { path: string } | { screenshot: number } | { result: string } | Blob;
type StoreName = "settings" | "outbox";

let connection: Promise<IDBDatabase> | undefined;
function database() {
  return connection ??= new Promise<IDBDatabase>((resolve, reject) => {
    const req = indexedDB.open("clippo-vault-v1", 1);
    req.onupgradeneeded = () => {
      req.result.createObjectStore("settings");
      req.result.createObjectStore("outbox");
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => { connection = undefined; reject(req.error); };
  });
}
async function record<T>(store: StoreName, mode: IDBTransactionMode, operation: (s: IDBObjectStore) => IDBRequest<T>) {
  const db = await database();
  return new Promise<T>((resolve, reject) => {
    const tx = db.transaction(store, mode);
    const req = operation(tx.objectStore(store));
    tx.oncomplete = () => resolve(req.result);
    tx.onabort = tx.onerror = () => reject(tx.error ?? req.error);
  });
}
export async function session(): Promise<Session | undefined> {
  return record("settings", "readonly", s => s.get("session"));
}
function encode(data: Uint8Array): string {
  let str = "";
  for (const byte of data) str += String.fromCharCode(byte);
  return btoa(str).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
}
function decode(value: string) {
  return Uint8Array.from(atob(value.replaceAll("-", "+").replaceAll("_", "/")), c => c.charCodeAt(0));
}
function random(n: number) { return crypto.getRandomValues(new Uint8Array(n)); }
async function keyFrom(raw: Uint8Array<ArrayBuffer>) {
  return crypto.subtle.importKey("raw", raw, "AES-GCM", true, ["encrypt", "decrypt"]);
}
async function encrypt(key: CryptoKey, label: string, value: BufferSource) {
  const iv = random(12);
  const bytes = await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: encoder.encode(label) }, key, value);
  const result = new Uint8Array(iv.length + bytes.byteLength);
  result.set(iv); result.set(new Uint8Array(bytes), iv.length);
  return result;
}
async function decrypt(key: CryptoKey, label: string, data: Uint8Array<ArrayBuffer>) {
  return crypto.subtle.decrypt({ name: "AES-GCM", iv: data.subarray(0, 12), additionalData: encoder.encode(label) }, key, data.subarray(12));
}
async function hash(value: string) {
  return encode(new Uint8Array(await crypto.subtle.digest("SHA-256", encoder.encode(value))));
}
const pairingAlphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ";
export function validPairingCode(code: string) {
  return code.length === 8 && [...code.toUpperCase()].every(c => pairingAlphabet.includes(c));
}
async function pairingKeys(code: string) {
  const password = await crypto.subtle.importKey("raw", encoder.encode(code), "PBKDF2", false, ["deriveBits"]);
  const root = new Uint8Array(await crypto.subtle.deriveBits({
    name: "PBKDF2", hash: "SHA-256", iterations: 600_000, salt: encoder.encode(endpoint + "pairing/v2"),
  }, password, 256));
  // Only the derived lookup token leaves the PC. The relay cannot use it to unwrap the vault key.
  return { bearer: await hash("ClippO lookup v2:" + encode(root)), key: await keyFrom(root) };
}
export class VaultError extends Error {
  constructor(public status: number, message: string) { super(message); }
}
async function request(path: string, auth: string, method = "GET", body?: Blob | object) {
  const headers: Record<string, string> = { Authorization: "Bearer " + auth };
  if (body && !(body instanceof Blob)) headers["Content-Type"] = "application/json";
  const res = await fetch(endpoint + path, { method, headers, credentials: "omit", redirect: "error", cache: "no-store",
    signal: AbortSignal.timeout(45000), body: body instanceof Blob ? body : body ? JSON.stringify(body) : undefined });
  if (!res.ok) {
    const error = await res.json().catch(() => ({}));
    throw new VaultError(res.status, error.error || ("HTTP " + res.status));
  }
  return res;
}
async function setSession(s: Session) {
  await record("settings", "readwrite", store => store.put(s, "session"));
  await record("settings", "readwrite", store => store.delete("draft"));
}
// Browser tabs share one device slot, including its pending pairing request.
async function changeSession(operation: () => Promise<void>) {
  return native ? operation() : navigator.locks.request("clippo-vault-session", operation);
}
export function connect(code: string, owner: boolean) {
  return changeSession(() => pair(code, owner));
}
async function pair(code: string, owner: boolean) {
  if (await session()) throw Error("Already connected");
  const secret = owner ? code.trim() : code.trim().toUpperCase();
  if (owner ? !/^[\w-]{43}$/.test(secret) : !validPairingCode(secret)) throw Error("Invalid code");
  const pairing = owner ? undefined : await pairingKeys(secret);
  const fingerprint = pairing?.bearer ?? await hash("create:" + secret);
  let draft: Draft | undefined = await record("settings", "readonly", s => s.get("draft"));
  if (draft?.fingerprint !== fingerprint) {
    draft = { fingerprint, owner, device: encode(random(32)), key: await keyFrom(random(32)) };
    await record("settings", "readwrite", s => s.put(draft, "draft"));
  }
  if (pairing) {
    const { bearer, key } = pairing;
    const { wrapped } = await (await request("join", bearer, "POST", { device: draft.device })).json();
    draft.key = await keyFrom(new Uint8Array(await decrypt(key, "vault-key:" + bearer, decode(wrapped))));
  } else {
    await request("create", secret, "POST", { device: draft.device });
  }
  await setSession({ owner, key: draft.key, device: draft.device });
  sessionChanges?.postMessage("changed");
}
export async function invite(s: Session) {
  for (;;) {
    const code = Array.from(random(8), byte => pairingAlphabet[byte % pairingAlphabet.length]).join("");
    const { bearer, key } = await pairingKeys(code);
    const wrapped = await encrypt(key, "vault-key:" + bearer, await crypto.subtle.exportKey("raw", s.key));
    try {
      await request("invite", s.device, "POST", { token: bearer, wrapped: encode(wrapped) });
      return code;
    } catch (e) {
      if (!(e instanceof VaultError && e.status === 409 && e.message === "Pairing code collision")) throw e;
    }
  }
}
export async function revoke(s: Session) { await request("peer", s.device, "DELETE"); }
export function disconnect(s: Session) {
  return changeSession(() => removeDevice(s));
}
async function removeDevice(s: Session) {
  if ((await session())?.device !== s.device) return;
  try { await request("device", s.device, "DELETE"); }
  catch (e) { if (!(e instanceof VaultError && e.status === 401)) throw e; }
  const db = await database();
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(["settings", "outbox"], "readwrite");
    tx.objectStore("settings").clear();
    tx.objectStore("outbox").clear();
    tx.oncomplete = () => resolve();
    tx.onabort = () => reject(tx.error);
  });
  downloads.clear();
  sessionChanges?.postMessage("changed");
}
async function thumbnail(name: string, bytes: ArrayBuffer) {
  if (!/\.(png|jpe?g|webp|gif|bmp)$/i.test(name) || bytes.byteLength > 16_000_000) return;
  const image = await createImageBitmap(new Blob([bytes]));
  try {
    const scale = Math.min(1, 150 / Math.max(image.width, image.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(image.width * scale));
    canvas.height = Math.max(1, Math.round(image.height * scale));
    canvas.getContext("2d")?.drawImage(image, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/jpeg", 0.65);
  } finally { image.close(); }
}
export async function enqueue(source: Source, name: string) {
  const s = await session();
  if (!s) throw Error("Connect the vault first");
  const id = crypto.randomUUID().replaceAll("-", "");
  if (source instanceof Blob && source.size > maxFile) throw Error("File must be at most 100 MB");
  const raw = source instanceof Blob ? await source.arrayBuffer() : await invoke<ArrayBuffer>("vault_read", { source });
  if (raw.byteLength > maxFile) throw Error("File must be at most 100 MB");
  const preview = await thumbnail(name, raw).catch(() => undefined);
  const meta = encode(await encrypt(s.key, id + ":meta", encoder.encode(JSON.stringify({ name, preview }))));
  const bytes = new Blob([await encrypt(s.key, id + ":file", raw)]);
  await changeSession(async () => {
    if ((await session())?.device !== s.device) throw Error("Device disconnected");
    await record("outbox", "readwrite", store => store.add({ device: s.device, bytes, meta }, id));
  });
  window.dispatchEvent(new Event("vault-queued"));
  return id;
}
export function queueIds() {
  return record("outbox", "readonly", s => s.getAllKeys()) as Promise<string[]>;
}
export function discard(id: string) {
  return record("outbox", "readwrite", s => s.delete(id));
}
let uploading: Promise<void> | undefined;
export function flush(s: Session) {
  return uploading ??= uploadQueued(s).finally(() => { uploading = undefined; });
}
async function uploadQueued(s: Session) {
  if (native) await upload(s);
  else await navigator.locks.request("clippo-vault-upload", () => upload(s));
}
async function upload(s: Session) {
  for (const id of await queueIds()) {
    const item: Pending | undefined = await record("outbox", "readonly", store => store.get(id));
    if (!item || item.device !== s.device) continue;
    const path = "files/" + id;
    const { ready } = await (await request(path, s.device, "POST", { meta: item.meta, size: item.bytes.size })).json();
    if (!ready) {
      for (let i = 0; i * chunkSize < item.bytes.size; i++) {
        await request(path + "/" + i, s.device, "PUT", item.bytes.slice(i * chunkSize, (i + 1) * chunkSize));
      }
      await request(path + "/finish", s.device, "POST", {});
    }
    await discard(id);
  }
}
export async function list(s: Session) {
  const response: { items: RemoteItem[]; paired: boolean } = await (await request("files", s.device)).json();
  const items = await Promise.all(response.items.map(async item => {
    if (!/^[0-9a-f]{32}$/.test(item.id) || item.size < 28 || item.size > maxFile + 28) throw Error("Invalid entry");
    const { name, preview } = JSON.parse(decoder.decode(await decrypt(s.key, item.id + ":meta", decode(item.meta))));
    if (typeof name !== "string") throw Error("Invalid file name");
    return { id: item.id, name, size: item.size - 28, expires: item.expires,
      preview: typeof preview === "string" && preview.startsWith("data:image/jpeg;base64,") ? preview : undefined };
  }));
  for (const id of downloads.keys()) if (!items.some(item => item.id === id)) downloads.delete(id);
  return { items, paired: response.paired };
}
const downloads = new Map<string, Promise<string>>();
export function materialize(s: Session, item: VaultItem) {
  if (Date.now() >= item.expires * 1000) throw Error("File expired");
  const existing = downloads.get(item.id);
  if (existing) return existing;
  const task = downloadBytes(s, item)
    .then(raw => invoke<string>("vault_receive", new Uint8Array(raw), { headers: { "x-clippo-name": encode(encoder.encode(item.name)) } }))
    .catch(e => { downloads.delete(item.id); throw e; });
  downloads.set(item.id, task);
  return task;
}
export async function downloadBytes(s: Session, item: VaultItem) {
  if (Date.now() >= item.expires * 1000) throw Error("File expired");
  const size = item.size + 28;
  const bytes = new Uint8Array(size);
  for (let offset = 0; offset < size; offset += chunkSize) {
    const res = await request("files/" + item.id + "/" + offset / chunkSize, s.device);
    const chunk = await res.arrayBuffer();
    if (chunk.byteLength !== Math.min(chunkSize, size - offset)) throw Error("Incomplete download");
    bytes.set(new Uint8Array(chunk), offset);
  }
  return decrypt(s.key, item.id + ":file", bytes);
}
