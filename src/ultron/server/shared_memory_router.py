"""Authenticated REST bridge for OpenSky's shared-memory/task tools."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ultron.server import shared_memory

router = APIRouter(prefix="/v1/studio/shared-memory", tags=["shared-memory"])


class ToolCallRequest(BaseModel):
    tool_name: str = Field(min_length=1, max_length=80)
    arguments: dict[str, Any] = Field(default_factory=dict)
    user_text: str = Field(default="", max_length=8000)


@router.get("/status")
async def shared_memory_status():
    return shared_memory.run("shared_memory_status", {}, "")


@router.get("/tools")
async def shared_memory_tools():
    return {"tools": shared_memory.TOOLS}


@router.post("/call")
async def call_shared_memory_tool(body: ToolCallRequest):
    if body.tool_name not in shared_memory.NAMES:
        raise HTTPException(
            status_code=404,
            detail="The requested shared-memory tool is not in the live catalog.",
        )
    try:
        result = shared_memory.run(body.tool_name, body.arguments, body.user_text)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Shared-memory operation failed ({type(exc).__name__}).",
        ) from exc
    return {"result": result}
