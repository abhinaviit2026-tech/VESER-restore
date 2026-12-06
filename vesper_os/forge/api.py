"""Optional standalone FastAPI app exposing Vesper Forge over HTTP.

Not mounted by default anywhere else in the project — run directly with::

    python -m vesper_os forge serve
    # or
    uvicorn vesper_os.forge.api:app --port 8791

Requires ``fastapi`` and ``uvicorn`` (not core Vesper dependencies); importing
this module without them installed will raise ImportError, which callers
should catch (see ``_run_forge`` in ``vesper_os/__main__.py``).
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Query
from pydantic import BaseModel

from .forge import Forge

app = FastAPI(title="Vesper Forge", description="Self-learning coding loop API")

_runtime_dir = Path(__file__).resolve().parent.parent / "runtime"
_forge = Forge(_runtime_dir)


class SessionStartRequest(BaseModel):
    user_request: str
    tags: list[str] = []


class SessionEndRequest(BaseModel):
    task_id: str
    final_status: str = "partial"
    final_fix: str = ""
    test_results: str = ""
    lesson_learned: str = ""
    reusable_pattern: str = ""
    when_to_reuse: str = ""
    confidence_score: float = 0.0


class PracticeRequest(BaseModel):
    task: str


@app.get("/api/forge/stats")
def get_stats() -> dict:
    return _forge.stats()


@app.get("/api/forge/lessons")
def get_lessons(q: str = Query(..., description="search query"),
                tags: str = Query("", description="comma-separated tags"),
                limit: int = 5) -> dict:
    tag_list = [t.strip() for t in tags.split(",") if t.strip()] or None
    records = _forge.retriever.get_relevant_lessons(q, tags=tag_list, limit=limit)
    return {"query": q, "count": len(records), "lessons": [r.to_dict() for r in records]}


@app.post("/api/forge/session/start")
def start_session(req: SessionStartRequest) -> dict:
    session = _forge.tracker.start(req.user_request, tags=req.tags)
    return {"task_id": session.record.task_id, "status": "started"}


@app.post("/api/forge/session/end")
def end_session(req: SessionEndRequest) -> dict:
    session = _forge.tracker.get(req.task_id)
    if session is None:
        return {"error": f"no active session {req.task_id!r}"}
    record = _forge.tracker.end(
        session,
        final_status=req.final_status,
        final_fix=req.final_fix,
        test_results=req.test_results,
        lesson_learned=req.lesson_learned,
        reusable_pattern=req.reusable_pattern,
        when_to_reuse=req.when_to_reuse,
        confidence_score=req.confidence_score,
    )
    return {"task_id": record.task_id, "final_status": record.final_status}


@app.post("/api/forge/practice")
def practice(req: PracticeRequest) -> dict:
    result = _forge.practice(req.task)
    return {"result": result}
