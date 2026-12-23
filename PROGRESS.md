# Session checkpoint

## 21 Dec 2026 — Phase 1

Completed:
- Public repository created in the candidate's GitHub account.
- Local FastAPI foundation: health, signup, login, list matches, balls replay, admin simulation.
- Durable sequential event writes, scoreboard, automated looping demo, real concurrency test.
- Environment template, production guard, README, architecture, CI and implementation plan.
- 10 local tests passed; 1 real PostgreSQL integration test skipped locally because TEST_POSTGRES_URL is not configured (CI service added). A separate live Uvicorn HTTP smoke test passed: health, three ordered simulated ball events, signup, and fan forbidden from admin simulation.

## Phase 2

Phase 1 GitHub Actions run 50833337589 succeeded. Added /ws, ordered replay, bounded queues, disconnect cleanup and tests. One Uvicorn worker only. Local regression suite passed 14 tests with one PostgreSQL-only skip.

Local Uvicorn / SQLite, 150 ms simulator sleep, compression off. Live latency measures server event timestamp to client receipt on the same machine. Reconnect measures opening through catch-up to the shared wave boundary, including waiting for peers. Each client reconnects twice after missing at least three events. Half abort the first connection. A separate late reader starts at seq 0 with 260 preloaded events.

| Clients | Live samples | Live p95 / max ms | Reconnects | Catch-up p95 / max ms |
|---|---:|---:|---:|---:|
| 64 | 1920 | 11.24 / 15.23 | 128 | 183.59 / 184.76 |
| 100 | 3000 | 11.13 / 43.74 | 200 | 267.14 / 271.05 |
| 100 | 3000 | 8.32 / 9.67 | 200 | 194.21 / 197.92 |

All 10,824 cohort events matched REST history in order. No missing or duplicate seq. These are short local runs. Public latency, production storage growth, Redis and deployment remain unverified.

## Phase 3

Verified Phase 2 CI. Added prediction windows, unique fan choices, automatic settlement and replayable leaderboard snapshots. Local SQLite test accepted one of 64 simultaneous competing choices, rejected 256 late writes and checked 64 live subscribers across four overs. CI runs the same contention harness with PostgreSQL. See Actions for results.

Next work includes chat, moderation, commentary, grounded answers, frontend, deployment and public latency testing. Candidate walkthrough still pending.

## Phase 4

Verified Phase 3 CI. Implemented persistent chat, account-wide rolling limit, Groq adapter and bounded failure handling. Local load test delivered 65 messages to 64 sockets in order. CI includes the same harness on PostgreSQL. Provider replies are simulated in automated tests. The optional live moderation smoke test still needs a server-side key. Chat UI, public network behavior and multi-instance operation remain unverified.

## Phase 5

Verified Phase 4 CI. Added asynchronous commentary and persistent upgrades, three highlights per completed innings, grounded Q&A, controlled failure tests and a 64-socket inference stall test. Run tests.live_insights and tests.live_moderation with a private backend key before claiming live provider success. Next frontend work must handle chat, ball and insight message types independently and label fallback sources accurately. Keep the public endpoint and free-tier deployment checks pending.

## Phase 6

Added a same-origin HTML/CSS/JavaScript frontend with a canvas stadium, match scoreboard, commentary and summary updates, batting card, predictions, standings, chat, authentication, admin simulation and grounded questions. Automated browser checks run against controlled fixtures. See the latest Actions run for browser screenshots and results. Next verify Groq, storage sizing and a public deployment, then repeat real network checks and rehearse the walkthrough.

## Phase 7 preparation

AI-assisted deployment setup includes a free Render blueprint, PostgreSQL pool, server clock and bounded public probe. CI fixtures do not verify the deployed endpoint, Supabase or Groq. External provisioning, credentials, real model checks, storage sizing and public testing remain separate release gates.
