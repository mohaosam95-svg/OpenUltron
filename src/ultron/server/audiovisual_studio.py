"""Local-first audiovisual studio API.

Projects and categories are stored in the user's OpenJarvis data directory.
Provider secrets are deliberately not accepted by these endpoints; the studio
reuses Ultron's configured inference engine and platform OAuth is added only
through official platform authorization flows.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/v1/studio", tags=["audiovisual-studio"])
_lock = threading.RLock()
_DEFAULT_CATEGORIES = [
    {"id": "islamic", "name": "Vídeos islámicos", "description": "Contenido islámico revisado y educativo", "color": "#16a37a"},
    {"id": "interesting", "name": "Vídeos interesantes", "description": "Historias, ciencia y curiosidades", "color": "#6d7cff"},
    {"id": "documentary", "name": "Documentales", "description": "Historias y reportajes de formato largo", "color": "#d69b45"},
]

def _data_dir() -> Path:
    override = os.environ.get("OPENJARVIS_STUDIO_DIR", "").strip()
    root = Path(override).expanduser() if override else Path.home() / ".openjarvis" / "studio"
    root.mkdir(parents=True, exist_ok=True)
    return root

def _state_path() -> Path:
    return _data_dir() / "studio.json"

def _read() -> dict[str, Any]:
    path = _state_path()
    if not path.exists():
        return {"categories": _DEFAULT_CATEGORIES, "projects": [], "publishing": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("invalid state")
        data.setdefault("categories", list(_DEFAULT_CATEGORIES))
        data.setdefault("projects", [])
        data.setdefault("publishing", [])
        return data
    except (OSError, ValueError, json.JSONDecodeError):
        raise HTTPException(status_code=500, detail="No se pudo leer el espacio de trabajo del estudio")

def _write(data: dict[str, Any]) -> None:
    path = _state_path()
    fd, temp_name = tempfile.mkstemp(prefix="studio-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()

class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    description: str = Field(default="", max_length=240)
    color: str = Field(default="#6d7cff", pattern=r"^#[0-9a-fA-F]{6}$")

class ProjectCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    category_id: str = Field(min_length=1, max_length=80)
    prompt: str = Field(default="", max_length=8000)
    script: str = Field(default="", max_length=24000)
    format: str = Field(default="vertical", pattern=r"^(vertical|horizontal|square)$")
    duration_minutes: int = Field(default=1, ge=1, le=90)
    language: str = Field(default="es", min_length=2, max_length=12)

class PublishRequest(BaseModel):
    project_id: str
    platforms: list[str] = Field(min_length=1, max_length=5)
    caption: str = Field(default="", max_length=2200)
    scheduled_at: str | None = None
    accounts_per_platform: dict[str, int] = Field(default_factory=dict)

@router.get("")
async def get_studio(request: Request):
    with _lock:
        data = _read()
    library = []
    for project in data["projects"]:
        category = next((c["name"] for c in data["categories"] if c["id"] == project.get("category_id")), "Sin categoría")
        for asset in project.get("assets", []):
            library.append({
                **{k: v for k, v in asset.items() if k != "path"},
                "project_id": project["id"],
                "project_title": project["title"],
                "category_id": project.get("category_id"),
                "category_name": category,
                "url": f"/v1/studio/assets/{asset['id']}",
            })
    raw_accounts = os.environ.get("OPENJARVIS_STUDIO_DRIVE_ACCOUNTS", "").strip()
    configured_accounts = []
    if raw_accounts:
        try:
            parsed_accounts = json.loads(raw_accounts)
            if isinstance(parsed_accounts, list):
                for index, account in enumerate(parsed_accounts[:4], start=1):
                    if isinstance(account, dict):
                        connected = bool(account.get("connected")) and bool(account.get("email"))
                        configured_accounts.append({
                            "id": str(account.get("id") or f"drive-{index}"),
                            "label": str(account.get("label") or f"Cuenta Google {index}"),
                            "email": str(account.get("email") or ""),
                            "connected": connected,
                            "status": "connected" if connected else "needs_oauth",
                        })
        except (TypeError, ValueError):
            configured_accounts = []
    while len(configured_accounts) < 4:
        index = len(configured_accounts) + 1
        configured_accounts.append({"id": f"drive-{index}", "label": f"Cuenta Google {index}", "email": "", "connected": False, "status": "needs_oauth"})
    return {
        **data,
        "library": library,
        "storage_accounts": configured_accounts,
        "ai": {"configured": getattr(request.app.state, "engine", None) is not None, "mode": getattr(request.app.state, "engine_name", "") or "ultron-engine", "model": getattr(request.app.state, "model", "")},
        "platforms": [
            {"id": "youtube", "name": "YouTube", "connected": False, "status": "oauth_required"},
            {"id": "instagram", "name": "Instagram", "connected": False, "status": "oauth_required"},
            {"id": "tiktok", "name": "TikTok", "connected": False, "status": "oauth_required"},
            {"id": "facebook", "name": "Facebook", "connected": False, "status": "oauth_required"},
        ],
    }

def _engine():
    # Router functions receive Request in later generation endpoints; this
    # helper is intentionally only a readiness probe, not a second AI client.
    return None

@router.post("/categories")
async def create_category(body: CategoryCreate):
    slug = re.sub(r"[^a-z0-9]+", "-", body.name.lower()).strip("-")[:60] or uuid.uuid4().hex[:8]
    with _lock:
        data = _read()
        if any(c["id"] == slug for c in data["categories"]):
            slug = f"{slug}-{uuid.uuid4().hex[:5]}"
        item = {"id": slug, **body.model_dump()}
        data["categories"].append(item)
        _write(data)
    return item

@router.delete("/categories/{category_id}")
async def delete_category(category_id: str):
    if category_id in {"islamic", "interesting"}:
        raise HTTPException(status_code=400, detail="Las categorías iniciales no se pueden eliminar")
    with _lock:
        data = _read()
        if any(p.get("category_id") == category_id for p in data["projects"]):
            raise HTTPException(status_code=409, detail="La categoría contiene proyectos")
        before = len(data["categories"])
        data["categories"] = [c for c in data["categories"] if c["id"] != category_id]
        if len(data["categories"]) == before:
            raise HTTPException(status_code=404, detail="Categoría no encontrada")
        _write(data)
    return {"deleted": category_id}

@router.post("/projects")
async def create_project(body: ProjectCreate):
    with _lock:
        data = _read()
        if not any(c["id"] == body.category_id for c in data["categories"]):
            raise HTTPException(status_code=404, detail="Categoría no encontrada")
        project = {
            "id": uuid.uuid4().hex,
            **body.model_dump(),
            "status": "draft",
            "created_at": _now(),
            "updated_at": _now(),
            "assets": [],
            "timeline": [],
        }
        data["projects"].insert(0, project)
        _write(data)
    return project


@router.post("/projects/{project_id}/assets")
async def upload_project_asset(project_id: str, file: UploadFile = File(...)):
    allowed = {".mp4", ".mov", ".webm", ".mkv", ".jpg", ".jpeg", ".png", ".webp", ".mp3", ".wav"}
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in allowed:
        raise HTTPException(status_code=415, detail="Formato no admitido")
    with _lock:
        data = _read()
        project = next((p for p in data["projects"] if p["id"] == project_id), None)
        if project is None:
            raise HTTPException(status_code=404, detail="Proyecto no encontrado")
        asset_id = uuid.uuid4().hex
        media_dir = _data_dir() / "media"
        media_dir.mkdir(parents=True, exist_ok=True)
        target = media_dir / f"{asset_id}{suffix}"
        size = 0
        try:
            with target.open("wb") as output:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > 512 * 1024 * 1024:
                        raise HTTPException(status_code=413, detail="El archivo supera el límite de 512 MB")
                    output.write(chunk)
        except Exception:
            target.unlink(missing_ok=True)
            raise
        asset = {
            "id": asset_id, "filename": Path(file.filename or f"asset{suffix}").name,
            "path": str(target), "size_bytes": size,
            "content_type": file.content_type or "application/octet-stream",
            "created_at": _now(),
        }
        project.setdefault("assets", []).append(asset)
        project["updated_at"] = _now()
        _write(data)
    return {k: v for k, v in asset.items() if k != "path"}

@router.get("/assets/{asset_id}")
async def get_project_asset(asset_id: str):
    with _lock:
        data = _read()
        asset = next((a for p in data["projects"] for a in p.get("assets", []) if a["id"] == asset_id), None)
    if asset is None:
        raise HTTPException(status_code=404, detail="Archivo no encontrado")
    path = Path(asset["path"]).resolve()
    if path.parent != (_data_dir() / "media").resolve() or not path.is_file():
        raise HTTPException(status_code=404, detail="Archivo no disponible")
    return FileResponse(path, media_type=asset.get("content_type", "application/octet-stream"), filename=asset.get("filename"))

@router.delete("/projects/{project_id}")
async def delete_project(project_id: str):
    with _lock:
        data = _read()
        before = len(data["projects"])
        data["projects"] = [p for p in data["projects"] if p["id"] != project_id]
        if len(data["projects"]) == before:
            raise HTTPException(status_code=404, detail="Proyecto no encontrado")
        _write(data)
    return {"deleted": project_id}

@router.post("/publish")
async def queue_publish(body: PublishRequest):
    allowed = {"youtube", "instagram", "tiktok", "facebook"}
    if any(p not in allowed for p in body.platforms):
        raise HTTPException(status_code=400, detail="Plataforma no admitida")
    with _lock:
        data = _read()
        project = next((p for p in data["projects"] if p["id"] == body.project_id), None)
        if project is None:
            raise HTTPException(status_code=404, detail="Proyecto no encontrado")
        # Never report a post as scheduled/published until OAuth and the
        # platform's upload API have actually accepted the media.
        job = {
            "id": uuid.uuid4().hex,
            "project_id": body.project_id,
            "platforms": body.platforms,
            "accounts_per_platform": {p: max(1, min(10, int(body.accounts_per_platform.get(p, 1)))) for p in body.platforms},
            "caption": body.caption,
            "scheduled_at": body.scheduled_at,
            "status": "needs_connection",
            "created_at": _now(),
            "detail": "Conecta cada red mediante su autorización oficial antes de publicar.",
        }
        data["publishing"].insert(0, job)
        _write(data)
    return job
