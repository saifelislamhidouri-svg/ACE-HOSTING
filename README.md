# ACE HOSTING

A small, single-admin Python/ZIP project runner for Render.

## Important security notice

This is an owner-operated prototype. Uploaded Python code runs as a child process under the same operating-system account as the web service. It is **not a secure multi-user sandbox**. Only upload code you wrote or fully trust. Do not expose this service to public users or accept unknown uploads. For a public hosting platform, use isolated per-project containers/VMs, strict CPU/RAM/time/network limits, separate credentials, and a queue/worker architecture.

## Deploy on Render

1. Create a new GitHub repository and upload all files in this folder.
2. In Render, choose **New + → Blueprint** and connect that repository.
3. Render reads `render.yaml`. This blueprint uses a Starter web service and a 1 GB persistent disk; these are paid Render resources. Check current pricing before confirming.
4. When Render asks for `ACE_ADMIN_TOKEN`, enter a long, unique random secret. Do not share it.
5. Deploy. Open the generated `https://...onrender.com` URL and enter the same token.
6. Upload a `.py` file or `.zip` archive. For ZIP projects, set the entry file (usually `main.py`) and press Start.

## Local test

Python 3.10+ is recommended.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

Set an admin token and data directory:

```bash
# Linux/macOS
export ACE_ADMIN_TOKEN='replace-with-a-long-random-secret'
export DATA_DIR='./data'
uvicorn app:app --host 127.0.0.1 --port 8000
```

```powershell
# Windows PowerShell
$env:ACE_ADMIN_TOKEN="replace-with-a-long-random-secret"
$env:DATA_DIR="./data"
uvicorn app:app --host 127.0.0.1 --port 8000
```

Then visit http://127.0.0.1:8000.

## Notes and limitations

- This starter keeps process state in memory. If Render restarts/redeploys the web service, running child processes stop; start them again from the dashboard.
- Use one Render instance. Multiple instances would each have separate in-memory process registries.
- Persistent Disk preserves uploaded project files and logs across deploys/restarts, but it does not keep processes alive.
- The UI supports uploading `.py` and `.zip`, starting/stopping, viewing the latest logs, listing files count, and deleting stopped projects.
- ZIP extraction checks for path traversal and limits upload/extracted sizes. It is not a substitute for OS-level isolation.
- Never put bot tokens, API keys, or passwords inside uploaded project archives. The child process receives a minimal environment, but code still shares the service account and filesystem.
