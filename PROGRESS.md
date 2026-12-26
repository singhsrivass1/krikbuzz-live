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


## 23–24 Dec 2026 — public preview and deployment preparation

[Public preview run](https://github.com/singhsrivass1/krikbuzz-live/actions/runs/51247075324) recorded 64 clients, 1,280 live samples and 64 reconnects matching REST. Median 143.37 ms, p95 493.22 ms, maximum 604.43 ms, clock uncertainty 119.41 ms. Maximum catch-up 2804.91 ms. The preview explicitly reported fallback Q&A. These measurements predate the database change.

ChatGPT assisted with recovery, review of deployment logs, dedicated free Postgres provisioning, the production Blueprint, GPT-OSS configuration, request throttling and answer source labels. Never infer live AI quality from mocked CI tests.

### Candidate walkthrough

1. Open the match centre in two tabs. Compare deliveries, switch to the scorecard, and reconnect one tab. Explain why only the ball sequence advances the replay cursor.
2. Create a fan account, predict the next over and watch settlement. Show duplicate/late rejection and the leaderboard.
3. Compare a run-rate answer with its ball number. Try an unsupported future prediction and explain the refusal. Identify fallback labels.
4. Show a benign chat message and moderation handling. Keep admin credentials off camera. Explain why the single worker and expiring free database limit this demo.

## 24 Dec 2026 — verified deployment

[Public test](https://github.com/singhsrivass1/krikbuzz-live/actions/runs/51510697060) on the PostgreSQL deployment recorded 64 clients, 1,280 live samples and 64 reconnects matching REST. Median 135.98 ms, p95 146.98 ms, maximum 170.61 ms, clock uncertainty 114.27 ms. Maximum reconnect catch-up was 3.36 seconds. Groq supplied both answer selection and commentary templates.

[Deployed commit and CI](https://github.com/singhsrivass1/krikbuzz-live/actions/runs/51510999584) added a time-limited private release check after the public test. Startup confirmed PostgreSQL, successful admin login and persisted sequence 86. Live moderation allowed one cricket compliment and blocked one threat without publishing either. ChatGPT assisted with the recovery retry, smoke test and documentation. This sample does not establish general moderation accuracy. Live innings summary selection and multi-instance operation remain unverified.

Hosting uses one free Singapore web service and a private free Render database expiring 23 Jan 2027. The free web service may sleep. Preserve records before database expiry. Review the implementation and competition requirements before submitting personally.
