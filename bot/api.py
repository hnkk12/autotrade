from __future__ import annotations

import asyncio
import json
import logging
import secrets
import threading
from collections import deque
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .config import ROOT, Config

TOGGLES_FILE = ROOT / "data" / "toggles.json"
INDICATORS = ("trendlines", "po3", "atr_channel")
NAMES = {"trendlines": "Trendlines", "po3": "PO3", "atr_channel": "ATR Channel"}

log = logging.getLogger("api")
STATIC = ROOT / "static"


class ReplayRequest:
    """Web thread asks the bot thread for `count` closed bars; result = (bars, point, digits)."""

    def __init__(self, count: int):
        self.count = count
        self.done = threading.Event()
        self.result: tuple[list, float, int] | None = None


class Hub:
    """Thread-safe state shared by the bot thread (writer) and the web thread (reader)."""

    def __init__(self, chart_bars: int):
        self.lock = threading.Lock()
        self.clients: set[tuple[asyncio.Queue, asyncio.AbstractEventLoop]] = set()
        self.candles: deque[dict] = deque(maxlen=chart_bars)
        self.forming: dict | None = None
        self.positions: list[dict] = []
        self.history: list[dict] = []
        self.trades: list[dict] = []
        for name in ("tl", "po3", "atc"):  # per indicator: chart points, simulated trades, stats
            setattr(self, name, deque(maxlen=chart_bars))
            setattr(self, f"{name}_sim", [])
            setattr(self, f"{name}_stats", {})
        self.toggles: dict[str, bool] = {}
        self.notifier: Any = None
        self.status: dict[str, Any] = {}
        self.tick: dict | None = None
        self.config: dict = {}
        self.replay_req: ReplayRequest | None = None
        self.replay_cache: tuple[Any, bytes] | None = None  # (last bar time, gzip-able JSON)

    def snapshot(self) -> dict:
        with self.lock:
            snap = {
                "type": "snapshot", "config": self.config, "status": dict(self.status),
                "candles": list(self.candles) + ([self.forming] if self.forming else []),
                "positions": list(self.positions), "history": list(self.history), "trades": list(self.trades),
                "toggles": dict(self.toggles), "tick": self.tick,
            }
            for name in ("tl", "po3", "atc"):
                snap[name] = list(getattr(self, name))
                snap[f"{name}_sim"] = list(getattr(self, f"{name}_sim"))
                snap[f"{name}_stats"] = getattr(self, f"{name}_stats")
            return snap

    def publish(self, msg: dict) -> None:
        data = json.dumps(msg, separators=(",", ":"))
        with self.lock:
            clients = list(self.clients)
        for q, loop in clients:
            try:
                loop.call_soon_threadsafe(_put, q, data)
            except RuntimeError:
                self.remove(q, loop)

    def add(self, q: asyncio.Queue, loop: asyncio.AbstractEventLoop) -> None:
        with self.lock:
            self.clients.add((q, loop))

    def remove(self, q: asyncio.Queue, loop: asyncio.AbstractEventLoop) -> None:
        with self.lock:
            self.clients.discard((q, loop))


def load_toggles(defaults: dict[str, bool]) -> dict[str, bool]:
    t = {k: bool(defaults.get(k, False)) for k in INDICATORS}
    try:
        saved = json.loads(TOGGLES_FILE.read_text(encoding="utf-8"))
        t.update({k: bool(v) for k, v in saved.items() if k in INDICATORS})
    except (OSError, ValueError):
        pass
    return t


def save_toggles(t: dict[str, bool]) -> None:
    tmp = TOGGLES_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(t), encoding="utf-8")
    tmp.replace(TOGGLES_FILE)


def _put(q: asyncio.Queue, data: str) -> None:
    if q.full():
        try:
            q.get_nowait()
        except asyncio.QueueEmpty:
            pass
    q.put_nowait(data)


def create_app(hub: Hub, cfg: Config) -> FastAPI:
    token = cfg.secrets.web_token
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    replay_lock = asyncio.Lock()

    @app.middleware("http")
    async def no_cache(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-cache"
        return response

    def ok(q_token: str | None, headers: Any) -> bool:
        given = q_token or headers.get("x-token") or ""
        auth = headers.get("authorization", "")
        if not given and auth.lower().startswith("bearer "):
            given = auth[7:]
        return bool(token) and secrets.compare_digest(given.encode(), token.encode())

    @app.get("/")
    async def index(request: Request):
        if not ok(request.query_params.get("token"), request.headers):
            raise HTTPException(401, "invalid token")
        return FileResponse(STATIC / "index.html")

    @app.get("/api/snapshot")
    async def snapshot(request: Request):
        if not ok(request.query_params.get("token"), request.headers):
            raise HTTPException(401, "invalid token")
        return JSONResponse(hub.snapshot())

    def load_replay() -> bytes:
        from .engine import replay_data

        req = ReplayRequest(cfg.web.replay_bars)
        hub.replay_req = req
        if not req.done.wait(30) or not req.result or not req.result[0]:
            raise HTTPException(503, "MT5 chưa sẵn sàng, thử lại sau")
        bars, point, digits = req.result
        cached = hub.replay_cache
        if cached and cached[0] == (bars[0].time, bars[-1].time):
            return cached[1]
        data = json.dumps(replay_data(cfg, bars, point, digits), separators=(",", ":"), allow_nan=False).encode()
        hub.replay_cache = ((bars[0].time, bars[-1].time), data)
        return data

    @app.get("/api/replay")
    async def replay(request: Request):
        if not ok(request.query_params.get("token"), request.headers):
            raise HTTPException(401, "invalid token")
        async with replay_lock:
            data = await asyncio.to_thread(load_replay)
        return Response(data, media_type="application/json")

    @app.post("/api/toggle")
    async def toggle(request: Request):
        if not ok(request.query_params.get("token"), request.headers):
            raise HTTPException(401, "invalid token")
        body = await request.json()
        name, enabled = body.get("name"), body.get("enabled")
        if name not in INDICATORS or not isinstance(enabled, bool):
            raise HTTPException(400, "bad toggle")
        with hub.lock:
            hub.toggles[name] = enabled
            snapshot = dict(hub.toggles)
        save_toggles(snapshot)
        log.warning("indicator %s turned %s from web UI", name, "ON" if enabled else "OFF")
        if hub.notifier is not None:
            hub.notifier.info(f"{NAMES[name]} được {'BẬT' if enabled else 'TẮT'} từ web")
        hub.publish({"type": "toggles", "toggles": snapshot})
        return JSONResponse(snapshot)

    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        if not ok(websocket.query_params.get("token"), websocket.headers):
            await websocket.close(code=1008)
            return
        await websocket.accept()
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue(maxsize=2000)
        hub.add(q, loop)
        try:
            await websocket.send_text(json.dumps(hub.snapshot(), separators=(",", ":")))

            async def sender():
                while True:
                    await websocket.send_text(await q.get())

            async def receiver():
                while True:
                    await websocket.receive_text()

            tasks = [asyncio.create_task(sender()), asyncio.create_task(receiver())]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
            for t in done:
                if t.exception() and not isinstance(t.exception(), WebSocketDisconnect):
                    log.debug("ws closed: %r", t.exception())
        except WebSocketDisconnect:
            pass
        finally:
            hub.remove(q, loop)

    return app


def run_web(hub: Hub, cfg: Config, stop: threading.Event) -> None:
    import uvicorn

    while not stop.is_set():
        try:
            server = uvicorn.Server(uvicorn.Config(create_app(hub, cfg), host=cfg.web.host, port=cfg.web.port,
                                                   log_level="warning", ws_ping_interval=20))
            log.info("web listening on http://%s:%s", cfg.web.host, cfg.web.port)
            server.run()
        except BaseException as e:  # web must never take the bot down
            if isinstance(e, KeyboardInterrupt):
                return
            log.exception("web server crashed: %r", e)
        if not stop.is_set():
            stop.wait(5)
