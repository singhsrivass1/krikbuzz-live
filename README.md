# Krikbuzz Live

Original simulated cricket match centre for the India AI Open Full Stack Developer Build track. The demo uses fictional teams and players, not an external live sports feed.

[Open the simulated match](https://krikbuzz-live-nfux.onrender.com/) · [CI results](https://github.com/singhsrivass1/krikbuzz-live/actions)

The free instance can take time to wake up. No sign-in is required to watch, inspect the scorecard or ask a match question.

## Run locally

Python 3.12 recommended.

```bash
cd backend
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
# Optionally copy ../.env.example to .env, generate JWT_SECRET, set local admin credentials.
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open the [match centre](http://localhost:8000/) or [API docs](http://localhost:8000/docs). The simulator generates a delivery every approximately 2.5 seconds by default. It loops two simulated 20-over innings indefinitely; a new cycle never resets the stream sequence. SQLite is for local use only. Set a dedicated PostgreSQL URL and stable JWT secret for deployment. Never commit `.env`.

```bash
curl http://localhost:8000/api/health
curl http://localhost:8000/api/matches
curl 'http://localhost:8000/api/matches/demo/balls?since=0'
python -m unittest discover -s tests -v
```

The test suite creates disposable databases and test-only accounts. Production admin credentials are supplied through environment variables (not a public demo password). Fan signup is open. Never publish admin passwords or connection strings.

## Feature status

| Requirement | Current status |
|---|---|
| M1 Auth and roles | Implemented; local contract tests pass |
| M2 Sequenced score and simulator | Implemented; local tests pass |
| M3 WebSocket fan-out / ordered reconnect | 64 clients and 64 reconnects passed on 26 Dec 2026, see PROGRESS.md |
| M4 Predictions / leaderboard | Integrated with match centre |
| M5 Fan chat and AI moderation | Live moderation smoke test passed on two synthetic messages |
| M6 AI commentary and grounded Q&A | Groq commentary and grounded answers verified on Render |
| M7 Mobile UI / accessibility | Responsive web client, keyboard controls, live status and browser tests |
| G1 Redis multi-instance | Two independent servers verified in CI. Live demo runs two hubs in one worker |
| G2 Innings summary | Three highlights at innings close. Groq selection verified against stored ball 1801 |
| Wicket alerts | Opt-in Web Push with signed, encrypted notifications |
| Offline PWA | Scorecard persists on the device after first online load |
| Voice Ask | Browser speech input and read-aloud, with typed fallback |
| Live deployment | Render Singapore, Neon PostgreSQL 17 and admin login verified |

See [ARCHITECTURE.md](ARCHITECTURE.md) and [PROGRESS.md](PROGRESS.md).

## AI usage log

- **21 Dec 2026, Phase 1:** ChatGPT assisted with requirements analysis, architecture, implementation, documentation, and test execution. The author must review and understand the code before submitting. No live application AI integration is implemented yet.
- Subsequent sessions should record AI-generated changes and actual verification outcomes.

## Live stream

Connect to `ws://localhost:8000/ws?matchId=demo&since=0`. Store the last applied integer seq and send it as since on reconnect. For a fresh score screen, initialize with GET /api/matches and use its seq to skip old history. Code 1008 means invalid cursor or match. Code 1013 means retry from the last applied seq with backoff.

From backend, run `python -m tests.load_stream 100` for a real loopback benchmark. It starts its own Uvicorn server using temporary SQLite. TEST_POSTGRES_URL, when set, must point to an isolated test database because this test appends deliveries. CI runs 64 clients against PostgreSQL.

- **Phase 2 AI usage** — ChatGPT implemented WebSockets, produced the test harness, ran local regressions and updated documentation. Public deployment verification remains open.

## Predictions

Read `prediction_window` from a match or the latest ball. POST that object plus a bucket to `/api/matches/demo/predictions` with the fan's bearer token. Example payload for the first over of cycle one:

```json
{"innings":1,"over":0,"bucket":"6-10","cycle":1}
```

Cycle is optional. Include it to reject stale predictions after a demo restart. A 409 means duplicate or closed window. The first delivery locks the over, including an extra. Exact predictions score 10, adjacent ones 3 and others 0.

GET `/api/matches/demo/leaderboard` returns cycle, seq and ranked leaderboard. Apply the leaderboard field on settling ball events, including replay. Ignore older snapshots if a newer HTTP response has already arrived. Scores span both innings and reset on the next cycle.

Run `python -m tests.load_predictions` from backend against temporary SQLite or an isolated TEST_POSTGRES_URL. It creates test users and a unique match, then tests real HTTP contention and 64 WebSocket listeners.

- **Phase 3 AI usage** — ChatGPT implemented prediction transactions, live standings, concurrency tests and documentation.

## Fan chat

Set GROQ_API_KEY securely in the backend environment. MODERATION_MODEL defaults to openai/gpt-oss-20b. Only message text is sent for classification. Without a key, ordinary posts return 503. The backend never publishes an unchecked message.

POST `/api/matches/demo/chat` with a bearer token and `{"text":"Great catch!"}`. The response and WebSocket event have the same match-local id, type chat, matchId, user_id, name, text and timestamp_ms. Render fields as plain text. Keep the chat id separate from the ball seq. Connect first, buffer chat events during GET `/api/matches/demo/chat?since=42&limit=100`, then merge by id and deduplicate. Without since, GET returns the latest 50 by default. Continue paging until caught up.

- 422 for invalid or blocked messages, 429 with Retry-After for rate limits, 503 for unavailable moderation.
- From backend, run `python -m tests.load_chat` for real HTTP/WebSocket traffic with simulated provider replies. Use only an isolated test database.
- Run `python -m tests.live_moderation` with a configured key for six synthetic live cases. This consumes provider quota. CI uses no external model credentials.

**Phase 4 AI usage** — ChatGPT implemented persistent fan chat, moderation, quota enforcement, tests and documentation. See PROGRESS.md for the limited live checks.

## Match insights

POST `/api/matches/demo/ask` with `{"question":"Who is the top scorer?"}`. Responses contain answer, source and the exact match seq used. Supported English questions cover the batting innings leader (including ties), score, overs, run rate, wickets, chase target and runs needed. Unrecognized questions receive a refusal.

Every ball carries immediate factual commentary. The innings-ending ball also carries a summary array of three highlights. For live AI upgrades, apply WebSocket messages of type insight by ball_seq. Only ball messages advance the reconnect cursor. On reconnect GET `/api/matches/demo/insights?since=0&limit=100` for the visible range. The original ball log remains immutable.

Use a backend-only GROQ_API_KEY. In backend create an ignored .env from ../.env.example only if no .env exists. Never put the key in frontend variables, screenshots or version control. Check with `git check-ignore .env`. Start a fresh process after configuration. For deployment set the secret in the backend service environment. Run `python -m tests.live_insights` and `python -m tests.live_moderation` locally to exercise synthetic live inputs. These consume API quota. Automated tests use controlled provider transports and require no key.

**Phase 5 AI usage** — ChatGPT implemented and tested the worker, constrained template generation, stat answers, highlight selection and provider failure handling. Live API output and public latency remain unverified.

## Browser checks

The web client ships under backend/web. No Node server or frontend environment file is needed. FastAPI serves the UI, REST endpoints and WebSocket at one origin. Open the root URL and sign up as a fan. Only a configured admin can see the extra delivery control.

From backend, install Playwright separately for end-to-end tests:

```bash
python -m pip install playwright
python -m playwright install chromium webkit
python -m tests.browser_ui chromium
python -m tests.browser_ui webkit
```

The checks use a disposable server, test-only accounts, controlled deliveries and simulated provider replies. Screenshots are uploaded by the browser jobs. Run tests only against the disposable fixtures. Public latency, live inference and physical phone testing are separate checks.

**Phase 6 AI usage** — ChatGPT built the mobile interface, original stadium artwork, stream handlers and browser tests.

## Free deployment and verification

Render hosts the application in Singapore. The live service uses Neon Free in the same region. Use a dedicated PostgreSQL 17 database, one web worker and one simulator. Configure DATABASE_URL, JWT_SECRET, ADMIN_PASSWORD, ADMIN_EMAIL and GROQ_API_KEY privately. REDIS_URL enables cross-hub fan-out. Keep the same JWT signing secret and push_config table across releases.

### Try the bonus features

- Open the scorecard online and wait for “Saved on device”. Switch to airplane mode and reload. The service worker caches static assets, while the browser stores the last 40 public deliveries and latest recap. Reconnect to resume.
- Sign in, choose Wicket alerts and allow notifications on a supported browser. On iOS use an installed Home Screen app. Toggle again to unsubscribe. Delivery requires a running simulator and a reachable push provider.
- In Ask, choose Ask by voice and say “What is the score?” Speech recognition depends on browser support, language settings, network and microphone permission. Type the question if recognition is unavailable.
- Check GET /api/matches/demo/summaries. AI means a fresh selection, AI format reuses the model’s previous ordering with new facts, and Ball data means deterministic fallback.

Production limits provider calls across chat and insights to 9 per rolling minute and 95 per rolling day per process. Restarts clear these counters. Provider quotas can still apply. The app uses factual ball data when AI is unavailable and refuses unchecked chat. The model chooses among computed answers, never calculates scores. Templates are validated before use. AI labels identify the source.

Verify health, real provider outputs and persistence after redeploy. In backend run `python -m tests.public_probe https://YOUR-KRIKBUZZ-SERVICE.onrender.com` against your own krikbuzz-live service. The probe requests 64 sockets twice, measures delivery time using the server clock, checks ordered replay and asks a single score question. It reads source markers for commentary and Q&A. Use the separate live moderation and insights checks for model quality. CI runs the probe on an isolated fixture without external inference.

Free hosting can sleep and quota exhaustion can interrupt the demo. Review database size and egress before launch and regularly during judging. The current simulator stores every ball and has no automatic retention policy. Manual deploys are enabled to control build usage.
