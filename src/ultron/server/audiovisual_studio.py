"""Local-first audiovisual studio API.

Projects and categories are stored in the user's OpenJarvis data directory.
Provider secrets are deliberately not accepted by these endpoints; the studio
reuses Ultron's configured inference engine and platform OAuth is added only
through official platform authorization flows.
"""

from __future__ import annotations

import asyncio
import base64
import html
import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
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
        "audio_policy": "nasheed_only",
    },
    {
        "id": "interesting",
        "name": "Entretenimiento",
        "description": "Historias, humor, curiosidades y entretenimiento",
        "color": "#6d7cff",
        "audio_policy": "music_ok",
    },
    {
        "id": "documentary",
        "name": "Documentales",
        "description": "Historias y reportajes de formato largo",
        "color": "#d69b45",
        "audio_policy": "contextual",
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
        data.setdefault("projects", [])
        data.setdefault("publishing", [])
        defaults = {item["id"]: item for item in _DEFAULT_CATEGORIES}
        for category in data["categories"]:
            default = defaults.get(category.get("id"))
            if default:
                category.setdefault("audio_policy", default["audio_policy"])
                if (
                    category.get("id") == "interesting"
                    and category.get("name") == "Vídeos interesantes"
                ):
                    category["name"] = "Entretenimiento"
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
        default="contextual", pattern=r"^(contextual|nasheed_only|no_music|music_ok)$"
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
    format: str | None = Field(default=None, pattern=r"^(vertical|horizontal|square)$")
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
            library.append(
                {
                    **{k: v for k, v in asset.items() if k != "path"},
                    "project_id": project["id"],
                    "project_title": project["title"],
                    "category_id": project.get("category_id"),
                    "category_name": category,
                    "url": f"/v1/studio/assets/{asset['id']}",
                }
            )
    public_projects = []
    for project in data["projects"]:
        public_projects.append(
            {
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
            }
        )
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
        "visual_generation": {
            "configured": bool(
                getattr(request.app.state, "image_generation_client", None)
                or os.environ.get("OPENAI_API_KEY", "").strip()
            ),
            "provider": "OpenAI Images API",
            "model": os.environ.get("OPENAI_IMAGE_MODEL", "gpt-image-2.6-sunburst"),
            "clip_renderer": bool(shutil.which("ffmpeg")),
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
            (
                item
                for item in data["categories"]
                if item["id"] == project.get("category_id")
            ),
            {"name": "General"},
        )
    scene_count = min(body.scene_count, max(2, snapshot["duration_minutes"] * 4))
    prompt = (
        "Eres un director audiovisual y guionista. Crea un plan de escenas "
        "original, coherente y producible a partir de este proyecto. "
        'Devuelve SOLO un objeto JSON válido con la clave "scenes" y un '
        "array de exactamente el número solicitado. Cada escena debe tener "
        "index (entero empezando en 1), duration_seconds (número), "
        "visual_prompt (descripción visual concreta, sin texto incrustado), "
        "narration (texto hablado en el idioma indicado), on_screen_text "
        "(máximo 8 palabras) y transition (cut, fade, dissolve o wipe). "
        "La suma de duraciones debe aproximarse a la duración total. "
        "No inventes citas, datos ni fuentes. Para contenido religioso, "
        "evita atribuciones no verificadas y señala en narration cualquier "
        "dato que requiera revisión. "
        f"Proyecto: {snapshot['title']}\nCategoría: {category['name']}\n"
        f"Brief: {snapshot.get('prompt', '')}\nGuion base: "
        f"{snapshot.get('script', '')}\nIdioma: {snapshot.get('language', 'es')}\n"
        "Política de audio de la categoría: "
        f"{category.get('audio_policy', 'contextual')}. "
        "Respétala: nasheed_only permite únicamente nasheeds autorizados, "
        "recitación o ambiente; no_music excluye música; music_ok permite "
        "música adecuada; contextual exige elegir sonido coherente con cada "
        "escena. Nunca inventes pistas ni atribuyas licencias."
        f"Duración total: {snapshot['duration_minutes'] * 60} segundos\n"
        f"Número de escenas: {scene_count}\n"
        f"Incluir narración: {body.include_narration}"
    )
    import asyncio

    model = getattr(request.app.state, "model", "") or None
    try:
        result = await asyncio.to_thread(
            engine.generate,
            [{"role": "user", "content": prompt}],
            **({"model": model} if model else {}),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"El motor de IA no pudo generar las escenas: {exc}",
        ) from exc
    content = result.get("content", "") if isinstance(result, dict) else str(result)
    review_prompt = (
        "Actúa como supervisor de continuidad y editor audiovisual. Revisa el "
        "plan generado: corrige escenas genéricas o repetidas, continuidad "
        "visual, narración redundante, planos poco concretos y duraciones "
        "incoherentes. Refuerza acción, composición, iluminación, variedad de "
        "planos y ritmo. Respeta estrictamente la política de audio de la "
        "categoría. Para contenido islámico no inventes referencias ni sugieras "
        "representar profetas. Mantén exactamente "
        f"{scene_count} escenas y una duración total cercana a "
        f"{snapshot['duration_minutes'] * 60} segundos. Cada escena debe tener "
        "index, duration_seconds, visual_prompt, narration, on_screen_text y "
        "transition. Devuelve SOLO JSON válido con la clave scenes. "
        "\n\nPLAN ORIGINAL:\n" + content
    )
    try:
        reviewed = await asyncio.to_thread(
            engine.generate,
            [{"role": "user", "content": review_prompt}],
            **({"model": model} if model else {}),
        )
        reviewed_content = (
            reviewed.get("content", "") if isinstance(reviewed, dict) else str(reviewed)
        )
        reviewed_match = re.search(r"\{[\s\S]*\}", reviewed_content)
        if reviewed_match:
            reviewed_payload = json.loads(reviewed_match.group(0))
            reviewed_raw = reviewed_payload.get("scenes")
            if isinstance(reviewed_raw, list) and len(reviewed_raw) == scene_count:
                reviewed_scenes = [
                    GeneratedScene.model_validate(item) for item in reviewed_raw
                ]
                reviewed_total = sum(
                    scene.duration_seconds for scene in reviewed_scenes
                )
                target_duration = snapshot["duration_minutes"] * 60
                if abs(reviewed_total - target_duration) <= max(
                    15, target_duration * 0.15
                ):
                    content = reviewed_content
    except Exception:
        # Keep the first plan if the editorial pass is unavailable or invalid.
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



class VisualGenerationRequest(BaseModel):
    scene_indices: list[int] = Field(default_factory=list, max_length=20)


def _studio_image_client(request: Request):
    injected = getattr(request.app.state, "image_generation_client", None)
    if injected is not None:
        return injected
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        from openai import OpenAI

        return OpenAI(api_key=api_key)
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="Instala el extra de OpenAI para activar la generación visual.",
        ) from exc


def _generate_scene_animation(client: Any, prompt: str, size: str) -> bytes:
    response = client.images.generate(
        model=os.environ.get("OPENAI_IMAGE_MODEL", "gpt-image-2.6-sunburst"),
        prompt=prompt,
        size=size,
        quality="medium",
        extra_body={
            "output_format": "gif",
            "frame_count": 9,
            "frame_duration_ms": 200,
        },
        n=1,
    )
    encoded = response.data[0].b64_json
    if not encoded:
        raise RuntimeError("El proveedor no devolvió la animación en base64")
    return base64.b64decode(encoded, validate=True)


async def _extract_animation_frame(
    animation_path: Path, image_path: Path
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise HTTPException(status_code=503, detail="FFmpeg no está disponible.")
    process = await asyncio.create_subprocess_exec(
        ffmpeg,
        "-y",
        "-i", str(animation_path),
        "-frames:v", "1",
        str(image_path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout=60)
    except TimeoutError:
        process.kill()
        await process.wait()
        image_path.unlink(missing_ok=True)
        raise HTTPException(status_code=504, detail="No se pudo extraer la imagen de portada.")
    if process.returncode != 0 or not image_path.is_file() or image_path.stat().st_size == 0:
        image_path.unlink(missing_ok=True)
        detail = stderr.decode("utf-8", errors="replace")[-800:]
        raise HTTPException(
            status_code=502,
            detail=f"FFmpeg no pudo extraer la imagen de portada: {detail}",
        )


async def _create_motion_clip(
    animation_path: Path, clip_path: Path, duration: float, width: int, height: int
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise HTTPException(
            status_code=503,
            detail="FFmpeg es necesario para convertir las animaciones en clips MP4.",
        )
    filter_graph = (
        f"scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase,"
        f"crop={width * 2}:{height * 2},fps=24,format=yuv420p"
    )
    process = await asyncio.create_subprocess_exec(
        ffmpeg,
        "-y",
        "-stream_loop", "-1",
        "-i", str(animation_path),
        "-t", str(duration),
        "-vf", filter_graph,
        "-an",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(clip_path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout=180)
    except TimeoutError:
        process.kill()
        await process.wait()
        clip_path.unlink(missing_ok=True)
        raise HTTPException(status_code=504, detail="La creación del clip agotó el tiempo.")
    if process.returncode != 0 or not clip_path.is_file() or clip_path.stat().st_size == 0:
        clip_path.unlink(missing_ok=True)
        detail = stderr.decode("utf-8", errors="replace")[-1200:]
        raise HTTPException(
            status_code=502,
            detail=f"FFmpeg no pudo crear el clip de la escena: {detail}",
        )


@router.post("/projects/{project_id}/generate-visuals")
async def generate_project_visuals(
    project_id: str,
    body: VisualGenerationRequest,
    request: Request,
):
    """Generate original scene artwork and convert AI-animated GIF loops into MP4 clips."""
    client = _studio_image_client(request)
    if client is None:
        raise HTTPException(
            status_code=503,
            detail=(
                "La generación visual necesita OPENAI_API_KEY en el entorno del "
                "servidor o un cliente image_generation_client configurado."
            ),
        )
    if not shutil.which("ffmpeg"):
        raise HTTPException(
            status_code=503,
            detail="Instala FFmpeg para producir los clips MP4 de cada imagen.",
        )
    with _lock:
        data = _read()
        project = next((p for p in data["projects"] if p.get("id") == project_id), None)
        if project is None:
            raise HTTPException(status_code=404, detail="Proyecto no encontrado")
        scenes = list(project.get("scene_plan") or [])
        category = next(
            (item for item in data["categories"] if item.get("id") == project.get("category_id")),
            {"name": "General"},
        )
        snapshot = dict(project)
    if not scenes:
        raise HTTPException(status_code=409, detail="Genera primero el plan de escenas.")
    selected = set(body.scene_indices) if body.scene_indices else {
        int(scene["index"]) for scene in scenes
    }
    available = {int(scene["index"]) for scene in scenes}
    if not selected or not selected.issubset(available):
        raise HTTPException(status_code=400, detail="La selección contiene escenas no válidas.")
    if len(selected) > 20:
        raise HTTPException(status_code=400, detail="Genera como máximo 20 escenas por lote.")
    size_by_format = {
        "vertical": (1024, 1536, "1024x1536"),
        "horizontal": (1536, 1024, "1536x1024"),
        "square": (1024, 1024, "1024x1024"),
    }
    width, height, image_size = size_by_format.get(snapshot.get("format"), size_by_format["vertical"])
    media_dir = _data_dir() / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    created: list[dict[str, Any]] = []
    temporary_paths: list[Path] = []

    try:
        for scene in scenes:
            scene_index = int(scene["index"])
            if scene_index not in selected:
                continue
            visual_prompt = str(scene.get("visual_prompt", "")).strip()
            if not visual_prompt:
                raise HTTPException(
                    status_code=422,
                    detail=f"La escena {scene_index} no tiene descripción visual.",
                )
            religious_guard = ""
            if snapshot.get("category_id") == "islamic":
                religious_guard = (
                    " Islamic-content safety: do not depict any prophet or messenger, "
                    "do not invent Quranic or hadith text, do not place pseudo-Arabic "
                    "calligraphy or fabricated religious quotations in the image. "
                    "Use respectful symbolic landscapes, architecture, objects and "
                    "non-identifiable environments where appropriate."
                )
            prompt = (
                "Create one original, cinematic production still for a professional "
                "video. No text, captions, logos, watermarks, borders or UI. "
                "Keep visual continuity with this project's art direction. "
                f"Project: {snapshot.get('title', '')}. "
                f"Category: {category.get('name', 'General')}. "
                f"Scene {scene_index}: {visual_prompt}. "
                f"Overall brief: {snapshot.get('prompt', '')}. "
                f"Aspect ratio target: {snapshot.get('format', 'vertical')}. "
                "Use a clear focal subject, intentional composition, coherent "
                "lighting, detailed environment and a visually readable action."
                + religious_guard
            )
            animation_bytes = await asyncio.to_thread(
                _generate_scene_animation, client, prompt, image_size
            )
            if not animation_bytes.startswith((b"GIF87a", b"GIF89a")):
                raise HTTPException(
                    status_code=502,
                    detail=f"El proveedor devolvió una animación GIF no válida en escena {scene_index}.",
                )
            animation_path = media_dir / f"{uuid.uuid4().hex}.gif"
            animation_path.write_bytes(animation_bytes)
            temporary_paths.append(animation_path)
            image_id = uuid.uuid4().hex
            image_path = media_dir / f"{image_id}.png"
            temporary_paths.append(image_path)
            await _extract_animation_frame(animation_path, image_path)
            image_bytes = image_path.read_bytes()
            if not image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
                raise HTTPException(
                    status_code=502,
                    detail=f"FFmpeg devolvió una portada PNG no válida en escena {scene_index}.",
                )
            image_asset = {
                "id": image_id,
                "filename": f"escena-{scene_index:02d}-generada.png",
                "path": str(image_path),
                "size_bytes": len(image_bytes),
                "content_type": "image/png",
                "created_at": _now(),
                "generated": True,
                "scene_index": scene_index,
                "asset_type": "generated_image",
            }
            created.append(image_asset)
            clip_id = uuid.uuid4().hex
            clip_path = media_dir / f"{clip_id}.mp4"
            temporary_paths.append(clip_path)
            duration = float(scene.get("duration_seconds", 5))
            await _create_motion_clip(animation_path, clip_path, duration, width, height)
            animation_path.unlink(missing_ok=True)
            temporary_paths.remove(animation_path)
            clip_asset = {
                "id": clip_id,
                "filename": f"escena-{scene_index:02d}-animada.mp4",
                "path": str(clip_path),
                "size_bytes": clip_path.stat().st_size,
                "content_type": "video/mp4",
                "created_at": _now(),
                "generated": True,
                "scene_index": scene_index,
                "asset_type": "generated_clip",
            }
            created.append(clip_asset)
    except HTTPException:
        for asset in created:
            Path(asset["path"]).unlink(missing_ok=True)
        for path in temporary_paths:
            path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        for asset in created:
            Path(asset["path"]).unlink(missing_ok=True)
        for path in temporary_paths:
            path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=502,
            detail=(
                "El proveedor de imágenes no pudo generar una escena. "
                "Comprueba la clave API, el modelo y la cuota disponible."
            ),
        ) from exc

    with _lock:
        latest = _read()
        target = next((p for p in latest["projects"] if p.get("id") == project_id), None)
        if target is None:
            for asset in created:
                Path(asset["path"]).unlink(missing_ok=True)
            raise HTTPException(status_code=404, detail="El proyecto se eliminó durante la generación.")
        superseded = [
            asset
            for asset in target.get("assets", [])
            if asset.get("generated")
            and int(asset.get("scene_index", -1)) in selected
        ]
        superseded_ids = {asset["id"] for asset in superseded}
        target["assets"] = [
            asset
            for asset in target.get("assets", [])
            if asset["id"] not in superseded_ids
        ]
        target.setdefault("assets", []).extend(created)
        timeline = [
            item
            for item in (target.get("timeline") or [])
            if item.get("asset_id") not in superseded_ids
        ]
        for asset in created:
            if asset["asset_type"] == "generated_clip":
                timeline.append({
                    "asset_id": asset["id"],
                    "duration_seconds": float(
                        next(s["duration_seconds"] for s in scenes if int(s["index"]) == asset["scene_index"])
                    ),
                    "trim_start_seconds": 0,
                })
        if sum(float(item["duration_seconds"]) for item in timeline) > 5400:
            for asset in created:
                Path(asset["path"]).unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="La línea de tiempo superaría 90 minutos.")
        target["timeline"] = timeline
        target["updated_at"] = _now()
        _write(latest)
    for asset in superseded:
        Path(asset["path"]).unlink(missing_ok=True)
    return {
        "project_id": project_id,
        "assets": [
            {key: value for key, value in asset.items() if key != "path"}
            for asset in created
        ],
        "timeline": target["timeline"],
        "generated_scenes": sorted(selected),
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
        ".opus",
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
            "id": asset_id,
            "filename": Path(file.filename or f"asset{suffix}").name,
            "path": str(target),
            "size_bytes": size,
            "content_type": file.content_type or "application/octet-stream",
            "created_at": _now(),
        }
        project.setdefault("assets", []).append(asset)
        project["updated_at"] = _now()
        _write(data)
    return {k: v for k, v in asset.items() if k != "path"}


class AudioImportRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=12, max_length=2048)
    title: str = Field(min_length=1, max_length=240)
    artist: str = Field(default="", max_length=240)
    attribution: str = Field(default="", max_length=500)
    attribution_required: bool = False
    license: str = Field(default="Licencia no indicada", max_length=120)
    license_url: str = Field(default="", max_length=2048)
    source_page: str = Field(default="", max_length=2048)


def _metadata_text(metadata: dict[str, Any], key: str, fallback: str = "") -> str:
    value = metadata.get(key, {})
    raw = value.get("value", "") if isinstance(value, dict) else ""
    cleaned = html.unescape(re.sub(r"<[^>]*>", " ", str(raw)))
    return re.sub(r"\s+", " ", cleaned).strip() or fallback


@router.post("/projects/{project_id}/audio/suggest")
async def suggest_project_audio(project_id: str, request: Request):
    """Use Ultron's active model to propose search terms, never to auto-select audio."""
    engine = getattr(request.app.state, "engine", None)
    if engine is None or not callable(getattr(engine, "generate", None)):
        raise HTTPException(
            status_code=503,
            detail="Configura un motor de IA para sugerir audio",
        )
    with _lock:
        data = _read()
        project = next(
            (item for item in data["projects"] if item.get("id") == project_id),
            None,
        )
        if project is None:
            raise HTTPException(status_code=404, detail="Proyecto no encontrado")
        category = next(
            (
                item
                for item in data["categories"]
                if item.get("id") == project.get("category_id")
            ),
            {"name": "General", "audio_policy": "contextual"},
        )
        snapshot = dict(project)
    policy = category.get("audio_policy", "contextual")
    prompt = (
        "Propón una búsqueda breve (máximo 8 palabras) para encontrar audio real "
        "en una biblioteca de archivos con licencia abierta. Devuelve solo las "
        "palabras de búsqueda, sin comillas ni explicación. No inventes nombres "
        "de canciones ni autores. Política obligatoria: "
        + policy
        + ". Si nasheed_only, busca solo nasheed apropiado, recitación o ambiente; "
        "si no_music, busca solo ambiente/sonidos/voz sin música; "
        "si music_ok, puede ser música instrumental adecuada; si contextual, "
        "elige el tipo de audio más coherente con la historia. "
        f"Título: {snapshot.get('title', '')}. "
        f"Brief: {snapshot.get('prompt', '')}. "
        f"Guion: {str(snapshot.get('script', ''))[:3500]}. "
        f"Idioma: {snapshot.get('language', 'es')}."
    )
    import asyncio

    model = getattr(request.app.state, "model", "") or None
    try:
        result = await asyncio.to_thread(
            engine.generate,
            [{"role": "user", "content": prompt}],
            **({"model": model} if model else {}),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail="No se pudo sugerir audio para este proyecto",
        ) from exc
    content = result.get("content", "") if isinstance(result, dict) else str(result)
    query = re.sub(r"[\r\n\"']+", " ", content).strip(" .,:;")
    query = re.sub(r"\s+", " ", query)[:100].strip()
    if len(query) < 2:
        raise HTTPException(
            status_code=502,
            detail="La IA no devolvió una búsqueda de audio válida",
        )
    return {
        "query": query,
        "audio_policy": policy,
        "category": category.get("name", "General"),
    }


def _license_is_editable(license_name: str) -> bool:
    normalized = license_name.casefold().strip()
    if normalized in {"cc0", "cc0 1.0", "public domain", "public domain mark"}:
        return True
    return re.fullmatch(r"cc by(?:-sa)?(?: \d(?:\.\d)?)?", normalized) is not None


@router.get("/audio/search")
async def search_audio(
    q: str = Query(min_length=2, max_length=100),
    limit: int = Query(default=12, ge=1, le=30),
):
    """Search openly licensed audio on Wikimedia Commons, independently of projects."""
    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": f"{q.strip()} filetype:audio",
        "gsrnamespace": 6,
        "maxlag": 5,
        "gsrlimit": limit,
        "prop": "imageinfo",
        "iiprop": "url|mime|size|extmetadata",
        "iiextmetadatafilter": (
            "LicenseShortName|Artist|AttributionRequired|LicenseUrl|ObjectName"
        ),
        "format": "json",
        "formatversion": 2,
    }
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(18.0),
            headers={
                "User-Agent": "OpenUltronStudio/1.0 (+https://github.com/mohaosam95-svg/OpenUltron)"
            },
        ) as client:
            response = await client.get(
                "https://commons.wikimedia.org/w/api.php",
                params=params,
            )
            response.raise_for_status()
            payload = response.json()
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in {429, 503}:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Wikimedia Commons está limitando las búsquedas. "
                    "Espera un momento y vuelve a intentarlo."
                ),
            ) from exc
        raise HTTPException(
            status_code=502,
            detail="No se pudo consultar la biblioteca pública de audio.",
        ) from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(
            status_code=502,
            detail=(
                "No se pudo consultar la biblioteca pública de audio. "
                "Inténtalo de nuevo."
            ),
        ) from exc

    results = []
    allowed_extensions = {
        ".mp3",
        ".ogg",
        ".oga",
        ".opus",
        ".wav",
        ".flac",
        ".m4a",
    }
    for page in payload.get("query", {}).get("pages", []):
        info = (page.get("imageinfo") or [{}])[0]
        preview = info.get("url", "")
        parsed = urlsplit(preview)
        suffix = Path(parsed.path).suffix.lower()
        if (
            parsed.scheme != "https"
            or parsed.hostname != "upload.wikimedia.org"
            or suffix not in allowed_extensions
            or not str(info.get("mime", "")).startswith("audio/")
        ):
            continue
        metadata = info.get("extmetadata") or {}
        license_name = _metadata_text(
            metadata, "LicenseShortName", "Licencia no indicada"
        )
        if not _license_is_editable(license_name):
            continue
        title = str(page.get("title", "Audio")).removeprefix("File:")
        results.append(
            {
                "id": str(page.get("pageid", "")),
                "title": _metadata_text(metadata, "ObjectName", title),
                "artist": _metadata_text(metadata, "Artist", "Autor no indicado"),
                "preview_url": preview,
                "source_url": preview,
                "source_page": info.get("descriptionurl", ""),
                "license": license_name,
                "license_url": _metadata_text(metadata, "LicenseUrl", ""),
                "attribution": _metadata_text(metadata, "Attribution", ""),
                "attribution_required": (
                    _metadata_text(metadata, "AttributionRequired").lower()
                    in {"true", "yes", "1"}
                ),
                "filename": title,
                "size_bytes": info.get("size", 0),
                "mime": info.get("mime", ""),
            }
        )
    return {"query": q, "source": "Wikimedia Commons", "results": results}


@router.post("/audio/import")
async def import_audio(body: AudioImportRequest):
    parsed = urlsplit(body.url)
    source_page = urlsplit(body.source_page)
    allowed = {".mp3", ".ogg", ".oga", ".opus", ".wav", ".flac", ".m4a"}
    suffix = Path(parsed.path).suffix.lower()
    if (
        parsed.scheme != "https"
        or parsed.hostname != "upload.wikimedia.org"
        or parsed.port not in (None, 443)
        or parsed.username
        or parsed.password
        or suffix not in allowed
        or source_page.scheme != "https"
        or source_page.hostname != "commons.wikimedia.org"
        or not source_page.path.startswith("/wiki/File:")
    ):
        raise HTTPException(
            status_code=400,
            detail="La fuente de audio no está permitida",
        )

    with _lock:
        initial = _read()
        if not any(item.get("id") == body.project_id for item in initial["projects"]):
            raise HTTPException(status_code=404, detail="Proyecto no encontrado")

    file_title = body.title.removeprefix("File:")
    params = {
        "action": "query",
        "format": "json",
        "formatversion": "2",
        "titles": "File:" + file_title,
        "prop": "imageinfo",
        "iiprop": "url|mime|size|extmetadata",
        "iiextmetadatafilter": (
            "LicenseShortName|Artist|AttributionRequired|LicenseUrl|Attribution"
        ),
    }
    media_dir = _data_dir() / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    asset_id = uuid.uuid4().hex
    target = media_dir / f"{asset_id}{suffix}"
    size = 0
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30.0),
            follow_redirects=False,
            headers={"User-Agent": "OpenUltronStudio/1.0"},
        ) as client:
            metadata_response = await client.get(
                "https://commons.wikimedia.org/w/api.php",
                params=params,
            )
            metadata_response.raise_for_status()
            pages = metadata_response.json().get("query", {}).get("pages", [])
            page = pages[0] if pages else {}
            info = (page.get("imageinfo") or [{}])[0]
            verified_url = info.get("url", "")
            verified_page = info.get("descriptionurl", "")
            verified_parsed = urlsplit(verified_url)
            metadata = info.get("extmetadata") or {}
            license_name = _metadata_text(
                metadata, "LicenseShortName", "Licencia no indicada"
            )
            if (
                verified_url != body.url
                or verified_parsed.scheme != "https"
                or verified_parsed.hostname != "upload.wikimedia.org"
                or verified_parsed.port not in (None, 443)
                or Path(verified_parsed.path).suffix.lower() != suffix
                or not str(info.get("mime", "")).startswith("audio/")
                or not _license_is_editable(license_name)
                or (
                    verified_page
                    and verified_page.rstrip("/") != body.source_page.rstrip("/")
                )
            ):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Commons no confirma esta pista o su licencia no permite "
                        "la reutilización y edición."
                    ),
                )
            declared = int(info.get("size") or 0)
            if declared > 30 * 1024 * 1024:
                raise HTTPException(
                    status_code=413,
                    detail="El audio supera el límite de 30 MB",
                )
            async with client.stream("GET", verified_url) as response:
                if response.status_code != 200:
                    raise HTTPException(
                        status_code=502,
                        detail="La biblioteca no entregó el audio",
                    )
                content_type = (
                    response.headers.get("content-type", "").split(";", 1)[0].lower()
                )
                if not (
                    content_type.startswith("audio/")
                    or content_type in {"application/ogg", "application/octet-stream"}
                ):
                    raise HTTPException(
                        status_code=415,
                        detail="La fuente no parece ser un archivo de audio",
                    )
                declared_header = int(
                    response.headers.get("content-length", "0") or 0
                )
                if declared_header > 30 * 1024 * 1024:
                    raise HTTPException(
                        status_code=413,
                        detail="El audio supera el límite de 30 MB",
                    )
                with target.open("wb") as output:
                    async for chunk in response.aiter_bytes(1024 * 256):
                        size += len(chunk)
                        if size > 30 * 1024 * 1024:
                            raise HTTPException(
                                status_code=413,
                                detail="El audio supera el límite de 30 MB",
                            )
                        output.write(chunk)
        if size == 0:
            raise HTTPException(
                status_code=422,
                detail="El archivo de audio está vacío",
            )
    except HTTPException:
        target.unlink(missing_ok=True)
        raise
    except (httpx.HTTPError, ValueError) as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(
            status_code=502,
            detail="No se pudo verificar o descargar el audio de Wikimedia Commons",
        ) from exc
    except Exception:
        target.unlink(missing_ok=True)
        raise

    safe_filename = Path(file_title).name[:180]
    if Path(safe_filename).suffix.lower() != suffix:
        safe_filename += suffix
    artist = _metadata_text(metadata, "Artist", "Autor no indicado")
    attribution = _metadata_text(metadata, "Attribution", "")
    attribution_required = (
        _metadata_text(metadata, "AttributionRequired").lower()
        in {"true", "yes", "1"}
    )
    license_url = _metadata_text(metadata, "LicenseUrl", "")
    asset = {
        "id": asset_id,
        "filename": safe_filename,
        "path": str(target),
        "size_bytes": size,
        "content_type": content_type,
        "created_at": _now(),
        "artist": artist,
        "attribution": attribution,
        "attribution_required": attribution_required,
        "license": license_name,
        "license_url": license_url,
        "source_url": verified_url,
        "source_page": verified_page or body.source_page,
    }
    with _lock:
        data = _read()
        project = next(
            (item for item in data["projects"] if item.get("id") == body.project_id),
            None,
        )
        if project is None:
            target.unlink(missing_ok=True)
            raise HTTPException(
                status_code=404,
                detail="El proyecto se eliminó durante la importación",
            )
        project.setdefault("assets", []).append(asset)
        project["updated_at"] = _now()
        _write(data)
    return {key: value for key, value in asset.items() if key != "path"}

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
        project.update(
            {key: value for key, value in updates.items() if value is not None}
        )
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
    files = [(asset, "media") for asset in project.get("assets", [])] + [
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
    scheduled_at = _validated_schedule(body.scheduled_at) if body.scheduled_at else None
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
    trim_start_seconds: float = Field(default=0, ge=0, le=86400, allow_inf_nan=False)


class TimelineUpdate(BaseModel):
    scenes: list[TimelineScene] = Field(min_length=1, max_length=100)
    audio_asset_id: str | None = Field(default=None, max_length=80)
    audio_volume: float = Field(default=1, ge=0, le=2, allow_inf_nan=False)
    audio_fade_in_seconds: float = Field(default=0, ge=0, le=30, allow_inf_nan=False)
    audio_fade_out_seconds: float = Field(default=0, ge=0, le=30, allow_inf_nan=False)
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
        if body.audio_fade_in_seconds + body.audio_fade_out_seconds > total_duration:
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
                ".mp3",
                ".wav",
                ".ogg",
                ".opus",
                ".flac",
                ".m4a",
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
            scene_assets.append(
                (
                    scene,
                    _safe_media_path(asset),
                    Path(asset["filename"]).suffix.lower(),
                )
            )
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
            float(scene["duration_seconds"]) for scene, _, _ in scene_assets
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
            command.extend(
                [
                    "-loop",
                    "1",
                    "-framerate",
                    "30",
                    "-t",
                    str(duration),
                    "-i",
                    str(path),
                ]
            )
        else:
            command.extend(
                ["-ss", str(trim_start), "-t", str(duration), "-i", str(path)]
            )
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
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=codec_type",
                "-of",
                "csv=p=0",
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
            command.extend(
                [
                    "-f",
                    "lavfi",
                    "-t",
                    str(duration),
                    "-i",
                    "anullsrc=channel_layout=stereo:sample_rate=48000",
                ]
            )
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
        concat_inputs + f"concat=n={len(scene_assets)}:v=1:a=1[outv][outa]"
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
        audio_filters.append(f"afade=t=out:st={fade_start}:d={audio_fade_out}")
    filter_parts.append(f"{audio_output_label}{','.join(audio_filters)}[final_audio]")
    command.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "[outv]",
            "-map",
            "[final_audio]",
            "-t",
            str(total_duration),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-movflags",
            "+faststart",
            "-threads",
            "2",
            str(output_path),
        ]
    )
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
