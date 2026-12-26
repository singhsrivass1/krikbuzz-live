# Progress log

What was built each day, how it was tested, and what was measured on the live site. The newest part is at the end.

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

Verified Phase 4 CI. Added asynchronous commentary and persistent upgrades, three highlights per completed innings, grounded Q&A, controlled failure tests and a 64-socket inference stall test. The real AI is checked separately, with a private key.

## Phase 6

Added a same-origin HTML/CSS/JavaScript frontend with a canvas stadium, match scoreboard, commentary and summary updates, batting card, predictions, standings, chat, authentication, admin simulation and grounded questions. Automated browser checks run against controlled fixtures. See the latest Actions run for browser screenshots and results. Next verify Groq, storage sizing and a public deployment, then repeat real network checks and rehearse the walkthrough.

## Phase 7 preparation

AI-assisted deployment setup includes a free Render blueprint, PostgreSQL pool, server clock and bounded public probe. CI fixtures do not verify the deployed endpoint, Supabase or Groq. External provisioning, credentials, real model checks, storage sizing and public testing remain separate release gates.


## 23–24 Dec 2026 — public preview and deployment preparation

[Public preview run](https://github.com/singhsrivass1/krikbuzz-live/actions/runs/51247075324) recorded 64 clients, 1,280 live samples and 64 reconnects matching REST. Median 143.37 ms, p95 493.22 ms, maximum 604.43 ms, clock uncertainty 119.41 ms. Maximum catch-up 2804.91 ms. The preview explicitly reported fallback Q&A. These measurements predate the database change.

ChatGPT assisted with recovery, review of deployment logs, dedicated free Postgres provisioning, the production Blueprint, GPT-OSS configuration, request throttling and answer source labels.

## 24 Dec 2026 — verified deployment

[Public test](https://github.com/singhsrivass1/krikbuzz-live/actions/runs/51510697060) on the PostgreSQL deployment recorded 64 clients, 1,280 live samples and 64 reconnects matching REST. Median 135.98 ms, p95 146.98 ms, maximum 170.61 ms, clock uncertainty 114.27 ms. Maximum reconnect catch-up was 3.36 seconds. Groq supplied both answer selection and commentary templates.

[Deployed commit and CI](https://github.com/singhsrivass1/krikbuzz-live/actions/runs/51510999584) added a time-limited private release check after the public test. Startup confirmed PostgreSQL, successful admin login and persisted sequence 86. Live moderation allowed one cricket compliment and blocked one threat without publishing either. ChatGPT assisted with the recovery retry, smoke test and documentation. This sample does not establish general moderation accuracy. Live innings summary selection and multi-instance operation remain unverified.

Hosting used one free web service in Singapore and a free Render database that would have expired on 23 January 2027. So the data moved to Neon on 26 December, where it has no end date (see below).

## 26 Dec 2026 — bonus verification

[Public checks](https://github.com/singhsrivass1/krikbuzz-live/actions/runs/51913067294) validated 1,280 live samples and 64 reconnects against persisted events. Median 130.50 ms, p95 177.41 ms, maximum 215.51 ms with 122 ms clock uncertainty. Maximum catch-up took 2.72 seconds. A separate CI fixture initially read the wrong match after the Redis test inserted another match. [Corrected fixture and migration rehearsal](https://github.com/singhsrivass1/krikbuzz-live/actions/runs/51913300239) selected demo by ID and passed.

The public recap check compared Groq's three selections at ball 1801 with stored facts. Mumbai Meteors finished on 163/10 at 9.06 runs per over, with Aman Joshi top scoring on 36. A mobile Chromium session received a grounded answer from a simulated transcript, reloaded 63/1 offline and reconnected. CI exercised signed Web Push with the outbound HTTP call intercepted. Actual device delivery and microphone hardware need a compatible device.

ChatGPT assisted with the bonus implementation, service configuration, test automation, verification and documentation.

[Integration checks](https://github.com/singhsrivass1/krikbuzz-live/actions/runs/51913618532) passed all seven jobs. The mobile check exercised the live push key and dispatched a synthetic push to the deployed service worker. It intercepted the call to display the notification. The two-server test idled past the Redis socket timeout before testing fan-out in both directions.

### PostgreSQL handoff

The private Render database was due to expire on 23 January. During a short read-only window the production service copied all nine application tables into its own empty Neon Free PostgreSQL 17 database in Singapore. Transactional row-count checks confirmed 2,190 balls, 1,098 insights, one match, one user, one VAPID configuration and zero rows in each remaining table. The startup check confirmed admin login at seq 2190. Moderation allowed the sports compliment and returned HTTP 422 for the threat. The simulator resumed on Neon. The normal runtime uses DATABASE_URL alone.

For an operator repeating this migration, first deploy FREEZE_DB=1 with the existing DATABASE_URL and a dedicated empty NEON_DATABASE_URL. Wait for all writers to stop. Deploy FREEZE_DB=0 with COPY_FROZEN_DB=1. Confirm the target marker, counts, login, sequence and live writes before setting DATABASE_URL to the target, clearing NEON_DATABASE_URL and disabling COPY_FROZEN_DB. Never point back at a stale database after accepting new writes.

## 26 Dec 2026 — upgrades from a second version

A second version of the project was built and load-tested side by side with this one, both limited to a tenth of a CPU core, which is what Render's free plan gives. This version was kept, because its AI and bonus features were already checked live. The stronger parts of the other one were added:

| Part | Before | After |
|---|---|---|
| 10 sign-ups at once, 50 fans watching | Live balls up to 2.2 s late, slowest sign-up 67 s | 0.1 s, slowest sign-up 3.5 s |
| One request for the full history of 3,400 balls | Live balls up to 24 s late | 0.04 s |
| 50 fans who all start from ball 0 | Not caught up after 45 s | 16 s |
| Questions "Ask the match" can answer | 7 kinds | 27 kinds |
| Chat when the AI quota is used up | Closed with a 503 | Open, checked by a word filter |
| Server without visitors | Asleep after 15 minutes | Awake, with the match paused |

Rejected: keeping only the last 1,000 balls. The brief asks for every ball after `seq`.

Claude wrote these changes and tests.

### Checked on the live site

[Public checks](https://github.com/singhsrivass1/krikbuzz-live/actions/runs/51922205727) after the deployment: 64 fans, 1,280 live samples, every ball within 0.18 seconds (median 132 ms, p99 153 ms, clock uncertainty 119 ms), 64 reconnects without a gap, all streams equal to the stored balls. The full history of 3,475 balls arrived in 0.91 seconds. The AI's highlights, voice, offline scorecard and wicket alert passed as well.

Two things did not pass. The AI step of the probe came at a moment when the 9 AI calls per minute were used up. And two questions were refused although the data has the answer: "Arjun Rao ne kitne run banaye?" and "How economical has Ved Singh been?" Both are fixed below.

## 26 Dec 2026 — new design and a better use of the AI

| Part | Before | After |
|---|---|---|
| Look | One dark page with a small score | Team colours, a big score, a ground that draws every shot, tabs on phones |
| Commentary | "Two runs! Kabir Mehta faces Om Saxena." The AI's text followed the ball in a second message | "Kabir Mehta places Sahil Rana past third man and they hustle back for two." It is part of the ball |
| Innings highlights | Score, overs, run rate or top scorer | Three of up to eight facts, such as best bowler, biggest over, powerplay and last five overs |
| AI calls for easy or repeated questions | One each | None |
| 30 people opening the page at once, 50 watching, a tenth of a CPU core | Pages live after 11 s, balls up to 0.8 s late | 4 s and 0.2 s |
| Leaderboard when a match ends | Empty after 2.5 seconds | The final table stays until the new match has points |

How it was checked, before the deployment:
- 86 unit tests, among them 25 kinds of wrong AI lines and every way an AI call can fail.
- A fan's whole visit in the engines of Chrome and Safari at eleven screen sizes. After a whole match the page's own scorecard is compared with the server's. During fast random play the two were equal in 218 of 218 comparisons. An earlier run had found two mistakes on the server's side: batters were not in batting order, and a batter who was not out without facing a ball was missing.
- Automatic accessibility checks (axe) in 24 combinations of screen, theme and section: no violations. Lighthouse on a simulated phone: performance 96, accessibility 100, best practices 100, SEO 100.
- The new version started on a database filled by the old one, in the middle of an innings. No ball was missing and old accounts still worked.

Claude wrote these changes and tests.

### Checked on the live site

After the deployment the new page, the scorecard (160 to 190 ms) and 5,580 balls without a gap (0.6 s) were fine. The real AI was not:

- Its lines were clumsy: "Dot ball, Ved Singh gives Dev Shah nothing over", "couple runs reach".
- The old version had used up the model's 100 free calls of the day. Until the evening every question that needed the AI got "I couldn't work out that question just now".
- "Which bowler has been the most expensive?" was answered with the bowler of the moment, by a rule.

## 26 Dec 2026 — the AI, second round

This time the prompts were tried with the real models before the deployment, in a temporary GitHub job with the key as a repository secret.

| Tried | Result |
|---|---|
| Patterns with blanks, only from a list of allowed words (`gpt-oss-20b`) | Clumsy, see above |
| Patterns with blanks, free choice of words (`gpt-oss-120b`) | Copies the instructions ("no run comes from this ball") and invents "run out" |
| Comments on example balls, one kind at a time (`gpt-oss-120b`, `qwen3.8-27b`) | Better, but with "drives" and "leg stump", which the data doesn't know |
| New lines in the style of good ones (`gpt-oss-120b`) | Telegram style ("Fresh run, ...") |
| Comments on a mixed list of example balls, with a little thinking time (`qwen3.8-27b`) | Natural: "Aditya Malik takes on Yash Patel, and that is huge! Over long-on for six." |
| An AI as the editor that throws out clumsy lines | Not reliable: it kept 16 of 30, among them clumsy ones, and lost good ones |

| Part | Before | After |
|---|---|---|
| Commentary | Clumsy AI lines, or two to three standard ones per kind of ball | 172 natural AI lines come with the code, and new ones may only use the same words |
| Milestones | None | "That's 50 for Shah, off 31 balls!", the batter's score at a wicket, the last over of a chase, the result |
| Free AI calls a day | 100, one model | 300, three models that stand in for each other |
| "Ask the match" | 27 statistics | 42, and typical questions that no ball can answer are refused without the AI |
| Typical questions with the right statistic, by rules alone | Not tested as a whole | More than 350, as a unit test |

Then the app's own code was tried with the real models:

- `gpt-oss-120b`, which now helps fans first, picked fitting statistics for 14 of 16 tricky questions in English and Hinglish. `qwen3.8-27b`, the last stand-in, did so for 15. Both judged 10 of 10 chat messages correctly, in 0.1 to 0.6 seconds.
- Two writing calls brought five new lines, such as "Samir Das gets the wicket! Aryan Sethi is caught at point." The check refused 19, among them "Aryan Sethi sixes Ishaan Roy" and "Yash Patel oversteps yet again".
- `gpt-oss-20b` picked highlights in 0.1 seconds. When it had no calls left, the standard three stayed.

Other checks: 95 unit tests, the load tests, a fan's whole visit in Chrome's engine, no accessibility violations in 24 combinations, and all 37 checks of a separate black-box script that goes through the brief, on a database filled by the version before.

Claude wrote these changes and tests.

### Checked on the live site

[All checks](https://github.com/singhsrivass1/krikbuzz-live/actions/runs/51951073095) passed after the deployment, which happened between two balls, one second apart:

- 64 fans, 1,280 live samples: median 134 ms, slowest 182 ms (clock uncertainty 113 ms). 64 reconnects without a gap, and all 8,252 balls in 1.28 seconds.
- Every ball since the deployment has a natural line, and the AI picked the highlights of the next innings.
- 15 questions: rules answered in 0.13 seconds, the real AI in 0.4 to 0.7. "Who will win?", "How many runs did Shubman Gill make?" and "Is anyone injured?" were refused.
- A spoken question, a wicket alert and the scorecard without a network, in a mobile browser.

Found and fixed on the way: "Who is out?" listed the batters in batting order, not in the order they fell. "Mumbai ka best bowler kaun hai?" named the best bowler of the match, who was from Delhi. In a tab that wakes up, an old "Four!" could show for a moment. Long names were cut off on screens between 1,000 and 1,100 pixels.

### Can it run on its own until 31 January?

The free limits, checked against measured numbers:

| Limit | Use | Safe because |
|---|---|---|
| Render: 750 hours a month | 744 in a month with 31 days | It is the only app that runs, and from 12 January it sleeps at night |
| Neon: 100 compute hours, or 400 hours of play | Only while somebody is on the site | The match pauses after 15 quiet minutes |
| Render: 5 GB of outgoing data a month | 84 MB to the database for a day of nonstop play, and 43 MB for each fan | The same pause |
| Groq: 100 calls a day for each of three models | 1 per innings, 2 an hour for new lines, the rest for questions and chat | Rules answer the easy questions, and standard lines and highlights are ready without AI |

One hole was left: a forgotten tab in the background kept the match running day and night, which would have used up the database hours in 17 days. Now the page hangs up after 30 minutes in the background and catches up when its fan returns.

A WebSocket without `since`, or with one that is still to come, now gets the live balls only. Before, it got the whole history or was refused.

### Second check on the live site

[All checks](https://github.com/singhsrivass1/krikbuzz-live/actions/runs/51957046687) passed after this deployment as well: 64 fans, 1,280 live samples, median 103 ms, slowest 233 ms (clock uncertainty 92 ms), 64 reconnects without a gap, and all 9,518 balls in 0.88 seconds. Since the deployment before it, 1,180 balls had all been bowled at most 2.74 seconds apart, each with a line by the AI. Three of the patterns were new, written while the match was running. Render had counted 81 MB of outgoing data for December.

One flaw was found on the way: a browser gives a tab in the background no animation frames, and the page updated the score in its title only with the next frame. So the title showed an old score. It now uses a timer, and the browser test covers it.
