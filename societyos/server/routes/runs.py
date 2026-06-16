from __future__ import annotations
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from ...config.loader import load_config
from ...db.queries.runs import get_run, list_runs
from ...db.queries.events import get_events, get_max_round
from ...db.queries.reports import get_report
from ...db.queries.reputation import get_reputation
from ...society.runner import run_society

router = APIRouter(prefix="/api/runs", tags=["runs"])

class StartRunRequest(BaseModel):
    config_path: str
    task: str

@router.post("")
async def start_run(req: StartRunRequest):
    try:
        config = load_config(req.config_path)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    async def event_stream():
        async for event in run_society(config, req.task):
            yield event.to_sse()
    return StreamingResponse(event_stream(), media_type="text/event-stream")

@router.get("")
async def list_runs_endpoint(society_id: str | None = None, limit: int = 20):
    return await list_runs(society_id=society_id, limit=limit)

@router.get("/compare")
async def compare_runs(run_id_a: str, run_id_b: str):
    from ...db.queries.events import get_events
    from ...db.queries.reports import get_report

    run_a = await get_run(run_id_a)
    run_b = await get_run(run_id_b)
    if not run_a or not run_b:
        raise HTTPException(status_code=404, detail="One or both runs not found")

    events_a = await get_events(run_id=run_id_a)
    events_b = await get_events(run_id=run_id_b)
    report_a = await get_report(run_id_a)
    report_b = await get_report(run_id_b)

    def summarise(events):
        proposals = [e for e in events if e.get("event_type") == "proposal"]
        votes     = [e for e in events if e.get("event_type") == "vote"]
        return {
            "total_proposals": len(proposals),
            "total_votes": len(votes),
            "agents": list({e.get("from_agent") for e in proposals if e.get("from_agent")}),
            "avg_confidence": round(
                sum(e.get("confidence") or 0 for e in proposals) / max(len(proposals), 1), 2
            ),
            "rounds": max((e.get("round") or 0 for e in events), default=0),
        }

    return {
        "a": {"run": run_a, "summary": summarise(events_a), "report": report_a.get("content","") if report_a else ""},
        "b": {"run": run_b, "summary": summarise(events_b), "report": report_b.get("content","") if report_b else ""},
    }

@router.get("/{run_id}")
async def get_run_endpoint(run_id: str):
    run = await get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return run

@router.get("/{run_id}/replay")
async def replay_run(run_id: str, up_to_round: int | None = None):
    run = await get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    events = await get_events(run_id=run_id, up_to_round=up_to_round)
    max_round = await get_max_round(run_id)
    return {"run_id": run_id, "max_round": max_round, "up_to_round": up_to_round, "events": events}

@router.get("/{run_id}/report")
async def get_report_endpoint(run_id: str):
    report = await get_report(run_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return report

@router.get("/{run_id}/reputation")
async def get_run_reputation(run_id: str):
    run = await get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return await get_reputation(run["society_id"])


class CompareRequest(BaseModel):
    run_id_a: str
    run_id_b: str

@router.get("")
async def list_runs_recent(limit: int = 10):
    return await list_runs(limit=limit)
