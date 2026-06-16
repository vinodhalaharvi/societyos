from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from contextlib import asynccontextmanager
from pydantic import BaseModel
from typing import Optional
import json
import os

from ..db.migrations import run_migrations
from ..db.connection import get_db
from .. import __version__
from ..settings import settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    await run_migrations()
    yield


app = FastAPI(title="SocietyOS", version=__version__, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health():
    return {"status": "ok", "version": __version__}


class SettingsPayload(BaseModel):
    apiKey: Optional[str] = None
    model: Optional[str] = None
    baseUrl: Optional[str] = None


@app.post("/api/settings")
async def save_settings(payload: SettingsPayload):
    updates = {}
    if payload.apiKey:
        updates["qwen_api_key"] = payload.apiKey
    if payload.model:
        updates["qwen_model"] = payload.model
    if payload.baseUrl:
        updates["qwen_base_url"] = payload.baseUrl

    if updates:
        async with get_db() as db:
            for k, v in updates.items():
                await db.execute(
                    """INSERT INTO runtime_settings(key, value, updated_at)
                       VALUES (?, ?, CURRENT_TIMESTAMP)
                       ON CONFLICT(key) DO UPDATE SET value=excluded.value,
                       updated_at=CURRENT_TIMESTAMP""",
                    (k, v),
                )
            await db.commit()
        env_map = {
            "qwen_api_key": "QWEN_API_KEY",
            "qwen_model":   "QWEN_MODEL",
            "qwen_base_url": "QWEN_BASE_URL",
        }
        for k, v in updates.items():
            if k in env_map:
                os.environ[env_map[k]] = v

    return {"status": "ok", "updated": list(updates.keys())}


@app.get("/api/settings")
async def get_settings():
    async with get_db() as db:
        cursor = await db.execute("SELECT key, value FROM runtime_settings")
        rows = await cursor.fetchall()
    result = {}
    for row in rows:
        k, v = row["key"], row["value"]
        if "key" in k:
            v = v[:6] + "..." + v[-4:] if len(v) > 12 else "***"
        result[k] = v
    return result


class ChartRequest(BaseModel):
    summary: str
    agents: list[str] = []


@app.post("/api/chart")
async def generate_chart(req: ChartRequest):
    from ..qwen_client import _client
    prompt = f"""You are a data visualization expert. Given the following agent activity summary from a multi-agent debate, generate a MINIMAL self-contained HTML snippet (no external scripts) that renders a beautiful dark-themed bar chart showing participation by agent.

Agent activity:
{req.summary}

Requirements:
- Pure HTML + inline CSS + vanilla JS only. No CDN libraries.
- Dark background: #07070f. Text color: #9090c0.
- Each agent gets a bar in a distinct color. Use these hex colors in order: #7c3aed, #059669, #d97706, #dc2626, #2563eb, #db2777, #0891b2, #65a30d
- Show agent name (shortened to first word if long) and event count.
- Chart height: 150px total. Simple horizontal bars.
- Animate bars in on load using CSS transitions.
- Return ONLY the HTML snippet, no markdown fences, no explanations."""
    try:
        client = _client()
        response = await client.chat.completions.create(
            model=settings.qwen_model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=1200,
            temperature=0.3,
        )
        html = response.choices[0].message.content.strip()
        if html.startswith("```"):
            html = html.split("\n", 1)[1].rsplit("```", 1)[0]
        return {"html": html}
    except Exception as e:
        return {"html": _fallback_chart(req.agents), "error": str(e)}


def _fallback_chart(agents: list[str]) -> str:
    colors = ["#7c3aed","#059669","#d97706","#dc2626","#2563eb","#db2777","#0891b2","#65a30d"]
    bars = "".join(
        f'<div style="display:flex;align-items:center;gap:8px;margin-bottom:6px">'
        f'<div style="width:70px;font-size:10px;color:#9090c0;text-align:right;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{a.split()[0]}</div>'
        f'<div style="flex:1;height:14px;background:{colors[i%len(colors)]};border-radius:3px;opacity:0.8"></div>'
        f'</div>'
        for i, a in enumerate(agents)
    )
    return f'<html><body style="margin:0;padding:10px;background:#07070f">{bars}</body></html>'


@app.get("/auth/callback")
async def oauth_callback(code: str = "", error: str = ""):
    if error or not code:
        return RedirectResponse(url="/?auth_error=1")
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "")
    client_secret = os.environ.get("GOOGLE_CLIENT_SECRET", "")
    if not client_id or not client_secret:
        return RedirectResponse(url="/?auth_error=no_credentials")
    try:
        import httpx, base64
        async with httpx.AsyncClient() as http:
            token_res = await http.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "redirect_uri": "http://localhost:8000/auth/callback",
                    "grant_type": "authorization_code",
                },
            )
            tokens = token_res.json()
            if "error" in tokens:
                return RedirectResponse(url=f"/?auth_error={tokens['error']}")
            userinfo_res = await http.get(
                "https://www.googleapis.com/oauth2/v2/userinfo",
                headers={"Authorization": f"Bearer {tokens['access_token']}"},
            )
            userinfo = userinfo_res.json()
        async with get_db() as db:
            await db.execute(
                """INSERT INTO users(id, email, name, avatar_url, google_id, last_login)
                   VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(google_id) DO UPDATE SET
                     name=excluded.name,
                     avatar_url=excluded.avatar_url,
                     last_login=CURRENT_TIMESTAMP""",
                (
                    userinfo["id"],
                    userinfo.get("email", ""),
                    userinfo.get("name", ""),
                    userinfo.get("picture", ""),
                    userinfo["id"],
                ),
            )
            await db.commit()
        user_payload = base64.b64encode(
            json.dumps({
                "id": userinfo["id"],
                "email": userinfo.get("email"),
                "name": userinfo.get("name"),
                "avatar": userinfo.get("picture"),
            }).encode()
        ).decode()
        return RedirectResponse(url=f"/?sos_user={user_payload}")
    except Exception as e:
        return RedirectResponse(url=f"/?auth_error=server_error")


@app.get("/api/audit")
async def get_audit(
    run_id: Optional[str] = None,
    event_type: Optional[str] = None,
    agent: Optional[str] = None,
    limit: int = 200,
    offset: int = 0,
):
    async with get_db() as db:
        conditions = []
        params: list = []
        if run_id:
            conditions.append("run_id = ?")
            params.append(run_id)
        if event_type:
            conditions.append("event_type = ?")
            params.append(event_type)
        if agent:
            conditions.append("from_agent LIKE ?")
            params.append(f"%{agent}%")
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        params += [limit, offset]
        cursor = await db.execute(
            f"""SELECT * FROM events {where} ORDER BY timestamp DESC LIMIT ? OFFSET ?""",
            params,
        )
        rows = await cursor.fetchall()
        total_cursor = await db.execute(
            f"SELECT COUNT(*) FROM events {where}", params[:-2],
        )
        total = (await total_cursor.fetchone())[0]
    return {"total": total, "limit": limit, "offset": offset, "rows": [dict(r) for r in rows]}


# ── Routers ───────────────────────────────────────────────────────────────────
from .routes.runs import router as runs_router
from .routes.generate import router as generate_router

app.include_router(runs_router)
app.include_router(generate_router)

# ── Static frontend ───────────────────────────────────────────────────────────
from fastapi.staticfiles import StaticFiles
from pathlib import Path

_frontend = Path(__file__).parent.parent.parent / "frontend"
if _frontend.exists():
    app.mount("/", StaticFiles(directory=str(_frontend), html=True), name="frontend")
