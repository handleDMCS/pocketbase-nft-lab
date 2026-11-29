# Non-Functional Testing Orchestration — PocketBase (Bare-Metal Local)

> **Instructions for Local AI Agent (Claude Code / Codex):**
> Execute **Phase 1** autonomously from start to finish in this empty directory. Keep everything **bare-metal, local, fast, and lean**. **DO NOT use Docker**, do not install global packages, and **DO NOT push to GitHub**. Once Phase 1 is committed locally, **HARD STOP** and hand off to the human for Phase 2.

## Core Constraints

* **Bare-Metal Only:** Run the official single-file PocketBase binary directly on this host OS (`127.0.0.1:8090`). No Docker, no VMs.

* **Python Test Harness:** Use a local Python virtual environment (`.venv`) with `aiohttp` + `psutil` (plus stdlib `sqlite3`, `subprocess`, `time`, `json`). Do not install `k6` or external load tools.

* **Time-Boxed Execution:** Total experiment wall-clock runtime must stay under **4 minutes**.

* **Clean Repo Output:** Commit all scripts and structured results (`results/`). Gitignore binaries, DB files, and `.venv/`.

* **Clean Shutdown:** Always terminate any spawned `pocketbase` process before exiting (even on error).

## Target Directory Layout

```
.
├── ORCHESTRATION.md        # This runbook
├── .gitignore              # Ignores bin/, pb_data/, .venv/, __pycache__/, *.zip, *.db*
├── requirements.txt        # aiohttp, psutil
├── scripts/
│   ├── bootstrap.py        # Setup schema, users, 50k fast SQLite seed
│   ├── test_perf.py        # Experiments 1–4 (Read, Write Stress, Spike, Volume/Index)
│   ├── test_security.py    # Experiment 5 (IDOR, SQLi, Bcrypt check, Rate limit)
│   ├── test_reliability.py # Experiment 6 (SIGKILL WAL integrity + Backup/Restore RTO)
│   └── run_all.py          # Orchestrates lifecycle, captures host specs, generates report data
└── results/
    ├── env_specs.json      # OS, CPU, RAM, Python & PocketBase versions
    ├── metrics.json        # All raw numeric outputs & time-series samples
    └── REPORT_DATA.md      # Clean Markdown summary + tables ready for PDF generation

```

## Phase 1: Autonomous Execution (Agent)

### Step 1.1 — Initialize Local Git & `.gitignore`

1. If `.git` does not exist, run `git init`.

2. Create `.gitignore` ignoring:

   ```
   bin/
   pb_data/
   .venv/
   __pycache__/
   *.pyc
   *.zip
   *.db
   *.db-wal
   *.db-shm
   
   ```

### Step 1.2 — Download Bare-Metal PocketBase Binary

1. Detect host OS (`linux`/`darwin`/`windows`) and arch (`amd64`/`arm64`).

2. Fetch the latest PocketBase release asset URL from `https://api.github.com/repos/pocketbase/pocketbase/releases/latest`, download the `.zip`, and extract the `pocketbase` binary into `./bin/pocketbase` (`chmod +x ./bin/pocketbase`).

   * *Fallback only if binary download fails:* `git clone --depth 1 https://github.com/pocketbase/pocketbase.git /tmp/pb-src` and `go build` into `./bin/pocketbase`.

3. Verify with `./bin/pocketbase --version` and record the exact version string.

4. Create the local superuser (PocketBase v0.23+ CLI):

   ```
   ./bin/pocketbase superuser upsert admin@test.local AdminPass123! --dir ./pb_data
   
   ```

### Step 1.3 — Local Python Environment

1. Create `.venv` (`python3 -m venv .venv` or `uv venv`).

2. Write `requirements.txt` (`aiohttp`, `psutil`) and install into `.venv`.

### Step 1.4 — Schema & Fast 50,000-Row Seeding (`scripts/bootstrap.py`)

Start `./bin/pocketbase serve --http=127.0.0.1:8090 --dir=./pb_data` in the background and wait for `GET /api/health` → `200`.

> **PocketBase v0.23+ API Notes:**
>
> * Superuser auth: `POST /api/collections/_superusers/auth-with-password` with `{"identity": "...", "password": "..."}`.
>
> * Collection creation uses `"fields"` (not legacy `"schema"`).

1. Authenticate as superuser.

2. Create collection `notes` (`type: "base"`):

   * Fields: `title` (`text`), `body` (`text`), `owner` (`relation` to `users`, `maxSelect: 1`).

   * API Rules:

     * `listRule`: `@request.auth.id != ""`

     * `viewRule`: `@request.auth.id != ""`

     * `createRule`: `@request.auth.id != ""`

     * `updateRule`: `owner = @request.auth.id`

     * `deleteRule`: `owner = @request.auth.id`

3. Create 2 regular test users in `users`:

   * `user_a@test.local` / `UserPass123!`

   * `user_b@test.local` / `UserPass123!`

   * Auth both via `POST /api/collections/users/auth-with-password` to obtain JWTs and record IDs.

4. **Fast Seed (50,000 rows in <2s):**

   * Create 1 sample note via API for `user_b` (save its `id` for the IDOR test).

   * Inspect actual columns of `notes` in `./pb_data/data.db` via `sqlite3`, then bulk-insert **50,000 rows** owned by `user_a` in a single SQLite transaction using valid 15-char lowercase alphanumeric IDs (`id`), deterministic titles (`note_00001` … `note_50000`), short body strings, and ISO timestamps.

   * Verify count via `GET /api/collections/notes/records?perPage=1` (`totalItems >= 50000`).

### Step 1.5 — Run the 6 Lean Non-Functional Experiments

Measure `pocketbase` PID CPU % and RSS RAM (MB) via `psutil` (sampled every 0.5s) during performance runs. Use `aiohttp.ClientSession` with an appropriately sized `TCPConnector(limit=0)`.

#### Pillar A: Performance (`scripts/test_perf.py`)

1. **Exp 1 — Baseline Read Load:**

   * **Workload:** 50 concurrent workers for **20s**, `GET /api/collections/notes/records?page=1&perPage=20` (User A JWT).

   * **Metrics:** Total requests, RPS, Error %, P50 / P95 / P99 latency (ms), Peak CPU %, Peak RAM MB.

   * **Pass Target:** P95 < 100 ms, Error rate = 0%.

2. **Exp 2 — Write Contention Stress (SQLite Single-Writer Lock):**

   * **Workload:** Step concurrency **10 → 50 → 100 → 150 → 200** workers (**10s per step**), `POST /api/collections/notes/records` creating small notes (User A JWT).

   * **Metrics:** Per-step RPS, P50/P95/P99 latency, HTTP 5xx / timeout count, and identified **breaking point** (concurrency where latency spikes sharply or errors begin).

3. **Exp 3 — Traffic Spike & Recovery:**

   * **Workload:** Mixed 80% Read / 20% Write across 3 phases: **10 workers (10s)** → **150 workers (15s)** → **10 workers (15s)**.

   * **Metrics:** Per-phase RPS, P95, Error %, process crash check (`pid` alive), and recovery time (seconds for P95 to return near baseline).

4. **Exp 4 — Volume & Indexing Impact (50k+ Rows):**

   * **Workload:** 20 concurrent workers for **15s** running exact-match filtered search: `GET /api/collections/notes/records?filter=(title='note_42000')` (use exact match `=` so B-Tree index applies cleanly; note `~` uses `LIKE '%...%'` which bypasses B-Tree indexes).

   * **Run A (Unindexed):** Measure RPS & P50/P95/P99.

   * **Add Index:** Update `notes` collection via superuser API adding `"CREATE INDEX idx_notes_title ON notes (title)"` to `indexes`.

   * **Run B (Indexed):** Re-run exact same workload and compute exact speedup factor (latency reduction % & RPS multiplier).

#### Pillar B: Security (`scripts/test_security.py`)

5. **Exp 5 — 4 Deterministic Security Checks:**

   * **5a. IDOR / Broken Access Control:** User A sends `PATCH` and `DELETE` to User B's note ID → **Pass:** returns `404` or `403` and User B's record remains unchanged.

   * **5b. SQL Injection in Filter:** Send `GET /api/collections/notes/records?filter=(title='x' OR 1=1--)` and malformed quote payloads → **Pass:** returns `400` or 0 leaked records (never dumps unauthorized data or raw SQLite errors).

   * **5c. Credential Storage Audit:** Query `SELECT email, password FROM users LIMIT 2` directly on `./pb_data/data.db` → **Pass:** password stored as bcrypt hash (`$2a$`/`$2b$`), never plaintext. Redact full hash in report (keep prefix + length).

   * **5d. Rate Limiting Verification:** Enable PocketBase's built-in rate limiter via `PATCH /api/settings` (`rateLimits.enabled = true`, tight rule e.g. `maxRequests: 10, duration: 10` on `/api/collections/notes/records`), fire 30 rapid requests → **Pass:** initial requests succeed (`200`), subsequent burst returns `429 Too Many Requests`. Disable rate limiter afterward so cleanup stays clean.

#### Pillar C: Reliability & Recoverability (`scripts/test_reliability.py`)

6. **Exp 6 — Crash Integrity & Backup/Restore RTO:**

   * **6a. Unclean Crash (`SIGKILL`) & SQLite WAL Integrity:**

     * Start continuous async writes (10 workers). After 3s, send `SIGKILL` (`kill -9`) to the `pocketbase` process mid-write.

     * Restart `pocketbase`, wait for `/api/health` → `200`, and run `sqlite3 ./pb_data/data.db "PRAGMA integrity_check;"`.

     * **Pass:** Returns `ok`, server boots cleanly, count of committed rows is intact.

   * **6b. Backup & Restore RTO Measurement:**

     * Trigger native backup via superuser API `POST /api/backups` (`{"name": "nft_backup.zip"}`). Record backup `.zip` file size (MB) and backup duration (s).

     * Stop PocketBase, wipe `./pb_data/data.db*` (keeping the backup `.zip` in a temp path).

     * Start timer → extract backup into `./pb_data` → start PocketBase → poll `/api/health` until `200` → verify `notes` row count matches pre-backup count → stop timer.

     * **Record:** Exact measured **RTO (seconds)** and backup artifact size.

### Step 1.6 — Generate `results/REPORT_DATA.md` & Commit Locally

1. Stop the `pocketbase` background process cleanly and verify no stray `pocketbase` processes remain.

2. Save raw specs to `results/env_specs.json` and full test metrics to `results/metrics.json`.

3. Generate `results/REPORT_DATA.md` containing:

   * **Executive Summary & Scope Exclusions:** Briefly document why 4 traditional enterprise domains were intentionally excluded for a single-node OSS backend lab:

     1. *Horizontal Scalability / Redis Failover:* PocketBase is single-node embedded SQLite by design.

     2. *WCAG Accessibility & Cross-Browser Testing:* Headless backend API (Admin UI is an internal dev console).

     3. *Regulatory Compliance (GDPR/HIPAA/PCI-DSS) & Multi-Day Soak:* Out of scope for a synthetic academic lab.

     4. *Static Source Maintainability (SonarQube):* Testing runtime black-box NFRs of the released binary.

   * **Test Environment Table:** Host CPU, RAM, OS, PocketBase version, Python version, plus explicit **methodology caveat** (load generator and SUT share localhost CPU/network).

   * **Complete Results Tables** for Experiments 1–6 with exact measured numbers, pass/fail status, and 2–3 key architectural takeaways (e.g., strong read throughput vs. SQLite single-writer contention, B-Tree index speedup, WAL crash resilience).

4. Run `git status` to verify NO binaries (`bin/`), NO DB files (`pb_data/`), and NO `.venv/` are tracked.

5. Stage and commit everything locally:

   ```
   git add .
   git commit -m "Add bare-metal PocketBase NFT scripts and experiment results"
   
   ```

### Step 1.7 — HARD STOP (Hand Off to Human)

Print a brief 10-line summary of the key numbers (Read P95/RPS, Write breaking point, Index speedup, Security pass/fail, WAL integrity, RTO) and tell the user:

> **"Phase 1 complete and committed locally. Stopping here—please proceed to Phase 2 to create and push to your public GitHub repo."**

## Phase 2: Manual GitHub Setup (Human Only)

1. Go to **https://github.com/new** and create a new **Public** repository (e.g., `pocketbase-nft-lab`) with **no** README, `.gitignore`, or license.

2. Push your local commits from this folder:

   ```
   git branch -M main
   git remote add origin https://github.com/<YOUR_USERNAME>/<YOUR_REPO>.git
   git push -u origin main
   
   ```

3. Confirm `results/REPORT_DATA.md`, `results/metrics.json`, and `scripts/` are visible on GitHub.

## Phase 3: PDF Content Tree Outlining via Fable (Human Only)

1. Provide `results/REPORT_DATA.md` and `results/metrics.json` to **Fable** and ask it to generate a structured **content tree** (formatted like a directory tree, mapping every section, subsection, chart, table, and key analytical point) for a **9–12 page, information-dense** academic Non-Functional Testing report.

2. Save Fable's output as `PDF_OUTLINE.md` in the root of this repository.

3. Commit and push the outline to GitHub so Web Claude can read it directly:

   ```
   git add PDF_OUTLINE.md
   git commit -m "Add Fable PDF content tree outline"
   git push
   
   ```

## Phase 4: Web Claude PDF Report Generation (Human Only)

Connect your public GitHub repository to **Claude (Web)** and paste this prompt:

> Read `PDF_OUTLINE.md`, `results/REPORT_DATA.md`, `results/metrics.json`, and `scripts/` from this repository. Generate a clean, publication-ready, **information-dense 9–12 page academic PDF report** for a **Software Testing — Non-Functional Testing** assignment evaluating **PocketBase** (bare-metal single-node Go + SQLite backend).
>
> Follow the section hierarchy and content tree defined in `PDF_OUTLINE.md` strictly, grounding every claim, table, and chart directly in `results/metrics.json` and `scripts/`:
>
> 1. **System Under Test & Scope Rationale** (justifying why we focused on Performance, Security, and Reliability while excluding distributed scaling, WCAG/browser UI, compliance, and static code analysis).
>
> 2. **Experimental Setup & Threats to Validity** (exact hardware specs from `env_specs.json`, schema, 50k seeded rows, localhost co-location caveat).
>
> 3. **Quantitative Results with Clean Charts** generated directly from `results/metrics.json` (specifically: Write Contention Stress curve showing latency/RPS vs. concurrency, Traffic Spike timeline, and Unindexed vs. Indexed Latency/RPS comparison).
>
> 4. **Security & Reliability Evidence** (pass/fail table with HTTP codes, sanitized bcrypt evidence, `PRAGMA integrity_check` result, and measured RTO).
>
> 5. **Engineering Takeaways & Recommendations** grounded strictly in the measured data. Keep the layout dense, visually crisp, and academically rigorous across **9–12 pages**.