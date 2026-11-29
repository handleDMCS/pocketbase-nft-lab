import asyncio
import shutil
import sqlite3
import tempfile
import time
import zipfile
from contextlib import closing
from pathlib import Path

import aiohttp

from bootstrap import RECORDS, api, count_notes

BACKUP = "nft_backup.zip"


async def crash_and_restart(session, server, fixture):
    data_file = server.data_dir / "data.db"
    before = await count_notes(session, fixture.user_a_headers)
    acknowledged = []
    writing = True
    body = {"title": "Crash write", "body": "WAL test", "owner": fixture.user_a_id}

    async def write():
        while writing:
            try:
                async with session.post(RECORDS, headers=fixture.user_a_headers, json=body) as response:
                    if response.status == 200:
                        acknowledged.append((await response.json())["id"])
                    else:
                        await response.read()
            except (aiohttp.ClientError, asyncio.TimeoutError):
                pass

    tasks = [asyncio.create_task(write()) for _ in range(10)]
    crash_pid = server.pid
    try:
        await asyncio.sleep(3)
        writing = False
        server.stop(force=True)
    finally:
        writing = False
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    restart_started = time.perf_counter()
    await server.start(session)
    restart_seconds = time.perf_counter() - restart_started
    after = await count_notes(session, fixture.user_a_headers)
    with closing(sqlite3.connect(data_file)) as db:
        integrity = [row[0] for row in db.execute("PRAGMA integrity_check")]
        journal_mode = db.execute("PRAGMA journal_mode").fetchone()[0]
        retained = 0
        for offset in range(0, len(acknowledged), 500):
            ids = acknowledged[offset:offset + 500]
            markers = ",".join("?" for _ in ids)
            retained += db.execute(
                f"SELECT count(*) FROM notes WHERE id IN ({markers})", ids,
            ).fetchone()[0]
    verified = (
        integrity == ["ok"] and journal_mode == "wal"
        and bool(acknowledged) and retained == len(acknowledged)
        and after >= before + retained
    )
    return {
        "status": "pass" if verified else "fail",
        "force_stop": "TerminateProcess" if server.windows else "SIGKILL",
        "crashed_pid": crash_pid,
        "restarted_pid": server.pid,
        "restart_health_s": restart_seconds,
        "journal_mode": journal_mode,
        "integrity_check": integrity,
        "count_before": before,
        "count_after": after,
        "acknowledged_writes": len(acknowledged),
        "acknowledged_writes_retained": retained,
    }


async def backup_and_restore(session, server, fixture, name=BACKUP):
    data_dir = server.data_dir
    before = await count_notes(session, fixture.user_a_headers)
    started = time.perf_counter()
    await api(
        session, "POST", "/api/backups", expected=204, headers=fixture.admin_headers,
        json={"name": name}, timeout=aiohttp.ClientTimeout(total=25),
    )
    archive = data_dir / "backups" / name
    backup_seconds = time.perf_counter() - started
    archive_bytes = archive.stat().st_size
    shutdown = server.stop()
    with tempfile.TemporaryDirectory(prefix="restore-", dir=server.binary.parent) as tmp:
        tmp = Path(tmp).resolve()
        if not data_dir.resolve().is_relative_to(server.binary.parent.parent) or tmp.parent != server.binary.parent:
            raise RuntimeError("Restore paths must stay within the experiment workspace")
        copy = tmp / BACKUP
        shutil.copyfile(archive, copy)
        with zipfile.ZipFile(copy) as snapshot:
            if "data.db" not in snapshot.namelist() or snapshot.testzip() is not None:
                raise RuntimeError("PocketBase backup is missing data.db or failed verification")
            original = tmp / "before_restore"
            data_dir.rename(original)
            try:
                started = time.perf_counter()
                data_dir.mkdir()
                snapshot.extractall(data_dir)
                await server.start(session)
                after = await count_notes(session, fixture.user_a_headers)
                rto = time.perf_counter() - started
                if after != before:
                    raise RuntimeError(f"Backup restored {after} notes, expected {before}")
            except BaseException:
                server.stop()
                if data_dir.exists():
                    data_dir.rename(tmp / "failed_restore")
                original.rename(data_dir)
                raise
    return {
        "status": "pass",
        "backup_s": backup_seconds,
        "backup_bytes": archive_bytes,
        "backup_mb": archive_bytes / 1_000_000,
        "rto_s": rto,
        "count_before": before,
        "count_restored": after,
        "shutdown_before_restore": shutdown,
    }
