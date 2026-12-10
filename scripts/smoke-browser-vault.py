"""Pair a packaged browser edition with an isolated Windows widget using a temporary local relay."""
import argparse
from contextlib import closing, contextmanager
import os
from pathlib import Path
import runpy
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import threading

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "vault"))
import server

desktop = runpy.run_path(str(ROOT / "scripts/smoke-windows-vault.py"))
ORIGIN = "http://127.0.0.1:1420"
ENDPOINT = "https://vault.dashbohub.de/v1/"


@contextmanager
def relay(folder):
    setup = secrets.token_urlsafe(32)
    server.SETUP_HASH = server.digest(setup)
    server.DB = folder / "test.sqlite3"
    with closing(sqlite3.connect(server.DB)) as db:
        db.executescript(server.SCHEMA)
    with server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as http:
        threading.Thread(target=http.serve_forever, daemon=True).start()
        try:
            def forward(route):
                path = route.request.url.removeprefix(ENDPOINT)
                response = route.fetch(url=f"http://127.0.0.1:{http.server_port}/v1/{path}")
                route.fulfill(response=response)
            yield setup, forward
        finally:
            http.shutdown()


def exercise(launcher, widget, folder):
    with relay(folder) as (setup, forward), sync_playwright() as pw:
        app = subprocess.Popen([launcher, "-no-browser"], stdout=subprocess.PIPE)
        try:
            assert ORIGIN.encode() in app.stdout.readline(), "Launcher could not open port 1420"
            with desktop["profile"](pw, widget, folder / "widget-profile") as owner:
                owner.route(ENDPOINT + "**", forward)
                desktop["connect"](owner, setup, True)
                owner.get_by_role("button", name="Pair PC").click()
                invitation = owner.locator(".vault-token input").input_value(timeout=30000)
                with pw.chromium.launch(channel="msedge") as browser:
                    ctx = browser.new_context(locale="en-US", accept_downloads=True)
                    ctx.route(ENDPOINT + "**", forward)
                    peer = ctx.new_page()
                    peer.goto(ORIGIN)
                    peer.get_by_role("button", name="Vault", exact=True).click()
                    other_tab = ctx.new_page()
                    other_tab.goto(ORIGIN)
                    other_tab.get_by_role("button", name="Vault", exact=True).click()
                    desktop["connect"](peer, invitation, False)
                    expect(other_tab.get_by_text("2 PCs connected")).to_be_visible(timeout=20000)
                    other_tab.close()
                    peer.reload()
                    peer.get_by_role("button", name="Vault", exact=True).click()
                    expect(peer.get_by_text("2 PCs connected")).to_be_visible(timeout=20000)

                    source = folder / "Grüße vom Desktop.bin"
                    source.write_bytes(os.urandom(1_100_000))
                    desktop["drop"](owner, [source])
                    row = peer.locator(".vault-file").filter(has_text=source.name)
                    with peer.expect_download(timeout=30000) as event:
                        row.get_by_role("button", name="Save to downloads").click(timeout=30000)
                    assert event.value.suggested_filename == source.name
                    assert event.value.path().read_bytes() == source.read_bytes()

                    reply = folder / ("browser-" + secrets.token_hex(8) + ".bin")
                    reply.write_bytes(os.urandom(1_200_000))
                    peer.route(ENDPOINT + "**", lambda route: route.abort())
                    with peer.expect_file_chooser() as picker:
                        peer.get_by_role("button", name="Add files").click()
                    picker.value.set_files(reply)
                    expect(peer.get_by_text("1 waiting for upload")).to_be_visible(timeout=15000)
                    peer.unroute(ENDPOINT + "**")
                    peer.reload()
                    peer.get_by_role("button", name="Vault", exact=True).click()
                    row = owner.locator(".vault-file").filter(has_text=reply.name)
                    row.get_by_role("button", name="Save to downloads").click(timeout=30000)
                    status = row.get_by_role("status")
                    expect(status).to_contain_text("Saved to ", timeout=30000)
                    saved = Path(status.inner_text().removeprefix("Saved to "))
                    assert saved.name == reply.name and saved != reply
                    assert saved.read_bytes() == reply.read_bytes()
                    saved.unlink()

                    peer.get_by_role("button", name="Back", exact=True).click()
                    with peer.expect_file_chooser() as picker:
                        peer.get_by_role("button", name="Browse files").click()
                    picker.value.set_files(ROOT / "public/clippo.png")
                    peer.get_by_role("button", name="Quick actions").click(timeout=30000)
                    peer.get_by_role("button", name="Add to vault").click()
                    expect(owner.locator(".vault-file").filter(has_text="clippo-clippo.png")).to_be_visible(timeout=30000)
                    ctx.close()
                    assert app.wait(timeout=20) == 0, "Launcher must exit after its last tab closes"
        finally:
            app.terminate()
            app.wait(timeout=10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("launcher", type=Path)
    parser.add_argument("isolated_widget", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        exercise(args.launcher.resolve(), args.isolated_widget.resolve(), Path(directory))
    print("Desktop/browser pairing, second tab, offline queue, reload, two-way file transfer and browser compression passed.")
