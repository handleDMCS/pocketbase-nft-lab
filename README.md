# PocketBase Non-Functional Testing Lab

Black-box non-functional tests of the released **PocketBase 0.40.6** binary (single-node Go + embedded SQLite), run bare-metal on one Windows 10 laptop with a Python `aiohttp` + `psutil` harness. Six experiments cover performance, security and reliability. One full run takes 206 s.

This README holds two things:

1. the [repo outline](#repo-outline), and
2. the [content tree](#pdf-report-content-tree) for the 9–12 page academic PDF report that Phase 4 of `ORCHESTRATION.md` generates from this repo. It takes the place of the `PDF_OUTLINE.md` file named in the runbook.

## Headline results

| # | Experiment | Result | Verdict |
| --- | --- | --- | --- |
| 1 | Read baseline, 50 workers, 20 s | 324.95 RPS, P95 388.16 ms, 0 errors | **Fail** (target P95 < 100 ms) |
| 2 | Write steps, 10 → 200 workers | 798–972 RPS at every step, 0 errors, P95 21 → 502 ms | Latency knee at 50 workers |
| 3 | Mixed 80/20 spike, 10 → 150 → 10 workers | Spike P95 3,001 ms with 123 client timeouts, process survived, recovered in 3 s | **Pass** |
| 4 | Exact-match search on 97,897 rows, before and after index | 31.00 → 1,773.92 RPS (57.22×), P95 3,000.99 → 20.94 ms | Flagged **fail**: the unindexed run had 25 timeouts |
| 5 | Security controls | bcrypt storage and rate limiting pass, access rules pass by configuration review | IDOR and SQL-injection probes **not executed** |
| 6 | Forced stop and backup/restore | `integrity_check` = `ok`, 1,791/1,791 acknowledged writes kept, RTO 2.377 s | **Pass** |

Full numbers are in `results/REPORT_DATA.md`. Per-second series are in `results/metrics.json`.

## Repo outline

```
.
├── README.md                 # This file: repo outline + PDF report content tree
├── ORCHESTRATION.md          # Four-phase runbook (agent run → GitHub → outline → PDF)
├── requirements.txt          # aiohttp, psutil
├── .gitignore                # bin/, pb_data/, .venv/, __pycache__/, *.pyc, *.zip, *.db*
│
├── scripts/                  # Test harness, 849 lines of Python
│   ├── run_all.py            # Entry point. Starts and stops PocketBase, captures host specs,
│   │                         #   runs experiments 1–6 in order, writes everything in results/
│   ├── bootstrap.py          # Shared constants and API helper. Creates the `notes` collection
│   │                         #   and two users, then seeds 50,000 rows straight into SQLite
│   ├── test_perf.py          # Exp 1–4. Closed-loop load generator, percentile, breaking-point
│   │                         #   and recovery-time rules
│   ├── test_security.py      # Exp 5. Access-rule review, bcrypt audit, rate-limit burst
│   └── test_reliability.py   # Exp 6. Forced stop with WAL check, native backup and timed restore
│
├── results/                  # Committed output of the single run on 2026-11-29
│   ├── env_specs.json        # OS, CPU, RAM, PocketBase, Python, aiohttp, psutil, SQLite versions
│   ├── metrics.json          # Every measurement: totals, 1 s latency windows, 0.5 s CPU/RSS samples
│   └── REPORT_DATA.md        # Markdown summary and tables generated from metrics.json
│
│   ── local only, git-ignored ──
├── bin/                      # pocketbase(.exe) binary, pocketbase.log, restore scratch space
├── pb_data/                  # SQLite databases and backups of the run
└── .venv/                    # Python virtual environment
```

Shape of `results/metrics.json`, which every chart in the report reads from:

```
metrics.json
├── started_utc, elapsed_s, shutdown, owned_pids, all_owned_processes_stopped
├── seed                      { inserted_rows, duration_s, api_total_items, status }
├── performance
│   ├── read                  <load result>  + status
│   ├── write
│   │   ├── steps[5]          <load result> for 10, 50, 100, 150, 200 workers
│   │   └── breaking_point    { workers, reason }, status
│   ├── spike
│   │   ├── phases            { baseline, spike, recovery } each a <load result>
│   │   └── recovery_threshold_ms, recovery_s, process_alive, status
│   └── index
│       ├── unindexed, indexed    each a <load result>
│       └── row_count, p95_reduction_pct, rps_multiplier, status
├── security                  { access_rules, idor, sql_injection, bcrypt, rate_limit }
├── reliability               { crash, backup_restore }
└── backup_retry              { initial_failure, resumed_utc, first_attempt_s, resume_attempt_s }

<load result>
├── workers, scheduled_s, duration_s, requests, rps, error_pct
├── p50_ms, p95_ms, p99_ms, http_5xx, timeouts, connection_errors, statuses{}
├── peak_cpu_pct, peak_rss_mb, pid, process_alive
├── intervals[]               one per 1 s window: start_s, requests, rps, p50/p95/p99_ms, error_pct, timeouts
└── process_samples[]         one per 0.5 s: elapsed_s, cpu_pct, rss_mb
```

### Run it again

Needs Python 3.11 or newer and a free port 8090. Download the PocketBase release for your OS first and place the binary at `bin/pocketbase.exe` (Windows) or `bin/pocketbase`.

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt      # Linux/macOS: .venv/bin/pip
.venv\Scripts\python scripts\run_all.py            # Linux/macOS: .venv/bin/python scripts/run_all.py
```

`run_all.py` creates the superuser itself, and overwrites the three files in `results/`. If `pb_data/` already has content, the run uses a fresh `pb_data/run-*` subfolder.

---

## PDF report content tree

Target: an information-dense academic report of **11 pages** (allowed range 9–12) for a *Software Testing — Non-Functional Testing* assignment.

### How to read the tree

| Mark | Meaning |
| --- | --- |
| `[T#]` | Table. Columns are listed after the colon. |
| `[F#]` | Figure, drawn from `results/metrics.json`. The series and axes are listed. |
| `▸` | Key analytical point the text must make. |
| `⚠` | Caveat the text must state next to the result it qualifies. |
| `(D)` | Derived number: computed from `metrics.json` values, not stored there. Recompute before printing. |
| `(H)` | Hypothesis: a plausible explanation the run did not test. Word it as a hypothesis. |
| `src:` | Where the content comes from. |

### Rules for the report generator

1. Every number comes from `results/metrics.json` or `results/env_specs.json`. Round to two decimals, as `results/REPORT_DATA.md` does.
2. Experiment 5 ran three checks. The IDOR write probe and the SQL-injection probe have status `skipped`. Report them as **not executed**. Never report them as passed.
3. Request timeouts are client-side: `sock_read=3 s`. Any P95 or P99 near 3,000 ms is capped by that timeout, so the true tail is longer and unknown.
4. The run happened once. There are no repetitions and no confidence intervals. Avoid language that implies statistical significance.
5. The load generator and PocketBase shared four cores. Treat absolute throughput as a lower bound on what the server alone could do.
6. Charts with two quantities of different units use stacked panels with a shared x-axis, not a dual y-axis. Latency axes are logarithmic wherever the range spans more than 20×.

### Page budget

| § | Section | Pages | Tables | Figures |
| --- | --- | ---: | --- | --- |
| 0 | Title block, abstract, scorecard | 0.5 | T1 | |
| 1 | System under test and scope rationale | 1.0 | T2 | |
| 2 | Experimental setup and threats to validity | 2.0 | T3–T7 | |
| 3 | Performance results | 4.25 | T8–T11 | F1–F6 |
| 4 | Security and reliability evidence | 2.0 | T12–T13 | F7 |
| 5 | Engineering takeaways and recommendations | 0.75 | T14 | |
| — | References and appendix | 0.5 | TA1–TA2 | |
| | **Total** | **11.0** | 16 | 7 |

### Tree

```
REPORT  "Non-Functional Testing of PocketBase 0.40.6: Performance, Security and
│        Reliability of a Single-Node SQLite Backend"                      11 pages
│
├── 0  FRONT MATTER                                                        0.5 p
│   ├── Title block: title, course, author, date of run (2026-11-29), repo link
│   ├── Abstract, 120–150 words
│   │   ├── ▸ What was tested: released binary, black-box, 6 experiments, 206.02 s wall clock
│   │   ├── ▸ Three results to carry: writes hold 798–972 RPS from 10 to 200 workers with
│   │   │     0 errors; one index gives 57.22× RPS; forced stop loses 0 acknowledged writes
│   │   └── ▸ Two negatives to carry: read P95 target missed (388.16 ms vs 100 ms);
│   │         2 of the 4 planned security probes were not executed
│   └── [T1] Scorecard: Experiment | Quality attribute | Headline metric | Target | Verdict
│             6 rows, one per experiment     src: the status field of each metrics.json block
│
├── 1  SYSTEM UNDER TEST & SCOPE RATIONALE                                 1.0 p
│   ├── 1.1 PocketBase architecture in brief
│   │   ├── Single Go executable, embedded SQLite in WAL mode, REST API, rule-based access control
│   │   ├── ▸ One process holds data, auth and API. Every NFR therefore reduces to the limits
│   │   │     of one process and one database file
│   │   └── ▸ SQLite allows many readers but one writer. This sets up Experiments 2 and 3
│   ├── 1.2 Quality attributes in scope
│   │   ├── Mapping to ISO/IEC 25010: Performance efficiency, Security, Reliability
│   │   └── ▸ Chosen because each has a failure mode specific to embedded SQLite: writer lock,
│   │         full table scan, crash during a WAL write
│   ├── 1.3 Attributes excluded, with reason
│   │   └── [T2] Scope matrix: Attribute | In or out | Reason | What would be needed to test it
│   │       ├── Out: horizontal scaling and failover: single-node by design
│   │       ├── Out: WCAG and cross-browser: headless API, Admin UI is a developer console
│   │       ├── Out: regulatory compliance and multi-day soak: synthetic academic lab
│   │       └── Out: static maintainability analysis: the test object is the released binary
│   │             src: REPORT_DATA.md "Scope exclusions"
│   └── 1.4 Research questions
│       ├── RQ1  How does latency grow with concurrent readers and writers?
│       ├── RQ2  Does the server survive and recover from a 15× traffic spike?
│       ├── RQ3  What does one B-tree index buy at about 100k rows?
│       ├── RQ4  Do the built-in security controls behave as configured?
│       └── RQ5  Does data survive a forced stop, and how long does a restore take?
│
├── 2  EXPERIMENTAL SETUP & THREATS TO VALIDITY                            2.0 p
│   ├── 2.1 Test environment
│   │   ├── [T3] Environment: Item | Value
│   │   │         OS Windows 10 10.0.19045 · CPU i5-6300HQ 2.30 GHz, 4 cores / 4 threads ·
│   │   │         RAM 7.92 GiB · PocketBase 0.40.6 · Python 3.14.2 · aiohttp 3.14.5 ·
│   │   │         psutil 7.2.2 · endpoint 127.0.0.1:8090        src: results/env_specs.json
│   │   └── ▸ CPU scale: 100% = one core, so the ceiling is 400% and it is shared with the
│   │         load generator
│   ├── 2.2 Data model and seeding
│   │   ├── Collection `notes`: title, body, owner → users, created, updated
│   │   ├── Rules: list/view/create need any authenticated user; update/delete need owner
│   │   ├── Seed: 50,000 rows in one SQLite transaction in 0.762 s, plus 1 API-created note
│   │   │         for user B                                    src: seed, scripts/bootstrap.py
│   │   └── ⚠ The table grows during the run: 50,001 rows at Exp 1, 97,897 at Exp 4,
│   │         99,690 at Exp 6. Growth = 46,758 writes in Exp 2 + 1,138 in Exp 3 (D)
│   ├── 2.3 Workload design
│   │   ├── [T4] Workload matrix: Exp | Request | Workers | Duration | Rows at start | Pass rule
│   │   │         1 read list page 1 × 20 | 50 | 20 s | 50,001 | P95 < 100 ms and 0 errors
│   │   │         2 create note | 10, 50, 100, 150, 200 | 10 s each | — | knee rule, see 2.4
│   │   │         3 mixed, every 5th request a write | 10 → 150 → 10 | 10, 15, 15 s | — |
│   │   │           process alive and recovery found
│   │   │         4 filter title = 'note_42000' | 20 | 15 s twice | 97,897 | 0 errors in both runs
│   │   └── ▸ Closed-loop generator: each worker sends its next request only after the
│   │         previous one returns. Offered load falls when the server slows, so the tests
│   │         understate queueing compared with open-loop traffic
│   ├── 2.4 Measurement definitions
│   │   └── [T5] Definitions: Metric | Definition | Source in code
│   │       ├── Latency: request start to full body read, failed requests included
│   │       ├── Percentiles: nearest rank over all requests of a load
│   │       ├── RPS: all completed requests ÷ actual elapsed time, errors included
│   │       ├── Error %: share of non-2xx outcomes, timeouts counted as errors
│   │       ├── Timeout: total 4 s, connect 1 s, socket read 3 s
│   │       ├── CPU and RSS: psutil sample of the PocketBase PID every 0.5 s, RSS in decimal MB
│   │       ├── Breaking point: first step with any error, or P95 ≥ 2× previous step and
│   │       │     at least 10 ms higher
│   │       └── Recovery time: end of the first run of 3 consecutive full 1 s windows with
│   │             P95 ≤ 1.2 × baseline P95                      src: scripts/test_perf.py
│   ├── 2.5 Deviations from the planned protocol
│   │   └── [T6] Deviations: Planned | Actual | Effect on conclusions
│   │       ├── SIGKILL → Windows TerminateProcess: equivalent uncatchable kill
│   │       ├── Exp 4 on 50k rows → 97,897 rows: index effect measured on a larger table
│   │       ├── IDOR PATCH/DELETE probe → access-rule configuration review plus owner check:
│   │       │     enforcement not demonstrated
│   │       ├── SQL-injection probe → not executed: no evidence either way
│   │       └── Backup → first request exceeded the 3 s read timeout; the backup and restore
│   │             check was re-run with a longer timeout. 163.61 s active runtime inside
│   │             206.02 s wall clock                           src: backup_retry
│   └── 2.6 Threats to validity
│       └── [T7] Threats: Type | Threat | Direction of bias | Mitigation or residual risk
│           ├── Internal: generator and server share 4 cores → server throughput understated
│           ├── Internal: loopback only, no network latency or TLS → latency understated
│           ├── Internal: fixed experiment order, table and caches change between experiments
│           ├── Internal: Exp 4 run B follows run A on a warm cache → speedup overstated
│           ├── Conclusion: one run, 10–20 s windows, no repetitions → no variance estimate
│           ├── Conclusion: 3 s timeout caps the tail → P95 and P99 understated under overload
│           ├── Construct: closed loop is not open-loop production traffic
│           ├── Construct: Exp 5 covers 3 controls, two by observation and one by configuration
│           ├── External: one laptop CPU, Windows, default settings → numbers do not transfer
│           └── Reproducibility: the backup retry was a manual resume, no committed script
│                 writes `backup_retry`
│
├── 3  PERFORMANCE RESULTS                                                 4.25 p
│   ├── 3.1 Exp 1: baseline read load                                      0.75 p
│   │   ├── [T8] Read baseline: Requests 6,549 | RPS 324.95 | P50 117.38 | P95 388.16 |
│   │   │         P99 694.56 | Errors 0 | Peak CPU 319.5% | Peak RSS 199.99 MB | Verdict fail
│   │   │         src: performance.read
│   │   ├── [F1] Read timeline, half width, two stacked panels over 0–20 s
│   │   │         top: RPS per second · bottom: P50 and P95 per second with a 100 ms target line
│   │   │         src: performance.read.intervals
│   │   ├── ▸ Verdict is fail and robust: the best 1 s window still has P95 = 222 ms (D)
│   │   ├── ▸ Throughput is unstable: 160–444 RPS per second. Seconds 2–6 dip to 160–288 RPS
│   │   │     with P95 up to 1,065 ms, then seconds 9–15 hold 392–444 RPS
│   │   ├── ▸ CPU peaks at 319.5% of 400%: the read path is CPU-bound on this host
│   │   ├── ▸ Reads are slower than writes here (324.95 vs 972 RPS). Counter-intuitive for
│   │   │     SQLite, so the text must address it
│   │   ├── (H) Each list request also computes `totalItems`, a count over the whole table.
│   │   │     Supported indirectly: 10-worker mixed load on 97k rows reaches only 138 RPS
│   │   └── ⚠ `skipTotal=1` was not tested on this workload. Name it as the first follow-up
│   │
│   ├── 3.2 Exp 2: write contention stress                                 1.25 p
│   │   ├── [T9] Write steps: Workers | Requests | RPS | P50 | P95 | P99 | Errors |
│   │   │         Peak CPU % | Peak RSS MB | workers ÷ RPS in ms (D)
│   │   │          10 | 9,731 | 971.90 |   5.77 |  21.35 |   120.08 | 0 | 154.4 | 146.03 |  10.3
│   │   │          50 | 9,777 | 966.14 |  27.82 | 201.30 |   305.37 | 0 | 154.2 | 147.35 |  51.8
│   │   │         100 | 8,218 | 798.37 |  62.86 | 369.64 |   869.03 | 0 | 133.8 | 140.50 | 125.3
│   │   │         150 | 9,189 | 878.68 |  89.58 | 430.43 | 1,320.31 | 0 | 195.3 | 145.80 | 170.7
│   │   │         200 | 9,843 | 964.02 | 134.37 | 502.35 |   812.67 | 0 | 159.2 | 153.65 | 207.5
│   │   │         src: performance.write.steps
│   │   ├── [F2] Write contention curve, full width, two stacked panels, x = workers
│   │   │         top: P50, P95, P99 on a log axis, breaking point marked at 50
│   │   │         bottom: RPS as bars with the 798–972 band shaded
│   │   │         REQUIRED by the Phase 4 prompt
│   │   ├── [F3] Stall close-up, half width, small multiples for the 100- and 150-worker steps
│   │   │         per-second RPS with CPU % samples overlaid on a second panel
│   │   │         src: steps[2] and steps[3], intervals and process_samples
│   │   ├── ▸ Throughput is flat: 20× more workers changes RPS by −0.8% (971.90 → 964.02).
│   │   │     The single writer is saturated from the first step
│   │   ├── ▸ Latency therefore grows with queue length: P50 5.77 → 134.37 ms, 23.3× (D).
│   │   │     workers ÷ RPS predicts the mean wait at every step, as a closed loop must
│   │   ├── ▸ "Breaking point 50" is a latency knee (P95 × 9.4), not a failure:
│   │   │     0 errors, 0 HTTP 5xx, 0 timeouts across 46,758 writes
│   │   ├── ▸ CPU peaks at 1.3–2 cores and RSS stays within 128–154 MB at every step. Writes are
│   │   │     bounded by serialization, not by CPU or memory
│   │   ├── ▸ Tail outliers come from short stalls: at 100 workers seconds 4–6 fall to
│   │   │     256–325 RPS while CPU drops to 6–21%; at 150 workers second 9 falls to 261 RPS
│   │   │     with P50 1,146 ms and CPU near 0%. This explains the 1,320 ms P99 at 150
│   │   ├── (H) Server idle during a stall points to waiting on disk, for example a WAL
│   │   │     checkpoint or fsync, and not to lock contention in Go
│   │   └── ⚠ Non-monotonic RPS (798 at 100 workers) is within single-run noise
│   │
│   ├── 3.3 Exp 3: traffic spike and recovery                              1.0 p
│   │   ├── [T10] Spike phases: Phase | Workers | Requests | RPS | P50 | P95 | P99 | Error % |
│   │   │          Timeouts | Peak CPU % | Peak RSS MB
│   │   │          baseline |  10 | 1,392 | 138.37 |  66.48 |   163.88 |   257.27 | 0.00 |   0 | 307.7 | 168.10
│   │   │          spike    | 150 | 2,051 | 131.50 | 902.35 | 3,001.27 | 3,007.81 | 6.00 | 123 | 276.5 | 480.30
│   │   │          recovery |  10 | 2,252 | 149.48 |  66.30 |   133.62 |   172.65 | 0.00 |   0 | 293.0 | 176.39
│   │   │          src: performance.spike.phases
│   │   ├── [F4] Spike timeline, full width, three stacked panels over 0–40 s, phases shaded
│   │   │         top: P95 per second on a log axis with the 196.65 ms recovery threshold
│   │   │         middle: RPS per second, timeouts per second as bars
│   │   │         bottom: RSS MB from the 0.5 s samples
│   │   │         REQUIRED by the Phase 4 prompt
│   │   ├── ▸ 15× more workers gives no extra throughput: 131.50 vs 138.37 RPS. The server is
│   │   │     already near CPU saturation at 10 workers (peak 307.7%)
│   │   ├── ▸ The overload shows up as waiting: P50 rises 13.6× (D) to 902 ms and 123 requests
│   │   │     (6.00%) hit the 3 s client timeout
│   │   ├── ▸ Degradation is graceful: 0 HTTP 5xx, 0 connection errors, process alive
│   │   ├── ▸ Timeouts start in second 3 of the spike. P95 sits at the 3,000 ms cap from
│   │   │     second 7 to second 14
│   │   ├── ▸ Memory follows load: RSS jumps 316 → 478 MB within the first second, plateaus
│   │   │     near 480 MB, and returns to about 170 MB in recovery. No leak signature
│   │   ├── ▸ Recovery is immediate at this resolution: the first recovery window already has
│   │   │     P95 = 132 ms. The reported 3 s is the smallest value the rule can return
│   │   └── ⚠ Spike P95 and P99 are capped by the timeout. Report them as "≥ 3 s"
│   │
│   ├── 3.4 Exp 4: volume and indexing impact                              1.0 p
│   │   ├── [T11] Index A/B: Run | Requests | RPS | P50 | P95 | P99 | Error % | Timeouts |
│   │   │          Peak CPU % | Peak RSS MB
│   │   │          A unindexed |    477 |    31.00 | 334.65 | 3,000.99 | 3,033.86 | 5.24 | 25 | 253.0 | 1,026.40
│   │   │          B indexed   | 26,613 | 1,773.92 |   9.83 |    20.94 |    43.66 | 0.00 |  0 | 219.8 |   287.83
│   │   │          Change      |        |   57.22× |  34.0× (D) | −99.30% |
│   │   │          src: performance.index
│   │   ├── [F5] Unindexed vs indexed, full width, two panels side by side
│   │   │         left: P50, P95, P99 grouped bars on a log axis · right: RPS bars
│   │   │         REQUIRED by the Phase 4 prompt
│   │   ├── [F6] Cold start and memory, half width, two stacked panels over 0–15 s
│   │   │         top: RPS per second for run A and run B · bottom: RSS MB for both runs
│   │   ├── ▸ One `CREATE INDEX idx_notes_title ON notes (title)` moves the lookup from a
│   │   │     full scan of 97,897 rows to a B-tree seek: 57.22× RPS, P95 down 99.30%
│   │   ├── ▸ Run A never settles into a healthy state: nothing completes in the first 3 s,
│   │   │     the first 20 completions are all timeouts, and steady state (seconds 9–14) is
│   │   │     46–78 RPS
│   │   ├── ▸ Memory cost of scanning: RSS climbs 408 → 1,026 MB in run A, against
│   │   │     260 → 288 MB in run B. On an 8 GB host this is the scarcest resource measured
│   │   ├── ▸ The harness labels the experiment "fail" because run A had errors. The index
│   │   │     itself worked. State both
│   │   ├── ⚠ Run A's P95 is capped at 3 s, so −99.30% is a lower bound on the improvement
│   │   └── ⚠ Run B started on a cache warmed by run A, and index build time was not measured
│   │
│   └── 3.5 Cross-experiment synthesis                                     0.25 p
│       ├── ▸ Ranking by throughput on this host: indexed lookup 1,774 > write 798–972 >
│       │     list read 325 > mixed 131–149 > unindexed lookup 31 RPS
│       ├── ▸ Bottleneck differs by workload: reads CPU, writes the single writer,
│       │     unindexed search memory and scan time
│       └── ▸ No workload produced an HTTP 5xx or a crash. Every failure was a client timeout
│
├── 4  SECURITY & RELIABILITY EVIDENCE                                     2.0 p
│   ├── 4.1 Exp 5: security controls                                       1.0 p
│   │   ├── [T12] Security checks: Check | Method | Observed | HTTP codes | Status
│   │   │   ├── Access-rule review | read collection config, read user B's sample as user B |
│   │   │   │     5 rules match the intended policy, owner verified | 200 | pass
│   │   │   ├── IDOR write probe | PATCH and DELETE on user B's note as user A | — | — |
│   │   │   │     NOT EXECUTED
│   │   │   ├── SQL-injection probe | crafted filter strings | — | — | NOT EXECUTED
│   │   │   ├── Credential storage | direct SQLite read of users.password |
│   │   │   │     both users: prefix `$2a$`, length 60 | — | pass
│   │   │   └── Rate limiting | 10 requests per 10 s on the records path, burst of 30 |
│   │   │         first response 200, then 10 × 200 and 20 × 429 in total | 200, 429 | pass
│   │   │         src: security, scripts/test_security.py
│   │   ├── ▸ Sanitized bcrypt evidence: print prefix and length only, never the hash
│   │   ├── ▸ Rate limiter is exact: 10 allowed and 20 rejected of 30, and the original
│   │   │     settings were restored afterwards
│   │   ├── ▸ The limiter was switched on only for this check. No 429 appears in any §3 load,
│   │   │     so the performance runs were not rate limited
│   │   ├── ▸ Access control result is configuration evidence. It shows the rules are set as
│   │   │     intended and does not show the server enforces them against a hostile request
│   │   ├── ⚠ Coverage: 2 of the 4 planned checks ran as designed, 1 was replaced by a weaker
│   │   │     review, 1 did not run. No claim about injection resistance can be made
│   │   └── ⚠ bcrypt cost factor was not recorded
│   │
│   └── 4.2 Exp 6: crash integrity and recoverability                      1.0 p
│       ├── [T13] Reliability evidence: Check | Measure | Value | Status
│       │   ├── Forced stop | method | TerminateProcess during 10-worker writes, after 3 s
│       │   ├── Forced stop | PRAGMA integrity_check | ok
│       │   ├── Forced stop | journal mode | wal
│       │   ├── Forced stop | acknowledged writes kept | 1,791 of 1,791
│       │   ├── Forced stop | row count before → after | 97,897 → 99,690
│       │   ├── Forced stop | restart to healthy | 1.117 s                    | pass
│       │   ├── Backup | archive size | 7,814,396 bytes (7.814 MB)
│       │   ├── Backup | duration | 2.957 s
│       │   ├── Restore | RTO | 2.377 s
│       │   └── Restore | rows restored | 99,690 of 99,690                    | pass
│       │         src: reliability, scripts/test_reliability.py
│       ├── [F7] Recovery timeline, half width, horizontal bars on one time axis
│       │         restart after kill 1.117 s · backup 2.957 s · restore RTO 2.377 s
│       ├── ▸ Durability held: every write the client saw confirmed was on disk after the kill
│       ├── ▸ The table grew by 1,793 rows but only 1,791 were acknowledged (D). Two writes
│       │     committed while their responses were lost. Clients that retry on error would
│       │     create duplicates, so writes need idempotency keys
│       ├── ▸ RTO scope: unzip + process start + health check + row-count verification.
│       │     It excludes failure detection and the decision to restore
│       ├── ▸ RPO was not measured. It equals the backup interval, since restore returns the
│       │     database to the moment of the backup
│       ├── ⚠ The backup took 2.957 s on an idle server, just under the 3 s read timeout that
│       │     the first attempt exceeded. Backup clients need a timeout sized to data volume
│       └── ⚠ One kill at one moment. It does not cover power loss, disk-full or a torn page
│
├── 5  ENGINEERING TAKEAWAYS & RECOMMENDATIONS                             0.75 p
│   ├── 5.1 Answers to RQ1–RQ5, one sentence each, each citing its table or figure
│   ├── 5.2 [T14] Recommendations: Finding | Evidence | Recommendation | Priority
│   │   ├── Unindexed filter is the worst case measured | T11, F5 |
│   │   │     index every field used in an exact-match filter | High
│   │   ├── Scans drive RSS past 1 GB | F6 | size memory for the worst query, not the average |
│   │   │     High
│   │   ├── List reads miss the 100 ms target | T8, F1 |
│   │   │     test `skipTotal`, smaller pages and cursor-style paging | High
│   │   ├── Writes queue behind one writer | T9, F2 |
│   │   │     cap client concurrency near 50 or batch writes; expect about 800–970 writes/s
│   │   │     on this class of hardware | Medium
│   │   ├── Overload turns into multi-second waits | T10, F4 |
│   │   │     enable the built-in rate limiter and set client timeouts with backoff | Medium
│   │   ├── Kill can commit a write without acknowledging it | T13 |
│   │   │     make create requests idempotent | Medium
│   │   └── Backup time is close to the default client timeout | T13 |
│   │         schedule backups off-peak with a long timeout, rehearse the restore | Low
│   ├── 5.3 Limits of these conclusions: three sentences that point back to T7
│   └── 5.4 Future work
│       ├── Execute the IDOR and SQL-injection probes
│       ├── Repeat each experiment 5 times and report median and spread
│       ├── Move the load generator to a second machine and add an open-loop mode
│       ├── Repeat Exp 1 with `skipTotal=1` and Exp 4 with the run order reversed
│       └── Raise the client timeout to measure the true overload tail
│
└── BACK MATTER                                                            0.5 p
    ├── References, 5–7 entries
    │     PocketBase documentation · SQLite WAL and query-planner documentation ·
    │     ISO/IEC 25010 · OWASP API Security Top 10 · a load-testing methodology source on
    │     closed-loop versus open-loop workloads
    └── Appendix A
        ├── [TA1] Full performance table: all 11 load rows × 12 columns
        │          src: REPORT_DATA.md "Experiments 1–4"
        ├── [TA2] Artifact map: Experiment | Script and function | metrics.json key
        └── Reproduction steps: the three commands from "Run it again" above
```

### Figure checklist

| Figure | Data path in `metrics.json` | Width | Required by Phase 4 |
| --- | --- | --- | --- |
| F1 Read timeline | `performance.read.intervals` | half | no |
| F2 Write contention curve | `performance.write.steps[*]` | full | **yes** |
| F3 Write stall close-up | `performance.write.steps[2..3].intervals`, `.process_samples` | half | no |
| F4 Spike timeline | `performance.spike.phases.*.intervals`, `.process_samples` | full | **yes** |
| F5 Unindexed vs indexed | `performance.index.unindexed`, `.indexed` | full | **yes** |
| F6 Cold start and memory | `performance.index.*.intervals`, `.process_samples` | half | no |
| F7 Recovery timeline | `reliability.crash.restart_health_s`, `reliability.backup_restore` | half | no |

If the report runs past 12 pages, drop F3, then F7, then F1, and move T5 into the appendix.

Every `intervals` list ends with a partial window shorter than 1 s (its `duration_s` is below 1). Leave that last point out of the per-second charts, because its RPS is not comparable.
