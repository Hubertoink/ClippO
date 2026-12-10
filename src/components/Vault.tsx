import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowLeft, Check, Copy, Download, File, GripVertical, Link2, Plus, RefreshCw } from "lucide-react";
import { invoke } from "@tauri-apps/api/core";
import { Button, Toggle } from "./ui";
import { native, pretty } from "../lib/types";
import * as vault from "../lib/vault";
import type { VaultItem } from "../lib/vault";

function describe(error: unknown, de: boolean) {
  const message = error instanceof Error ? error.message : String(error);
  if (error instanceof TypeError || /timeout|failed to fetch|network/i.test(message))
    return de ? "Server nicht erreichbar. ClippO versucht es erneut." : "Server unreachable. ClippO will retry.";
  const messages: Record<string, string> = {
    "Invalid code": "Der Code hat ein ungültiges Format.",
    "Invalid setup code": "Der Einrichtungscode stimmt nicht.",
    "Invitation expired or already used": "Prüfe den Kopplungscode. Er ist falsch, abgelaufen oder bereits verwendet.",
    "Too many pairing attempts. Try again in a minute.": "Zu viele Kopplungsversuche. Bitte versuche es in einer Minute erneut.",
    "Device disconnected": "Dieser PC wurde getrennt.",
    "Peer already connected": "Ein zweiter PC ist bereits verbunden.",
    "File expired": "Diese Datei ist abgelaufen.",
    "Vault full": "Der Vault ist voll. Ausstehende Dateien werden später erneut übertragen.",
    "File must be at most 100 MB": "Pro Datei sind höchstens 100 MB möglich.",
    "Storage temporarily unavailable": "Speicher vorübergehend nicht erreichbar.",
  };
  return de ? messages[message] ?? message : message;
}

export function useVault(open: boolean, de: boolean) {
  const [device, setDevice] = useState<Awaited<ReturnType<typeof vault.session>>>();
  const [items, setItems] = useState<VaultItem[]>([]);
  const [paired, setPaired] = useState(false);
  const [pending, setPending] = useState(0);
  const [status, setStatus] = useState("");
  const refreshSession = useCallback(async () => setDevice(await vault.session()), []);
  useEffect(() => {
    if (!vault.vaultAvailable) return;
    const refresh = () => { void refreshSession().catch(e => setStatus(String(e))); };
    vault.sessionChanges?.addEventListener("message", refresh);
    refresh();
    return () => vault.sessionChanges?.removeEventListener("message", refresh);
  }, [refreshSession]);
  useEffect(() => {
    setItems([]); setPaired(false); setStatus(""); setPending(0);
  }, [device]);
  useEffect(() => {
    if (!device) return;
    let active = true;
    let running = false;
    let rerun = false;
    async function sync() {
      if (!active || !device) return;
      if (running) { rerun = true; return; }
      running = true;
      try {
        const ids = await vault.queueIds();
        if (active) setPending(ids.length);
        if (open) {
          const state = await vault.list(device);
          if (active) { setItems(state.items); setPaired(state.paired); }
        }
        if (ids.length) {
          await vault.flush(device);
          if (active) { setPending((await vault.queueIds()).length); rerun = open; }
        }
        if (active) setStatus("");
      } catch (e) {
        if (active) {
          setStatus(describe(e, de));
          if (e instanceof vault.VaultError && e.status === 401) { setItems([]); setPaired(false); }
        }
      }
      finally {
        running = false;
        if (active && rerun) { rerun = false; void sync(); }
      }
    }
    void sync();
    const timer = setInterval(sync, open ? 6000 : 30000);
    window.addEventListener("online", sync);
    window.addEventListener("vault-queued", sync);
    return () => { active = false; clearInterval(timer); window.removeEventListener("online", sync); window.removeEventListener("vault-queued", sync); };
  }, [device, open, de]);
  return { device, items, paired, pending, status, refreshSession };
}

type Props = {
  state: ReturnType<typeof useVault>; de: boolean; auto: boolean; watch: boolean;
  onAuto: (value: boolean) => void; close: () => void; browse: () => Promise<void>;
  onDrag: (id: string, image: { png: string; x: number; y: number }) => void;
};
export function Vault({ state, de, auto, watch, onAuto, close, browse, onDrag }: Props) {
  const { device, items, paired, pending, status, refreshSession } = state;
  const [mode, setMode] = useState<"join" | "create">(native ? "create" : "join");
  const [code, setCode] = useState("");
  const [invitation, setInvitation] = useState("");
  const [confirm, setConfirm] = useState<"peer" | "device">();
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [fileToast, setFileToast] = useState<{ id: string; message: string; shownAt: number }>();
  const toastRef = useRef<HTMLDivElement>(null);
  const held = useRef<{ pointer: number; x: number; y: number } | null>(null);
  const t = (en: string, german: string) => de ? german : en;
  const perform = async (fn: () => Promise<void>) => {
    setBusy(true); setFeedback("");
    try { await fn(); } catch (e) { setFeedback(describe(e, de)); } finally { setBusy(false); }
  };
  useEffect(() => {
    if (!invitation) return;
    const timer = setTimeout(() => setInvitation(""), 600000);
    return () => clearTimeout(timer);
  }, [invitation]);
  useEffect(() => { if (paired) setInvitation(""); }, [paired]);
  useLayoutEffect(() => {
    if (!fileToast) return;
    const toast = toastRef.current;
    const row = toast?.parentElement;
    const panel = row?.closest(".vault-view");
    const position = () => {
      if (toast && row && panel) {
        const spaceAbove = row.getBoundingClientRect().top - panel.getBoundingClientRect().top;
        toast.toggleAttribute("data-below", spaceAbove < toast.offsetHeight + 4);
      }
    };
    position();
    panel?.addEventListener("scroll", position, { passive: true });
    const timer = window.setTimeout(() => setFileToast(undefined), 2000);
    return () => { window.clearTimeout(timer); panel?.removeEventListener("scroll", position); };
  }, [fileToast]);
  const receive = async (item: VaultItem, copy: boolean) => {
    if (!device) return;
    if (!native) {
      const bytes = await vault.downloadBytes(device, item);
      const { downloadBlob } = await import("../lib/browser");
      downloadBlob(new Blob([bytes], { type: "application/octet-stream" }), item.name);
      setFileToast({ id: item.id, message: t("Download started", "Download gestartet"), shownAt: performance.now() });
      return;
    }
    const id = await vault.materialize(device, item);
    const action = copy ? /\.(png|jpe?g|gif|webp|bmp|heic|avif|tiff?)$/i.test(item.name) ? "copy" : "file" : "save-path";
    const text = await invoke<string>("result_action", { id, action, folder: "", language: de ? "de" : "en" });
    setFileToast({ id: item.id, message: copy ? text : t("Saved to ", "Gespeichert in ") + text, shownAt: performance.now() });
  };
  return <section className="preferences vault-view" data-drop-action={device ? "vault" : undefined}>
    <div className="view-title"><Button variant="icon" aria-label={t("Back", "Zurück")} onClick={close}><ArrowLeft /></Button>
      <h1>Vault</h1>{device && <small>{paired ? t("2 PCs connected", "2 PCs verbunden") : t("1 PC connected", "1 PC verbunden")}</small>}
    </div>
    {!device ? <form onSubmit={e => { e.preventDefault(); void perform(async () => {
      await vault.connect(code, mode === "create"); setCode(""); await refreshSession();
    }); }}>
      <div className="vault-tabs">
        <Button type="button" variant={mode === "create" ? "default" : "secondary"} onClick={() => { if (mode !== "create") setCode(""); setMode("create"); }}>{t("Create vault", "Vault erstellen")}</Button>
        <Button type="button" variant={mode === "join" ? "default" : "secondary"} onClick={() => { if (mode !== "join") setCode(""); setMode("join"); }}>{t("Join vault", "Vault beitreten")}</Button>
      </div>
      <label>{mode === "create" ? t("Setup code from your host", "Einrichtungscode vom Betreiber") : t("8-character code from the first PC", "8-stelliger Code vom ersten PC")}
        <input autoComplete="off" spellCheck={false} type={mode === "create" ? "password" : "text"}
          className={mode === "join" ? "vault-pairing-code" : undefined} maxLength={mode === "join" ? 8 : undefined}
          value={code} onChange={e => setCode(mode === "join" ? e.target.value.toUpperCase() : e.target.value)} required /></label>
      <Button disabled={busy || (mode === "join" ? !vault.validPairingCode(code) : !code.trim())}><Link2 />{t("Connect", "Verbinden")}</Button>
    </form> : <>
      <div className="vault-tools">
        <Button disabled={busy} onClick={() => void perform(browse)}><Plus />{t("Add files", "Dateien ablegen")}</Button>
        {device.owner && !paired && <Button variant="secondary" disabled={busy} onClick={() => void perform(async () => setInvitation(await vault.invite(device)))}><Link2 />{t("Pair PC", "PC koppeln")}</Button>}
      </div>
      {invitation && !paired && <label>{t("Pairing code · 10 minutes", "Kopplungscode · 10 Minuten")}
        <div className="vault-token"><input readOnly className="vault-pairing-code" value={invitation} onFocus={e => e.target.select()} />
          <Button variant="icon" aria-label={t("Copy token", "Token kopieren")} onClick={() => void perform(async () => {
            await navigator.clipboard.writeText(invitation); setFeedback(t("Token copied", "Token kopiert"));
          })}><Copy /></Button></div></label>}
      <p className="vault-caption">{t("Drop files here · 24 hours · 100 MB per file", "Dateien hier ablegen · 24 Stunden · 100 MB je Datei")}</p>
      {pending > 0 && <p role="status">{pending} {t("waiting for upload", "zur Übertragung vorgemerkt")}</p>}
      <div className="vault-files">
        {!items.length && <p className="vault-empty">{t("No shared files yet", "Noch keine geteilten Dateien")}</p>}
        {items.filter(item => item.expires * 1000 > Date.now()).map(item => <div className="vault-file" key={item.id}>
          {fileToast?.id === item.id && <div key={fileToast.shownAt} ref={toastRef} className="vault-file-toast" role="status">
            <Check size={14} aria-hidden="true" /><span>{fileToast.message}</span>
          </div>}
          {item.preview ? <img src={item.preview} alt="" /> : <File aria-hidden />}
          <div className="vault-name"><b title={item.name}>{item.name}</b><small>{pretty(item.size)} · {t("until ", "bis ")}{new Date(item.expires * 1000).toLocaleString(de ? "de-DE" : "en", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })}</small></div>
          {native && <Button variant="icon" disabled={busy} title={t("Copy", "Kopieren")} aria-label={t("Copy", "Kopieren")} onClick={() => void perform(() => receive(item, true))}><Copy /></Button>}
          <Button variant="icon" disabled={busy} title={t("Save to downloads", "In Downloads speichern")} aria-label={t("Save to downloads", "In Downloads speichern")} onClick={() => void perform(() => receive(item, false))}><Download /></Button>
          {native && <Button variant="icon" title={t("Drag file out", "Datei herausziehen")} aria-label={t("Drag file out", "Datei herausziehen")}
            onPointerDown={e => { if (e.button !== 0) return; e.currentTarget.setPointerCapture(e.pointerId); held.current = { pointer: e.pointerId, x: e.clientX, y: e.clientY }; }}
            onPointerUp={() => { held.current = null; }} onLostPointerCapture={() => { held.current = null; }}
            onPointerMove={async e => {
              const start = held.current;
              if (!start || !(e.buttons & 1) || Math.hypot(e.clientX - start.x, e.clientY - start.y) < 5) return;
              const button = e.currentTarget;
              try {
                const id = await vault.materialize(device, item);
                if (held.current !== start) return;
                held.current = null;
                button.releasePointerCapture(start.pointer);
                const canvas = document.createElement("canvas"); canvas.width = 160; canvas.height = 32;
                const ctx = canvas.getContext("2d")!; ctx.fillStyle = "#302e3a"; ctx.fillRect(0, 0, 160, 32);
                ctx.fillStyle = "white"; ctx.font = "13px sans-serif"; ctx.fillText(item.name, 8, 21, 144);
                onDrag(id, { png: canvas.toDataURL().split(",")[1], x: 8, y: 16 });
              } catch (e) { held.current = null; setFeedback(describe(e, de)); }
            }}><GripVertical /></Button>}
        </div>)}
      </div>
      {native && <div className="pref-row"><span>{t("Auto-share detected screenshots", "Erkannte Screenshots automatisch teilen")}<small>{t("Screenshot folder and copied images", "Screenshot-Ordner und kopierte Bilder")}</small></span>
        <Toggle label={t("Auto-share screenshots", "Screenshots automatisch teilen")} checked={auto} onChange={onAuto} /></div>}
      {native && auto && !watch && <small>{t("Enable screenshot detection in Preferences.", "Aktiviere die Screenshot-Erkennung in den Einstellungen.")}</small>}
      <div className="vault-tools">
        {device.owner && (paired || invitation) && <Button variant="ghost" disabled={busy} onClick={() => setConfirm("peer")}>{t("Disconnect peer", "Zweiten PC trennen")}</Button>}
        <Button variant="ghost" disabled={busy} onClick={() => setConfirm("device")}>{device.owner ? t("Delete vault", "Vault löschen") : t("Leave vault", "Vault verlassen")}</Button>
      </div>
      {confirm && <div className="vault-confirm"><p>{confirm === "peer" ? t("Revoke the second PC and active token?", "Zugriff des zweiten PCs und aktuellen Token widerrufen?") : device.owner ? t("Delete this vault and all shared files?", "Vault und alle geteilten Dateien löschen?") : t("Disconnect this PC and discard pending transfers?", "Diesen PC trennen und ausstehende Übertragungen verwerfen?")}</p>
        <Button disabled={busy} onClick={() => void perform(async () => {
          if (confirm === "peer") await vault.revoke(device);
          else { await vault.disconnect(device); onAuto(false); }
          setInvitation(""); setConfirm(undefined); await refreshSession();
        })}>{t("Confirm", "Bestätigen")}</Button> <Button variant="ghost" onClick={() => setConfirm(undefined)}>{t("Cancel", "Abbrechen")}</Button></div>}
    </>}
    {busy && <p role="status"><RefreshCw size={13} /> {t("Working…", "In Arbeit …")}</p>}
    {status && <p role="status">{status}</p>}{feedback && <p role="status">{feedback}</p>}
  </section>;
}
