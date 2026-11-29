import asyncio
import math
import time
from collections import Counter, defaultdict

import aiohttp
import psutil

from bootstrap import COLLECTION, RECORDS, api, count_notes

EXACT_TITLE = "note_42000"
INDEX_SQL = "CREATE INDEX idx_notes_title ON notes (title)"


def percentile(ordered, percentage):
    return ordered[math.ceil(len(ordered) * percentage / 100) - 1] if ordered else None


def summarize(latencies, statuses, seconds):
    ordered = sorted(latencies)
    total = len(ordered)
    successes = sum(n for status, n in statuses.items() if status.startswith("2"))
    return {
        "requests": total,
        "duration_s": seconds,
        "rps": total / seconds,
        "error_pct": 100 * (total - successes) / total if total else None,
        "p50_ms": percentile(ordered, 50),
        "p95_ms": percentile(ordered, 95),
        "p99_ms": percentile(ordered, 99),
        "http_5xx": sum(n for status, n in statuses.items() if status.startswith("5")),
        "timeouts": statuses.get("timeout", 0),
        "connection_errors": statuses.get("connection_error", 0),
        "statuses": dict(statuses),
    }


async def load(session, pid, fixture, *, workers, seconds, workload):
    latencies = []
    statuses = Counter()
    windows = defaultdict(list)
    window_statuses = defaultdict(Counter)
    samples = []
    process = psutil.Process(pid)
    alive = True
    request_number = 0
    started = time.perf_counter()
    deadline = started + seconds
    write_body = {"title": "Load note", "body": "Local workload", "owner": fixture.user_a_id}
    search_params = {"filter": f"(title='{EXACT_TITLE}')"}
    read_params = {"page": 1, "perPage": 20}

    async def worker():
        nonlocal request_number
        while time.perf_counter() < deadline:
            request_number += 1
            write = workload == "write" or (workload == "mixed" and request_number % 5 == 0)
            if write:
                method, options = "POST", {"json": write_body}
            else:
                params = search_params if workload == "search" else read_params
                method, options = "GET", {"params": params}
            before = time.perf_counter()
            try:
                async with session.request(
                    method, RECORDS, headers=fixture.user_a_headers, **options,
                ) as response:
                    await response.read()
                    status = str(response.status)
            except asyncio.TimeoutError:
                status = "timeout"
            except aiohttp.ClientError:
                status = "connection_error"
            finished = time.perf_counter()
            latency = (finished - before) * 1_000
            window = int(finished - started)
            latencies.append(latency)
            statuses[status] += 1
            windows[window].append(latency)
            window_statuses[window][status] += 1

    async def monitor():
        nonlocal alive
        process.cpu_percent()
        while True:
            await asyncio.sleep(0.5)
            try:
                cpu = process.cpu_percent()
                rss = process.memory_info().rss / 1_000_000
            except psutil.NoSuchProcess:
                alive = False
                return
            samples.append({"elapsed_s": time.perf_counter() - started, "cpu_pct": cpu, "rss_mb": rss})

    monitor_task = asyncio.create_task(monitor())
    try:
        async with asyncio.TaskGroup() as group:
            for _ in range(workers):
                group.create_task(worker())
    finally:
        monitor_task.cancel()
        await asyncio.gather(monitor_task, return_exceptions=True)
    elapsed = time.perf_counter() - started
    return summarize(latencies, statuses, elapsed) | {
        "workers": workers,
        "scheduled_s": seconds,
        "peak_cpu_pct": max((sample["cpu_pct"] for sample in samples), default=None),
        "peak_rss_mb": max((sample["rss_mb"] for sample in samples), default=None),
        "pid": pid,
        "process_alive": alive and process.is_running(),
        "process_samples": samples,
        "intervals": [
            {"start_s": second, **summarize(windows[second], window_statuses[second], min(1, elapsed - second))}
            for second in sorted(windows)
        ],
    }


def breaking_point(steps):
    previous = None
    for step in steps:
        if step["error_pct"]:
            return {"workers": step["workers"], "reason": "First request errors"}
        current = step["p95_ms"]
        if previous is not None and current is not None and current >= 2 * previous and current - previous >= 10:
            return {"workers": step["workers"], "reason": "P95 doubled and increased by at least 10 ms"}
        previous = current
    return {"workers": None, "reason": "Neither threshold was reached"}


def recovery_time(baseline, recovery):
    threshold_ms = baseline["p95_ms"] * 1.2 if baseline["p95_ms"] is not None else None
    consecutive = 0
    previous_second = -1
    for window in recovery["intervals"]:
        if window["start_s"] != previous_second + 1:
            consecutive = 0
        previous_second = window["start_s"]
        consecutive = consecutive + 1 if (
            threshold_ms is not None
            and window["duration_s"] == 1
            and window["p95_ms"] <= threshold_ms
        ) else 0
        if consecutive == 3:
            return threshold_ms, window["start_s"] + 1
    return threshold_ms, None


async def performance(session, pid, fixture, metrics):
    print("Experiment 1 — 50-worker read baseline", flush=True)
    read = await load(session, pid, fixture, workers=50, seconds=20, workload="read")
    read["status"] = (
        "pass" if read["p95_ms"] is not None and read["p95_ms"] < 100 and read["error_pct"] == 0
        else "fail"
    )
    metrics["read"] = read

    steps = []
    metrics["write"] = {"steps": steps}
    for workers in (10, 50, 100, 150, 200):
        print(f"Experiment 2 — {workers}-worker write step", flush=True)
        steps.append(await load(session, pid, fixture, workers=workers, seconds=10, workload="write"))
    metrics["write"].update(status="measured", breaking_point=breaking_point(steps))

    phases = {}
    metrics["spike"] = {"phases": phases}
    for name, workers, seconds in (("baseline", 10, 10), ("spike", 150, 15), ("recovery", 10, 15)):
        print(f"Experiment 3 — {name} ({workers} workers)", flush=True)
        phases[name] = await load(session, pid, fixture, workers=workers, seconds=seconds, workload="mixed")
    threshold_ms, recovery_seconds = recovery_time(phases["baseline"], phases["recovery"])
    alive = all(phase["process_alive"] for phase in phases.values())
    metrics["spike"].update(
        status="pass" if alive and recovery_seconds is not None else "fail",
        recovery_threshold_ms=threshold_ms, recovery_s=recovery_seconds, process_alive=alive,
    )

    print("Experiment 4 — exact-match search before indexing", flush=True)
    volume = {"row_count": await count_notes(session, fixture.user_a_headers)}
    metrics["index"] = volume
    schema = await api(session, "GET", COLLECTION, headers=fixture.admin_headers)
    volume["unindexed"] = await load(session, pid, fixture, workers=20, seconds=15, workload="search")
    await api(
        session, "PATCH", COLLECTION, headers=fixture.admin_headers,
        json={"indexes": [*schema["indexes"], INDEX_SQL]},
    )
    print("Experiment 4 — exact-match search after indexing", flush=True)
    volume["indexed"] = await load(session, pid, fixture, workers=20, seconds=15, workload="search")
    before, after = volume["unindexed"], volume["indexed"]
    volume["status"] = "measured" if before["error_pct"] == after["error_pct"] == 0 else "fail"
    volume["p95_reduction_pct"] = (
        100 * (1 - after["p95_ms"] / before["p95_ms"])
        if before["p95_ms"] and after["p95_ms"] is not None else None
    )
    volume["rps_multiplier"] = after["rps"] / before["rps"] if before["rps"] else None
