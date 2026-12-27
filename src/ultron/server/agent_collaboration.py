"""Authenticated, durable task hand-off between independent Ultron agents.

Configure ULTRON_AGENT_PEER_TOKENS as a JSON object mapping agent IDs to
high-entropy bearer tokens, e.g. {"ultron":"...","chatgpt":"..."}.
Tokens are compared in constant time and are never returned by this API.
"""

from __future__ import annotations

import hmac
import json
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/v1/agent-collaboration", tags=["agent-collaboration"])
_lock = threading.RLock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _peer_tokens() -> dict[str, str]:
    raw = os.environ.get("ULTRON_AGENT_PEER_TOKENS", "")
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            503, "Agent collaboration credentials are misconfigured"
        ) from exc
    if not isinstance(value, dict) or not value:
        raise HTTPException(503, "Agent collaboration credentials are misconfigured")
    clean = {}
    for agent_id, token in value.items():
        if (
            not isinstance(agent_id, str)
            or not agent_id
            or len(agent_id) > 64
            or not agent_id.replace("-", "").replace("_", "").isalnum()
            or not isinstance(token, str)
            or len(token) < 32
        ):
            raise HTTPException(
                503, "Agent collaboration credentials are misconfigured"
            )
        clean[agent_id] = token
    return clean


def _identity(authorization: str | None) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Agent bearer token required")
    supplied = authorization[7:].strip()
    if not supplied or len(supplied) > 512:
        raise HTTPException(401, "Invalid agent credentials")
    matches = [
        agent
        for agent, token in _peer_tokens().items()
        if hmac.compare_digest(token.encode(), supplied.encode())
    ]
    if len(matches) != 1:
        raise HTTPException(401, "Invalid agent credentials")
    return matches[0]


def _db_path() -> Path:
    raw = os.environ.get("ULTRON_AGENT_COLLAB_DB", "").strip()
    path = (
        Path(raw).expanduser()
        if raw
        else Path.home() / ".openjarvis" / "agents" / "collaboration.sqlite3"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _connect() -> sqlite3.Connection:
    db = sqlite3.connect(_db_path(), timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("""CREATE TABLE IF NOT EXISTS tasks (
        id TEXT PRIMARY KEY, created_by TEXT NOT NULL, assigned_to TEXT NOT NULL,
        title TEXT NOT NULL, description TEXT NOT NULL, status TEXT NOT NULL,
        result TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        claimed_by TEXT, claimed_at TEXT, completed_at TEXT
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL,
        actor TEXT NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL,
        created_at TEXT NOT NULL
    )""")
    return db


@contextmanager
def _database():
    db = _connect()
    try:
        with db:
            yield db
    finally:
        db.close()


def _event(
    db: sqlite3.Connection,
    task_id: str,
    actor: str,
    event: str,
    detail: str = "",
) -> None:
    db.execute(
        "INSERT INTO events(task_id,actor,event,detail,created_at) VALUES(?,?,?,?,?)",
        (task_id, actor, event, detail[:4000], _now()),
    )


def _task(row: sqlite3.Row) -> dict[str, Any]:
    return dict(row)


def _local_actor() -> str:
    """Resolve Ultron's own identity without exposing its peer token to the model."""
    actor = os.environ.get("ULTRON_AGENT_SELF_ID", "ultron").strip()
    if actor not in _peer_tokens():
        raise RuntimeError("Ultron agent identity is not configured for collaboration")
    return actor


def delegate_for_local_agent(
    assigned_to: str, title: str, description: str
) -> dict[str, Any]:
    actor = _local_actor()
    if assigned_to not in _peer_tokens() or assigned_to == actor:
        raise ValueError("Choose another configured agent as the recipient")
    task_id, now = str(uuid.uuid4()), _now()
    with _lock, _database() as db:
        db.execute(
            """INSERT INTO tasks
            (id,created_by,assigned_to,title,description,status,created_at,updated_at)
            VALUES(?,?,?,?,?,'queued',?,?)""",
            (
                task_id,
                actor,
                assigned_to,
                title.strip()[:160],
                description.strip()[:12000],
                now,
                now,
            ),
        )
        _event(db, task_id, actor, "delegated", assigned_to)
        row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    return _task(row)


def list_for_local_agent(box: str = "inbox", limit: int = 30) -> list[dict[str, Any]]:
    actor = _local_actor()
    if box not in {"inbox", "outbox", "all"}:
        raise ValueError("box must be inbox, outbox or all")
    limit = max(1, min(int(limit), 100))
    column = {"inbox": "assigned_to", "outbox": "created_by"}.get(box)
    query, args = "SELECT * FROM tasks", ()
    if column:
        query, args = query + f" WHERE {column}=?", (actor,)
    elif box == "all":
        query, args = query + " WHERE created_by=? OR assigned_to=?", (actor, actor)
    with _lock, _database() as db:
        rows = db.execute(
            query + " ORDER BY created_at DESC LIMIT ?", (*args, limit)
        ).fetchall()
    return [_task(row) for row in rows]


def claim_for_local_agent(task_id: str) -> dict[str, Any]:
    actor = _local_actor()
    with _lock, _database() as db:
        row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise ValueError("Task not found")
        if row["assigned_to"] != actor:
            raise PermissionError("Only the assigned agent can claim this task")
        if row["status"] != "queued":
            raise ValueError("Task is not available to claim")
        now = _now()
        db.execute(
            (
                "UPDATE tasks SET status='claimed',"
                "claimed_by=?,claimed_at=?,updated_at=? WHERE id=?"
            ),
            (actor, now, now, task_id),
        )
        _event(db, task_id, actor, "claimed")
        return _task(
            db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        )


def complete_for_local_agent(
    task_id: str, status: str, result: str = ""
) -> dict[str, Any]:
    actor = _local_actor()
    if status not in {"completed", "failed"}:
        raise ValueError("status must be completed or failed")
    with _lock, _database() as db:
        row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise ValueError("Task not found")
        if row["assigned_to"] != actor or row["claimed_by"] != actor:
            raise PermissionError(
                "Only the agent that claimed this task can complete it"
            )
        if row["status"] != "claimed":
            raise ValueError("Task is not currently claimed")
        now = _now()
        db.execute(
            "UPDATE tasks SET status=?,result=?,updated_at=?,completed_at=? WHERE id=?",
            (status, result[:20000], now, now, task_id),
        )
        _event(db, task_id, actor, status, result[:4000])
        return _task(
            db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        )


class DelegateRequest(BaseModel):
    assigned_to: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(min_length=1, max_length=12000)


class CompleteRequest(BaseModel):
    status: str = Field(pattern=r"^(completed|failed)$")
    result: str = Field(default="", max_length=20000)


@router.get("/status")
def collaboration_status(authorization: str | None = Header(default=None)):
    actor = _identity(authorization)
    peers = sorted(_peer_tokens())
    return {
        "agent_id": actor,
        "peers": [peer for peer in peers if peer != actor],
        "protocol": "ultron-agent-handoff-v1",
        "storage": "sqlite",
    }


@router.post("/tasks")
def delegate_task(
    body: DelegateRequest,
    authorization: str | None = Header(default=None),
):
    actor = _identity(authorization)
    peers = _peer_tokens()
    if body.assigned_to not in peers or body.assigned_to == actor:
        raise HTTPException(400, "Task must be assigned to another configured agent")
    task_id, now = str(uuid.uuid4()), _now()
    with _lock, _database() as db:
        db.execute(
            """INSERT INTO tasks
            (id,created_by,assigned_to,title,description,status,created_at,updated_at)
            VALUES(?,?,?,?,?,'queued',?,?)""",
            (
                task_id,
                actor,
                body.assigned_to,
                body.title.strip(),
                body.description.strip(),
                now,
                now,
            ),
        )
        _event(db, task_id, actor, "delegated", body.assigned_to)
        row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    return _task(row)


@router.get("/tasks")
def list_tasks(
    authorization: str | None = Header(default=None),
    box: str = "inbox",
    limit: int = 50,
):
    actor = _identity(authorization)
    if box not in {"inbox", "outbox", "all"}:
        raise HTTPException(400, "box must be inbox, outbox or all")
    limit = max(1, min(limit, 100))
    column = {"inbox": "assigned_to", "outbox": "created_by"}.get(box)
    query = "SELECT * FROM tasks"
    args: tuple[Any, ...] = ()
    if column:
        query += f" WHERE {column}=?"
        args = (actor,)
    else:
        query += " WHERE created_by=? OR assigned_to=?"
        args = (actor, actor)
    query += " ORDER BY created_at DESC LIMIT ?"
    with _lock, _connect() as db:
        rows = db.execute(query, (*args, limit)).fetchall()
    return {"tasks": [_task(row) for row in rows]}


@router.post("/tasks/{task_id}/claim")
def claim_task(task_id: str, authorization: str | None = Header(default=None)):
    actor = _identity(authorization)
    with _lock, _connect() as db:
        row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Task not found")
        if row["assigned_to"] != actor:
            raise HTTPException(403, "Only the assigned agent can claim this task")
        if row["status"] != "queued":
            raise HTTPException(409, "Task is not available to claim")
        now = _now()
        db.execute(
            (
                "UPDATE tasks SET status='claimed',"
                "claimed_by=?,claimed_at=?,updated_at=? WHERE id=?"
            ),
            (actor, now, now, task_id),
        )
        _event(db, task_id, actor, "claimed")
        updated = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    return _task(updated)


@router.post("/tasks/{task_id}/complete")
def complete_task(
    task_id: str,
    body: CompleteRequest,
    authorization: str | None = Header(default=None),
):
    actor = _identity(authorization)
    with _lock, _connect() as db:
        row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Task not found")
        if row["assigned_to"] != actor or row["claimed_by"] != actor:
            raise HTTPException(
                403, "Only the agent that claimed this task can complete it"
            )
        if row["status"] != "claimed":
            raise HTTPException(409, "Task is not currently claimed")
        now = _now()
        db.execute(
            "UPDATE tasks SET status=?,result=?,updated_at=?,completed_at=? WHERE id=?",
            (body.status, body.result, now, now, task_id),
        )
        _event(db, task_id, actor, body.status, body.result[:4000])
        updated = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    return _task(updated)


@router.get("/tasks/{task_id}/events")
def task_events(task_id: str, authorization: str | None = Header(default=None)):
    actor = _identity(authorization)
    with _lock, _connect() as db:
        task = db.execute(
            "SELECT created_by,assigned_to FROM tasks WHERE id=?", (task_id,)
        ).fetchone()
        if task is None:
            raise HTTPException(404, "Task not found")
        if actor not in {task["created_by"], task["assigned_to"]}:
            raise HTTPException(403, "Task is not shared with this agent")
        rows = db.execute(
            (
                "SELECT actor,event,detail,created_at FROM events "
                "WHERE task_id=? ORDER BY id"
            ),
            (task_id,),
        ).fetchall()
    return {"events": [dict(row) for row in rows]}
