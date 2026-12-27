"""FFmpeg-backed rendering endpoints for Ultron Studio.

This first renderer deliberately uses user-uploaded media only: it never
silently downloads copyrighted stock footage or substitutes unrelated audio.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import uuid
from html import unescape
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ultron.server import audiovisual_studio as studio

router = APIRouter(prefix="/v1/studio", tags=["audiovisual-studio-render"])
_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
_VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm", ".mkv"}
_SCENE_EXTENSIONS = _IMAGE_EXTENSIONS | _VIDEO_EXTENSIONS
_AUDIO_EXTENSIONS = {".mp3", ".wav", ".ogg", ".oga", ".flac", ".m4a"}
_FORMATS = {
    "vertical": (1080, 1920),
    "horizontal": (1920, 1080),
    "square": (1080, 1080),
}


class RenderRequest(BaseModel):
    scene_asset_ids: list[str] = Field(min_length=1, max_length=80)
    scene_seconds: int = Field(default=5, ge=2, le=30)
    format: Literal["vertical", "horizontal", "square"] = "vertical"
    narration_asset_id: str | None = None
    music_asset_id: str | None = None
    music_volume: float = Field(default=0.16, ge=0, le=1)
    narration_volume: float = Field(default=1.0, ge=0, le=2)
    scene_durations: list[int] | None = Field(default=None, max_length=80)



class VoiceRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=20, max_length=24000)
    voice: Literal["es-ES-AlvaroNeural", "es-ES-ElviraNeural"] = "es-ES-ElviraNeural"
    rate: int = Field(default=0, ge=-20, le=20)


class AudioImportRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=10, max_length=2048)
    title: str = Field(min_length=1, max_length=240)
    artist: str = Field(default="Autor no indicado", max_length=500)
    license: str = Field(min_length=2, max_length=80)
    license_url: str = Field(default="", max_length=2048)


def _asset_path(project: dict, asset_id: str, extensions: set[str]) -> Path:
    asset = next(
        (a for a in project.get("assets", []) if a.get("id") == asset_id),
        None,
    )
    if asset is None:
        raise HTTPException(
            status_code=404,
            detail="Archivo del proyecto no encontrado",
        )
    path = Path(asset.get("path", "")).resolve()
    media_root = (studio._data_dir() / "media").resolve()
    if (
        path.parent != media_root
        or path.suffix.lower() not in extensions
        or not path.is_file()
    ):
        raise HTTPException(
            status_code=415,
            detail="El archivo no es un recurso multimedia válido",
        )
    return path


def _build_ffmpeg_command(
    ffmpeg: str,
    images: list[Path],
    output: Path,
    width: int,
    height: int,
    scene_seconds: int,
    narration: Path | None = None,
    music: Path | None = None,
    narration_volume: float = 1.0,
    music_volume: float = 0.16,
    scene_durations: list[int] | None = None,
) -> list[str]:
    durations = scene_durations or [scene_seconds] * len(images)
    if len(durations) != len(images) or any(value < 2 or value > 30 for value in durations):
        raise ValueError("Scene durations must match the image list and be between 2 and 30 seconds")
    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    for image, duration in zip(images, durations):
        if image.suffix.lower() in _IMAGE_EXTENSIONS:
            command.extend(["-loop", "1", "-t", str(duration), "-i", str(image)])
        elif image.suffix.lower() in _VIDEO_EXTENSIONS:
            command.extend(["-stream_loop", "-1", "-t", str(duration), "-i", str(image)])
        else:
            raise ValueError(f"Unsupported scene media type: {image.suffix}")
    audio_inputs: list[tuple[str, float]] = []
    if narration:
        command.extend(["-i", str(narration)])
        audio_inputs.append((f"{len(images)}:a", narration_volume))
    if music:
        command.extend(["-stream_loop", "-1", "-i", str(music)])
        music_index = len(images) + (1 if narration else 0)
        audio_inputs.append((f"{music_index}:a", music_volume))

    filters: list[str] = []
    for index in range(len(images)):
        filters.append(
            f"[{index}:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},setsar=1,fps=30,format=yuv420p[v{index}]"
        )
    video_inputs = "".join(f"[v{i}]" for i in range(len(images)))
    filters.append(f"{video_inputs}concat=n={len(images)}:v=1:a=0[vout]")
    if len(audio_inputs) == 1:
        label, volume = audio_inputs[0]
        filters.append(f"[{label}]volume={volume}[aout]")
    elif len(audio_inputs) > 1:
        volumes = "".join(
            f"[{label}]volume={volume}[mix{i}];"
            for i, (label, volume) in enumerate(audio_inputs)
        )
        mixed_inputs = "".join(
            f"[mix{i}]" for i in range(len(audio_inputs))
        )
        filters.append(
            volumes
            + mixed_inputs
            + f"amix=inputs={len(audio_inputs)}:duration=first:"
            "dropout_transition=2[aout]"
        )
    command.extend(["-filter_complex", ";".join(filters), "-map", "[vout]"])
    if audio_inputs:
        command.extend(["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"])
    else:
        command.append("-an")
    command.extend([
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        "-t", str(sum(durations)), str(output),
    ])
    return command


def _render(command: list[str], output: Path) -> None:
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=900,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        output.unlink(missing_ok=True)
        raise HTTPException(
            status_code=504,
            detail="El render superó el límite de 15 minutos",
        ) from exc
    if completed.returncode != 0 or not output.is_file() or output.stat().st_size == 0:
        output.unlink(missing_ok=True)
        detail = (completed.stderr or "FFmpeg no pudo crear el vídeo")[-1800:]
        raise HTTPException(status_code=500, detail=detail)


def _metadata_value(metadata: dict, key: str, fallback: str = "") -> str:
    raw = metadata.get(key, {})
    value = raw.get("value", "") if isinstance(raw, dict) else ""
    return unescape(str(value)).strip() or fallback


def _license_is_editable(license_name: str) -> bool:
    normalized = license_name.casefold().strip()
    if normalized in {"cc0", "cc0 1.0", "public domain", "public domain mark"}:
        return True
    # Deliberately exclude NC/ND variants: this renderer modifies and combines
    # tracks, so only attribution/share-alike licenses are safe to offer.
    return re.fullmatch(r"cc by(?:-sa)?(?: \d(?:\.\d)?)?", normalized) is not None


@router.get("/audio/search")
async def search_free_audio(q: str, limit: int = 12):
    """Search Wikimedia Commons audio and return only reusable/editable licenses."""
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
            response = await client.get(
                "https://commons.wikimedia.org/w/api.php",
                params=params,
            )
            response.raise_for_status()
            payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(
            status_code=502,
            detail="No se pudo consultar la biblioteca de audio libre",
        ) from exc

    pages = payload.get("query", {}).get("pages", [])
    results = []
    for page in pages:
        info = (page.get("imageinfo") or [{}])[0]
        mime = info.get("mime", "")
        if not mime.startswith("audio/"):
            continue
        metadata = info.get("extmetadata") or {}
        license_name = _metadata_value(metadata, "LicenseShortName")
        if not _license_is_editable(license_name):
            continue
        results.append({
            "title": page.get("title", "").removeprefix("File:"),
            "url": info.get("url"),
            "mime": mime,
            "size_bytes": info.get("size"),
            "artist": _metadata_value(metadata, "Artist", "Autor no indicado"),
            "license": license_name,
            "license_url": _metadata_value(metadata, "LicenseUrl"),
            "description_url": page.get("canonicalurl")
            or "https://commons.wikimedia.org/wiki/"
            + str(page.get("title", "")).replace(" ", "_"),
            "source": "Wikimedia Commons",
        })
        if len(results) >= limit:
            break
    return {"query": query, "source": "Wikimedia Commons", "results": results}


@router.post("/voice/generate")
async def generate_narration(body: VoiceRequest):
    """Create Spanish narration with the optional, no-key Edge TTS adapter."""
    try:
        import edge_tts
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="La voz IA requiere instalar la dependencia edge-tts del extra server.",
        ) from exc

    with studio._lock:
        state = studio._read()
        if not any(p.get("id") == body.project_id for p in state["projects"]):
            raise HTTPException(status_code=404, detail="Proyecto no encontrado")

    asset_id = uuid.uuid4().hex
    media_dir = studio._data_dir() / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    target = media_dir / f"{asset_id}.mp3"
    try:
        communicate = edge_tts.Communicate(
            body.text.strip(),
            body.voice,
            rate=f"{body.rate:+d}%",
        )
        await communicate.save(str(target))
        if not target.is_file() or target.stat().st_size == 0:
            raise RuntimeError("El motor de voz no generó audio")
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(
            status_code=502,
            detail=f"No se pudo generar la narración: {type(exc).__name__}",
        ) from exc

    asset = {
        "id": asset_id,
        "filename": f"narracion-{body.voice.removeprefix('es-ES-').replace('Neural', '').lower()}.mp3",
        "path": str(target),
        "size_bytes": target.stat().st_size,
        "content_type": "audio/mpeg",
        "created_at": studio._now(),
        "kind": "narration",
        "source": "Edge TTS",
        "voice": body.voice,
        "language": "es-ES",
    }
    with studio._lock:
        latest = studio._read()
        project = next(
            (p for p in latest["projects"] if p.get("id") == body.project_id),
            None,
        )
        if project is None:
            target.unlink(missing_ok=True)
            raise HTTPException(status_code=409, detail="El proyecto se eliminó durante la generación")
        project.setdefault("assets", []).append(asset)
        project["updated_at"] = studio._now()
        studio._write(latest)
    return {k: v for k, v in asset.items() if k != "path"} | {
        "url": f"/v1/studio/assets/{asset_id}"
    }


@router.post("/audio/import")
async def import_free_audio(body: AudioImportRequest):
    """Import one result from Wikimedia Commons with its license attribution."""
    parsed = urlsplit(body.url)
    suffix = Path(parsed.path).suffix.lower()
    if (
        parsed.scheme != "https"
        or parsed.hostname != "upload.wikimedia.org"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
        or suffix not in _AUDIO_EXTENSIONS
        or not _license_is_editable(body.license)
    ):
        raise HTTPException(
            status_code=400,
            detail=(
                "Solo se pueden importar audios de Wikimedia con licencia "
                "editable permitida."
            ),
        )

    with studio._lock:
        state = studio._read()
        if not any(p.get("id") == body.project_id for p in state["projects"]):
            raise HTTPException(status_code=404, detail="Proyecto no encontrado")

    asset_id = uuid.uuid4().hex
    media_dir = studio._data_dir() / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    target = media_dir / f"{asset_id}{suffix}"
    size = 0
    try:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            async with client.stream("GET", body.url) as response:
                response.raise_for_status()
                if (
                    response.url.scheme != "https"
                    or response.url.host != "upload.wikimedia.org"
                    or response.url.port not in (None, 443)
                    or response.url.username is not None
                ):
                    raise HTTPException(
                        status_code=400,
                        detail="La redirección del audio no es segura",
                    )
                content_type = response.headers.get(
                    "content-type", ""
                ).split(";", 1)[0].lower()
                if not content_type.startswith("audio/"):
                    raise HTTPException(
                        status_code=415,
                        detail="La fuente no devolvió un archivo de audio",
                    )
                declared_size = int(response.headers.get("content-length", "0") or "0")
                if declared_size > 50 * 1024 * 1024:
                    raise HTTPException(
                        status_code=413,
                        detail="El audio supera el límite de 50 MB",
                    )
                with target.open("wb") as output:
                    async for chunk in response.aiter_bytes(1024 * 256):
                        size += len(chunk)
                        if size > 50 * 1024 * 1024:
                            raise HTTPException(
                                status_code=413,
                                detail="El audio supera el límite de 50 MB",
                            )
                        output.write(chunk)
        if size == 0:
            raise HTTPException(
                status_code=502,
                detail="La fuente devolvió un archivo de audio vacío",
            )
    except Exception:
        target.unlink(missing_ok=True)
        raise

    asset = {
        "id": asset_id,
        "filename": (
            re.sub(r"[^a-zA-Z0-9._-]+", "-", body.title).strip("-")[:100]
            or "audio"
        ) + suffix,
        "path": str(target),
        "size_bytes": size,
        "content_type": content_type,
        "created_at": studio._now(),
        "kind": "audio",
        "source": "Wikimedia Commons",
        "source_url": body.url,
        "artist": body.artist,
        "license": body.license,
        "license_url": body.license_url,
    }
    with studio._lock:
        latest = studio._read()
        project = next(
            (p for p in latest["projects"] if p.get("id") == body.project_id),
            None,
        )
        if project is None:
            target.unlink(missing_ok=True)
            raise HTTPException(
                status_code=409,
                detail="El proyecto se eliminó durante la importación",
            )
        project.setdefault("assets", []).append(asset)
        project["updated_at"] = studio._now()
        studio._write(latest)
    return {k: v for k, v in asset.items() if k != "path"} | {
        "url": f"/v1/studio/assets/{asset_id}"
    }


@router.post("/projects/{project_id}/render")
async def render_project(project_id: str, body: RenderRequest):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise HTTPException(
            status_code=503,
            detail="FFmpeg no está instalado. Instala FFmpeg para habilitar el render.",
        )
    with studio._lock:
        data = studio._read()
        project = next(
            (p for p in data["projects"] if p.get("id") == project_id),
            None,
        )
        if project is None:
            raise HTTPException(status_code=404, detail="Proyecto no encontrado")
        if len(set(body.scene_asset_ids)) != len(body.scene_asset_ids):
            raise HTTPException(
                status_code=400,
                detail="No repitas la misma imagen como escena",
            )
        images = [
            _asset_path(project, asset_id, _SCENE_EXTENSIONS)
            for asset_id in body.scene_asset_ids
        ]
        scene_durations = body.scene_durations or [body.scene_seconds] * len(images)
        if (
            len(scene_durations) != len(images)
            or any(value < 2 or value > 30 for value in scene_durations)
            or sum(scene_durations) > 1800
        ):
            raise HTTPException(
                status_code=422,
                detail=(
                    "Cada escena debe durar entre 2 y 30 segundos y el vídeo "
                    "no puede superar 30 minutos."
                ),
            )
        narration = (
            _asset_path(project, body.narration_asset_id, _AUDIO_EXTENSIONS)
            if body.narration_asset_id
            else None
        )
        music = (
            _asset_path(project, body.music_asset_id, _AUDIO_EXTENSIONS)
            if body.music_asset_id
            else None
        )
        width, height = _FORMATS[body.format]
        output_id = uuid.uuid4().hex
        output = studio._data_dir() / "media" / f"render-{output_id}.mp4"
        command = _build_ffmpeg_command(
            ffmpeg,
            images,
            output,
            width,
            height,
            body.scene_seconds,
            narration,
            music,
            body.narration_volume,
            body.music_volume,
            scene_durations,
        )

    await run_in_threadpool(_render, command, output)
    asset = {
        "id": output_id,
        "filename": (
            re.sub(
                r"[^a-zA-Z0-9._-]+",
                "-",
                str(project.get("title") or "ultron-video"),
            ).strip("-")[:80]
            or "ultron-video"
        ) + ".mp4",
        "path": str(output),
        "size_bytes": output.stat().st_size,
        "content_type": "video/mp4",
        "created_at": studio._now(),
        "kind": "render",
        "format": body.format,
        "duration_seconds": sum(scene_durations),
    }
    with studio._lock:
        latest = studio._read()
        current = next(
            (p for p in latest["projects"] if p.get("id") == project_id),
            None,
        )
        if current is None:
            output.unlink(missing_ok=True)
            raise HTTPException(
                status_code=409,
                detail="El proyecto se eliminó durante el render",
            )
        current.setdefault("assets", []).append(asset)
        current["status"] = "rendered"
        current["updated_at"] = studio._now()
        studio._write(latest)
    return {k: v for k, v in asset.items() if k != "path"} | {
        "url": f"/v1/studio/assets/{output_id}"
    }
