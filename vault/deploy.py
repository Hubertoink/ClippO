"""Deploy to a dedicated mittwald stack using mw and MITTWALD_API_TOKEN."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from urllib.request import Request, urlopen
from uuid import UUID
import zlib


def container_environment(stack, setup_file):
    token = os.environ.get("MITTWALD_API_TOKEN")
    if not token:
        raise ValueError("Set MITTWALD_API_TOKEN for the deployment process")
    request = Request(f"https://api.mittwald.de/v2/stacks/{stack}", headers={"X-Access-Token": token})
    with urlopen(request, timeout=30) as response:
        services = json.load(response)["services"]
    if any(service["serviceName"] != "clippo-vault" for service in services):
        raise ValueError("Choose the dedicated ClippO Vault stack")
    state = (services[0].get("pendingState") or services[0].get("deployedState")) if services else {}
    if state is None:
        raise ValueError("Container configuration unavailable")
    return setup_environment(state.get("envs", {}), setup_file)


def setup_environment(current, setup_file):
    env = dict(current)
    if "VAULT_SETUP_CODE" in env:
        secret = env["VAULT_SETUP_CODE"]
    else:
        if setup_file is None:
            raise ValueError("Set VAULT_SETUP_CODE in mStudio or supply --setup-file for initialization")
        secret = setup_file.read_text().strip()
        if "VAULT_SETUP_HASH" in env and hashlib.sha256(secret.encode()).hexdigest() != env["VAULT_SETUP_HASH"]:
            raise ValueError("Setup file does not match the existing setup hash")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", secret):
        raise ValueError("VAULT_SETUP_CODE must contain 43 URL-safe characters for ClippO 0.11.1")
    env.pop("VAULT_SETUP_HASH", None)
    env["VAULT_SETUP_CODE"] = secret
    return env


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stack", type=UUID, required=True, help="Dedicated ClippO stack UUID")
    parser.add_argument("--setup-file", type=Path, help="Initial provisioning or migration from VAULT_SETUP_HASH")
    args = parser.parse_args()
    try:
        environment = container_environment(args.stack, args.setup_file)
    except ValueError as err:
        parser.error(str(err))
    code = Path(__file__).with_name("server.py").read_bytes()
    # Ship the exact checked-out source without a registry or SSH credentials.
    payload = base64.b64encode(zlib.compress(code, 9)).decode()
    compose = {"services": {"clippo-vault": {
        "image": "python:3.13-slim", "restart": "unless-stopped",
        "ports": ["8080:8080"], "volumes": ["clippo-data:/data"],
        "environment": environment,
        "command": ["python", "-c", "import base64,sys,zlib;exec(zlib.decompress(base64.b64decode(''.join(sys.argv[1:]))))",
                    *[payload[i:i + 700] for i in range(0, len(payload), 700)]]
    }}, "volumes": {"clippo-data": {}}}
    cli = shutil.which("mw.cmd") or shutil.which("mw")
    # Keep container secrets out of command lines, temporary compose files and CLI diagnostics.
    result = subprocess.run([cli, "stack", "deploy", "--stack-id", str(args.stack), "--compose-file", "-"],
                            input=json.dumps(compose), text=True, capture_output=True)
    if result.returncode:
        raise SystemExit(f"mittwald stack deployment failed (exit {result.returncode})")
    print("Vault stack deployed.")

if __name__ == "__main__":
    main()
