# DEXTER — Full administration distribution
- `source/`: complete tracked source of this online administration project, including Worker, tests, Windows and Ubuntu connection agents, deployment configuration.
- `windows/DEXTER.exe`: unsigned Windows x64 connection and telemetry client. It is not the original Telegram application or an execution service.
- Ubuntu: run `bash START-CONNECT.sh` from source with Python 3.10+ and the dependencies in that script.
- Worker: deploy `source` with `npx wrangler@4 deploy` in your authorized Cloudflare account.
- Web: pair each machine, then select it in Quản lý Session and load administrative data. Manage aliases and manual tasks, export/restore JSON. Backups exclude connection tokens. Delete a device to revoke it and remove its administrative records.
- The connection is outbound HTTPS only. No remote commands, account credentials, automated Telegram sending or arbitrary proxy probing. No permanent session after stopping the process; active connections renew automatically. Browser stores per-device viewing capabilities; do not use a shared browser.
- Tests cover source logic and an offline EXE smoke test; they do not certify deployment or live machine connectivity.
