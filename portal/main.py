# portal/main.py
"""
Portal — lightweight FastAPI app that serves the project dashboard.
Reads apps.yaml for the app registry.
Pings each app's health_url to determine live status.
"""

import asyncio
import os
from pathlib import Path
from typing import List, Optional

import httpx
import yaml
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

BASE_DIR   = Path(__file__).parent
APPS_YAML  = BASE_DIR / "apps.yaml"
templates  = Jinja2Templates(directory=str(BASE_DIR / "templates"))

app = FastAPI(title="GenAI Portfolio Portal")


# ── App registry ──────────────────────────────────────────────────────────────

def load_apps() -> List[dict]:
    with open(APPS_YAML) as f:
        cfg = yaml.safe_load(f)
    return cfg.get("apps", [])


# ── Health checks ─────────────────────────────────────────────────────────────

async def _ping(client: httpx.AsyncClient, entry: dict) -> dict:
    """Ping one app's health_url; return entry with live status fields added."""
    health_url = entry.get("health_url", "")
    if not health_url or entry.get("status") == "planned":
        return {**entry, "live": False, "planned": entry.get("status") == "planned",
                "latency_ms": None}
    try:
        t0 = asyncio.get_event_loop().time()
        resp = await client.get(health_url, timeout=2.0)
        latency_ms = int((asyncio.get_event_loop().time() - t0) * 1000)
        live = resp.status_code < 500
    except Exception:
        live, latency_ms = False, None
    return {**entry, "live": live, "planned": False, "latency_ms": latency_ms}


async def health_check_all(entries: List[dict]) -> List[dict]:
    async with httpx.AsyncClient() as client:
        results = await asyncio.gather(*[_ping(client, e) for e in entries])
    return list(results)


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    entries  = load_apps()
    checked  = await health_check_all(entries)
    live_count    = sum(1 for e in checked if e.get("live"))
    planned_count = sum(1 for e in checked if e.get("planned"))
    return templates.TemplateResponse("index.html", {
        "request":       request,
        "apps":          checked,
        "live_count":    live_count,
        "total_count":   len(checked),
        "planned_count": planned_count,
    })


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/api/status")
async def api_status():
    """JSON status of all apps — useful for monitoring."""
    entries = load_apps()
    checked = await health_check_all(entries)
    return {"apps": [
        {"id": e["id"], "name": e["name"],
         "live": e.get("live"), "latency_ms": e.get("latency_ms")}
        for e in checked
    ]}
