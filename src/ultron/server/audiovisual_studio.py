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

from fastapi import APIRouter, HTTPException, Request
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
    format: str = Field(default="vertical", pattern=r"^(vertical|horizontal|square)$")
    duration_minutes: int = Field(default=1, ge=1, le=90)
    language: str = Field(default="es", min_length=2, max_length=12)

class PublishRequest(BaseModel):
    project_id: str
    platforms: list[str] = Field(min_length=1, max_length=5)
    caption: str = Field(default="", max_length=2200)
    scheduled_at: str | None = None

@router.get("")
async def get_studio(request: Request):
    with _lock:
        data = _read()
    return {
        **data,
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
            "caption": body.caption,
            "scheduled_at": body.scheduled_at,
            "status": "needs_connection",
            "created_at": _now(),
            "detail": "Conecta cada red mediante su autorización oficial antes de publicar.",
        }
        data["publishing"].insert(0, job)
        _write(data)
    return job
