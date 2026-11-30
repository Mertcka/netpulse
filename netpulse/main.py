"""FastAPI service with periodic, bounded local network monitoring."""
import asyncio
from contextlib import asynccontextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
import os
import random
import sqlite3
import time
from typing import Literal
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator
from starlette.concurrency import run_in_threadpool

from .probe import check, validate_address, Result
from .store import Store, summarize

STATIC = Path(__file__).resolve().parent.parent / "static"

class Target(BaseModel):
    name: str = Field(min_length=1, max_length=70)
    address: str = Field(min_length=1, max_length=60)
    method: Literal["icmp", "tcp"] = "icmp"
    port: int | None = Field(default=None, ge=1, le=65535)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value):
        if not value.strip():
            raise ValueError("Name cannot be blank.")
        return value.strip()

    @field_validator("address")
    @classmethod
    def local_only(cls, value):
        return validate_address(value)

    @model_validator(mode="after")
    def check_port(self):
        if self.method == "tcp" and self.port is None:
            raise ValueError("TCP checks require an explicit port.")
        if self.method == "icmp":
            self.port = None
        return self

def demo_snapshot(hours: int):
    now = time.time()
    randomizer = random.Random(42)
    names = ["Gateway", "Development server", "NAS", "Office workstation", "Printer"]
    devices = [{"id": f"demo-{i}", "name": name, "address": f"192.168.1.{i+1}", "method": "icmp",
                "port": None, "created": now - hours * 3600} for i, name in enumerate(names)]
    measurement = {}
    for idx, device in enumerate(devices):
        rows = []
        for sample in range(72):
            timestamp = now - (71 - sample) * (hours * 3600 / 72)
            outage = (idx == 2 and 24 <= sample <= 30) or (idx == 4 and sample >= 65)
            latency = None if outage else round(1.5 + idx * 1.3 + randomizer.random() * (3 + idx), 2)
            rows.append({"ts": timestamp, "status": "down" if outage else "up",
                         "latency_ms": latency, "detail": "Simulated sample, not measured."})
        measurement[device["id"]] = rows
    return summarize(devices, measurement, hours, now, demo=True)

def create_app(db_path: Path | None = None, scheduler: bool = True):
    store = Store(db_path or Path(os.getenv("NETPULSE_DB", "data/netpulse.sqlite3")))
    interval = max(15, min(3600, int(os.getenv("NETPULSE_INTERVAL", "30"))))
    cycle_lock = Lock()

    def run_cycle() -> bool:
        if not cycle_lock.acquire(blocking=False):
            return False
        try:
            targets = store.devices()

            def measure(target):
                try:
                    result = check(target)
                except Exception as exc:
                    result = Result("error", None, type(exc).__name__)
                store.record(target["id"], result)

            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(measure, targets))
            store.prune(time.time())
            return True
        finally:
            cycle_lock.release()

    async def monitor():
        while True:
            try:
                await asyncio.to_thread(run_cycle)
            except (OSError, sqlite3.Error):
                # A temporary storage error should not kill periodic monitoring.
                pass
            await asyncio.sleep(interval)

    @asynccontextmanager
    async def lifespan(_app):
        store.setup()
        task = asyncio.create_task(monitor()) if scheduler else None
        try:
            yield
        finally:
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    app = FastAPI(title="NetPulse", version="1.0.0", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    app.state.store = store

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/status")
    def status():
        return {"interval_seconds": interval, "monitoring": scheduler, "max_devices": 24, "retention_days": 7}

    @app.get("/api/snapshot")
    def snapshot(hours: int = Query(24, ge=1, le=168)):
        return store.snapshot(hours)

    @app.get("/api/demo")
    def demo(hours: int = Query(24, ge=1, le=168)):
        return demo_snapshot(hours)

    @app.post("/api/devices", status_code=201)
    def add_device(target: Target):
        try:
            return store.add(target.model_dump())
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "A device with that name already exists.") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.delete("/api/devices/{device_id}", status_code=204)
    def remove_device(device_id: str):
        store.remove(device_id)

    @app.post("/api/check")
    async def trigger():
        if not await run_in_threadpool(run_cycle):
            raise HTTPException(409, "A monitoring cycle is already running.")
        return {"status": "completed"}

    return app

app = create_app()
