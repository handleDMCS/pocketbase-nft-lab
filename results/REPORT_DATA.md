# PocketBase non-functional test results

## Executive summary

The local run seeded 50,000 notes in 0.762 s and completed in 206.02 s. The read baseline recorded 388.16 ms P95 and 324.95 RPS. The crash integrity check returned `ok`. The verified restore took 2.377 s.

The initial backup request exceeded the 3-second socket read timeout. The backup and restore check was retried against the recovered database. The two attempts took 163.61 s of active runtime.

### Scope exclusions

- Horizontal scalability and Redis failover fall outside this single-node SQLite deployment.
- WCAG and cross-browser testing fall outside the headless API scope. The Admin UI serves developers.
- Regulatory compliance and multi-day soak testing fall outside the synthetic academic lab.
- Static source maintainability falls outside runtime black-box testing of the released binary.

## Test environment

| Item | Value |
| --- | --- |
| OS | Windows-10-10.0.19045-SP0 |
| CPU | Intel(R) Core(TM) i5-6300HQ CPU @ 2.30GHz (4 physical, 4 logical) |
| RAM | 7.92 GiB |
| PocketBase | pocketbase.exe version 0.40.6 |
| Python | 3.14.2 |
| Endpoint | http://127.0.0.1:8090 |
| Initial notes | 50,001 |

The load generator and PocketBase share the host CPU and loopback network.
RPS includes request completion after the scheduled load window. Latency includes reading the response body.
Percentiles use nearest rank. CPU and RSS snapshots were sampled every 0.5 s. CPU uses one logical core as 100%.

## Experiments 1–4 — Performance

| Workload | Workers | Requests | RPS | P50 ms | P95 ms | P99 ms | Error % | HTTP 5xx | Timeouts | Peak CPU % | Peak RSS MB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1. Read baseline | 50 | 6,549 | 324.95 | 117.38 | 388.16 | 694.56 | 0.00 | 0 | 0 | 319.50 | 199.99 |
| 2. Write step | 10 | 9,731 | 971.90 | 5.77 | 21.35 | 120.08 | 0.00 | 0 | 0 | 154.40 | 146.03 |
| 2. Write step | 50 | 9,777 | 966.14 | 27.82 | 201.30 | 305.37 | 0.00 | 0 | 0 | 154.20 | 147.35 |
| 2. Write step | 100 | 8,218 | 798.37 | 62.86 | 369.64 | 869.03 | 0.00 | 0 | 0 | 133.80 | 140.50 |
| 2. Write step | 150 | 9,189 | 878.68 | 89.58 | 430.43 | 1,320.31 | 0.00 | 0 | 0 | 195.30 | 145.80 |
| 2. Write step | 200 | 9,843 | 964.02 | 134.37 | 502.35 | 812.67 | 0.00 | 0 | 0 | 159.20 | 153.65 |
| 3. Mixed baseline | 10 | 1,392 | 138.37 | 66.48 | 163.88 | 257.27 | 0.00 | 0 | 0 | 307.70 | 168.10 |
| 3. Mixed spike | 150 | 2,051 | 131.50 | 902.35 | 3,001.27 | 3,007.81 | 6.00 | 0 | 123 | 276.50 | 480.30 |
| 3. Mixed recovery | 10 | 2,252 | 149.48 | 66.30 | 133.62 | 172.65 | 0.00 | 0 | 0 | 293.00 | 176.39 |
| 4. Unindexed search | 20 | 477 | 31.00 | 334.65 | 3,000.99 | 3,033.86 | 5.24 | 0 | 25 | 253.00 | 1,026.40 |
| 4. Indexed search | 20 | 26,613 | 1,773.92 | 9.83 | 20.94 | 43.66 | 0.00 | 0 | 0 | 219.80 | 287.83 |

- Read target (fail) required P95 below 100 ms and zero request errors.
- Write breaking point (measured) was 50. The threshold was the first request error or the first step where P95 doubled and rose by at least 10 ms.
- Spike recovery (pass) was 3.00 s. The PocketBase PID survived the workload. Recovery required three consecutive one-second windows at or below 196.65 ms P95.
- Search (fail) used 97,897 notes in both runs. Indexing yielded a 57.22× RPS multiplier and 99.30% P95 reduction. The unindexed run produced 25 timeouts. The reported latencies and RPS include failed requests.

## Experiment 5 — Security controls

| Check | Status | Evidence |
| --- | --- | --- |
| Access-rule review | pass | Update and delete require record ownership. List, view, and create allow authenticated users. The owner sample was verified. |
| Cross-user write probe (IDOR) | skipped | Access rules were reviewed in the configuration. |
| SQL injection probe | skipped | Experiment 4 measured ordinary exact-match filtering. |
| Credential storage | pass | `$2a$` prefix, 60 characters, `$2a$` prefix, 60 characters |
| Local rate limiting | pass | First response HTTP 200. 10 × HTTP 200, 20 × HTTP 429. Original rate settings restored. |

## Experiment 6 — Reliability and recoverability

| Check | Status | Evidence |
| --- | --- | --- |
| Forced stop and WAL recovery | pass | TerminateProcess, journal mode `wal`, integrity `ok`. 1,791/1,791 acknowledged notes retained. Row count 97,897 → 99,690. Health recovered in 1.117 s. |
| Native backup and restore | pass | 7,814,396 bytes (7.814 MB), backup 2.957 s. RTO 2.377 s, 99,690/99,690 notes restored. |

## Architectural takeaways

- The 50-worker read baseline sustained 324.95 RPS. The highest-concurrency write step delivered 964.02 RPS at 502.35 ms P95 under SQLite's single-writer contention.
- In the mixed workload, P95 went from 163.88 ms at 10 workers to 3001.27 ms at 150 workers. The exact-match search moved from 3000.99 ms to 20.94 ms P95 after adding the B-tree index.
- The WAL integrity check returned `ok` after the forced stop. The native archive restored the recorded note count within the measured RTO.
