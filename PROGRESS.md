# Session checkpoint

## 21 Dec 2026 — Phase 1

Completed:
- Public repository created in the candidate's GitHub account.
- Local FastAPI foundation: health, signup, login, list matches, balls replay, admin simulation.
- Durable sequential event writes, scoreboard, automated looping demo, real concurrency test.
- Environment template, production guard, README, architecture, CI and implementation plan.
- 10 local tests passed; 1 real PostgreSQL integration test skipped locally because TEST_POSTGRES_URL is not configured (CI service added). A separate live Uvicorn HTTP smoke test passed: health, three ordered simulated ball events, signup, and fan forbidden from admin simulation.

Next session:
- Read this file and ARCHITECTURE.md, check actual CI results, then implement M3.
- Confirm real Postgres integration and inspect storage growth.
- Ensure WebSocket handshake at `/ws?matchId=demo&since=seq`, replay before live, bounded queues and no gaps under concurrent connect/write.
- Add latency and reconnect tests. No frontend, AI provider, predictions, moderation, Redis or deployment yet.

Pending user-side actions: code review / walkthrough; configure hosting and provider accounts/secrets later. Keep secrets out of history. Candidate makes final submission declaration only after understanding the work.
