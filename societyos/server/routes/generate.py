from __future__ import annotations
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from ...society.generator import generate_society, generate_society_preview
from ...society.runner import run_society

router = APIRouter(prefix="/api/generate", tags=["generate"])

class GenerateRequest(BaseModel):
    context: str
    task: str = ""

@router.post("/preview")
async def preview_society(req: GenerateRequest):
    try:
        return await generate_society_preview(req.context)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

@router.post("/run")
async def generate_and_run(req: GenerateRequest):
    if not req.task:
        raise HTTPException(status_code=400, detail="task is required")
    try:
        config = await generate_society(req.context)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    import json
    society_meta = json.dumps({
        "event": "society_generated",
        "name": config.name,
        "agents": [{"name": a.name, "role": a.role, "weight": a.weight} for a in config.agents],
        "flavor": getattr(config, "_flavor", ""),
    })
    async def event_stream():
        yield f"data: {society_meta}\n\n"
        async for event in run_society(config, req.task):
            yield event.to_sse()
    return StreamingResponse(event_stream(), media_type="text/event-stream")
