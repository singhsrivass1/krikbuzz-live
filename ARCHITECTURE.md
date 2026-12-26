# Architecture

## Phase 1 design and planned evolution

```mermaid
flowchart LR
  S[Simulator / admin] --> T[Atomic delivery transaction]
  T --> P[(Persistent event log + score projection)]
  P --> API[FastAPI REST]
  T -->|after commit| H[WebSocket hub]
  H --> F[Browser client]
  T -. Phase 3: asynchronous jobs .-> AI[LLM commentary]
  P -. Grounded query .-> Q[Ask API]
```

Solid arrows are implemented. Dashed arrows are planned. Every ball is an immutable event, and its associated match state is updated in the same transaction before it can be broadcast.

## Storage

- `users`: unique normalized email; UUID; password hash; role.
- `matches`: match ID, last sequence, serialized current cricket state (cycle, innings, batting stats, score).
- `balls`: primary key (match_id, seq); cycle, innings, zero-based over, serialized delivery and score snapshot; indexed by over for predictions.
- Predictions keyed by (fan, match, cycle, innings, over). Planned: chat messages and moderation status; AI commentary separate from the authoritative ball event.

SQLite WAL and a write transaction serialize local writes. Postgres row locking serializes writers per match. RLS enabled on the Postgres tables to limit exposure through Supabase's data API; backend connects directly with its server-side database credentials. The next deployment phase must verify privileges against the actual Supabase project.

## Scoring and API decisions

- Wides and no-balls add extras without incrementing the legal ball count. Run rate = total runs × 6 / legal deliveries, zero before legal play.
- The simulator models dot balls, normal runs, legal wickets, wides and no-balls, not every MCC dismissal or exotic extra. Fictional players and 20-over innings. Teams alternate batting by innings; at 120 legal balls, ten wickets, or a successful chase, innings end. The next delivery moves into a new innings or cycle.
- Sequence is scoped to match, never reset across cycles or restart.
- `over` is zero-based; displayed overs use cricket notation. A delivery's `ball` is one-based; repeated position is possible for extras.
- Signup never accepts role input. PBKDF2-HMAC-SHA256 with unique random salts and constant-time comparison; signed expiring JWT with fixed algorithm; authorization loads actual role from DB.
- Admin bootstrap creates an admin account only if the email does not exist. It will not silently promote a fan.
- Simulator runs in a cancellable lifespan task, with blocking SQL off the event loop. The hub assumes one simulator process. Multi-instance deployment must elect a single writer or disable simulator on replicas.
- REST `since` is exclusive. Return all later balls ordered by seq. An in-memory-only replay buffer would lose events after a restart.

## Replay and live delivery

Both writers use Hub.deliver. A process-local lock keeps commit and publish in order. Register a bounded queue before reading the last committed sequence H. Replay (since, H] from storage in pages of 128. A single sender drains its queue after replay and ignores sequences already seen. For example, if 42 commits during registration, it may appear in both history and the queue. The cursor permits sending it once. A hole, a full queue or a three-second send timeout signals retry (1013). The client must persist only its last successfully applied seq. A disconnect watcher releases idle sockets.

Run one worker until cross-instance coordination exists. The semaphore caps concurrent stream read operations at eight. A late joiner still pays the cost of reading every requested historical event. For long-running demos use a current snapshot cursor for fresh page loads.

## Predictions and standings

Prediction insertion and ball production acquire the same match lock. The writer that acquires it first establishes whether the prediction arrived in time. The unique database key handles concurrent retries. A prediction records the last committed seq at acceptance. The current over stays open until its first delivery. After that, the following over is available. An innings ending early voids any prediction for an unplayed over. A partial final over scores on its actual runs.

Settlement updates only pending rows in the ball transaction. Standings sum settled rows, ordered by points then user ID. The HTTP endpoint reads the match cursor and standings in a consistent snapshot. Embedding standings in the final ball of each over makes replays deterministic and avoids a second stream cursor. Snapshot size grows with participation. At higher volumes, switch to a bounded top list plus paginated standings.

## Upcoming AI and chat

LLM never produces authoritative figures. Derive stats deterministically from current match/cycle events; answer through allowlisted stat intents and structured evidence, refuse unsupported questions. Commentary uses immutable per-ball fields; timeouts and errors must not delay ball commit or fan-out. Explicitly distinguish AI-generated versus fallback commentary and moderation. Chat rate limit and persistence need server-side tests.

## Deployment and scale risks

- Free Render may sleep after idle; cold start can violate an immediate evaluation. Render Postgres persists across redeploys until database expiry, but cannot keep a sleeping simulator running. Need verify a permitted free always-on host or discuss budget; no external artificial keep-alive assumption.
- Full historical snapshots are currently verbose. Before continuous deployment, estimate actual PostgreSQL table/index growth and optimize event encoding without losing replay correctness.
- At 100k clients, per-instance socket limits, memory/backpressure and outbound bandwidth become bottlenecks. Redis pub/sub distributes notifications, but durable Postgres events remain replay authority. Multi-instance free-tier capacity remains unverified.
- Production uses a PostgreSQL pool of one to six connections. The free database expires 23 January 2027.

## Fan chat

Reserve a per-account slot under a user-row lock (SQLite uses a write transaction). Five slots are shared across rooms and expire after ten seconds. Pending calls occupy slots. A failed moderation check releases its slot. Approval refreshes the timestamp in the same transaction that inserts the message. This guards against bursts after variable inference delays. The database never waits for inference inside a transaction.

A local abuse filter precedes Groq classification. The API checks the completion status and exact boolean verdict, rejecting incomplete responses and timing out after four seconds. Posting is unavailable on provider failure. A separate single-process chat writer orders insert and publish. The socket sender multiplexes live chat with sequenced balls. Reconnect chat history uses HTTP and its own cursor. A multi-worker deployment needs distributed sequencing and fan-out before it can replace this design.

## Grounded insights

Ball transactions include an immediate factual line and, at innings close, three facts. After commit the hub enqueues work without awaiting inference. A single worker uses a 32-item queue, a three-second request deadline and a one-minute cooldown after HTTP 429. When unavailable, overloaded or interrupted, the original event stays usable. Pending jobs are in memory. Restart loses unfinished upgrades and the wording cache. Successful upgrades persist in insights keyed by match and seq.

The provider generates reusable phrasing per outcome, with literal placeholders verified against a small grammar. Player names and the delivery outcome come exclusively from that event. New balls rotate through validated templates to control quota. A summary request ranks three distinct facts including the final score. The Q&A endpoint reads one consistent match snapshot and matches a supported question. It permits the model to choose only a server-computed answer by index. Invented answer fields, invalid indices and incomplete responses fall back to local text. This constrains coverage to known phrasings. It cannot predict outcomes or answer external trivia.

Before public release, add per-user Q&A quotas and monitor actual provider limits. A four-request inference semaphore bounds concurrency but does not limit cumulative usage. Keep moderation available when sizing the quota.

## Web client

FastAPI mounts the static frontend after all application routes. Relative API paths and same-origin WebSocket connections avoid a separate proxy. The first request reads the current match and starts replay up to 40 balls behind. The visible feed retains 60 recent balls. On interruption, the client requests every event after its last applied seq and ignores duplicate deliveries. Chat uses its own id. An insight is keyed by ball_seq and can arrive before the corresponding history item. Recent history is refreshed on reconnect. Leaderboard snapshots have a sequence guard.

Tokens are scoped to browser session storage and must be protected against cross-site scripting. Dynamic names, chat text and API answers are inserted as text. The browser holds no Groq key. Prediction state is cached per fan, cycle, innings and over. Server enforcement remains authoritative on other devices. No service worker or multi-instance transport yet.
