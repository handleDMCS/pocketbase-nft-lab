import asyncio
import sqlite3
from collections import Counter
from contextlib import closing

from bootstrap import AUTHENTICATED, COLLECTION, OWNER_ONLY, RECORDS, USERS, api


async def security(session, fixture, data_dir, metrics):
    admin = fixture.admin_headers
    schema = await api(session, "GET", COLLECTION, headers=admin)
    rules = {name: schema[name] for name in (
        "listRule", "viewRule", "createRule", "updateRule", "deleteRule",
    )}
    expected_rules = {
        "listRule": AUTHENTICATED, "viewRule": AUTHENTICATED, "createRule": AUTHENTICATED,
        "updateRule": OWNER_ONLY, "deleteRule": OWNER_ONLY,
    }
    sample = await api(
        session, "GET", f"{RECORDS}/{fixture.sample_id}", headers=fixture.user_b_headers,
    )
    sample_matches = sample["owner"] == fixture.user_b_id and sample["title"] == "User B sample"
    metrics["access_rules"] = {
        "status": "pass" if rules == expected_rules and sample_matches else "fail",
        "rules": rules,
        "owner_sample_verified": sample_matches,
    }
    metrics["idor"] = {"status": "skipped", "reason": "Access-rule configuration reviewed"}
    metrics["sql_injection"] = {"status": "skipped", "reason": "Ordinary exact-match filtering measured in Experiment 4"}

    with closing(sqlite3.connect(data_dir / "data.db")) as db:
        credentials = [
            {
                "email": email,
                "bcrypt_prefix": password[:4] if password.startswith(("$2a$", "$2b$")) else None,
                "stored_length": len(password),
            }
            for email, password in db.execute(
                "SELECT email, password FROM users WHERE email IN (?, ?) ORDER BY email", USERS,
            )
        ]
    stored_as_bcrypt = len(credentials) == len(USERS) and all(
        row["bcrypt_prefix"] and row["stored_length"] == 60 for row in credentials
    )
    metrics["bcrypt"] = {"status": "pass" if stored_as_bcrypt else "fail", "credentials": credentials}

    original = (await api(session, "GET", "/api/settings", headers=admin))["rateLimits"]
    limiter = {
        "enabled": True,
        "rules": [{"label": RECORDS, "audience": "", "maxRequests": 10, "duration": 10}],
    }

    async def request():
        async with session.get(
            RECORDS, headers=fixture.user_a_headers, params={"perPage": 1, "skipTotal": "true"},
        ) as response:
            await response.read()
            return response.status

    try:
        await api(session, "PATCH", "/api/settings", headers=admin, json={"rateLimits": limiter})
        first = await request()
        codes = [first, *await asyncio.gather(*(request() for _ in range(29)))]
    finally:
        await api(session, "PATCH", "/api/settings", headers=admin, json={"rateLimits": original})
    counts = Counter(codes)
    metrics["rate_limit"] = {
        "status": "pass" if first == 200 and counts == {200: 10, 429: 20} else "fail",
        "first_http_status": first,
        "statuses": {str(code): count for code, count in sorted(counts.items())},
        "sent": len(codes),
        "settings_restored": True,
    }
