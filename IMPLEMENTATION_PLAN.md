# India AI Open — execution plan

Deadline: 27 Dec 2026, 23:59 IST. Submission is not authorized until actual end-to-end verification and candidate review.

1. Foundation: secure API, transactional ball event model, simulator, local + Postgres CI tests.
2. Realtime: ordered replay, reconnect, slow-client isolation, contract/load tests; initial UI scaffold.
3. Product: predictions/locking/scoring, leaderboard, chat/rate-limit/moderation, ground truth AI.
4. UX and deployment: mobile score centre, failure/loading states, accessible controls, verify free-host constraints, deployment secrets through dashboards only.
5. Bonus and hardening: only when mandatory features stable; summaries, offline PWA, notifications/voice as feasible; real 50-client load test; walkthrough.
6. Final buffer: independent live incognito/API/socket verification, docs, security audit, candidate code review and own submission declaration.

## Scoring gates

| Area | Points | Exit evidence |
|---|---:|---|
| Auth | 10 | signup/login; invalid JWT; fan/admin checks |
| Live feed | 12 | extras/overs/innings tests, persistence, seq |
| Realtime | 20 | remote 50 concurrent clients, latency measured, ordered missed events |
| Predictions | 15 | uniqueness, lock same transaction as delivery, scoring edge cases |
| Chat | 10 | realtime, 5 per 10 seconds, moderation 422 |
| AI | 18 | grounded evidence tests, actual provider, never blocks score |
| Engineering | 15 | CI, docs, history, accessibility, mobile UX |
| Bonus | +30 | verified live, not placeholder |

No claims of guaranteed points/rank or tests not run. Track remaining work in PROGRESS.md.
