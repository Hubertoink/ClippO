"""Exercise an isolated ClippO build against the live relay with a disposable vault."""
import argparse
from contextlib import contextmanager
import hashlib
import os
import re
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import tempfile
import uuid
import zipfile

from playwright.sync_api import expect, sync_playwright

connect_debugger = runpy.run_path(str(Path(__file__).with_name("smoke-windows-drop.py")))["connect"]


@contextmanager
def profile(pw, exe, path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    args = f"--remote-debugging-port={port} --remote-debugging-address=127.0.0.1"
    if ip := os.environ.get("CLIPPO_SMOKE_VAULT_IP"):
        import ipaddress
        args += f" --host-resolver-rules=\"MAP vault.dashbohub.de {ipaddress.ip_address(ip)}\""
    env = dict(os.environ, WEBVIEW2_USER_DATA_FOLDER=str(path), WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=args)
    app = subprocess.Popen([exe], env=env)
    try:
        browser = pw.chromium.connect_over_cdp(connect_debugger(app, port))
        context = browser.contexts[0]
        page = context.pages[0] if context.pages else context.wait_for_event("page", timeout=15000)
        page.wait_for_selector(".widget")
        page.evaluate("""() => {
            localStorage.setItem("clippo.preferences", JSON.stringify({language:"en",teardrop:false,watch:false,motion:"Off"}));
        }""")
        page.reload()
        page.evaluate("""() => {
            window.testAlerts = [];
            new MutationObserver(() => {
                const message = document.querySelector('.notice.error')?.innerText;
                if (message && !window.testAlerts.includes(message)) window.testAlerts.push(message);
            }).observe(document.body, {subtree:true, childList:true});
        }""")
        page.get_by_role("button", name="Vault", exact=True).click()
        try:
            yield page
        except Exception:
            print("Vault status:", page.get_by_role("status").all_text_contents(), page.evaluate("window.testAlerts"), flush=True)
            raise
    finally:
        app.terminate()
        app.wait(timeout=10)


def connect(page, code, create):
    page.get_by_role("button", name="Create vault" if create else "Join vault", exact=True).click()
    if create:
        page.locator("input[type=password]").fill(code)
    else:
        page.get_by_label("8-character code from the first PC").press_sequentially(code.lower(), delay=40)
    page.get_by_role("button", name="Connect", exact=True).click()
    page.get_by_role("button", name="Add files").wait_for(timeout=45000)


def drop(page, files, action=None):
    client = page.context.new_cdp_session(page)
    box = page.locator(".dropzone" if action else ".vault-files").bounding_box()
    data = {"items": [], "files": [str(p) for p in files], "dragOperationsMask": 1}
    for event in ("dragEnter", "dragOver", "drop"):
        if action and event != "dragEnter":
            target = page.locator(f'[data-drop-action="{action}"]')
            target.wait_for()
            box = target.bounding_box()
        client.send("Input.dispatchDragEvent", {"type": event, "x": box["x"] + 20,
                    "y": box["y"] + 8, "data": data})


def exercise(exe, setup, folder):
    name = "ClippO-Test-" + uuid.uuid4().hex[:12]
    image = folder / (name + ".png")
    shutil.copyfile(Path(__file__).resolve().parents[1] / "src-tauri/icons/icon.png", image)
    doc = folder / (name + "-Grüße.docx")
    with zipfile.ZipFile(doc, "w") as archive:
        archive.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        archive.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>' + 'ClippO ' * 160000 + '</w:t></w:r></w:p></w:body></w:document>')
    with sync_playwright() as pw:
        owner = lambda: profile(pw, exe, folder / "first")
        peer = lambda: profile(pw, exe, folder / "second")
        created = False
        try:
            with owner() as page:
                connect(page, setup, True)
                created = True
                page.get_by_role("button", name="Pair PC").click()
                invite = page.locator(".vault-token input").input_value(timeout=30000)
                assert re.fullmatch(r"[2-9A-HJ-NP-Z]{8}", invite), "Expected eight unambiguous characters"
            with peer() as page:
                connect(page, invite, False)
                expect(page.get_by_text("2 PCs connected")).to_be_visible(timeout=15000)
            with owner() as page:
                page.route("https://vault.dashbohub.de/v1/**", lambda route: route.abort())
                page.get_by_role("button", name="Add files").wait_for()
                page.get_by_role("button", name="Back", exact=True).click()
                drop(page, [doc], "vault")
                page.get_by_role("button", name="Add files").wait_for()
                drop(page, [image])
                expect(page.get_by_text("2 waiting for upload")).to_be_visible(timeout=30000)
            with owner() as page:
                expect(page.locator(".vault-file")).to_have_count(2, timeout=90000)
                page.get_by_role("button", name="Back", exact=True).click()
                drop(page, [image], "compress")
                page.get_by_role("button", name="Quick actions").click(timeout=30000)
                page.get_by_role("button", name="Add to vault", exact=True).click()
                expect(page.locator(".vault-file")).to_have_count(3, timeout=45000)
            with peer() as page:
                # Exercise the normal scroll container with this small fixture set.
                page.add_style_tag(content=".vault-view { max-height: 170px; }")
                # Only stub clipboard writes so the smoke test preserves the user's clipboard.
                page.evaluate("""() => {
                    const fetch = window.fetch;
                    window.testClipboardActions = [];
                    window.fetch = (url, init) => {
                        if (String(url).endsWith("/result_action")) {
                            const {action} = JSON.parse(init.body);
                            if (action === "file" || action === "copy") {
                                window.testClipboardActions.push(action);
                                return Promise.resolve(new Response(action === "file" ? "File copied" : "Image copied", {
                                    headers: {"Tauri-Response": "ok", "Content-Type": "text/plain"}
                                }));
                            }
                        }
                        return fetch(url, init);
                    };
                }""")
                for file in [image, doc]:
                    row = page.locator(".vault-file").filter(has_text=file.name)
                    row.wait_for(timeout=30000)
                    row.evaluate("""(row, gap) => {
                        const panel = row.closest('.vault-view');
                        panel.scrollTop += row.getBoundingClientRect().top - panel.getBoundingClientRect().top - gap;
                    }""", 3 if file == image else 76)
                    row.get_by_role("button", name="Copy", exact=True).click()
                    msg = row.get_by_role("status")
                    expect(msg).to_have_text("Image copied" if file == image else "File copied")
                    expect(msg).to_be_in_viewport(ratio=0.95)
                    assert msg.evaluate("el => el.hasAttribute('data-below')") == (file == image)
                    assert page.locator(".vault-view").evaluate("panel => panel.scrollTop") > 0
                    expect(msg).to_be_hidden(timeout=3000)
                    row.get_by_role("button", name="Save to downloads").click(timeout=30000)
                    expect(msg).to_contain_text("Saved to ", timeout=45000)
                    expect(msg).to_be_in_viewport(ratio=0.95)
                    saved = Path(msg.inner_text().removeprefix("Saved to "))
                    assert saved.name == file.name and saved != file
                    assert hashlib.sha256(saved.read_bytes()).digest() == hashlib.sha256(file.read_bytes()).digest()
                    saved.unlink()
                    remaining = msg.evaluate("""el => new Promise(resolve => {
                        const start = performance.now();
                        const observer = new MutationObserver(() => {
                            if (!el.isConnected) { observer.disconnect(); resolve(performance.now() - start); }
                        });
                        observer.observe(el.parentElement, {childList:true});
                    })""")
                    assert 1200 <= remaining <= 3000, f"Unexpected toast lifetime: {remaining} ms"
                assert page.evaluate("window.testClipboardActions") == ["copy", "file"]
                expect(page.locator(".vault-file img")).to_have_count(2)
            with owner() as page:
                page.get_by_role("button", name="Disconnect peer").click(timeout=20000)
                page.get_by_role("button", name="Confirm", exact=True).click()
                expect(page.get_by_text("1 PC connected")).to_be_visible()
            with peer() as page:
                expect(page.get_by_text("Device disconnected", exact=True)).to_be_visible(timeout=20000)
        finally:
            if created:
                with owner() as page:
                    page.get_by_role("button", name="Delete vault").click()
                    page.get_by_role("button", name="Confirm", exact=True).click()
                    page.get_by_role("button", name="Create vault", exact=True).wait_for(timeout=20000)
    print("PASS: native pairing, widget drop targets, result sharing, offline queue across restart, multi-chunk upload, byte-identical PNG/DOCX downloads, previews, revocation and cleanup")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("isolated_exe", type=Path)
    parser.add_argument("setup_file", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        exercise(args.isolated_exe.resolve(strict=True), args.setup_file.read_text().strip(), Path(folder))
