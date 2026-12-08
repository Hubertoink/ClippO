"""Deploy to a dedicated mittwald stack using mw and MITTWALD_API_TOKEN."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zlib

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stack", required=True, help="Dedicated ClippO stack UUID")
    parser.add_argument("--setup-file", type=Path, required=True)
    args = parser.parse_args()
    secret = args.setup_file.read_text().strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", secret):
        parser.error("Generate a setup code with secrets.token_urlsafe(32)")
    code = Path(__file__).with_name("server.py").read_bytes()
    # Ship the exact checked-out source without a registry or SSH credentials.
    payload = base64.b64encode(zlib.compress(code, 9)).decode()
    compose = {"services": {"clippo-vault": {
        "image": "python:3.13-slim", "restart": "unless-stopped",
        "ports": ["8080:8080"], "volumes": ["clippo-data:/data"],
        "environment": {"VAULT_SETUP_HASH": hashlib.sha256(secret.encode()).hexdigest()},
        "command": ["python", "-c", "import base64,sys,zlib;exec(zlib.decompress(base64.b64decode(''.join(sys.argv[1:]))))",
                    *[payload[i:i + 700] for i in range(0, len(payload), 700)]]
    }}, "volumes": {"clippo-data": {}}}
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "compose.json"
        path.write_text(json.dumps(compose))
        cli = shutil.which("mw.cmd") or shutil.which("mw")
        subprocess.run([cli, "stack", "deploy", "--stack-id", args.stack,
                        "--compose-file", str(path)], check=True)

if __name__ == "__main__":
    main()
