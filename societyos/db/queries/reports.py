from __future__ import annotations
from ..connection import get_db

async def save_report(run_id: str, content: str, fmt: str = "markdown") -> None:
    async with get_db() as conn:
        await conn.execute(
            "INSERT OR REPLACE INTO reports (run_id, content, format) VALUES (?, ?, ?)",
            (run_id, content, fmt)
        )
        await conn.commit()

async def get_report(run_id: str) -> dict | None:
    async with get_db() as conn:
        async with conn.execute(
            "SELECT * FROM reports WHERE run_id = ?", (run_id,)
        ) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None