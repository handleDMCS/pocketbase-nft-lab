import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

HOST = "127.0.0.1:8090"
RECORDS = "/api/collections/notes/records"
COLLECTION = "/api/collections/notes"
ADMIN_EMAIL = "admin@test.local"
ADMIN_PASSWORD = "AdminPass123!"
USER_PASSWORD = "UserPass123!"
USERS = ("user_a@test.local", "user_b@test.local")
SEED_ROWS = 50_000
AUTHENTICATED = '@request.auth.id != ""'
OWNER_ONLY = "owner = @request.auth.id"


@dataclass
class Fixture:
    admin_headers: dict
    user_a_headers: dict
    user_b_headers: dict
    user_a_id: str
    user_b_id: str
    sample_id: str
    seed_seconds: float
    total_items: int


async def api(session, method, path, *, expected=200, **kwargs):
    async with session.request(method, path, **kwargs) as response:
        if response.status != expected:
            raise RuntimeError(f"{method} {path} returned HTTP {response.status}")
        return await response.json() if expected != 204 else None


async def authenticate(session, collection, email, password):
    result = await api(
        session, "POST", f"/api/collections/{collection}/auth-with-password",
        json={"identity": email, "password": password},
    )
    return {"Authorization": result["token"]}, result["record"]["id"]


def seed(data_dir: Path, owner: str):
    timestamp = datetime.now(timezone.utc).isoformat(sep=" ", timespec="milliseconds")
    timestamp = timestamp.replace("+00:00", "Z")
    values = {
        "id": lambda n: f"s{n:014d}",
        "title": lambda n: f"note_{n:05d}",
        "body": lambda n: "Seeded test note.",
        "owner": lambda n: owner,
        "created": lambda n: timestamp,
        "updated": lambda n: timestamp,
    }
    started = time.perf_counter()
    with closing(sqlite3.connect(data_dir / "data.db", timeout=3)) as db, db:
        columns = [
            name for _, name, *_ in db.execute("PRAGMA table_info(notes)") if name in values
        ]
        if not {"id", "title", "body", "owner"}.issubset(columns):
            raise RuntimeError(f"Unexpected notes schema: {columns}")
        names = ", ".join(f'"{name}"' for name in columns)
        placeholders = ", ".join("?" for _ in columns)
        db.execute("BEGIN IMMEDIATE")
        db.executemany(
            f"INSERT INTO notes ({names}) VALUES ({placeholders})",
            (tuple(values[name](n) for name in columns) for n in range(1, SEED_ROWS + 1)),
        )
    return time.perf_counter() - started


async def count_notes(session, headers):
    page = await api(session, "GET", RECORDS, headers=headers, params={"perPage": 1})
    return page["totalItems"]


async def bootstrap(session, data_dir):
    admin, _ = await authenticate(session, "_superusers", ADMIN_EMAIL, ADMIN_PASSWORD)
    users = await api(session, "GET", "/api/collections/users", headers=admin)
    await api(
        session, "POST", "/api/collections", headers=admin,
        json={
            "name": "notes",
            "type": "base",
            "fields": [
                {"name": "title", "type": "text"},
                {"name": "body", "type": "text"},
                {"name": "owner", "type": "relation", "collectionId": users["id"], "maxSelect": 1},
                {"name": "created", "type": "autodate", "onCreate": True, "onUpdate": False},
                {"name": "updated", "type": "autodate", "onCreate": True, "onUpdate": True},
            ],
            "listRule": AUTHENTICATED,
            "viewRule": AUTHENTICATED,
            "createRule": AUTHENTICATED,
            "updateRule": OWNER_ONLY,
            "deleteRule": OWNER_ONLY,
        },
    )
    for email in USERS:
        await api(
            session, "POST", "/api/collections/users/records", headers=admin,
            json={"email": email, "password": USER_PASSWORD, "passwordConfirm": USER_PASSWORD},
        )
    a_headers, a_id = await authenticate(session, "users", USERS[0], USER_PASSWORD)
    b_headers, b_id = await authenticate(session, "users", USERS[1], USER_PASSWORD)
    sample = await api(
        session, "POST", RECORDS, headers=b_headers,
        json={"title": "User B sample", "body": "Lab sample", "owner": b_id},
    )
    seed_seconds = seed(data_dir, a_id)
    total_items = await count_notes(session, a_headers)
    if total_items != SEED_ROWS + 1:
        raise RuntimeError(f"Expected {SEED_ROWS + 1} initial notes, found {total_items}")
    return Fixture(admin, a_headers, b_headers, a_id, b_id, sample["id"], seed_seconds, total_items)
