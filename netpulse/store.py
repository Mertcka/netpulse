"""SQLite storage and windowed monitoring statistics."""
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import time
from uuid import uuid4
from .probe import Result

RETENTION = 7 * 24 * 3600
MAX_TARGETS = 24

class Store:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            with db:
                yield db
        finally:
            db.close()

    def setup(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS devices (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, address TEXT NOT NULL,
                method TEXT NOT NULL, port INTEGER, created REAL NOT NULL,
                UNIQUE(name)
            );
            CREATE TABLE IF NOT EXISTS measurements (
                id INTEGER PRIMARY KEY, device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
                ts REAL NOT NULL, status TEXT NOT NULL, latency_ms REAL, detail TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS measurements_device_time ON measurements(device_id, ts);
            """)

    def add(self, data: dict) -> dict:
        record = {**data, "id": uuid4().hex, "created": time.time()}
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT COUNT(*) FROM devices").fetchone()[0] >= MAX_TARGETS:
                raise ValueError(f"Maximum {MAX_TARGETS} devices.")
            db.execute("INSERT INTO devices(id,name,address,method,port,created) VALUES(:id,:name,:address,:method,:port,:created)", record)
        return record

    def devices(self) -> list[dict]:
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM devices ORDER BY created")]

    def remove(self, device_id: str):
        with self.connect() as db:
            db.execute("DELETE FROM devices WHERE id=?", (device_id,))

    def record(self, device_id: str, result: Result, timestamp: float | None = None):
        with self.connect() as db:
            db.execute("""INSERT INTO measurements(device_id,ts,status,latency_ms,detail)
                SELECT ?,?,?,?,? WHERE EXISTS (SELECT 1 FROM devices WHERE id=?)""",
                (device_id, timestamp if timestamp is not None else time.time(), result.status,
                 result.latency_ms, result.detail, device_id))

    def prune(self, now: float):
        with self.connect() as db:
            db.execute("DELETE FROM measurements WHERE ts < ?", (now - RETENTION,))

    def snapshot(self, hours: int) -> dict:
        now = time.time()
        with self.connect() as db:
            devices = [dict(row) for row in db.execute("SELECT * FROM devices ORDER BY created")]
            measurements = {}
            for device in devices:
                rows = db.execute("SELECT ts,status,latency_ms,detail FROM measurements WHERE device_id=? AND ts>=? ORDER BY ts,id",
                                  (device["id"], now - hours * 3600)).fetchall()
                measurements[device["id"]] = [dict(row) for row in rows]
        return summarize(devices, measurements, hours, now)

def summarize(devices: list[dict], measurements: dict, hours: int, now: float, demo: bool = False) -> dict:
    result, incidents = [], []
    for device in devices:
        rows = measurements.get(device["id"], [])
        up = sum(item["status"] == "up" for item in rows)
        down = sum(item["status"] == "down" for item in rows)
        samples = [item["latency_ms"] for item in rows if item["status"] == "up" and item["latency_ms"] is not None]
        previous = None
        for item in rows:
            if item["status"] == "down":
                if previous is None:
                    previous = item["ts"]
            elif previous is not None:
                incidents.append({"device": device["name"], "started": previous,
                                  "ended": item["ts"] if item["status"] == "up" else None,
                                  "duration": round(item["ts"] - previous) if item["status"] == "up" else None,
                                  "state": "recovered" if item["status"] == "up" else "unknown"})
                previous = None
        if previous is not None:
            incidents.append({"device": device["name"], "started": previous, "ended": None,
                              "duration": None, "state": "ongoing"})
        result.append({**device, "latest": rows[-1] if rows else None,
                       "success_ratio": round(up / (up + down) * 100, 1) if up + down else None,
                       "average_latency": round(sum(samples) / len(samples), 1) if samples else None,
                       "sample_count": len(rows), "history": rows[-90:]})
    return {"demo": demo, "hours": hours, "timestamp": now,
            "devices": result, "incidents": sorted(incidents, key=lambda x: x["started"], reverse=True)[:60]}
