import os
import re
import sys
import json
import time
import shutil
import signal
import zipfile
import subprocess
from pathlib import Path
from threading import Lock
from typing import Optional

from fastapi import FastAPI, UploadFile, File, Form, Header, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

APP_NAME = "ACE HOSTING"
DATA_DIR = Path(os.getenv("DATA_DIR", "/var/data"))
PROJECTS_DIR = DATA_DIR / "projects"
LOGS_DIR = DATA_DIR / "logs"
MAX_UPLOAD = 100 * 1024 * 1024
MAX_EXTRACTED = 250 * 1024 * 1024
ADMIN_TOKEN = os.getenv("ACE_ADMIN_TOKEN", "")

PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title=APP_NAME)
app.mount("/static", StaticFiles(directory="static"), name="static")
processes = {}
lock = Lock()

def auth(authorization: Optional[str]):
    if not ADMIN_TOKEN:
        raise HTTPException(503, "ACE_ADMIN_TOKEN is not configured on the server.")
    if not authorization or authorization != f"Bearer {ADMIN_TOKEN}":
        raise HTTPException(401, "Unauthorized")

def safe_name(name: str) -> str:
    name = re.sub(r"[^a-zA-Z0-9_-]", "-", name.strip())[:40].strip("-_")
    if not name:
        raise HTTPException(400, "Invalid project name.")
    return name

def project_path(name: str) -> Path:
    p = (PROJECTS_DIR / safe_name(name)).resolve()
    if p.parent != PROJECTS_DIR.resolve():
        raise HTTPException(400, "Invalid project path.")
    return p

def log_path(name: str) -> Path:
    return LOGS_DIR / f"{safe_name(name)}.log"

def get_status(name):
    with lock:
        proc = processes.get(name)
        if proc and proc.poll() is None:
            return "running"
        if proc:
            processes.pop(name, None)
    return "stopped"

@app.get("/", response_class=HTMLResponse)
def home():
    return FileResponse("static/index.html")

@app.get("/api/health")
def health():
    return {"status": "ok", "app": APP_NAME}

@app.get("/api/projects")
def list_projects(authorization: Optional[str] = Header(default=None)):
    auth(authorization)
    result = []
    for p in sorted(PROJECTS_DIR.iterdir()):
        if p.is_dir():
            result.append({
                "name": p.name,
                "status": get_status(p.name),
                "files": sum(1 for x in p.rglob("*") if x.is_file())
            })
    return {"projects": result}

@app.post("/api/upload")
async def upload(
    name: str = Form(...),
    file: UploadFile = File(...),
    authorization: Optional[str] = Header(default=None)
):
    auth(authorization)
    name = safe_name(name)
    dest = project_path(name)
    raw = await file.read(MAX_UPLOAD + 1)
    if not raw or len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "Upload must be between 1 byte and 100 MB.")
    filename = Path(file.filename or "upload").name
    if filename.lower().endswith(".py"):
        dest.mkdir(parents=True, exist_ok=True)
        (dest / filename).write_bytes(raw)
        return {"ok": True, "name": name, "message": f"Uploaded {filename}"}
    if not filename.lower().endswith(".zip"):
        raise HTTPException(400, "Only .py and .zip files are supported.")
    temp_zip = dest.parent / f".{name}.upload.zip"
    dest.mkdir(parents=True, exist_ok=True)
    temp_zip.write_bytes(raw)
    total = 0
    try:
        with zipfile.ZipFile(temp_zip) as zf:
            for info in zf.infolist():
                target = (dest / info.filename).resolve()
                if target != dest.resolve() and dest.resolve() not in target.parents:
                    raise HTTPException(400, "ZIP contains an unsafe file path.")
                if info.is_dir():
                    continue
                total += info.file_size
                if total > MAX_EXTRACTED:
                    raise HTTPException(413, "Extracted ZIP exceeds 250 MB.")
            zf.extractall(dest)
    except zipfile.BadZipFile:
        raise HTTPException(400, "Invalid ZIP archive.")
    finally:
        temp_zip.unlink(missing_ok=True)
    return {"ok": True, "name": name, "message": "ZIP extracted successfully."}

@app.post("/api/{name}/start")
def start(name: str, entry: str = Form("main.py"), authorization: Optional[str] = Header(default=None)):
    auth(authorization)
    name = safe_name(name)
    folder = project_path(name)
    if not folder.is_dir():
        raise HTTPException(404, "Project not found.")
    entry_path = (folder / entry).resolve()
    if folder.resolve() not in entry_path.parents or not entry_path.is_file() or entry_path.suffix != ".py":
        raise HTTPException(400, "Entry file must be a .py file inside this project.")
    with lock:
        old = processes.get(name)
        if old and old.poll() is None:
            raise HTTPException(409, "Project is already running.")
        log = open(log_path(name), "ab", buffering=0)
        env = {
            "PATH": os.getenv("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": str(folder),
            "PYTHONUNBUFFERED": "1",
            "PYTHONDONTWRITEBYTECODE": "1"
        }
        try:
            proc = subprocess.Popen(
                [sys.executable, "-u", str(entry_path)],
                cwd=str(folder),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=env,
                start_new_session=True
            )
        except Exception:
            log.close()
            raise
        processes[name] = proc
    return {"ok": True, "status": "running", "pid": proc.pid}

@app.post("/api/{name}/stop")
def stop(name: str, authorization: Optional[str] = Header(default=None)):
    auth(authorization)
    name = safe_name(name)
    with lock:
        proc = processes.get(name)
        if not proc or proc.poll() is not None:
            processes.pop(name, None)
            return {"ok": True, "status": "stopped"}
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=5)
        except Exception:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except Exception:
                pass
        processes.pop(name, None)
    return {"ok": True, "status": "stopped"}

@app.get("/api/{name}/logs")
def logs(name: str, authorization: Optional[str] = Header(default=None)):
    auth(authorization)
    p = log_path(name)
    if not p.exists():
        return {"logs": ""}
    data = p.read_bytes()[-50000:]
    return {"logs": data.decode("utf-8", errors="replace")}

@app.get("/api/{name}/files")
def project_files(name: str, authorization: Optional[str] = Header(default=None)):
    auth(authorization)
    folder = project_path(name)
    if not folder.is_dir():
        raise HTTPException(404, "Project not found.")
    return {"files": [str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file()]}

@app.delete("/api/{name}")
def delete_project(name: str, authorization: Optional[str] = Header(default=None)):
    auth(authorization)
    name = safe_name(name)
    if get_status(name) == "running":
        raise HTTPException(409, "Stop the project before deleting it.")
    shutil.rmtree(project_path(name), ignore_errors=True)
    log_path(name).unlink(missing_ok=True)
    return {"ok": True, "message": "Project deleted."}
