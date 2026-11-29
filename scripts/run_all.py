import asyncio
import json
import os
import platform
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import aiohttp
import psutil

from bootstrap import ADMIN_EMAIL, ADMIN_PASSWORD, HOST, SEED_ROWS, bootstrap
from test_perf import performance
from test_reliability import backup_and_restore, crash_and_restart
from test_security import security

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
BINARY = ROOT / "bin" / ("pocketbase.exe" if WINDOWS else "pocketbase")


def check_port():
    host, port = HOST.split(":")
    with socket.socket() as probe:
        if WINDOWS:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind((host, int(port)))


class Server:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.binary = BINARY
        self.windows = WINDOWS
        self.data_flags = [
            "--dir", str(data_dir),
            "--migrationsDir", str(data_dir / "pb_migrations"),
            "--automigrate=false",
        ]
        self.process = None
        self.pids = []

    @property
    def pid(self):
        return self.process.pid

    async def start(self, session):
        if self.process is not None:
            raise RuntimeError("PocketBase is already managed by this runner")
        check_port()
        with (self.binary.parent / "pocketbase.log").open("ab") as log:
            self.process = subprocess.Popen(
                [str(self.binary), "serve", f"--http={HOST}", *self.data_flags],
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0,
            )
        self.pids.append(self.pid)
        deadline = time.perf_counter() + 8
        while time.perf_counter() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError("PocketBase exited during startup. See bin/pocketbase.log.")
            try:
                async with session.get(
                    "/api/health", timeout=aiohttp.ClientTimeout(total=0.5),
                ) as response:
                    if response.status == 200:
                        await response.read()
                        return
            except (aiohttp.ClientError, asyncio.TimeoutError):
                pass
            await asyncio.sleep(0.04)
        raise RuntimeError("PocketBase health endpoint did not become ready")

    def stop(self, *, force=False):
        process = self.process
        if process is None:
            return "already_stopped"
        method = "already_exited"
        if process.poll() is None:
            if force:
                process.kill()
                method = "forced"
            else:
                try:
                    process.send_signal(signal.CTRL_BREAK_EVENT if WINDOWS else signal.SIGTERM)
                    process.wait(timeout=3)
                    method = "graceful"
                except (OSError, subprocess.TimeoutExpired):
                    process.kill()
                    method = "forced_fallback"
        process.wait(timeout=3)
        self.process = None
        return method


def cpu_name():
    if WINDOWS:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    if platform.system() == "Darwin":
        return subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip()
    proc_cpuinfo = Path("/proc/cpuinfo")
    if proc_cpuinfo.is_file():
        for line in proc_cpuinfo.read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                return line.partition(":")[2].strip()
    return platform.processor() or platform.machine()


def environment():
    version = subprocess.check_output([str(BINARY), "--version"], text=True, timeout=5).strip()
    return {
        "os": platform.platform(),
        "architecture": platform.machine(),
        "cpu": cpu_name(),
        "physical_cores": psutil.cpu_count(logical=False),
        "logical_cores": psutil.cpu_count(),
        "ram_bytes": psutil.virtual_memory().total,
        "python": platform.python_version(),
        "python_sqlite": sqlite3.sqlite_version,
        "pocketbase": version,
        "aiohttp": aiohttp.__version__,
        "psutil": psutil.__version__,
        "endpoint": f"http://{HOST}",
        "methodology_caveat": "The load generator and PocketBase share the host CPU and loopback network.",
    }


def number(value, places=2):
    return f"{value:,.{places}f}" if value is not None else "—"


def load_row(label, result):
    values = [
        label, str(result["workers"]), f"{result['requests']:,}", number(result["rps"]),
        *(number(result[key]) for key in ("p50_ms", "p95_ms", "p99_ms", "error_pct")),
        str(result["http_5xx"]), str(result["timeouts"]),
        number(result["peak_cpu_pct"]), number(result["peak_rss_mb"]),
    ]
    return "| " + " | ".join(values) + " |"


def report(env, metrics):
    perf = metrics["performance"]
    read, write, spike, index = (perf[key] for key in ("read", "write", "spike", "index"))
    security_checks = metrics["security"]
    crash, backup = (metrics["reliability"][key] for key in ("crash", "backup_restore"))
    point = write["breaking_point"]
    spike_baseline, spike_peak = spike["phases"]["baseline"], spike["phases"]["spike"]
    rate = security_checks["rate_limit"]
    bcrypt = security_checks["bcrypt"]
    rules = security_checks["access_rules"]
    retry = metrics.get("backup_retry")
    retry_note = []
    if retry:
        active_seconds = retry["first_attempt_s"] + retry["resume_attempt_s"]
        retry_note = [
            "The initial backup request exceeded the 3-second socket read timeout. "
            "The backup and restore check was retried against the recovered database. "
            f"The two attempts took {active_seconds:.2f} s of active runtime.",
            "",
        ]
    lines = [
        "# PocketBase non-functional test results",
        "",
        "## Executive summary",
        "",
        f"The local run seeded {metrics['seed']['inserted_rows']:,} notes in "
        f"{metrics['seed']['duration_s']:.3f} s and completed in {metrics['elapsed_s']:.2f} s. "
        f"The read baseline recorded {read['p95_ms']:.2f} ms P95 and {read['rps']:.2f} RPS. "
        f"The crash integrity check returned `{', '.join(crash['integrity_check'])}`. "
        f"The verified restore took {backup['rto_s']:.3f} s.",
        "",
        *retry_note,
        "### Scope exclusions",
        "",
        "- Horizontal scalability and Redis failover fall outside this single-node SQLite deployment.",
        "- WCAG and cross-browser testing fall outside the headless API scope. The Admin UI serves developers.",
        "- Regulatory compliance and multi-day soak testing fall outside the synthetic academic lab.",
        "- Static source maintainability falls outside runtime black-box testing of the released binary.",
        "",
        "## Test environment",
        "",
        "| Item | Value |",
        "| --- | --- |",
        f"| OS | {env['os']} |",
        f"| CPU | {env['cpu']} ({env['physical_cores']} physical, {env['logical_cores']} logical) |",
        f"| RAM | {env['ram_bytes'] / 2**30:.2f} GiB |",
        f"| PocketBase | {env['pocketbase']} |",
        f"| Python | {env['python']} |",
        f"| Endpoint | {env['endpoint']} |",
        f"| Initial notes | {metrics['seed']['api_total_items']:,} |",
        "",
        env["methodology_caveat"],
        "RPS includes request completion after the scheduled load window. Latency includes reading the response body.",
        "Percentiles use nearest rank. CPU and RSS snapshots were sampled every 0.5 s. "
        "CPU uses one logical core as 100%.",
        "",
        "## Experiments 1–4 — Performance",
        "",
        "| Workload | Workers | Requests | RPS | P50 ms | P95 ms | P99 ms | Error % | HTTP 5xx | Timeouts | Peak CPU % | Peak RSS MB |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        load_row("1. Read baseline", read),
        *(load_row("2. Write step", step) for step in write["steps"]),
        *(load_row(f"3. Mixed {phase}", result) for phase, result in spike["phases"].items()),
        load_row("4. Unindexed search", index["unindexed"]),
        load_row("4. Indexed search", index["indexed"]),
        "",
        f"- Read target ({read['status']}) required P95 below 100 ms and zero request errors.",
        f"- Write breaking point ({write['status']}) was {point['workers'] or 'not observed'}. "
        "The threshold was the first request error or the first step where P95 doubled and rose by at least 10 ms.",
        f"- Spike recovery ({spike['status']}) was {number(spike['recovery_s'])} s. "
        f"The PocketBase PID {'survived' if spike['process_alive'] else 'exited during'} the workload. "
        f"Recovery required three consecutive one-second windows at or below {number(spike['recovery_threshold_ms'])} ms P95.",
        f"- Search ({index['status']}) used {index['row_count']:,} notes in both runs. "
        f"Indexing yielded a {number(index['rps_multiplier'])}× RPS multiplier and "
        f"{number(index['p95_reduction_pct'])}% P95 reduction. "
        f"The unindexed run produced {index['unindexed']['timeouts']} timeouts. "
        "The reported latencies and RPS include failed requests.",
        "",
        "## Experiment 5 — Security controls",
        "",
        "| Check | Status | Evidence |",
        "| --- | --- | --- |",
        f"| Access-rule review | {rules['status']} | Update and delete require record ownership. "
        "List, view, and create allow authenticated users. The owner sample was verified. |",
        "| Cross-user write probe (IDOR) | skipped | Access rules were reviewed in the configuration. |",
        "| SQL injection probe | skipped | Experiment 4 measured ordinary exact-match filtering. |",
        f"| Credential storage | {bcrypt['status']} | "
        + ", ".join(f"`{row['bcrypt_prefix']}` prefix, {row['stored_length']} characters" for row in bcrypt["credentials"])
        + " |",
        f"| Local rate limiting | {rate['status']} | First response HTTP {rate['first_http_status']}. "
        + ", ".join(f"{n} × HTTP {code}" for code, n in rate["statuses"].items())
        + ". Original rate settings restored. |",
        "",
        "## Experiment 6 — Reliability and recoverability",
        "",
        "| Check | Status | Evidence |",
        "| --- | --- | --- |",
        f"| Forced stop and WAL recovery | {crash['status']} | "
        f"{crash['force_stop']}, journal mode `{crash['journal_mode']}`, integrity `{', '.join(crash['integrity_check'])}`. "
        f"{crash['acknowledged_writes_retained']:,}/{crash['acknowledged_writes']:,} acknowledged notes retained. "
        f"Row count {crash['count_before']:,} → {crash['count_after']:,}. "
        f"Health recovered in {crash['restart_health_s']:.3f} s. |",
        f"| Native backup and restore | {backup['status']} | "
        f"{backup['backup_bytes']:,} bytes ({backup['backup_mb']:.3f} MB), backup {backup['backup_s']:.3f} s. "
        f"RTO {backup['rto_s']:.3f} s, {backup['count_restored']:,}/{backup['count_before']:,} notes restored. |",
        "",
        "## Architectural takeaways",
        "",
        f"- The 50-worker read baseline sustained {read['rps']:.2f} RPS. "
        f"The highest-concurrency write step delivered {write['steps'][-1]['rps']:.2f} RPS at "
        f"{write['steps'][-1]['p95_ms']:.2f} ms P95 under SQLite's single-writer contention.",
        f"- In the mixed workload, P95 went from {spike_baseline['p95_ms']:.2f} ms at "
        f"{spike_baseline['workers']} workers to {spike_peak['p95_ms']:.2f} ms at {spike_peak['workers']} workers. "
        f"The exact-match search moved from {index['unindexed']['p95_ms']:.2f} ms to "
        f"{index['indexed']['p95_ms']:.2f} ms P95 after adding the B-tree index.",
        f"- The WAL integrity check returned `{', '.join(crash['integrity_check'])}` after the forced stop. "
        "The native archive restored the recorded note count within the measured RTO.",
        "",
    ]
    return "\n".join(lines)


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


async def run():
    started = time.perf_counter()
    check_port()
    env = environment()
    data_dir = ROOT / "pb_data"
    data_dir.mkdir(exist_ok=True)
    if any(data_dir.iterdir()):
        data_dir = Path(tempfile.mkdtemp(prefix="run-", dir=data_dir))
    server = Server(data_dir)
    metrics = {"started_utc": datetime.now(timezone.utc).isoformat()}
    try:
        subprocess.run(
            [str(BINARY), "superuser", "upsert", ADMIN_EMAIL, ADMIN_PASSWORD, *server.data_flags],
            check=True, timeout=10, capture_output=True, text=True,
        )
        async with asyncio.timeout(225 - (time.perf_counter() - started)):
            timeout = aiohttp.ClientTimeout(total=4, connect=1, sock_read=3)
            async with aiohttp.ClientSession(
                base_url=env["endpoint"], connector=aiohttp.TCPConnector(limit=0), timeout=timeout,
            ) as session:
                await server.start(session)
                fixture = await bootstrap(session, data_dir)
                metrics["seed"] = {
                    "inserted_rows": SEED_ROWS, "duration_s": fixture.seed_seconds,
                    "api_total_items": fixture.total_items,
                    "status": "pass" if fixture.seed_seconds < 2 else "fail",
                }
                print(f"Seeded {SEED_ROWS:,} notes in {fixture.seed_seconds:.3f}s", flush=True)
                metrics["performance"] = {}
                await performance(session, server.pid, fixture, metrics["performance"])
                print("Experiment 5 — security controls", flush=True)
                metrics["security"] = {}
                await security(session, fixture, data_dir, metrics["security"])
                print("Experiment 6 — forced stop and WAL recovery", flush=True)
                reliability = metrics["reliability"] = {}
                reliability["crash"] = await crash_and_restart(session, server, fixture)
                print("Experiment 6 — backup and restore", flush=True)
                reliability["backup_restore"] = await backup_and_restore(session, server, fixture)
    except BaseException:
        write_json(BINARY.parent / "partial_metrics.json", metrics)
        raise
    finally:
        metrics["shutdown"] = server.stop()
    metrics["elapsed_s"] = time.perf_counter() - started
    metrics["owned_pids"] = server.pids
    metrics["all_owned_processes_stopped"] = not any(psutil.pid_exists(pid) for pid in server.pids)
    if metrics["elapsed_s"] >= 240 or not metrics["all_owned_processes_stopped"]:
        raise RuntimeError("The run exceeded the time budget or a PocketBase process is still present")
    output = ROOT / "results"
    markdown = report(env, metrics)
    output.mkdir(exist_ok=True)
    write_json(output / "env_specs.json", env)
    write_json(output / "metrics.json", metrics)
    (output / "REPORT_DATA.md").write_text(markdown, encoding="utf-8")
    print(f"Saved results in {metrics['elapsed_s']:.2f}s", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(run())
