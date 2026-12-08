# ClippO Vault relay

The desktop app connects to `https://vault.dashbohub.de/v1/`. The dedicated mittwald stack runs one Python container with SQLite in the `clippo-data` volume, mounted at `/data`. The ingress maps the hostname to port 8080. `GET /health` reports the service version.

To update the service, set `MITTWALD_API_TOKEN` in the deployment process and run the following command against the dedicated Vault stack. Supply the existing setup-code file. The deployment sends its SHA-256 hash and the compressed server source. A new installation can generate a setup code with Python's `secrets.token_urlsafe(32)`.

```powershell
python vault/deploy.py --stack e1bcf0e4-5391-4adc-a5fd-0d83b873cf27 --setup-file "$env:LOCALAPPDATA/ClippO/vault-setup.txt"
```

The setup code allows creation of up to eight two-device vaults on this installation. Each vault reserves space for up to 256 entries and 1 GB of file data, including unfinished uploads. Each completed entry expires 24 hours after publication. An unfinished reservation expires after an hour. Reads check expiration immediately. The service removes expired rows and their chunks every minute. Provider backups have their own retention period.

Clients encrypt metadata and file contents with AES-256-GCM. The owner generates an eight-character code from a 32-character alphabet. Both devices derive the wrapping key locally with PBKDF2-SHA-256 (600,000 iterations). The relay accepts up to 30 join requests per minute across the installation. The relay receives a derived lookup token and the wrapped key. Device credentials are stored as hashes on the relay. The original code and client credentials should stay out of deployment logs, issues and repository files.

Run the relay tests with `python -B vault/test_server.py`. The Windows integration test uses an executable built with a separate Tauri application identifier and its matching resources directory. It creates a disposable live vault and removes it after the test.

```powershell
python -B scripts/smoke-windows-vault.py path/to/isolated/clippo.exe "$env:LOCALAPPDATA/ClippO/vault-setup.txt"
```
