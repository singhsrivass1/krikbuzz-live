# Architecture

## Phase 1 design and planned evolution

```mermaid
flowchart LR
  S[Simulator / admin] --> T[Atomic delivery transaction]
  T --> P[(Persistent event log + score projection)]
  P --> API[FastAPI REST]
  P -. Phase 2: committed seq .-> H[WebSocket hub]
  H -.-> F[Browser client]
  T -. Phase 3: asynchronous jobs .-> AI[LLM commentary]
  P -. Grounded query .-> Q[Ask API]
```

Solid arrows are implemented. Dashed arrows are planned. Every ball is an immutable event, and its associated match state is updated in the same transaction before it can be broadcast.

## Storage

- `users`: unique normalized email; UUID; password hash; role.
- `matches`: match ID, last sequence, serialized current cricket state (cycle, innings, batting stats, score).
- `balls`: primary key (match_id, seq); cycle, innings, zero-based over, serialized delivery and score snapshot; indexed by over for predictions.
- Planned: predictions keyed by (fan, match, cycle, innings, over); chat messages and moderation status; AI commentary separate from the authoritative ball event.

SQLite WAL and a write transaction serialize local writes. Postgres row locking serializes writers per match. RLS enabled on the Postgres tables to limit exposure through Supabase's data API; backend connects directly with its server-side database credentials. The next deployment phase must verify privileges against the actual Supabase project.

## Scoring and API decisions

- Wides and no-balls add extras without incrementing the legal ball count. Run rate = total runs × 6 / legal deliveries, zero before legal play.
- The simulator models dot balls, normal runs, legal wickets, wides and no-balls, not every MCC dismissal or exotic extra. Fictional players and 20-over innings. Teams alternate batting by innings; at 120 legal balls, ten wickets, or a successful chase, innings end. The next delivery moves into a new innings or cycle.
- Sequence is scoped to match, never reset across cycles or restart.
- `over` is zero-based; displayed overs use cricket notation. A delivery's `ball` is one-based; repeated position is possible for extras.
- Signup never accepts role input. PBKDF2-HMAC-SHA256 with unique random salts and constant-time comparison; signed expiring JWT with fixed algorithm; authorization loads actual role from DB.
- Admin bootstrap creates an admin account only if the email does not exist. It will not silently promote a fan.
- Simulator runs in a cancellable lifespan task, with blocking SQL off the event loop. Phase 1 assumes one simulator process. Multi-instance deployment must elect a single writer or disable simulator on replicas.
- REST `since` is exclusive. Return all later balls ordered by seq. An in-memory-only replay buffer would lose events after a restart.

## Phase 2 critical path

Implement a bounded per-client send queue, database-backed replay, and atomic registration/replay boundary (or a high-watermark + deduplication protocol). Slow clients should be disconnected and recover via seq; one stalled socket must not block others. Full 50-client measured test remains required.

## Phase 3 critical path

LLM never produces authoritative figures. Derive stats deterministically from current match/cycle events; answer through allowlisted stat intents and structured evidence, refuse unsupported questions. Commentary uses immutable per-ball fields; timeouts and errors must not delay ball commit or fan-out. Explicitly distinguish AI-generated versus fallback commentary and moderation. Prediction locking and scoring must be transactional with ball writes. Chat rate limit and persistence need server-side tests.

## Deployment and scale risks

- Free Render may sleep after idle; cold start can violate an immediate evaluation. Supabase is persistent, but cannot keep a sleeping simulator running. Need verify a permitted free always-on host or discuss budget; no external artificial keep-alive assumption.
- Full historical snapshots are currently verbose. Before continuous deployment, estimate actual PostgreSQL table/index growth and optimize event encoding without losing replay correctness.
- At 100k clients, per-instance socket limits, memory/backpressure and outbound bandwidth become bottlenecks. Redis pub/sub distributes notifications, but durable Postgres events remain replay authority. Multi-instance free-tier capacity remains unverified.
- Phase 1 uses a new DB connection per operation; production should add a bounded pool after measuring.
