#!/usr/bin/env python3
"""QA Device Lab - backend performance test (CRUD on /devices).

Requirements and the pass/fail standard are in Performance-Test.md (same folder).

Backend only: the script calls the REST API directly over HTTP. No browser, no UI.
Requests are sent on a fixed cadence (one every --interval ms), even if earlier
requests have not returned yet.

Before the test starts, the script saves a snapshot of every device. Nothing is
cleaned up automatically. When the run ends, the HTML report is served on
http://127.0.0.1:<port>/ and its "Restore" button puts the devices back exactly as
they were in the snapshot. Restore runs only when you ask for it.

Credentials (an ADMIN user): environment variables PERF_USER and PERF_PASSWORD,
otherwise the script asks for them.

Examples:
  python perf_test.py --mode read --count 200 --interval 100
  python perf_test.py --mode lifecycle --count 100 --interval 300
  python perf_test.py --mode mix --mix read=60,list=10,create=15,update=10,delete=5 --count 2000 --interval 50
  python perf_test.py --url https://qa-device-lab.onrender.com --mode read --count 150 --interval 250
  python perf_test.py --restore ../Reports/performance/<run folder>/snapshot.json

Exit codes: 0 = PASS, 1 = FAIL, 2 = INVALID run or setup error.
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import html
import json
import math
import os
import random
import secrets
import statistics
import sys
import threading
import time
import webbrowser
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    import httpx
except ImportError:  # pragma: no cover
    sys.exit("httpx is required: pip install httpx")

# --------------------------------------------------------------------------------------
# Performance standard (Performance-Test.md, version 1). Values are (p95 ms, p99 ms).
# --------------------------------------------------------------------------------------
THRESHOLDS = {
    "local": {
        "health": (20, 50), "read": (50, 100), "list_20": (150, 300), "list_100": (400, 800),
        "create": (100, 200), "update": (100, 200), "delete": (100, 200),
    },
    "render": {
        "health": (400, 800), "read": (600, 1200), "list_20": (1000, 2000), "list_100": (2500, 4000),
        "create": (800, 1500), "update": (800, 1500), "delete": (800, 1500),
    },
}
LOGIN_LIMIT_MS = {"local": 500, "render": 3000}
ENV_DEFAULTS = {
    "local": {"timeout": 5000, "max_in_flight": 50, "health_wait": 15, "prep_parallel": 20},
    "render": {"timeout": 10000, "max_in_flight": 10, "health_wait": 90, "prep_parallel": 5},
}
RENDER_MIN_INTERVAL_MS = 200
RENDER_MAX_IN_FLIGHT = 10
MIN_SAMPLE = 100           # per method, so p95 means something
MIN_SAMPLE_P99 = 200       # p99 is only judged with at least this many
WARMUP_REQUESTS = 10
SEND_LAG_P99_MS = 20       # requests leave within 20 ms of their planned time...
SEND_LAG_MAX_MS = 100      # ...and none later than 100 ms
SEND_RATE_MIN = 0.99
DRIFT_MAX = 1.5
BACKLOG_MAX = 2.0
COMPLETED_RATE_MIN = 0.95
MIX_ERROR_RATE_MAX = 0.005

MODES = ("create", "read", "update", "delete", "lifecycle", "mix")
MIX_OPS = ("read", "list", "create", "update", "delete")
DEFAULT_MIX = "read=60,list=10,create=15,update=10,delete=5"
POOL_SIZE = 50
DEVICE_FIELDS = ("name", "model", "platform", "os_version", "serial_number", "location", "notes")
METRIC_LABELS = {
    "health": "GET /health", "read": "GET /devices/{id}", "list_20": "GET /devices?page_size<=20",
    "list_100": "GET /devices?page_size<=100", "create": "POST /devices", "update": "PATCH /devices/{id}",
    "delete": "DELETE /devices/{id}",
}

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_REPORT_DIR = SCRIPT_DIR.parent / "Reports" / "performance"


class SetupError(Exception):
    """The test could not be prepared (service down, bad login, not admin, ...)."""


# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------
def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile."""
    if not values:
        return None
    ordered = sorted(values)
    k = max(0, math.ceil(p / 100 * len(ordered)) - 1)
    return ordered[k]


def fmt_ms(v: float | None) -> str:
    return "-" if v is None else f"{v:,.1f} ms"


def error_text(body) -> str:
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        e = body["error"]
        return f"{e.get('code')}: {e.get('message')}"
    return ""


def diff_fields(expected: dict, body) -> str | None:
    if not isinstance(body, dict):
        return "response is not a JSON object"
    for key, value in expected.items():
        if body.get(key) != value:
            return f"{key}: expected {value!r}, got {body.get(key)!r}"
    return None


def norm_status(status: str | None) -> str | None:
    # "booked" is computed by the app from bookings; in the DB the device is "available"
    return "available" if status == "booked" else status


def detect_env(url: str) -> str:
    return "render" if "onrender.com" in url else "local"


def enable_fine_timer() -> None:
    """Windows sleeps in ~15 ms steps by default; ask for 1 ms so the cadence is accurate."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.winmm.timeBeginPeriod(1)
        except Exception:
            pass


def get_credentials() -> tuple[str, str]:
    user = os.environ.get("PERF_USER") or input("Admin username: ").strip()
    password = os.environ.get("PERF_PASSWORD") or getpass.getpass("Admin password: ")
    if not user or not password:
        raise SetupError("Admin username and password are required (PERF_USER / PERF_PASSWORD).")
    return user, password


# --------------------------------------------------------------------------------------
# Measurement
# --------------------------------------------------------------------------------------
@dataclass
class Sample:
    op: str
    metric: str
    tick: int
    planned: float | None      # planned send time (only for the first request of a tick)
    sent: float
    ended: float = 0.0
    status: int | None = None
    ok_status: bool = False
    ok_body: bool = False
    timeout: bool = False
    error: str = ""
    expected: int | None = None
    method: str = ""
    path: str = ""

    @property
    def latency_ms(self) -> float:
        return (self.ended - self.sent) * 1000

    @property
    def ok(self) -> bool:
        return self.ok_status and self.ok_body


class PerfRun:
    def __init__(self, args, env: str, client: httpx.AsyncClient, run_id: str):
        self.args = args
        self.env = env
        self.client = client
        self.run_id = run_id
        self.headers: dict[str, str] = {}
        self.counter = 0
        self.samples: list[Sample] = []
        self.inflight = 0
        self.inflight_at_tick: list[int] = []
        self.tick_times: list[float] = []
        self.task_ends: list[float] = []
        self.task_errors: list[str] = []
        self.skipped = 0
        self.sent_tasks = 0
        self.list_metric = "list_20" if args.list_page_size <= 20 else "list_100"

    # ---- one HTTP call, measured -------------------------------------------------------
    async def call(self, op, metric, method, path, expect, *, tick, planned=None,
                   json_body=None, params=None, check=None):
        s = Sample(op=op, metric=metric, tick=tick, planned=planned, sent=time.perf_counter(),
                   expected=expect, method=method, path=_path_pattern(op, path))
        body = None
        try:
            resp = await self.client.request(method, path, json=json_body, params=params, headers=self.headers)
            s.ended = time.perf_counter()
            s.status = resp.status_code
            try:
                body = resp.json()
            except ValueError:
                body = None
            s.ok_status = resp.status_code == expect
            if not s.ok_status:
                extra = error_text(body)
                s.error = f"expected HTTP {expect}, got {resp.status_code}" + (f" ({extra})" if extra else "")
            else:
                problem = check(body) if check else None
                s.ok_body = problem is None
                s.error = problem or ""
        except httpx.TimeoutException:
            s.ended = time.perf_counter()
            s.timeout = True
            s.error = "timeout"
        except httpx.HTTPError as exc:
            s.ended = time.perf_counter()
            s.error = f"{type(exc).__name__}: {exc}"
        self.samples.append(s)
        return s, body

    # ---- test data -----------------------------------------------------------------------
    def new_payload(self) -> dict:
        self.counter += 1
        n = self.counter
        android = n % 2 == 0
        return {
            "name": f"perf_test_{self.run_id}_{n:05d}",
            "model": "Pixel 8" if android else "iPhone 15",
            "platform": "Android" if android else "iOS",
            "os_version": "15" if android else "18.1",
            "serial_number": f"PERF-{self.run_id}-{n:05d}",
            "location": "Perf Lab",
            "notes": "Created by performance test",
        }

    # ---- CRUD operations -----------------------------------------------------------------
    async def op_create(self, tick, planned=None):
        payload = self.new_payload()

        def check(body):
            problem = diff_fields(payload, body)
            if problem:
                return problem
            if not isinstance(body.get("id"), int) or body["id"] <= 0:
                return f"bad id: {body.get('id')!r}"
            if body.get("status") != "available":
                return f"status: expected 'available', got {body.get('status')!r}"
            if body.get("holder") is not None:
                return f"holder: expected None, got {body.get('holder')!r}"
            return None

        s, body = await self.call("create", "create", "POST", "/devices", 201, tick=tick, planned=planned,
                                  json_body=payload, check=check)
        return (body["id"] if s.ok else None), payload

    async def op_read(self, device_id, expected, tick, planned=None) -> bool:
        def check(body):
            if not isinstance(body, dict) or body.get("id") != device_id:
                return f"id: expected {device_id}, got {body.get('id') if isinstance(body, dict) else body!r}"
            return diff_fields(expected, body)

        s, _ = await self.call("read", "read", "GET", f"/devices/{device_id}", 200, tick=tick, planned=planned,
                               check=check)
        return s.ok

    async def op_read_gone(self, device_id, deleted_name, tick) -> bool:
        def check(body):
            code = body.get("error", {}).get("code") if isinstance(body, dict) else None
            return None if code == "NOT_FOUND" else f"error code: expected 'NOT_FOUND', got {code!r}"

        s, body = await self.call("read_deleted", "read", "GET", f"/devices/{device_id}", 404, tick=tick,
                                  check=check)
        if s.status == 200 and isinstance(body, dict):
            if body.get("name") == deleted_name:
                s.error = f"device {device_id} still exists after DELETE returned 200"
            else:
                s.error = (f"id {device_id} was reused by a newer device ({body.get('name')}): "
                           f"the database gives deleted ids to new devices")
        return s.ok

    async def op_update(self, device_id, tick, planned=None):
        self.counter += 1
        changes = {"location": f"Perf Lab {self.counter}", "notes": f"Updated by performance test #{self.counter}"}

        def check(body):
            if not isinstance(body, dict) or body.get("id") != device_id:
                return f"id: expected {device_id}"
            return diff_fields(changes, body)

        s, _ = await self.call("update", "update", "PATCH", f"/devices/{device_id}", 200, tick=tick,
                               planned=planned, json_body=changes, check=check)
        return changes if s.ok else None

    async def op_delete(self, device_id, tick, planned=None) -> bool:
        def check(body):
            expected = {"deleted": True, "id": device_id}
            return None if body == expected else f"expected {expected}, got {body!r}"

        s, _ = await self.call("delete", "delete", "DELETE", f"/devices/{device_id}", 200, tick=tick,
                               planned=planned, check=check)
        return s.ok

    async def op_list(self, tick, planned=None) -> bool:
        size = self.args.list_page_size

        def check(body):
            if not isinstance(body, dict) or not isinstance(body.get("items"), list):
                return "response has no 'items' list"
            if len(body["items"]) > size:
                return f"got {len(body['items'])} items, page_size is {size}"
            if not isinstance(body.get("total"), int):
                return "response has no 'total'"
            return None

        s, _ = await self.call("list", self.list_metric, "GET", "/devices", 200, tick=tick, planned=planned,
                               params={"page_size": size}, check=check)
        return s.ok

    async def lifecycle(self, tick, planned):
        device_id, payload = await self.op_create(tick, planned)
        if device_id is None:
            return
        if not await self.op_read(device_id, payload, tick):
            return
        changes = await self.op_update(device_id, tick)
        if changes is None:
            return
        if not await self.op_read(device_id, {**payload, **changes}, tick):
            return
        if not await self.op_delete(device_id, tick):
            return
        await self.op_read_gone(device_id, payload["name"], tick)

    # ---- setup (not measured) ------------------------------------------------------------
    async def create_unmeasured(self, n: int) -> list[dict]:
        sem = asyncio.Semaphore(ENV_DEFAULTS[self.env]["prep_parallel"])

        async def one():
            async with sem:
                payload = self.new_payload()
                resp = await self.client.post("/devices", json=payload, headers=self.headers)
                if resp.status_code != 201:
                    raise SetupError(f"Could not create test device: HTTP {resp.status_code} {error_text(resp.json())}")
                return {"id": resp.json()["id"], **payload}

        return list(await asyncio.gather(*(one() for _ in range(n))))

    # ---- fixed-cadence scheduler -----------------------------------------------------------
    async def schedule(self, count: int, interval_s: float, make_task):
        start = time.perf_counter() + 0.05
        tasks = []
        for i in range(count):
            planned = start + i * interval_s
            delay = planned - time.perf_counter()
            if delay > 0.003:
                await asyncio.sleep(delay - 0.002)
            while time.perf_counter() < planned:      # last ~2 ms: yield until the exact time
                await asyncio.sleep(0)
            self.tick_times.append(time.perf_counter())
            self.inflight_at_tick.append(self.inflight)
            if self.inflight >= self.args.max_in_flight:
                self.skipped += 1
                continue
            self.inflight += 1
            self.sent_tasks += 1
            tasks.append(asyncio.create_task(self._run_task(make_task(i, planned))))
        if tasks:
            await asyncio.gather(*tasks)

    async def _run_task(self, coro):
        try:
            await coro
        except Exception as exc:  # a bug in the script, not a service error
            self.task_errors.append(f"{type(exc).__name__}: {exc}")
        finally:
            self.inflight -= 1
            self.task_ends.append(time.perf_counter())


# --------------------------------------------------------------------------------------
# API helpers (async, used by the test)
# --------------------------------------------------------------------------------------
async def wait_for_health(client: httpx.AsyncClient, max_wait_s: float) -> tuple[bool, float]:
    start = time.perf_counter()
    while time.perf_counter() - start < max_wait_s:
        try:
            resp = await client.get("/health")
            if resp.status_code == 200:
                return True, time.perf_counter() - start
        except httpx.HTTPError:
            pass
        await asyncio.sleep(2)
    return False, time.perf_counter() - start


async def fetch_all_devices(client: httpx.AsyncClient, headers: dict) -> list[dict]:
    items, page = [], 1
    while True:
        resp = await client.get("/devices", headers=headers, params={
            "include_retired": "true", "page": page, "page_size": 100, "sort": "created_at"})
        if resp.status_code != 200:
            raise SetupError(f"Could not read the device list: HTTP {resp.status_code} {error_text(resp.json())}")
        data = resp.json()
        items += data["items"]
        if len(items) >= data["total"] or not data["items"]:
            return items
        page += 1


# --------------------------------------------------------------------------------------
# Restore (sync, used by the report button and by --restore)
# --------------------------------------------------------------------------------------
def _fetch_all_sync(c: httpx.Client, headers: dict) -> list[dict]:
    items, page = [], 1
    while True:
        resp = c.get("/devices", headers=headers, params={
            "include_retired": "true", "page": page, "page_size": 100, "sort": "created_at"})
        resp.raise_for_status()
        data = resp.json()
        items += data["items"]
        if len(items) >= data["total"] or not data["items"]:
            return items
        page += 1


def _resp_error(resp: httpx.Response) -> str:
    try:
        return f"HTTP {resp.status_code} {error_text(resp.json())}".strip()
    except ValueError:
        return f"HTTP {resp.status_code}"


def restore_devices(base_url: str, snapshot: dict, user: str, password: str, timeout_s: float) -> dict:
    """Put the devices back exactly as they were in the snapshot.

    1. Delete every device that is not in the snapshot (devices the test created).
    2. Edit devices whose fields or status changed back to the snapshot values.
    3. Re-create snapshot devices that no longer exist (they get a new id).
    4. Read everything again and compare with the snapshot.
    """
    actions, problems = [], []
    started = now_iso()
    with httpx.Client(base_url=base_url, timeout=timeout_s) as c:
        resp = c.post("/auth/login", json={"username": user, "password": password})
        if resp.status_code != 200:
            raise SetupError(f"Restore login failed: {_resp_error(resp)}")
        headers = {"Authorization": f"Bearer {resp.json()['token']}"}
        try:
            current = _fetch_all_sync(c, headers)
            snap = {d["id"]: d for d in snapshot["devices"]}
            cur = {d["id"]: d for d in current}

            # Pair snapshot devices with current ones: same id, or (after an earlier re-create) same serial.
            pairs = {sid: sid for sid in snap if sid in cur}
            extras = {cid: d for cid, d in cur.items() if cid not in snap}
            extras_by_serial = {d["serial_number"]: cid for cid, d in extras.items()}
            for sid, s in snap.items():
                if sid not in cur and s["serial_number"] in extras_by_serial:
                    cid = extras_by_serial[s["serial_number"]]
                    pairs[sid] = cid
                    extras.pop(cid)

            for did in sorted(extras):
                d = extras[did]
                r = c.delete(f"/devices/{did}", headers=headers)
                if r.status_code == 200:
                    actions.append({"action": "deleted", "id": did, "name": d["name"], "detail": "not in snapshot"})
                else:
                    problems.append(f"Could not delete device {did} ({d['name']}): {_resp_error(r)}")

            for sid in sorted(pairs):
                did = pairs[sid]
                s, d = snap[sid], cur[did]
                if d["status"] == "retired" and s["status"] != "retired":
                    problems.append(f"Device {did} ({d['name']}) was retired after the snapshot; retired is final")
                    continue
                changes = {f: s.get(f) for f in DEVICE_FIELDS if s.get(f) != d.get(f)}
                if changes:
                    r = c.patch(f"/devices/{did}", json=changes, headers=headers)
                    if r.status_code == 200:
                        actions.append({"action": "updated", "id": did, "name": s["name"],
                                        "detail": "fields: " + ", ".join(changes)})
                    else:
                        problems.append(f"Could not edit device {did} ({s['name']}): {_resp_error(r)}")
                target, now_status = norm_status(s["status"]), norm_status(d["status"])
                if target != now_status:
                    if target in ("available", "broken", "retired") and now_status in ("available", "broken"):
                        r = c.post(f"/devices/{did}/status", json={"status": target}, headers=headers)
                        if r.status_code == 200:
                            actions.append({"action": "status", "id": did, "name": s["name"],
                                            "detail": f"{now_status} -> {target}"})
                        else:
                            problems.append(f"Could not set status of device {did}: {_resp_error(r)}")
                    else:
                        problems.append(f"Device {did} ({s['name']}) is '{now_status}', snapshot was '{target}': "
                                        f"can't be changed through the devices API")

            for did in sorted(set(snap) - set(pairs)):
                s = snap[did]
                r = c.post("/devices", json={f: s.get(f) for f in DEVICE_FIELDS}, headers=headers)
                if r.status_code != 201:
                    problems.append(f"Could not re-create device {did} ({s['name']}): {_resp_error(r)}")
                    continue
                new_id = r.json()["id"]
                detail = f"re-created with new id {new_id}"
                target = norm_status(s["status"])
                if target in ("broken", "retired"):
                    r2 = c.post(f"/devices/{new_id}/status", json={"status": target}, headers=headers)
                    detail += f", status {target}" if r2.status_code == 200 else f", status FAILED ({_resp_error(r2)})"
                actions.append({"action": "re-created", "id": did, "name": s["name"], "detail": detail})

            after = _fetch_all_sync(c, headers)
        finally:
            c.post("/auth/logout", headers=headers)

    by_serial = {d["serial_number"]: d for d in after}
    mismatches = []
    for s in snapshot["devices"]:
        a = by_serial.pop(s["serial_number"], None)
        if a is None:
            mismatches.append(f"Missing: {s['name']} ({s['serial_number']})")
            continue
        for f in DEVICE_FIELDS:
            if s.get(f) != a.get(f):
                mismatches.append(f"{s['name']}: {f} is {a.get(f)!r}, snapshot {s.get(f)!r}")
        if norm_status(s["status"]) != norm_status(a["status"]):
            mismatches.append(f"{s['name']}: status is {a['status']!r}, snapshot {s['status']!r}")
    for extra in by_serial.values():
        mismatches.append(f"Extra device: {extra['name']} ({extra['serial_number']})")

    return {
        "ok": not problems and not mismatches,
        "started_at": started,
        "finished_at": now_iso(),
        "snapshot_devices": len(snapshot["devices"]),
        "devices_before_restore": len(current),
        "devices_after_restore": len(after),
        "actions": actions,
        "problems": problems,
        "mismatches": mismatches,
    }


# --------------------------------------------------------------------------------------
# Evaluation against the standard
# --------------------------------------------------------------------------------------
STEP_LABELS = {"create": "Create", "read": "Read", "read_deleted": "Read after delete", "update": "Update",
               "delete": "Delete", "list": "List"}
STEP_ORDER = ["create", "read", "update", "delete", "read_deleted", "list"]


def _path_pattern(op: str, path: str) -> str:
    return "/devices" if op in ("create", "list") else "/devices/{id}"


def status_breakdown(samples: list[Sample]) -> list[dict]:
    """One row per step + received status code, with the expected code next to it."""
    counts: dict[tuple, int] = {}
    for s in samples:
        got = s.status if s.status is not None else ("timeout" if s.timeout else "no response")
        key = (s.op, s.method, s.path, s.expected, got)
        counts[key] = counts.get(key, 0) + 1
    rows = [{"step": STEP_LABELS.get(op, op), "op": op, "endpoint": f"{method} {path}", "expected": exp,
             "got": got, "count": n, "ok": got == exp} for (op, method, path, exp, got), n in counts.items()]
    rows.sort(key=lambda r: (STEP_ORDER.index(r["op"]) if r["op"] in STEP_ORDER else 99, not r["ok"], str(r["got"])))
    return rows


def summarize(samples: list[Sample]) -> dict:
    groups: dict[str, list[Sample]] = {}
    for s in samples:
        groups.setdefault(s.metric, []).append(s)
    out = {}
    for metric, ss in groups.items():
        lat = [s.latency_ms for s in ss if s.status is not None]
        out[metric] = {
            "n": len(ss),
            "errors": sum(not s.ok for s in ss),
            "avg": statistics.fmean(lat) if lat else None,
            "p50": percentile(lat, 50), "p95": percentile(lat, 95), "p99": percentile(lat, 99),
            "min": min(lat) if lat else None, "max": max(lat) if lat else None,
        }
    return out


def evaluate(run: PerfRun, ctx: dict) -> list[dict]:
    env, args = run.env, run.args
    interval_s = args.interval / 1000
    stats = ctx["stats"]
    samples = run.samples
    criteria: list[dict] = []

    def add(group, name, target, measured, result):
        criteria.append({"group": group, "name": name, "target": target, "measured": measured, "result": result})

    # --- run rules (INVALID if broken) ---
    add("Run rules", "Warm-up: GET /health returns 200", f"within {ctx['health_wait_s']} s",
        f"ready after {ctx['health_ready_s']:.1f} s", "PASS")
    for metric, st in stats.items():
        add("Run rules", f"Sample size: {METRIC_LABELS[metric]}", f">= {MIN_SAMPLE} requests",
            str(st["n"]), "PASS" if st["n"] >= MIN_SAMPLE else "INVALID")
    lags = [(s.sent - s.planned) * 1000 for s in samples if s.planned is not None]
    if lags:
        lag_p99, lag_max = percentile(lags, 99), max(lags)
        ok = lag_p99 <= SEND_LAG_P99_MS and lag_max <= SEND_LAG_MAX_MS
        add("Run rules", "Send accuracy (sent vs planned time)",
            f"p99 <= {SEND_LAG_P99_MS} ms, max <= {SEND_LAG_MAX_MS} ms",
            f"p99 {lag_p99:.1f} ms, max {lag_max:.1f} ms", "PASS" if ok else "INVALID")
    if len(run.tick_times) >= 2:
        rate = (len(run.tick_times) - 1) / (run.tick_times[-1] - run.tick_times[0])
        target = 1 / interval_s
        add("Run rules", "Send rate", f">= {SEND_RATE_MIN:.0%} of {target:.2f} req/s",
            f"{rate:.2f} req/s ({rate / target:.1%})", "PASS" if rate >= SEND_RATE_MIN * target else "INVALID")
    add("Run rules", "Script errors", "0", str(len(run.task_errors)), "PASS" if not run.task_errors else "INVALID")

    # --- response time ---
    for metric, st in stats.items():
        p95_lim, p99_lim = THRESHOLDS[env][metric]
        add("Response time", f"{METRIC_LABELS[metric]} p95", f"<= {p95_lim:,} ms", fmt_ms(st["p95"]),
            "PASS" if st["p95"] is not None and st["p95"] <= p95_lim else "FAIL")
        if st["n"] >= MIN_SAMPLE_P99:
            add("Response time", f"{METRIC_LABELS[metric]} p99", f"<= {p99_lim:,} ms", fmt_ms(st["p99"]),
                "PASS" if st["p99"] is not None and st["p99"] <= p99_lim else "FAIL")
        else:
            add("Response time", f"{METRIC_LABELS[metric]} p99", f"<= {p99_lim:,} ms",
                f"{fmt_ms(st['p99'])} (not judged: needs >= {MIN_SAMPLE_P99} requests)", "N/A")
    add("Response time", "POST /auth/login (once, reported only)", f"<= {LOGIN_LIMIT_MS[env]:,} ms",
        fmt_ms(ctx["login_ms"]), "INFO")

    # --- errors and correctness ---
    total = len(samples)
    five_xx = sum(1 for s in samples if s.status is not None and s.status >= 500)
    unexpected = sum(1 for s in samples if s.status is not None and not s.ok_status)
    no_response = sum(1 for s in samples if s.status is None)
    bad_body = sum(1 for s in samples if s.ok_status and not s.ok_body)
    add("Errors", "5xx responses", "0", str(five_xx), "PASS" if five_xx == 0 else "FAIL")
    if args.mode == "mix":
        limit = MIX_ERROR_RATE_MAX * total
        add("Errors", "Unexpected status codes", f"<= {MIX_ERROR_RATE_MAX:.1%} of requests",
            f"{unexpected} ({unexpected / total:.2%})" if total else "0", "PASS" if unexpected <= limit else "FAIL")
    else:
        add("Errors", "Unexpected status codes", "0", str(unexpected), "PASS" if unexpected == 0 else "FAIL")
    add("Errors", "Timeouts / no response", "0", str(no_response), "PASS" if no_response == 0 else "FAIL")
    add("Errors", "Response body checks", "100% pass",
        f"{bad_body} failed" if bad_body else "100% pass", "PASS" if bad_body == 0 else "FAIL")

    # --- stability ---
    add("Stability", "GET /health before and after the run", "200 / 200",
        f"200 / {ctx['health_after']}", "PASS" if ctx["health_after"] == 200 else "FAIL")
    if env == "render":
        add("Stability", "No restart during the run", "no restart event", "check Render dashboard > Events", "INFO")
    ordered = sorted((s for s in samples if s.status is not None), key=lambda s: s.sent)
    tenth = len(ordered) // 10
    if tenth >= 10:
        first = percentile([s.latency_ms for s in ordered[:tenth]], 95)
        last = percentile([s.latency_ms for s in ordered[-tenth:]], 95)
        ratio = last / first if first else float("inf")
        add("Stability", "Slow-down over time (p95 last 10% / first 10%)", f"<= {DRIFT_MAX}x",
            f"{ratio:.2f}x ({fmt_ms(first)} -> {fmt_ms(last)})", "PASS" if ratio <= DRIFT_MAX else "FAIL")
    else:
        add("Stability", "Slow-down over time", f"<= {DRIFT_MAX}x", "not enough requests", "N/A")
    add("Stability", "Skipped ticks (--max-in-flight reached)", "0", str(run.skipped),
        "PASS" if run.skipped == 0 else "FAIL")
    if run.inflight_at_tick:
        at10 = run.inflight_at_tick[len(run.inflight_at_tick) // 10]
        at_end = run.inflight_at_tick[-1]
        add("Stability", "In-flight backlog (end vs 10% of run)", f"<= {BACKLOG_MAX:.0f}x",
            f"{at_end} vs {at10}", "PASS" if at_end <= BACKLOG_MAX * max(at10, 1) else "FAIL")
    if run.sent_tasks >= 2 and run.task_ends:
        send_span = run.tick_times[-1] - run.tick_times[0] + interval_s
        done_span = max(run.task_ends) - run.tick_times[0] + interval_s
        send_rate = run.sent_tasks / send_span
        done_rate = len(run.task_ends) / done_span
        unit = "lifecycles/s" if args.mode == "lifecycle" else "req/s"
        add("Stability", "Completed throughput", f">= {COMPLETED_RATE_MIN:.0%} of send rate",
            f"{done_rate:.2f} vs {send_rate:.2f} {unit} ({done_rate / send_rate:.1%})",
            "PASS" if done_rate >= COMPLETED_RATE_MIN * send_rate else "FAIL")

    # --- restore ---
    add("Restore", "Snapshot saved before the test", "yes", f"{ctx['snapshot_count']} devices", "INFO")
    add("Restore", "Test devices left in the system", "restore on demand", str(ctx["leftovers"]), "INFO")
    return criteria


def verdict(criteria: list[dict]) -> str:
    results = {c["result"] for c in criteria}
    if "INVALID" in results:
        return "INVALID"
    if "FAIL" in results:
        return "FAIL"
    return "PASS"


# --------------------------------------------------------------------------------------
# HTML report
# --------------------------------------------------------------------------------------
REPORT_CSS = """
body{font-family:Segoe UI,Arial,sans-serif;margin:0;background:#f5f6f8;color:#1d2330}
main{max-width:1100px;margin:0 auto;padding:24px}
h1{margin:0 0 4px;font-size:24px} h2{font-size:18px;margin:28px 0 10px}
.sub{color:#5b6475;margin-bottom:18px}
.verdict{display:inline-block;padding:8px 18px;border-radius:6px;font-weight:700;font-size:20px;color:#fff}
.PASS{background:#1f8a4c} .FAIL{background:#c62828} .INVALID{background:#b26a00}
table{border-collapse:collapse;width:100%;background:#fff;border:1px solid #dde1e7;font-size:14px}
th,td{padding:7px 10px;border-bottom:1px solid #eceff3;text-align:left;vertical-align:top}
th{background:#eef1f5;font-weight:600}
td.num{text-align:right;font-variant-numeric:tabular-nums}
.tag{display:inline-block;min-width:56px;text-align:center;padding:2px 8px;border-radius:4px;font-size:12px;font-weight:700;color:#fff}
.tag.PASS{background:#1f8a4c}.tag.FAIL{background:#c62828}.tag.INVALID{background:#b26a00}
.tag.INFO,.tag.N\\/A{background:#7a8496}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:8px 24px;background:#fff;
border:1px solid #dde1e7;padding:12px 16px;font-size:14px}
.grid b{color:#5b6475;font-weight:600}
.restore{background:#fff;border:1px solid #dde1e7;padding:16px}
button{background:#1d4ed8;color:#fff;border:0;border-radius:6px;padding:10px 18px;font-size:15px;cursor:pointer}
button:disabled{background:#9aa5b8;cursor:not-allowed}
code{background:#eef1f5;padding:2px 5px;border-radius:3px}
.ok{color:#1f8a4c;font-weight:700}.bad{color:#c62828;font-weight:700}
"""


def build_report(ctx: dict, restore_result: dict | None = None) -> str:
    e = html.escape
    v = ctx["verdict"]
    info = [
        ("Target", ctx["base_url"]), ("Environment", ctx["env"]), ("Mode", ctx["mode"]),
        ("Ticks (--count)", ctx["count"]), ("Interval", f"{ctx['interval_ms']} ms"),
        ("Max in flight", ctx["max_in_flight"]), ("Timeout", f"{ctx['timeout_ms']} ms"),
        ("Started", ctx["started_at"]), ("Finished", ctx["finished_at"]), ("Run id", ctx["run_id"]),
    ]
    if ctx["mode"] == "mix":
        info.append(("Mix", ctx["mix"]))
    info_html = "".join(f"<div><b>{e(str(k))}:</b> {e(str(val))}</div>" for k, val in info)

    crit_rows = "".join(
        f"<tr><td>{e(c['group'])}</td><td>{e(c['name'])}</td><td>{e(c['target'])}</td>"
        f"<td>{e(c['measured'])}</td><td><span class='tag {e(c['result'])}'>{e(c['result'])}</span></td></tr>"
        for c in ctx["criteria"])

    stat_rows = ""
    for metric, st in ctx["stats"].items():
        p95_lim, p99_lim = THRESHOLDS[ctx["env"]][metric]
        stat_rows += (
            f"<tr><td>{e(METRIC_LABELS[metric])}</td><td class=num>{st['n']}</td><td class=num>{st['errors']}</td>"
            f"<td class=num>{fmt_ms(st['avg'])}</td><td class=num>{fmt_ms(st['p50'])}</td>"
            f"<td class=num>{fmt_ms(st['p95'])}<br><small>limit {p95_lim:,}</small></td>"
            f"<td class=num>{fmt_ms(st['p99'])}<br><small>limit {p99_lim:,}</small></td>"
            f"<td class=num>{fmt_ms(st['min'])}</td><td class=num>{fmt_ms(st['max'])}</td></tr>")

    codes_rows = "".join(
        f"<tr><td>{e(r['step'])}</td><td>{e(r['endpoint'])}</td><td class=num>{r['expected']}</td>"
        f"<td class=num>{e(str(r['got']))}</td><td class=num>{r['count']:,}</td>"
        f"<td><span class='tag {'PASS' if r['ok'] else 'FAIL'}'>{'Expected' if r['ok'] else 'Unexpected'}</span></td></tr>"
        for r in ctx.get("status_codes", []))
    codes_html = ("<table><tr><th>Step</th><th>Endpoint</th><th>Expected</th><th>Received</th><th>Count</th>"
                  f"<th>Result</th></tr>{codes_rows}</table>")
    failures = ctx["failures"]
    fail_html = "<p>None.</p>" if not failures else (
        "<table><tr><th>Tick</th><th>Step</th><th>Status</th><th>Latency</th><th>Problem</th></tr>" + "".join(
            f"<tr><td>{f['tick']}</td><td>{e(f['op'])}</td><td>{f['status'] if f['status'] is not None else '-'}</td>"
            f"<td class=num>{fmt_ms(f['latency_ms'])}</td><td>{e(f['error'])}</td></tr>" for f in failures)
        + "</table>" + (f"<p>Showing the first {len(failures)} of {ctx['failure_count']}.</p>"
                        if ctx["failure_count"] > len(failures) else ""))

    if restore_result:
        r = restore_result
        status = "<span class=ok>Restored: the devices match the snapshot.</span>" if r["ok"] else \
            "<span class=bad>Restore finished with problems (see below).</span>"
        acts = "".join(f"<tr><td>{e(a['action'])}</td><td>{a['id']}</td><td>{e(a['name'])}</td><td>{e(a['detail'])}</td></tr>"
                       for a in r["actions"]) or "<tr><td colspan=4>Nothing to change.</td></tr>"
        probs = "".join(f"<li>{e(p)}</li>" for p in r["problems"] + r["mismatches"])
        restore_body = (
            f"<p>{status}<br>Finished {e(r['finished_at'])}. Snapshot: {r['snapshot_devices']} devices. "
            f"Before restore: {r['devices_before_restore']}. After restore: {r['devices_after_restore']}.</p>"
            f"<details{' open' if len(r['actions']) <= 10 else ''}><summary>{len(r['actions'])} changes made</summary>"
            f"<table><tr><th>Action</th><th>Device id</th><th>Name</th><th>Detail</th></tr>{acts}</table></details>"
            + (f"<h3>Problems</h3><ul>{probs}</ul>" if probs else ""))
        button = "<button id=restoreBtn disabled>Restored</button>" if r["ok"] else \
            "<button id=restoreBtn onclick='doRestore()'>Try restore again</button>"
    else:
        restore_body = (f"<p>The test does not clean up by itself. A snapshot of all "
                        f"<b>{ctx['snapshot_count']}</b> devices was saved before the test started. "
                        f"There are now <b>{ctx['leftovers']}</b> test devices in the system.</p>"
                        f"<p>Restore deletes devices that were not in the snapshot and changes edited devices "
                        f"back. Bookings and check-outs are not touched (the test doesn't change them).</p>")
        button = "<button id=restoreBtn onclick='doRestore()'>Restore to initial state</button>"

    cli = f"python perf_test.py --restore \"{ctx['snapshot_path']}\""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Performance test - {e(ctx['mode'])} - {v}</title>
<style>{REPORT_CSS}</style></head><body><main>
<h1>QA Device Lab - Performance Test</h1>
<div class=sub>{e(ctx['base_url'])} &middot; mode <b>{e(ctx['mode'])}</b> &middot; {e(ctx['finished_at'])}</div>
<div class="verdict {v}">{v}</div>
<h2>Run</h2><div class=grid>{info_html}</div>
<h2>Pass / fail criteria</h2>
<table><tr><th>Group</th><th>Criterion</th><th>Target</th><th>Measured</th><th>Result</th></tr>{crit_rows}</table>
<h2>Response times per endpoint</h2>
<table><tr><th>Endpoint</th><th>Requests</th><th>Errors</th><th>Avg</th><th>p50</th><th>p95</th><th>p99</th>
<th>Min</th><th>Max</th></tr>{stat_rows}</table>
<h2>Status codes per step</h2>
<p>Every request, by step. Some steps expect an error code on purpose: <b>Read after delete</b> must get 404, which proves the device is gone.</p>
{codes_html}
<h2>Failed requests</h2>{fail_html}
<h2>Restore to initial state</h2>
<div class=restore>{restore_body}{button}
<p id=restoreMsg></p>
<p><small>Without the report server: <code>{e(cli)}</code></small></p></div>
</main>
<script>
const RESTORE_TOKEN = "{ctx['restore_token']}";
const served = location.protocol.startsWith("http");
const btn0 = document.getElementById("restoreBtn");
if (!served && !btn0.disabled) {{
  btn0.disabled = true;
  document.getElementById("restoreMsg").textContent =
    "This report was opened as a file, so the button can't reach the restore service. " +
    "Run the command below instead.";
}}
async function doRestore() {{
  if (!confirm("Restore the devices to the snapshot taken before the test?")) return;
  const b = document.getElementById("restoreBtn"), m = document.getElementById("restoreMsg");
  b.disabled = true; m.textContent = "Restoring...";
  try {{
    const r = await fetch("/restore", {{method: "POST", headers: {{"X-Restore-Token": RESTORE_TOKEN}}}});
    const j = await r.json();
    if (!r.ok && j.error) {{ m.textContent = "Restore failed: " + j.error; b.disabled = false; return; }}
    location.reload();
  }} catch (err) {{ m.textContent = "Restore failed: " + err; b.disabled = false; }}
}}
</script></body></html>"""


# --------------------------------------------------------------------------------------
# Report server with the Restore button
# --------------------------------------------------------------------------------------
def serve_report(ctx: dict, out_dir: Path, base_url: str, creds: tuple[str, str], timeout_s: float,
                 port: int, open_browser: bool) -> None:
    state = {"result": None}
    lock = threading.Lock()
    snapshot = json.loads((out_dir / "snapshot.json").read_text(encoding="utf-8"))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def _send(self, code: int, body: str, ctype: str):
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path in ("/", "/report.html"):
                self._send(200, build_report(ctx, state["result"]), "text/html; charset=utf-8")
            else:
                self._send(404, "Not found", "text/plain")

        def do_POST(self):
            if self.path != "/restore":
                return self._send(404, json.dumps({"error": "not found"}), "application/json")
            if self.headers.get("X-Restore-Token") != ctx["restore_token"]:
                return self._send(403, json.dumps({"error": "bad restore token"}), "application/json")
            with lock:
                if state["result"] and state["result"]["ok"]:
                    return self._send(409, json.dumps({"error": "already restored"}), "application/json")
                try:
                    result = restore_devices(base_url, snapshot, *creds, timeout_s)
                except Exception as exc:
                    return self._send(500, json.dumps({"error": str(exc)}), "application/json")
                state["result"] = result
                (out_dir / "restore_result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
                (out_dir / "report.html").write_text(build_report(ctx, result), encoding="utf-8")
                print(f"\nRestore {'OK' if result['ok'] else 'finished with problems'}: "
                      f"{len(result['actions'])} changes, {len(result['problems']) + len(result['mismatches'])} problems")
            self._send(200, json.dumps(result), "application/json")

    httpd = None
    for p in range(port, port + 11):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            break
        except OSError:
            continue
    if httpd is None:
        print(f"Could not start the report server on ports {port}-{port + 10}. "
              f"Open {out_dir / 'report.html'} and use the --restore command instead.")
        return
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    print(f"\nReport with the Restore button: {url}")
    print("Press Ctrl+C to stop the report server (devices stay as they are unless you click Restore).")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        print("Report server stopped.")


# --------------------------------------------------------------------------------------
# Main flow
# --------------------------------------------------------------------------------------
def parse_mix(text: str) -> dict[str, float]:
    weights: dict[str, float] = {}
    for part in text.split(","):
        key, _, value = part.partition("=")
        key = key.strip().lower()
        if key not in MIX_OPS:
            raise argparse.ArgumentTypeError(f"unknown method in --mix: {key!r} (use {', '.join(MIX_OPS)})")
        try:
            weights[key] = float(value)
        except ValueError:
            raise argparse.ArgumentTypeError(f"bad weight for {key!r}: {value!r}")
    if sum(weights.values()) <= 0:
        raise argparse.ArgumentTypeError("--mix weights must add up to more than 0")
    return weights


def mix_sequence(weights: dict[str, float], count: int, rng: random.Random) -> list[str]:
    """Exact share for each method (largest remainder), then shuffled."""
    total = sum(weights.values())
    exact = {k: count * w / total for k, w in weights.items()}
    alloc = {k: int(x) for k, x in exact.items()}
    for k in sorted(exact, key=lambda k: exact[k] - alloc[k], reverse=True)[:count - sum(alloc.values())]:
        alloc[k] += 1
    seq = [k for k, n in alloc.items() for _ in range(n)]
    rng.shuffle(seq)
    return seq


async def run_test(args, env: str, creds: tuple[str, str], run_id: str, out_dir: Path) -> tuple[PerfRun, dict]:
    timeout_s = args.timeout / 1000
    limits = httpx.Limits(max_connections=args.max_in_flight + 10, max_keepalive_connections=args.max_in_flight + 10)
    async with httpx.AsyncClient(base_url=args.url, timeout=timeout_s, limits=limits) as client:
        run = PerfRun(args, env, client, run_id)
        ctx: dict = {"started_at": now_iso()}

        health_wait = ENV_DEFAULTS[env]["health_wait"]
        print(f"Waiting for {args.url}/health (up to {health_wait} s)...")
        ok, ready_s = await wait_for_health(client, health_wait)
        if not ok:
            raise SetupError(f"{args.url}/health did not return 200 within {health_wait} s")
        ctx.update(health_wait_s=health_wait, health_ready_s=ready_s)

        t0 = time.perf_counter()
        resp = await client.post("/auth/login", json={"username": creds[0], "password": creds[1]})
        ctx["login_ms"] = (time.perf_counter() - t0) * 1000
        if resp.status_code != 200:
            source = "PERF_USER / PERF_PASSWORD" if os.environ.get("PERF_PASSWORD") else "the password you typed"
            raise SetupError(f"Login as {creds[0]!r} failed: HTTP {resp.status_code} {error_text(resp.json())}. "
                             f"Check {source} (environment variables only exist in the window where you set them).")
        login = resp.json()
        if login["user"]["role"] != "admin":
            raise SetupError(f"User {creds[0]!r} is '{login['user']['role']}'. The test needs an admin user.")
        run.headers = {"Authorization": f"Bearer {login['token']}"}

        try:
            print("Saving a snapshot of all devices...")
            devices = await fetch_all_devices(client, run.headers)
            snapshot = {"taken_at": now_iso(), "base_url": args.url, "run_id": run_id, "devices": devices}
            snapshot_path = out_dir / "snapshot.json"
            snapshot_path.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
            ctx.update(snapshot_count=len(devices), snapshot_path=str(snapshot_path))

            print(f"Warm-up ({WARMUP_REQUESTS} requests, not measured)...")
            for i in range(WARMUP_REQUESTS):
                if i % 2:
                    await client.get("/health")
                else:
                    await client.get("/devices", params={"page_size": 1}, headers=run.headers)

            count, interval_s = args.count, args.interval / 1000
            mode = args.mode
            if mode == "create":
                make = lambda i, planned: run.op_create(i, planned)
            elif mode == "lifecycle":
                make = lambda i, planned: run.lifecycle(i, planned)
            elif mode in ("read", "update"):
                print(f"Creating {min(count, POOL_SIZE)} test devices for the {mode} pool (not measured)...")
                pool = await run.create_unmeasured(min(count, POOL_SIZE))
                if mode == "read":
                    make = lambda i, planned: run.op_read(
                        pool[i % len(pool)]["id"], {"name": pool[i % len(pool)]["name"]}, i, planned)
                else:
                    make = lambda i, planned: run.op_update(pool[i % len(pool)]["id"], i, planned)
            elif mode == "delete":
                print(f"Creating {count} test devices to delete (not measured)...")
                to_delete = await run.create_unmeasured(count)
                make = lambda i, planned: run.op_delete(to_delete[i]["id"], i, planned)
            else:  # mix
                seq = mix_sequence(args.mix, count, random.Random(args.seed))
                n_delete = seq.count("delete")
                n_pool = min(POOL_SIZE, max(1, seq.count("read") + seq.count("update"))) \
                    if ("read" in seq or "update" in seq) else 0
                print(f"Creating {n_pool} read/update devices and {n_delete} delete devices (not measured)...")
                pool = await run.create_unmeasured(n_pool) if n_pool else []
                delete_pool = await run.create_unmeasured(n_delete) if n_delete else []
                delete_index = {}
                j = 0
                for i, op in enumerate(seq):
                    if op == "delete":
                        delete_index[i] = delete_pool[j]["id"]
                        j += 1

                def make(i, planned):
                    op = seq[i]
                    if op == "read":
                        d = pool[i % len(pool)]
                        return run.op_read(d["id"], {"name": d["name"]}, i, planned)
                    if op == "update":
                        return run.op_update(pool[i % len(pool)]["id"], i, planned)
                    if op == "create":
                        return run.op_create(i, planned)
                    if op == "delete":
                        return run.op_delete(delete_index[i], i, planned)
                    return run.op_list(i, planned)

            unit = "lifecycles" if mode == "lifecycle" else "requests"
            print(f"Running: {count} {unit}, one every {args.interval} ms (about {count * interval_s:.0f} s)...")
            await run.schedule(count, interval_s, make)

            try:
                ctx["health_after"] = (await client.get("/health")).status_code
            except httpx.HTTPError:
                ctx["health_after"] = "no response"
            resp = await client.get("/devices", headers=run.headers,
                                    params={"q": f"perf_test_{run_id}", "include_retired": "true", "page_size": 1})
            ctx["leftovers"] = resp.json().get("total", "?") if resp.status_code == 200 else "?"
        finally:
            try:
                await client.post("/auth/logout", headers=run.headers)
            except httpx.HTTPError:
                pass
        ctx["finished_at"] = now_iso()
        return run, ctx


def print_summary(ctx: dict) -> None:
    print("\n" + "=" * 78)
    print(f"RESULT: {ctx['verdict']}")
    print("=" * 78)
    for c in ctx["criteria"]:
        print(f"[{c['result']:<7}] {c['group']:<13} {c['name']:<48} {c['measured']}")
    print("-" * 78)
    for row in ctx["status_codes"]:
        print(f"{row['step']:<20} {row['endpoint']:<24} expected {row['expected']}  got {row['got']:<6} x{row['count']:<6} {'OK' if row['ok'] else 'UNEXPECTED'}")
    print("-" * 78)
    for metric, st in ctx["stats"].items():
        print(f"{METRIC_LABELS[metric]:<30} n={st['n']:<6} errors={st['errors']:<4} "
              f"p50={fmt_ms(st['p50']):>11} p95={fmt_ms(st['p95']):>11} p99={fmt_ms(st['p99']):>11}")


def cli_restore(args) -> int:
    path = Path(args.restore)
    snapshot = json.loads(path.read_text(encoding="utf-8"))
    base_url = args.url or snapshot["base_url"]
    env = args.env or detect_env(base_url)
    timeout_s = (args.timeout or ENV_DEFAULTS[env]["timeout"]) / 1000
    print(f"Restoring {base_url} to the snapshot taken {snapshot['taken_at']} ({len(snapshot['devices'])} devices)")
    result = restore_devices(base_url, snapshot, *get_credentials(), timeout_s)
    (path.parent / "restore_result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    for a in result["actions"]:
        print(f"  {a['action']:<11} id={a['id']:<6} {a['name']}  ({a['detail']})")
    for p in result["problems"] + result["mismatches"]:
        print(f"  PROBLEM: {p}")
    print("Restore OK: devices match the snapshot." if result["ok"] else "Restore finished with problems.")
    return 0 if result["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="QA Device Lab backend performance test (CRUD on /devices).",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("Examples:")[1])
    p.add_argument("--url", default=None, help="Base URL (default http://127.0.0.1:8000)")
    p.add_argument("--mode", choices=MODES, default="lifecycle", help="What to test (default lifecycle)")
    p.add_argument("--count", type=int, default=100,
                   help="How many requests to send (in lifecycle mode: how many lifecycles). Default 100")
    p.add_argument("--interval", type=int, default=200, help="Cadence: ms between one request and the next. Default 200")
    p.add_argument("--mix", type=parse_mix, default=parse_mix(DEFAULT_MIX),
                   help=f"Weights for --mode mix (default {DEFAULT_MIX})")
    p.add_argument("--timeout", type=int, default=None, help="Request timeout in ms (default 5000 local, 10000 Render)")
    p.add_argument("--max-in-flight", type=int, default=None,
                   help="Most requests waiting for a response at once (default 50 local, 10 Render)")
    p.add_argument("--list-page-size", type=int, default=20, help="page_size for the list method in mix mode (1-100)")
    p.add_argument("--env", choices=("local", "render"), default=None, help="Which standard to use (default: from URL)")
    p.add_argument("--seed", type=int, default=1, help="Random seed for the mix order (default 1)")
    p.add_argument("--report-dir", default=str(DEFAULT_REPORT_DIR), help="Where to write results")
    p.add_argument("--port", type=int, default=8765, help="Port for the report server (default 8765)")
    p.add_argument("--no-serve", action="store_true", help="Don't start the report server at the end")
    p.add_argument("--no-open", action="store_true", help="Don't open the report in the browser")
    p.add_argument("--restore", metavar="SNAPSHOT_JSON", help="Restore devices from a snapshot and exit")
    return p


def main() -> int:
    args = build_parser().parse_args()
    try:
        if args.restore:
            return cli_restore(args)

        args.url = (args.url or "http://127.0.0.1:8000").rstrip("/")
        env = args.env or detect_env(args.url)
        args.timeout = args.timeout or ENV_DEFAULTS[env]["timeout"]
        args.max_in_flight = args.max_in_flight or ENV_DEFAULTS[env]["max_in_flight"]
        if args.count < 1 or args.interval < 1:
            raise SetupError("--count and --interval must be at least 1")
        if not 1 <= args.list_page_size <= 100:
            raise SetupError("--list-page-size must be 1-100")
        if env == "render" and (args.interval < RENDER_MIN_INTERVAL_MS or args.max_in_flight > RENDER_MAX_IN_FLIGHT):
            raise SetupError(f"Render load limit: --interval must be >= {RENDER_MIN_INTERVAL_MS} ms and "
                             f"--max-in-flight <= {RENDER_MAX_IN_FLIGHT} (shared demo on 0.1 CPU)")
        if args.count < MIN_SAMPLE:
            print(f"WARNING: --count {args.count} is below {MIN_SAMPLE}; the run will be marked INVALID.")

        creds = get_credentials()
        run_id = datetime.now().strftime("%Y%m%d%H%M%S")
        out_dir = Path(args.report_dir) / f"perf_{args.mode}_{run_id}"
        out_dir.mkdir(parents=True, exist_ok=True)
        enable_fine_timer()

        run, ctx = asyncio.run(run_test(args, env, creds, run_id, out_dir))
        ctx.update(
            run_id=run_id, base_url=args.url, env=env, mode=args.mode, count=args.count,
            interval_ms=args.interval, max_in_flight=args.max_in_flight, timeout_ms=args.timeout,
            mix=", ".join(f"{k}={v:g}" for k, v in args.mix.items()),
            restore_token=secrets.token_urlsafe(16), stats=summarize(run.samples),
        )
        ctx["criteria"] = evaluate(run, ctx)
        ctx["verdict"] = verdict(ctx["criteria"])
        failed = [s for s in run.samples if not s.ok]
        ctx["status_codes"] = status_breakdown(run.samples)
        ctx["failure_count"] = len(failed)
        ctx["failures"] = [{"tick": s.tick, "op": s.op, "status": s.status,
                            "latency_ms": s.latency_ms if s.status is not None else None, "error": s.error}
                           for s in failed[:50]]
        if run.task_errors:
            ctx["failures"] += [{"tick": "-", "op": "script", "status": None, "latency_ms": None, "error": t}
                                for t in run.task_errors[:10]]

        public_ctx = {k: v for k, v in ctx.items() if k != "restore_token"}
        (out_dir / "results.json").write_text(json.dumps(
            {**public_ctx, "samples": [{**asdict(s), "latency_ms": s.latency_ms} for s in run.samples]},
            indent=2, default=str), encoding="utf-8")
        (out_dir / "report.html").write_text(build_report(ctx), encoding="utf-8")
        print_summary(ctx)
        print(f"\nResults folder: {out_dir}")

        if not args.no_serve:
            serve_report(ctx, out_dir, args.url, creds, args.timeout / 1000, args.port, not args.no_open)
        else:
            print(f"Restore later with: python perf_test.py --restore \"{out_dir / 'snapshot.json'}\"")
        return {"PASS": 0, "FAIL": 1}.get(ctx["verdict"], 2)
    except SetupError as exc:
        print(f"SETUP ERROR: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
