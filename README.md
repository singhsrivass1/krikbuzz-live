# Krikbuzz Live

Original simulated cricket match centre for the India AI Open Full Stack Developer Build track. The demo uses fictional teams and players, not an external live sports feed.

**Status: Phase 1 — backend foundation. Not yet a complete competition submission.**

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

Open [API docs](http://localhost:8000/docs). The simulator generates a delivery every approximately 2.5 seconds by default. It loops two simulated 20-over innings indefinitely; a new cycle never resets the stream sequence. SQLite is for local use only. Set a Supabase Postgres session-pooler URL and stable JWT secret for deployment. Never commit `.env`.

```bash
curl http://localhost:8000/api/health
curl http://localhost:8000/api/matches
curl 'http://localhost:8000/api/matches/demo/balls?since=0'
python -m unittest discover -s tests -v
```

The test suite creates disposable databases and test-only accounts. Production admin credentials are supplied through environment variables (not a public demo password). Fan signup is open. No production credentials are currently configured.

## Feature status

| Requirement | Phase 1 status |
|---|---|
| M1 Auth and roles | Implemented; local contract tests pass |
| M2 Sequenced score and simulator | Implemented; local tests pass |
| M3 WebSocket fan-out / ordered reconnect | Pending |
| M4 Predictions / leaderboard | Pending |
| M5 Fan chat and AI moderation | Pending |
| M6 AI commentary and grounded Q&A | Pending |
| M7 Mobile UI / accessibility | Pending |
| G1 Redis multi-instance | Pending; requires budget/hosting verification |
| G2 Innings summary | Pending |
| Bonuses | Pending |
| Live deployment | Pending |

See [ARCHITECTURE.md](ARCHITECTURE.md) and [PROGRESS.md](PROGRESS.md).

## AI usage log

- **21 Dec 2026, Phase 1:** ChatGPT assisted with requirements analysis, architecture, implementation, documentation, and test execution. The author must review and understand the code before submitting. No live application AI integration is implemented yet.
- Subsequent sessions should record AI-generated changes and actual verification outcomes.
