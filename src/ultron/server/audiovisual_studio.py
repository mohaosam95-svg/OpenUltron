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
from html import unescape
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import httpx
from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/v1/studio", tags=["audiovisual-studio"])
_lock = threading.RLock()
_DEFAULT_CATEGORIES = [
    {
        "id": "islamic",
        "name": "Vídeos islámicos",
        "description": "Contenido islámico revisado y educativo",
        "color": "#16a37a",
        "audio_policy": (
            "Prioriza nasheeds sin instrumentos cuando sea apropiado, recitación "
            "auténtica con permiso, voz y ambientes discretos. Nunca añadas música "
            "incompatible con el brief religioso ni atribuyas recitaciones sin verificar."
        ),
    },
    {
        "id": "interesting",
        "name": "Vídeos interesantes",
        "description": "Historias, ciencia y curiosidades",
        "color": "#6d7cff",
        "audio_policy": (
            "Usa música instrumental o efectos que refuercen el ritmo y la emoción "
            "sin tapar la narración. Ajusta la energía al tema y evita pistas discordantes."
        ),
    },
    {
        "id": "documentary",
        "name": "Documentales",
        "description": "Historias y reportajes de formato largo",
        "color": "#d69b45",
        "audio_policy": (
            "Prefiere ambientes realistas, música cinematográfica discreta y efectos "
            "contextuales. Mantén inteligible la narración y evita dramatizar hechos "
            "sin fundamento."
        ),
    },
]


def _data_dir() -> Path:
    override = os.environ.get("OPENJARVIS_STUDIO_DIR", "").strip()
    root = (
        Path(override).expanduser()
        if override
        else Path.home() / ".openjarvis" / "studio"
    )
    root.mkdir(parents=True, exist_ok=True)
    return root


def _state_path() -> Path:
    return _data_dir() / "studio.json"


def _read() -> dict[str, Any]:
    path = _state_path()
    if not path.exists():
        return {
            "categories": [dict(item) for item in _DEFAULT_CATEGORIES],
            "projects": [],
            "publishing": [],
        }
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("invalid state")
        data.setdefault("categories", [dict(item) for item in _DEFAULT_CATEGORIES])
        for category in data["categories"]:
            default = next(
                (item for item in _DEFAULT_CATEGORIES if item["id"] == category.get("id")),
                None,
            )
            if default:
                category.setdefault("audio_policy", default["audio_policy"])
            else:
                category.setdefault(
                    "audio_policy",
                    "Elige audio coherente con el tema y respeta las licencias y atribuciones.",
                )
        data.setdefault("projects", [])
        data.setdefault("publishing", [])
        return data
    except (OSError, ValueError, json.JSONDecodeError):
        raise HTTPException(
            status_code=500,
            detail="No se pudo leer el espacio de trabajo del estudio",
        )


def _write(data: dict[str, Any]) -> None:
    path = _state_path()
    fd, temp_name = tempfile.mkstemp(
        prefix="studio-",
        suffix=".tmp",
        dir=str(path.parent),
    )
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
    audio_policy: str = Field(
        default="Elige audio coherente con el tema y respeta las licencias y atribuciones.",
        max_length=600,
    )


class ProjectCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    category_id: str = Field(min_length=1, max_length=80)
    prompt: str = Field(default="", max_length=8000)
    script: str = Field(default="", max_length=24000)
    format: str = Field(default="vertical", pattern=r"^(vertical|horizontal|square)$")
    duration_minutes: int = Field(default=1, ge=1, le=90)
    language: str = Field(default="es", min_length=2, max_length=12)


class SceneGenerationRequest(BaseModel):
    scene_count: int = Field(default=8, ge=2, le=60)
    include_narration: bool = True


class GeneratedScene(BaseModel):
    index: int = Field(ge=1)
    duration_seconds: float = Field(ge=1, le=600, allow_inf_nan=False)
    visual_prompt: str = Field(min_length=1, max_length=1200)
    narration: str = Field(default="", max_length=1600)
    on_screen_text: str = Field(default="", max_length=240)
    transition: str = Field(default="cut", pattern=r"^(cut|fade|dissolve|wipe)$")
    audio_search_terms: list[str] = Field(default_factory=list, max_length=4)


class PublishRequest(BaseModel):
    project_id: str
    platforms: list[str] = Field(min_length=1, max_length=5)
    caption: str = Field(default="", max_length=2200)
    scheduled_at: str | None = None
    accounts_per_platform: dict[str, int] = Field(default_factory=dict)


class ScheduleUpdate(BaseModel):
    scheduled_at: str = Field(min_length=20, max_length=64)


class ProjectUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    category_id: str | None = Field(default=None, min_length=1, max_length=80)
    prompt: str | None = Field(default=None, max_length=8000)
    script: str | None = Field(default=None, max_length=24000)
    format: str | None = Field(
        default=None, pattern=r"^(vertical|horizontal|square)$"
    )
    duration_minutes: int | None = Field(default=None, ge=1, le=90)
    language: str | None = Field(default=None, min_length=2, max_length=12)


@router.get("")
async def get_studio(request: Request):
    with _lock:
        data = _read()
    library = []
    for project in data["projects"]:
        category = next(
            (
                c["name"]
                for c in data["categories"]
                if c["id"] == project.get("category_id")
            ),
            "Sin categoría",
        )
        for asset in project.get("assets", []):
            library.append({
                **{k: v for k, v in asset.items() if k != "path"},
                "project_id": project["id"],
                "project_title": project["title"],
                "category_id": project.get("category_id"),
                "category_name": category,
                "url": f"/v1/studio/assets/{asset['id']}",
            })
    public_projects = []
    for project in data["projects"]:
        public_projects.append({
            **{
                key: value
                for key, value in project.items()
                if key not in {"assets", "renders"}
            },
            "assets": [
                {key: value for key, value in asset.items() if key != "path"}
                for asset in project.get("assets", [])
            ],
            "renders": [
                {key: value for key, value in render.items() if key != "path"}
                for render in project.get("renders", [])
            ],
        })
    return {
        "categories": data["categories"],
        "projects": public_projects,
        "publishing": data["publishing"],
        "library": library,
        "ai": {
            "configured": getattr(request.app.state, "engine", None) is not None,
            "mode": getattr(request.app.state, "engine_name", "") or "ultron-engine",
            "model": getattr(request.app.state, "model", ""),
        },
        "platforms": [
            {
                "id": "youtube",
                "name": "YouTube",
                "connected": False,
                "status": "oauth_required",
            },
            {
                "id": "instagram",
                "name": "Instagram",
                "connected": False,
                "status": "oauth_required",
            },
            {
                "id": "tiktok",
                "name": "TikTok",
                "connected": False,
                "status": "oauth_required",
            },
            {
                "id": "facebook",
                "name": "Facebook",
                "connected": False,
                "status": "oauth_required",
            },
        ],
    }


def _engine():
    # Router functions receive Request in later generation endpoints; this
    # helper is intentionally only a readiness probe, not a second AI client.
    return None


@router.post("/categories")
async def create_category(body: CategoryCreate):
    slug = (
        re.sub(r"[^a-z0-9]+", "-", body.name.lower()).strip("-")[:60]
        or uuid.uuid4().hex[:8]
    )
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
    if category_id in {item["id"] for item in _DEFAULT_CATEGORIES}:
        raise HTTPException(
            status_code=400,
            detail="Las categorías iniciales no se pueden eliminar",
        )
    with _lock:
        data = _read()
        if any(p.get("category_id") == category_id for p in data["projects"]):
            raise HTTPException(
                status_code=409,
                detail="La categoría contiene proyectos",
            )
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


@router.post("/projects/{project_id}/generate-scenes")
async def generate_project_scenes(
    project_id: str,
    body: SceneGenerationRequest,
    request: Request,
):
    """Generate an editable scene plan with the configured Ultron inference engine."""
    engine = getattr(request.app.state, "engine", None)
    if engine is None or not callable(getattr(engine, "generate", None)):
        raise HTTPException(
            status_code=503,
            detail="No hay un motor de IA configurado para generar escenas",
        )
    with _lock:
        data = _read()
        project = next(
            (item for item in data["projects"] if item["id"] == project_id),
            None,
        )
        if project is None:
            raise HTTPException(status_code=404, detail="Proyecto no encontrado")
        snapshot = dict(project)
        category = next(
            (item for item in data["categories"]
             if item["id"] == project.get("category_id")),
            {"name": "General"},
        )
    scene_count = min(body.scene_count, max(2, snapshot["duration_minutes"] * 4))
    prompt = (
        "Eres un director audiovisual y guionista. Crea un plan de escenas "
        "original, coherente y producible a partir de este proyecto. "
        "Devuelve SOLO un objeto JSON válido con la clave \"scenes\" y un "
        "array de exactamente el número solicitado. Cada escena debe tener "
        "index (entero empezando en 1), duration_seconds (número), "
        "visual_prompt (descripción visual concreta, sin texto incrustado), "
        "narration (texto hablado en el idioma indicado), on_screen_text "
        "(máximo 8 palabras), transition (cut, fade, dissolve o wipe) y "
        "audio_search_terms (2-4 consultas breves para encontrar música o "
        "efectos que encajen con la escena). "
        "La suma de duraciones debe aproximarse a la duración total. "
        "No inventes citas, datos ni fuentes. Para contenido religioso, "
        "evita atribuciones no verificadas y señala en narration cualquier "
        "dato que requiera revisión. "
        f"Proyecto: {snapshot['title']}\nCategoría: {category['name']}\n"
        f"Brief: {snapshot.get('prompt', '')}\nGuion base: "
        f"{snapshot.get('script', '')}\nPolítica de audio de la categoría: "
        f"{category.get('audio_policy', '')}\nIdioma: {snapshot.get('language', 'es')}\n"
        f"Duración total: {snapshot['duration_minutes'] * 60} segundos\n"
        f"Número de escenas: {scene_count}\n"
        f"Incluir narración: {body.include_narration}"
    )
    import asyncio

    model = getattr(request.app.state, "model", "") or None

    def _generate_text(text: str) -> str:
        result = engine.generate(
            [{"role": "user", "content": text}],
            **({"model": model} if model else {}),
        )
        return result.get("content", "") if isinstance(result, dict) else str(result)

    try:
        content = await asyncio.to_thread(_generate_text, prompt)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"El motor de IA no pudo generar las escenas: {exc}",
        ) from exc

    # A second model pass acts as a continuity editor and returns strict JSON.
    review_prompt = (
        "Actúa como supervisor de continuidad y editor audiovisual. Revisa "
        "el plan de escenas siguiente. Corrige repeticiones visuales, escenas "
        "genéricas, duración incoherente, narración redundante y audio que "
        "no encaje. Refuerza variedad de planos, acciones concretas, "
        "iluminación, composición y continuidad. Respeta estrictamente la "
        "política de audio de la categoría. Para contenido islámico no "
        "inventes referencias ni representes profetas. Mantén exactamente "
        f"{scene_count} escenas y una duración total cercana a "
        f"{snapshot['duration_minutes'] * 60} segundos. " 
        "Cada escena debe contener index, duration_seconds, visual_prompt, "
        "narration, on_screen_text, transition y audio_search_terms. "
        "Devuelve SOLO JSON válido con la clave scenes. No añadas Markdown. "
        "\n\nPLAN ORIGINAL:\n" + content
    )
    try:
        reviewed_content = await asyncio.to_thread(_generate_text, review_prompt)
        reviewed_match = re.search(r"\{[\s\S]*\}", reviewed_content)
        if reviewed_match:
            reviewed_payload = json.loads(reviewed_match.group(0))
            reviewed_scenes = reviewed_payload.get("scenes")
            if isinstance(reviewed_scenes, list) and len(reviewed_scenes) == scene_count:
                content = reviewed_content
    except Exception:
        # Keep the first plan if the editorial pass is temporarily unavailable.
        pass
    try:
        match = re.search(r"\{[\s\S]*\}", content)
        if not match:
            raise ValueError("No se encontró un objeto JSON")
        payload = json.loads(match.group(0))
        raw_scenes = payload.get("scenes")
        if not isinstance(raw_scenes, list) or len(raw_scenes) != scene_count:
            raise ValueError("El número de escenas devuelto no coincide")
        scenes = [GeneratedScene.model_validate(item) for item in raw_scenes]
        total = sum(scene.duration_seconds for scene in scenes)
        target = snapshot["duration_minutes"] * 60
        if abs(total - target) > max(15, target * 0.15):
            raise ValueError(
                "La duración total de las escenas se aleja demasiado del objetivo"
            )
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=502,
            detail=f"La IA devolvió un plan de escenas no válido: {exc}",
        ) from exc
    with _lock:
        latest = _read()
        target_project = next(
            (item for item in latest["projects"] if item["id"] == project_id),
            None,
        )
        if target_project is None:
            raise HTTPException(status_code=404, detail="El proyecto se eliminó")
        target_project["scene_plan"] = [scene.model_dump() for scene in scenes]
        target_project["updated_at"] = _now()
        _write(latest)
    return {
        "project_id": project_id,
        "scenes": [scene.model_dump() for scene in scenes],
        "duration_seconds": total,
    }


class AudioImportRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=240)


def _metadata_value(metadata: dict, key: str, fallback: str = "") -> str:
    raw = metadata.get(key, {})
    value = raw.get("value", "") if isinstance(raw, dict) else ""
    return unescape(str(value)).strip() or fallback


def _license_is_editable(license_name: str) -> bool:
    normalized = license_name.casefold().strip()
    if normalized in {"cc0", "cc0 1.0", "public domain", "public domain mark"}:
        return True
    return re.fullmatch(r"cc by(?:-sa)?(?: \d(?:\.\d)?)?", normalized) is not None


@router.get("/audio/search")
async def search_free_audio(q: str, limit: int = 12):
    query = q.strip()
    if len(query) < 2 or len(query) > 160:
        raise HTTPException(
            status_code=422,
            detail="Escribe al menos 2 caracteres para buscar audio",
        )
    limit = max(1, min(limit, 20))
    params = {
        "action": "query",
        "format": "json",
        "formatversion": "2",
        "generator": "search",
        "gsrnamespace": "6",
        "gsrsearch": f"filetype:audio {query}",
        "gsrlimit": str(limit * 3),
        "prop": "imageinfo",
        "iiprop": "url|mime|size|extmetadata",
    }
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
            response = await client.get("https://commons.wikimedia.org/w/api.php", params=params)
            response.raise_for_status()
            payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(
            status_code=502,
            detail="No se pudo consultar la biblioteca de audio libre",
        ) from exc

    results = []
    for page in payload.get("query", {}).get("pages", []):
        info = (page.get("imageinfo") or [{}])[0]
        if not info.get("mime", "").startswith("audio/"):
            continue
        metadata = info.get("extmetadata") or {}
        license_name = _metadata_value(metadata, "LicenseShortName")
        if not _license_is_editable(license_name):
            continue
        title = page.get("title", "").removeprefix("File:")
        results.append({
            "title": title,
            "url": info.get("url"),
            "mime": info.get("mime"),
            "size_bytes": info.get("size"),
            "artist": _metadata_value(metadata, "Artist", "Autor no indicado"),
            "license": license_name,
            "license_url": _metadata_value(metadata, "LicenseUrl"),
            "description_url": page.get("canonicalurl") or (
                "https://commons.wikimedia.org/wiki/"
                + quote(page.get("title", "").replace(" ", "_"))
            ),
            "source": "Wikimedia Commons",
        })
        if len(results) >= limit:
            break
    return {"query": query, "source": "Wikimedia Commons", "results": results}


@router.post("/audio/import")
async def import_free_audio(body: AudioImportRequest):
    parsed_title = "File:" + body.title
    params = {
        "action": "query",
        "format": "json",
        "formatversion": "2",
        "titles": parsed_title,
        "prop": "imageinfo",
        "iiprop": "url|mime|size|extmetadata",
    }
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
            metadata_response = await client.get(
                "https://commons.wikimedia.org/w/api.php",
                params=params,
            )
            metadata_response.raise_for_status()
            pages = metadata_response.json().get("query", {}).get("pages", [])
            page = pages[0] if pages else {}
            info = (page.get("imageinfo") or [{}])[0]
            verified_url = info.get("url", "")
            parsed = urlsplit(verified_url)
            suffix = Path(parsed.path).suffix.lower()
            license_data = info.get("extmetadata") or {}
            license_name = _metadata_value(license_data, "LicenseShortName")
            if (
                parsed.scheme != "https"
                or parsed.hostname != "upload.wikimedia.org"
                or parsed.port not in (None, 443)
                or suffix not in {".mp3", ".wav", ".ogg", ".oga", ".flac", ".m4a"}
                or not info.get("mime", "").startswith("audio/")
                or not _license_is_editable(license_name)
            ):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "La pista no tiene una licencia editable permitida "
                        "o no es un audio válido"
                    ),
                )
            declared_size = int(info.get("size") or 0)
            if declared_size > 30 * 1024 * 1024:
                raise HTTPException(status_code=413, detail="El audio supera el límite de 30 MB")

            with _lock:
                state = _read()
                if not any(project.get("id") == body.project_id for project in state["projects"]):
                    raise HTTPException(status_code=404, detail="Proyecto no encontrado")

            asset_id = uuid.uuid4().hex
            media_dir = _data_dir() / "media"
            media_dir.mkdir(parents=True, exist_ok=True)
            target = media_dir / f"{asset_id}{suffix}"
            size = 0
            async with client.stream("GET", verified_url) as response:
                response.raise_for_status()
                if (
                    response.url.scheme != "https"
                    or response.url.host != "upload.wikimedia.org"
                    or response.url.port not in (None, 443)
                ):
                    raise HTTPException(
                        status_code=400,
                        detail="La redirección del audio no es segura",
                    )
                content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
                if not content_type.startswith("audio/"):
                    raise HTTPException(
                        status_code=415,
                        detail="La fuente no devolvió un archivo de audio",
                    )
                with target.open("wb") as output:
                    async for chunk in response.aiter_bytes(256 * 1024):
                        size += len(chunk)
                        if size > 30 * 1024 * 1024:
                            raise HTTPException(
                                status_code=413,
                                detail="El audio supera el límite de 30 MB",
                            )
                        output.write(chunk)
            if size == 0:
                raise HTTPException(status_code=502, detail="La fuente devolvió un archivo vacío")
    except HTTPException:
        if "target" in locals():
            target.unlink(missing_ok=True)
        raise
    except (httpx.HTTPError, ValueError) as exc:
        if "target" in locals():
            target.unlink(missing_ok=True)
        raise HTTPException(
            status_code=502,
            detail="No se pudo importar el audio desde Wikimedia Commons",
        ) from exc

    asset = {
        "id": asset_id,
        "filename": re.sub(r"[^a-zA-Z0-9._-]+", "-", body.title).strip("-")[:100] + suffix,
        "path": str(target),
        "size_bytes": size,
        "content_type": content_type,
        "created_at": _now(),
        "kind": "audio",
        "source": "Wikimedia Commons",
        "source_url": verified_url,
        "description_url": page.get("canonicalurl", ""),
        "artist": _metadata_value(license_data, "Artist", "Autor no indicado"),
        "license": license_name,
        "license_url": _metadata_value(license_data, "LicenseUrl"),
    }
    with _lock:
        latest = _read()
        project = next(
            (item for item in latest["projects"] if item.get("id") == body.project_id),
            None,
        )
        if project is None:
            target.unlink(missing_ok=True)
            raise HTTPException(
                status_code=409,
                detail="El proyecto se eliminó durante la importación",
            )
        project.setdefault("assets", []).append(asset)
        project["updated_at"] = _now()
        _write(latest)
    return {key: value for key, value in asset.items() if key != "path"} | {
        "url": f"/v1/studio/assets/{asset_id}"
    }


@router.post("/projects/{project_id}/assets")
async def upload_project_asset(project_id: str, file: UploadFile = File(...)):
    allowed = {
        ".mp4",
        ".mov",
        ".webm",
        ".mkv",
        ".m4v",
        ".avi",
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".mp3",
        ".wav",
        ".ogg",
        ".oga",
        ".flac",
        ".m4a",
    }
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
                        raise HTTPException(
                            status_code=413,
                            detail="El archivo supera el límite de 512 MB",
                        )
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
        asset = next(
            (
                a
                for p in data["projects"]
                for a in p.get("assets", [])
                if a["id"] == asset_id
            ),
            None,
        )
    if asset is None:
        raise HTTPException(status_code=404, detail="Archivo no encontrado")
    path = Path(asset["path"]).resolve()
    if path.parent != (_data_dir() / "media").resolve() or not path.is_file():
        raise HTTPException(status_code=404, detail="Archivo no disponible")
    return FileResponse(
        path,
        media_type=asset.get("content_type", "application/octet-stream"),
        filename=asset.get("filename"),
    )


@router.patch("/projects/{project_id}")
async def update_project(project_id: str, body: ProjectUpdate):
    updates = body.model_dump(exclude_unset=True)
    with _lock:
        data = _read()
        project = next(
            (item for item in data["projects"] if item["id"] == project_id),
            None,
        )
        if project is None:
            raise HTTPException(status_code=404, detail="Proyecto no encontrado")
        category_id = updates.get("category_id")
        if category_id and not any(
            category["id"] == category_id for category in data["categories"]
        ):
            raise HTTPException(status_code=404, detail="Categoría no encontrada")
        project.update({
            key: value for key, value in updates.items() if value is not None
        })
        project["updated_at"] = _now()
        _write(data)
    return {"id": project_id, "updated_fields": list(updates)}


def _cleanup_project_files(project: dict[str, Any]) -> tuple[int, int]:
    roots = {
        "media": (_data_dir() / "media").resolve(),
        "renders": (_data_dir() / "renders").resolve(),
    }
    removed = 0
    failed = 0
    files = [
        (asset, "media") for asset in project.get("assets", [])
    ] + [
        (render, "renders") for render in project.get("renders", [])
    ]
    for item, root_name in files:
        path = Path(item.get("path", "")).resolve()
        if path.parent != roots[root_name]:
            continue
        try:
            if path.is_file():
                path.unlink()
                removed += 1
        except OSError:
            failed += 1
    return removed, failed


@router.delete("/projects/{project_id}")
async def delete_project(project_id: str):
    with _lock:
        data = _read()
        project = next(
            (item for item in data["projects"] if item["id"] == project_id),
            None,
        )
        if project is None:
            raise HTTPException(status_code=404, detail="Proyecto no encontrado")
        data["projects"] = [
            item for item in data["projects"] if item["id"] != project_id
        ]
        _write(data)
    removed, cleanup_failures = _cleanup_project_files(project)
    return {
        "deleted": project_id,
        "files_removed": removed,
        "cleanup_failures": cleanup_failures,
    }


def _validated_schedule(value: str) -> str:
    try:
        scheduled = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="La fecha programada debe ser una fecha ISO 8601 válida",
        ) from exc
    if scheduled.tzinfo is None or scheduled.utcoffset() is None:
        raise HTTPException(
            status_code=400,
            detail="La fecha programada debe incluir zona horaria",
        )
    scheduled = scheduled.astimezone(timezone.utc)
    if scheduled <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=400,
            detail="La fecha programada debe estar en el futuro",
        )
    return scheduled.isoformat()


@router.post("/publish")
async def queue_publish(body: PublishRequest):
    allowed = {"youtube", "instagram", "tiktok", "facebook"}
    if any(p not in allowed for p in body.platforms):
        raise HTTPException(status_code=400, detail="Plataforma no admitida")
    scheduled_at = (
        _validated_schedule(body.scheduled_at) if body.scheduled_at else None
    )
    with _lock:
        data = _read()
        project = next(
            (p for p in data["projects"] if p["id"] == body.project_id),
            None,
        )
        if project is None:
            raise HTTPException(status_code=404, detail="Proyecto no encontrado")
        # This is a local schedule entry, not proof of remote publication.
        # Platform OAuth/upload APIs must confirm before a post is marked sent.
        job = {
            "id": uuid.uuid4().hex,
            "project_id": body.project_id,
            "platforms": body.platforms,
            "accounts_per_platform": {
                p: max(1, min(10, int(body.accounts_per_platform.get(p, 1))))
                for p in body.platforms
            },
            "caption": body.caption,
            "scheduled_at": scheduled_at,
            "schedule_state": "scheduled" if scheduled_at else "unscheduled",
            "status": "needs_connection",
            "created_at": _now(),
            "detail": (
                "Conecta cada red mediante su autorización oficial antes de publicar."
            ),
        }
        data["publishing"].insert(0, job)
        _write(data)
    return job


@router.patch("/publishing/{job_id}")
async def reschedule_publish(job_id: str, body: ScheduleUpdate):
    scheduled_at = _validated_schedule(body.scheduled_at)
    with _lock:
        data = _read()
        job = next(
            (item for item in data["publishing"] if item.get("id") == job_id),
            None,
        )
        if job is None:
            raise HTTPException(status_code=404, detail="Publicación no encontrada")
        if job.get("status") in {"published", "cancelled", "failed"}:
            raise HTTPException(
                status_code=409,
                detail="Esta publicación ya no se puede reprogramar",
            )
        job["scheduled_at"] = scheduled_at
        job["schedule_state"] = "scheduled"
        job["updated_at"] = _now()
        _write(data)
    return job


@router.delete("/publishing/{job_id}")
async def cancel_publish(job_id: str):
    with _lock:
        data = _read()
        job = next(
            (item for item in data["publishing"] if item.get("id") == job_id),
            None,
        )
        if job is None:
            raise HTTPException(status_code=404, detail="Publicación no encontrada")
        if job.get("status") == "published":
            raise HTTPException(
                status_code=409,
                detail="Una publicación enviada no se puede cancelar desde la agenda",
            )
        data["publishing"] = [
            item for item in data["publishing"] if item.get("id") != job_id
        ]
        _write(data)
    return {"cancelled": job_id}


class TimelineScene(BaseModel):
    asset_id: str = Field(min_length=1, max_length=80)
    duration_seconds: float = Field(ge=1, le=600, allow_inf_nan=False)
    trim_start_seconds: float = Field(
        default=0, ge=0, le=86400, allow_inf_nan=False
    )


class TimelineUpdate(BaseModel):
    scenes: list[TimelineScene] = Field(min_length=1, max_length=100)
    audio_asset_id: str | None = Field(default=None, max_length=80)
    audio_volume: float = Field(default=1, ge=0, le=2, allow_inf_nan=False)
    audio_fade_in_seconds: float = Field(
        default=0, ge=0, le=30, allow_inf_nan=False
    )
    audio_fade_out_seconds: float = Field(
        default=0, ge=0, le=30, allow_inf_nan=False
    )
    include_original_audio: bool = True


def _find_project_asset(
    project: dict[str, Any], asset_id: str
) -> dict[str, Any] | None:
    return next(
        (asset for asset in project.get("assets", []) if asset.get("id") == asset_id),
        None,
    )


def _safe_media_path(asset: dict[str, Any]) -> Path:
    media_root = (_data_dir() / "media").resolve()
    path = Path(asset.get("path", "")).resolve()
    if path.parent != media_root or not path.is_file():
        raise HTTPException(status_code=404, detail="Archivo multimedia no disponible")
    return path


@router.put("/projects/{project_id}/timeline")
async def update_project_timeline(project_id: str, body: TimelineUpdate):
    with _lock:
        data = _read()
        project = next((p for p in data["projects"] if p["id"] == project_id), None)
        if project is None:
            raise HTTPException(status_code=404, detail="Proyecto no encontrado")
        scenes = []
        total_duration = sum(scene.duration_seconds for scene in body.scenes)
        if total_duration > 5400:
            raise HTTPException(
                status_code=400,
                detail="La línea de tiempo no puede superar 90 minutos",
            )
        if (
            body.audio_fade_in_seconds + body.audio_fade_out_seconds
            > total_duration
        ):
            raise HTTPException(
                status_code=400,
                detail="La suma de los fundidos supera la duración del vídeo",
            )
        for scene in body.scenes:
            asset = _find_project_asset(project, scene.asset_id)
            if asset is None:
                raise HTTPException(
                    status_code=400,
                    detail="Una escena usa un archivo que no pertenece al proyecto",
                )
            suffix = Path(asset.get("filename", "")).suffix.lower()
            if suffix not in {
                ".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi",
                ".jpg", ".jpeg", ".png", ".webp",
            }:
                raise HTTPException(
                    status_code=400,
                    detail="Las escenas solo admiten vídeos e imágenes",
                )
            _safe_media_path(asset)
            scenes.append(scene.model_dump())
        audio_asset_id = body.audio_asset_id
        if audio_asset_id:
            audio = _find_project_asset(project, audio_asset_id)
            if audio is None or Path(audio.get("filename", "")).suffix.lower() not in {
                ".mp3", ".wav", ".ogg", ".oga", ".flac", ".m4a"
            }:
                raise HTTPException(
                    status_code=400, detail="La pista de audio no es válida"
                )
            _safe_media_path(audio)
        project["timeline"] = scenes
        project["audio_asset_id"] = audio_asset_id
        project["audio_volume"] = body.audio_volume
        project["audio_fade_in_seconds"] = body.audio_fade_in_seconds
        project["audio_fade_out_seconds"] = body.audio_fade_out_seconds
        project["include_original_audio"] = body.include_original_audio
        project["updated_at"] = _now()
        _write(data)
    return {
        "project_id": project_id,
        "scenes": scenes,
        "audio_asset_id": audio_asset_id,
        "audio_volume": body.audio_volume,
        "audio_fade_in_seconds": body.audio_fade_in_seconds,
        "audio_fade_out_seconds": body.audio_fade_out_seconds,
        "include_original_audio": body.include_original_audio,
        "duration_seconds": total_duration,
    }


@router.post("/projects/{project_id}/render")
async def render_project(project_id: str):
    import asyncio
    import shutil

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise HTTPException(
            status_code=503,
            detail=(
                "FFmpeg no está instalado o no está disponible en PATH. "
                "Instala FFmpeg para habilitar el render."
            ),
        )
    with _lock:
        data = _read()
        project = next((p for p in data["projects"] if p["id"] == project_id), None)
        if project is None:
            raise HTTPException(status_code=404, detail="Proyecto no encontrado")
        timeline = list(project.get("timeline") or [])
        if not timeline:
            raise HTTPException(
                status_code=400,
                detail="Añade al menos una escena a la línea de tiempo",
            )
        assets = {asset["id"]: asset for asset in project.get("assets", [])}
        scene_assets = []
        for scene in timeline:
            asset = assets.get(scene.get("asset_id"))
            if asset is None:
                raise HTTPException(
                    status_code=400,
                    detail="La línea de tiempo contiene un archivo eliminado",
                )
            scene_assets.append((
                scene,
                _safe_media_path(asset),
                Path(asset["filename"]).suffix.lower(),
            ))
        audio_asset_id = project.get("audio_asset_id")
        audio_volume = float(project.get("audio_volume", 1))
        audio_fade_in = float(project.get("audio_fade_in_seconds", 0))
        audio_fade_out = float(project.get("audio_fade_out_seconds", 0))
        include_original_audio = bool(project.get("include_original_audio", True))
        audio_asset = assets.get(audio_asset_id) if audio_asset_id else None
        audio_path = _safe_media_path(audio_asset) if audio_asset else None
        video_format = project.get("format", "vertical")
        dimensions = {
            "vertical": (1080, 1920),
            "horizontal": (1920, 1080),
            "square": (1080, 1080),
        }
        width, height = dimensions.get(video_format, dimensions["vertical"])
        total_duration = sum(
            float(scene["duration_seconds"])
            for scene, _, _ in scene_assets
        )
        render_id = uuid.uuid4().hex
        render_dir = _data_dir() / "renders"
        render_dir.mkdir(parents=True, exist_ok=True)
        output_path = render_dir / f"{render_id}.mp4"

    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    filter_parts = []
    video_labels = []
    audio_labels = []
    input_index = 0
    ffprobe = shutil.which("ffprobe")
    for index, (scene, path, suffix) in enumerate(scene_assets):
        duration = float(scene["duration_seconds"])
        trim_start = float(scene.get("trim_start_seconds", 0))
        is_image = suffix in {".jpg", ".jpeg", ".png", ".webp"}
        video_input_index = input_index
        if is_image:
            command.extend([
                "-loop", "1", "-framerate", "30", "-t", str(duration),
                "-i", str(path),
            ])
        else:
            command.extend([
                "-ss", str(trim_start), "-t", str(duration), "-i", str(path)
            ])
        input_index += 1
        label = f"v{index}"
        filter_parts.append(
            f"[{video_input_index}:v]tpad=stop_mode=clone:stop_duration={duration},"
            f"trim=duration={duration},setpts=PTS-STARTPTS,"
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,"
            f"setsar=1,fps=30,format=yuv420p[{label}]"
        )
        video_labels.append(f"[{label}]")

        has_audio = False
        if include_original_audio and not is_image:
            if not ffprobe:
                output_path.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=503,
                    detail="FFprobe es necesario para conservar el audio original",
                )
            probe = await asyncio.create_subprocess_exec(
                ffprobe,
                "-v", "error",
                "-select_streams", "a:0",
                "-show_entries", "stream=codec_type",
                "-of", "csv=p=0",
                str(path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                probe_stdout, probe_stderr = await asyncio.wait_for(
                    probe.communicate(), timeout=20
                )
            except TimeoutError:
                probe.kill()
                await probe.wait()
                output_path.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=408,
                    detail="FFprobe tardó demasiado al analizar el clip",
                )
            if probe.returncode != 0:
                output_path.unlink(missing_ok=True)
                detail = probe_stderr.decode("utf-8", errors="replace")[-800:]
                raise HTTPException(
                    status_code=422,
                    detail=f"No se pudo analizar el audio del clip: {detail}",
                )
            has_audio = bool(probe_stdout.strip())

        if has_audio:
            audio_input_index = video_input_index
        else:
            audio_input_index = input_index
            command.extend([
                "-f", "lavfi", "-t", str(duration), "-i",
                "anullsrc=channel_layout=stereo:sample_rate=48000",
            ])
            input_index += 1
        audio_label = f"a{index}"
        filter_parts.append(
            f"[{audio_input_index}:a:0]aresample=48000,"
            f"atrim=duration={duration},asetpts=PTS-STARTPTS,"
            f"apad=pad_dur={duration},atrim=duration={duration}[{audio_label}]"
        )
        audio_labels.append(f"[{audio_label}]")

    concat_inputs = "".join(
        f"{video_labels[index]}{audio_labels[index]}"
        for index in range(len(scene_assets))
    )
    filter_parts.append(
        concat_inputs
        + f"concat=n={len(scene_assets)}:v=1:a=1[outv][outa]"
    )
    audio_output_label = "[outa]"
    if audio_path:
        external_audio_index = input_index
        command.extend(["-stream_loop", "-1", "-i", str(audio_path)])
        filter_parts.append(
            f"[outa][{external_audio_index}:a:0]"
            "amix=inputs=2:duration=first:dropout_transition=0:normalize=0"
            "[mixed_audio]"
        )
        audio_output_label = "[mixed_audio]"
    audio_filters = [
        f"volume={audio_volume}",
        f"atrim=duration={total_duration}",
        "asetpts=PTS-STARTPTS",
    ]
    if audio_fade_in > 0:
        audio_filters.append(f"afade=t=in:st=0:d={audio_fade_in}")
    if audio_fade_out > 0:
        fade_start = max(0, total_duration - audio_fade_out)
        audio_filters.append(
            f"afade=t=out:st={fade_start}:d={audio_fade_out}"
        )
    filter_parts.append(
        f"{audio_output_label}{','.join(audio_filters)}[final_audio]"
    )
    command.extend([
        "-filter_complex", ";".join(filter_parts),
        "-map", "[outv]", "-map", "[final_audio]",
        "-t", str(total_duration), "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart",
        "-threads", "2", str(output_path),
    ])
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await asyncio.wait_for(process.communicate(), timeout=1800)
        if process.returncode != 0:
            output_path.unlink(missing_ok=True)
            detail = stderr.decode("utf-8", errors="replace")[-1800:]
            raise HTTPException(
                status_code=422,
                detail=f"FFmpeg no pudo renderizar el proyecto: {detail}",
            )
    except TimeoutError:
        process.terminate()
        try:
            await asyncio.wait_for(process.wait(), timeout=10)
        except TimeoutError:
            process.kill()
            await process.wait()
        output_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=408, detail="El render superó el límite de 30 minutos"
        )
    except HTTPException:
        raise
    except Exception as exc:
        output_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=500, detail=f"Error durante el render: {exc}"
        ) from exc

    render = {
        "id": render_id,
        "filename": f"{project_id}.mp4",
        "path": str(output_path),
        "size_bytes": output_path.stat().st_size,
        "duration_seconds": total_duration,
        "created_at": _now(),
        "url": f"/v1/studio/renders/{render_id}",
    }
    with _lock:
        latest = _read()
        target = next((p for p in latest["projects"] if p["id"] == project_id), None)
        if target is None:
            output_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=404,
                detail="El proyecto se eliminó durante el render",
            )
        target.setdefault("renders", []).insert(0, render)
        target["status"] = "rendered"
        target["updated_at"] = _now()
        _write(latest)
    return {key: value for key, value in render.items() if key != "path"}


@router.get("/renders/{render_id}")
async def get_render(render_id: str):
    with _lock:
        data = _read()
        render = next(
            (
                item
                for project in data["projects"]
                for item in project.get("renders", [])
                if item["id"] == render_id
            ),
            None,
        )
    if render is None:
        raise HTTPException(status_code=404, detail="Render no encontrado")
    path = Path(render.get("path", "")).resolve()
    if path.parent != (_data_dir() / "renders").resolve() or not path.is_file():
        raise HTTPException(
            status_code=404, detail="El vídeo renderizado no está disponible"
        )
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=render.get("filename", "ultron-studio.mp4"),
    )
