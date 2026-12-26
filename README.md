# Krikbuzz Live

A live cricket match centre that is always on: whenever you open it, a ball is bowled every 2.5 seconds, with a scorecard that is right to the ball, AI commentary, next-over predictions, moderated fan chat, and "Ask the match" by text or voice. Built by [Srivass Kumar](https://github.com/singhsrivass1) as a solo project for India AI Open 2026, Round 2, Full Stack Developer (Build).

**Live:** https://krikbuzz-live-nfux.onrender.com · **API docs:** [/docs](https://krikbuzz-live-nfux.onrender.com/docs) · **How it works:** [ARCHITECTURE.md](ARCHITECTURE.md) · **Test runs:** [GitHub Actions](https://github.com/singhsrivass1/krikbuzz-live/actions)

![Krikbuzz Live on a laptop: the score and a ground that draws every shot, commentary, predictions and chat](docs/laptop.png)

![The same page on a phone: live, scorecard, predictions and "Ask the match"](docs/phone.png)

The teams and players are fictional, and the match is simulated. You can watch, open the scorecard and ask questions without an account. To predict and chat, a name is enough: "Play as a guest".

## Test logins

| Role | Email | Password |
|---|---|---|
| Fan | `fan@krikbuzz.live` | `krikbuzz-fan-2026` |
| Admin | `admin@krikbuzz.live` | `krikbuzz-admin-2026` |

These two are public on purpose. The only thing an admin can do is bowl an extra ball in the demo match, at most 60 a minute. The private admin account and all keys exist only in the hosting settings.

## Feature status

| | Requirement | Status | Where |
|---|---|---|---|
| M1 | Sign up, log in, fan and admin roles checked on the server | Done | [auth.py](backend/app/auth.py) |
| M2 | Every ball stored with a sequence number, scoreboard correct to the ball | Done | [cricket.py](backend/app/cricket.py), [store.py](backend/app/store.py) |
| M3 | Every ball to every fan within 1 second, missed balls in order after a reconnect | Done | [stream.py](backend/app/stream.py), [history.py](backend/app/history.py) |
| M4 | Predict the next over: locked at its first ball, one per fan, 10 or 3 points, live leaderboard | Done | [predictions.py](backend/app/predictions.py) |
| M5 | Live chat, 5 messages per 10 seconds, AI moderation with HTTP 422 | Done | [chat.py](backend/app/chat.py) |
| M6a | One AI commentary line per ball, from the ball data, never blocking the feed | Done | [commentary.py](backend/app/commentary.py) |
| M6b | "Ask the match": 42 statistics worked out from stored balls, the rest refused | Done | [questions.py](backend/app/questions.py), [stats.py](backend/app/stats.py) |
| M7 | Mobile first, loading, empty and error states, keyboard and screen reader support | Done. Lighthouse on a simulated phone: performance 96, accessibility 100 | [web/](backend/web) |
| G1 | WebSocket hub across servers with Redis | Done, two servers tested in CI. The live site runs one server | [relay.py](backend/app/relay.py) |
| G2 | AI innings summary with 3 highlights | Done | [insights.py](backend/app/insights.py), [stats.py](backend/app/stats.py) |
| Bonus | Push notifications for wickets | Done | [push.py](backend/app/push.py), [alerts.js](backend/web/js/alerts.js) |
| Bonus | PWA with an offline scorecard | Done | [sw.js](backend/web/sw.js), [match.js](backend/web/js/match.js) |
| Bonus | Voice "Ask the match" | Done, where the browser supports speech input | [ask.js](backend/web/js/ask.js) |
| Extra | Commentary read aloud, a ground that draws every shot, dark mode | Done | [extras.js](backend/web/js/extras.js), [ground.js](backend/web/js/ground.js) |

What was measured on the live site, and when, is in [PROGRESS.md](PROGRESS.md).

## Run it on your computer

You need Python 3.12 or newer. There is no build step and no Node. The page's files are read once at the start, so restart the server after changing one.

```bash
git clone https://github.com/singhsrivass1/krikbuzz-live
cd krikbuzz-live/backend
python -m venv .venv
.venv\Scripts\activate          # Windows. On Mac or Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app
```

Open http://localhost:8000. It uses a local SQLite file and works without any key. To turn on the AI, copy `.env.example` to `backend/.env` and add a free [Groq key](https://console.groq.com/keys). Never commit `.env`.

## Tests

From the `backend` folder:

| Command | What it checks |
|---|---|
| `python -m unittest discover -s tests` | Cricket rules, the contract from the brief, locking races, statistics against the scoreboard in random matches, AI guardrails |
| `python -m tests.load_stream 64` | 64 fans on real sockets: every ball within 1 second, two reconnects each, compared with the stored balls |
| `python -m tests.load_predictions`, `load_chat`, `load_insights` | 64 fans competing for one prediction, chat bursts, and an AI that hangs |
| `python -m tests.bonus` | Two servers with Postgres and Redis, and signed push messages. Needs `TEST_POSTGRES_URL` and `REDIS_URL` |
| `python -m tests.browser_ui chromium` | A fan's whole visit in a real browser at eleven screen sizes, with a lost connection, offline mode and voice. Needs `pip install playwright` |
| `python -m tests.public_probe https://...` | The live site: 64 fans, reconnects, the full history, real AI commentary and answers |
| `python -m tests.try_ai` | The real AI: which of its lines pass the check, which statistics it picks, what it blocks. Needs your own `GROQ_API_KEY` |

GitHub Actions runs the first five rows on every push: on Linux with Postgres and Redis, the unit tests on Windows, and the browser tests in the engines of Chrome and Safari. The live site is checked when a commit message contains `[public-check]`. The load tests write test data, so never point `TEST_POSTGRES_URL` at a real database.

## API

| Method and path | Who | Notes |
|---|---|---|
| `GET /api/health` | Anyone | `{"status": "ok"}` |
| `POST /api/auth/signup`, `POST /api/auth/login` | Anyone | Returns `{"token", "user"}`. Send the token as `Authorization: Bearer ...`. 429 after 10 wrong passwords in 5 minutes |
| `GET /api/matches` | Anyone | Scoreboard, newest `seq`, and `prediction_window`, the only over open for predictions |
| `GET /api/matches/demo/balls?since=<seq>` | Anyone | Every ball after `seq`, in order. `since=0` returns the whole history |
| `GET /api/matches/demo/scorecard` | Anyone | Everything the page needs to start: both innings in full, the last highlights, the leaderboard and the last 40 balls |
| `WS /ws?matchId=demo&since=<seq>` | Anyone | Missed balls first, then live. Without `since`: live balls only. Other message types: `chat`, and `summary` when the AI has picked the highlights of an innings. Close code 1013: reconnect with your last `seq`. 1008: unknown match |
| `POST /api/matches/demo/predictions` | Fan | `{innings, over, bucket}`. `over` counts from 0, like in every ball. 409 when locked or already picked |
| `GET /api/matches/demo/predictions` | Fan | Your own newest predictions and their points |
| `GET /api/matches/demo/leaderboard` | Anyone | Points in the current match. Until its first points, the final table of the match before |
| `POST /api/matches/demo/chat` | Signed in | `{"text"}`. 422 when blocked, 429 after 5 messages in 10 seconds |
| `POST /api/matches/demo/ask` | Anyone | `{"answer", "seq", "source", "lookups"}`. `source` is `rules`, `groq` when the AI understood the question, or `refusal`. `lookups` are the statistics that were used |
| `POST /api/matches/demo/simulate` | Admin | Bowls one ball now |
| `GET /api/matches/demo/summaries` | Anyone | Three highlights for each recent innings |

## Try the bonus features

- **Offline scorecard:** open the page, wait a few seconds, switch to airplane mode and reload. The last scorecard is still there. It catches up when you are back online.
- **Wicket alerts:** press "Wicket alerts" and allow notifications. On an iPhone, add the page to the Home Screen first. Alerts come while the match is running, also when the page is closed.
- **Voice:** in "Ask the match", press "Speak" and say "Who is the top scorer?" The answer is read aloud. Where speech input is missing, type the question.
- **Listen:** press "Listen" above the commentary, and every ball is read aloud.

## AI inside the product

All AI calls go to Groq's free plan ([ai.py](backend/app/ai.py)). The rule everywhere: the AI chooses words or picks an option, and code supplies every name and number.

| Job | What the AI does | First model | When no AI answers |
|---|---|---|---|
| Commentary | Comments on example balls, ahead of time. Code turns the names into blanks, checks every word, and fills in the real ball | `qwen3.8-27b` | The best lines the AI wrote while the app was built ([lines.json](backend/app/lines.json)) |
| Ask the match | Picks which of 42 statistics answer the question. Code works them out from stored balls | `gpt-oss-120b` | Common questions still work, by rules |
| Chat moderation | Answers block or allow, in any language | `gpt-oss-120b` | A word filter decides, so chat stays open |
| Innings summary | Picks the three facts that matter most, out of up to eight that code has worked out | `gpt-oss-20b` | The score, the result and the top scorer |

The free plan gives every model 10 calls a minute and 100 a day. When a model has none left, or is slow, a fan's question or message goes to the next one. Easy questions, repeated questions and the commentary of a ball need no call at all.

## Development and AI usage log

Krikbuzz Live is my solo engineering project. I own the codebase, technical decisions, feature priorities, integration and release process. I developed it using ChatGPT and Claude extensively for AI-assisted code generation, debugging, tests and documentation. The table records both my responsibilities and the tools used during implementation.

| Date | Contributor / tool | Work | How it was checked |
|---|---|---|---|
| 21–26 Dec | Srivass Kumar (project owner) | Defined feature priorities from the competition brief, including real-time scores, complete replay, AI features and all three bonuses. Directed the project through implementation and recovery. | Checked the scope against M1–M7, G1–G2 and the bonus requirements |
| 23–26 Dec | Srivass Kumar (project owner) | Directed the free hosting and deployment workflow, approved the Neon migration and preserved the existing live link. | Confirmed the deployment plan stayed free and checked release results |
| 26 Dec | Srivass Kumar (project owner) | Selected the live-tested codebase, prioritized faster authentication and full-history replay, chose the stronger AI features, and rejected the proposal to retain only the latest 1,000 balls. | Compared the reported load-test results and retained the required replay contract |
| 26 Dec | Srivass Kumar (project owner) | Managed integration into the repository, merged five improvement PRs and manually deployed the releases. | Green CI checks and the reports from the public site tests |
| 21–24 Dec | ChatGPT | AI-assisted implementation of the original match engine, API, accounts, real-time replay, predictions, chat, AI features, mobile interface and deployment. | Unit and contract tests, PostgreSQL checks, WebSocket load tests and browser tests |
| 26 Dec | ChatGPT | AI-assisted development of offline PWA, wicket notifications, voice, innings summaries and Redis, plus database migration and live verification. | Two-server integration, live mobile checks and verified AI summaries |
| 26 Dec | Claude | AI-assisted performance analysis and improvements, including Argon2id, memory-backed history, 42-statistic Q&A, redesigned UI, expanded commentary and moderation fallback. | Before-and-after load tests, 98 unit tests, real-model tests, Lighthouse and Chromium/WebKit checks |
| 26 Dec | Claude | AI-assisted final debugging, browser background handling, API documentation and release checks. | Final 64-client live tests, reconnect checks and mobile browser testing |

Where AI output was rejected or replaced:

- The first replay read every ball from the database for every fan. It passed its tests with a short history. After two hours of play, one request for the full history made live balls 24 seconds late on a free-size server.
- PBKDF2 with 600,000 rounds was the textbook choice for passwords, but ten sign-ups at once made live balls 2 seconds late. Argon2id replaced it.
- One suggestion was to keep only the last 1,000 balls. The brief asks for every ball after `seq`, so the full history stayed.
- Chat used to close with an error when the free AI quota ran out. Now a word filter takes over.
- The first commentary was safe but dull ("Two runs! Kabir Mehta faces Om Saxena."), because the AI could only fill in a tiny grammar. The second was free but clumsy ("couple runs reach"), because the AI had to build sentences from a list of allowed words. Asking for lines about real-looking example balls worked best, and only with one of the three models. The clumsy ones among about 300 lines were sorted out, and the others now decide which words a new line may use.
- The rule for "bowler" once answered "Which bowler has been the most expensive?" with the bowler of the moment. Now a list of more than 350 typical questions says which statistic must answer each of them, and tricky ones are left to the AI.
- The new design first made 30 people who open the page together slow down the live feed by 1.4 seconds, because it has more files. They come from memory now.
- Easy questions used to spend an AI call on choosing between two wordings of the same answer. That used up the free calls that hard questions needed.

Where AI is not used on purpose: scores, statistics, prediction points and the final text of every answer.

## Deployment

Render runs one free web service in Singapore ([render.yaml](render.yaml)). The Postgres database is at Neon, in the same region and also free, and it has no end date. These settings are typed into Render and are never in this repository: `DATABASE_URL`, `GROQ_API_KEY`, and optionally `REDIS_URL`. Render generates `JWT_SECRET` and `ADMIN_PASSWORD`. Every setting is explained in [.env.example](.env.example).

- The server visits its own address every 10 minutes, because Render stops free servers after 15 quiet minutes: round the clock until 12 January, then from 8 AM to midnight in India.
- The match pauses when nobody has used the site for 15 minutes, and continues within 3 seconds of the next visit. Free database hours are limited, and this way they are only used while somebody is there. A tab that was forgotten in the background hangs up after 30 minutes, and catches up when its fan returns.
