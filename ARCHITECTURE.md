# Architecture

One Python server (FastAPI) serves the page, the API and the WebSocket. Postgres stores everything. The web page is plain JavaScript, HTML and CSS, with no build step.

```mermaid
flowchart LR
  subgraph Server
    S[Simulator<br>a ball every 2.5 s] --> T[One transaction:<br>ball + score + prediction points]
    C[Commentary patterns,<br>written ahead of time] --> T
    T --> H[Hub and ball history<br>in memory]
    H --> W[In the background:<br>innings highlights, wicket alerts]
  end
  T <--> P[(Postgres)]
  H -- WebSocket --> F[Fans]
  F -- "predict, chat, ask" --> A[API routes]
  A --> P
  A --> H
  AI[Groq] --> C
  W <--> AI
  A <--> AI
  H <-. "Redis pub/sub, when there<br>is more than one server" .-> O[Other servers]
```

## The life of a ball

1. The simulator asks for the next delivery every 2.5 seconds. `cricket.transition` is a pure function: match in, new match and ball out. It knows no database and no clock, so it is easy to test.
2. `store.append_ball` locks the match row, plays the ball, adds its line of commentary, scores the predictions if the over ended, and saves ball and score together. Either all of it is saved or none of it.
3. Only then does the hub show it. The ball is turned into JSON once, remembered in memory, and put in every fan's queue.
4. Slower work (the AI's choice of innings highlights, wicket alerts) runs in the background. A failure there is logged and never stops the next ball.

## How a reconnecting fan gets missed balls

Every ball has a sequence number, `seq`, that only goes up, also when a new match starts. The page remembers the last one it applied and reconnects with `since=<seq>`.

The server first adds the fan to the live list, and then reads which ball is the newest. A new ball is therefore in the missed balls, in the fan's live queue, or in both. The missed balls are sent first, in order. Then the queue is sent, and every ball the fan already has is skipped. So nothing is lost and nothing comes twice.

- **Fan too slow:** when 128 messages are waiting, the server drops them and closes with code 1013. The page reconnects from its last `seq`.
- **Fan away for hours:** all balls are kept, so a client that asks for them gets all of them. Our own page starts from the current score after an hour away, instead of replaying everything.
- **Tab forgotten in the background:** after 30 minutes the page hangs up. When the fan comes back, it reconnects from its last `seq`.
- **No `since`, or one that is still to come:** live balls only.
- **Server restarted:** the history is read back from Postgres before the first fan is served.

## The ball history in memory

`history.py` keeps the newest 20,000 balls as ready-made JSON text, about 25 MB. Any `since` is then a cut from a list, with no database work and no JSON conversion. Older balls come from Postgres in pages of 500. The answer is sent in pieces, so live balls go out in between.

Postgres stays the truth. When a ball number is missing, because a message between two servers got lost, the missing balls are read from Postgres in order. While balls keep arriving in order, nothing is missing, so a crowd that connects at the same moment causes no database work.

## The page

The page is made of small JavaScript modules. One of them knows the match, and the others only draw or send.

| File | Job |
|---|---|
| `js/match.js` | Loads the scorecard, keeps the live connection, and adds every new ball to the scorecard. All other parts listen to it |
| `js/hero.js`, `js/ground.js`, `js/feed.js`, `js/scorecard.js` | Draw the score, the shots of the over, the commentary and both innings |
| `js/predict.js`, `js/chat.js`, `js/ask.js`, `js/account.js`, `js/api.js` | Predictions, chat, questions by text or voice, sign-in, and requests to the server |
| `js/alerts.js`, `js/extras.js`, `sw.js` | Wicket alerts, commentary read aloud, install, and opening without a network |

One request, `/scorecard`, brings everything that is needed to draw the page: both innings, the last highlights, the leaderboard and the last 40 balls. The server works it out once per ball for everyone. Then the page connects with `since=<seq>` and adds each ball itself. The browser test compares its scorecard with the server's after two innings and a new match.

`page.py` answers for the page's files from memory, compressed. The browser asks every time whether a file has changed, so nobody sees an old version after a deployment.

## Data model

| Table | Key | Holds |
|---|---|---|
| `users` | `id`, unique `email` | Name, Argon2id password hash, role |
| `matches` | `id` | `seq` of the newest ball and the match state |
| `balls` | `match_id, seq` | The exact message fans received |
| `predictions` | `match_id, cycle, innings, over, user_id` | Bucket and points. The key is what makes a second prediction impossible |
| `insights` | `match_id, seq` | The highlights the AI picked, for the last ball of an innings. The ball itself never changes |
| `phrases` | `kind, line` | Commentary patterns the AI wrote while the app was running, and that passed the check |
| `chat_messages`, `chat_slots` | `match_id, id` | Approved messages, and the slots behind the 5-per-10-seconds limit |
| `push_config`, `push_devices` | `id` | The key that signs wicket alerts, and up to four devices per fan |

`demo` is an endless series. `cycle` is the number of the match in the series. The first ball after a finished innings starts the next one.

## Predictions

A prediction and a ball both need the match row's lock, so one always comes completely before the other. If the ball is first, the over has started and the prediction gets a 409. Points are given in the same transaction as the last ball of the over: 10 for the right bucket, 3 for the one next to it. An over that is never bowled, because the innings ended early, is void.

## How the AI is kept from inventing things

The rule is the same everywhere: **the AI chooses words or picks an option. Code supplies every name and number.**

- **Commentary.** In the background the AI comments on made-up example balls, such as "Ved Singh to Dev Shah, SIX, long-on". Code turns the names and the place in its line into blanks: `{batter} sends {bowler} sailing over {place}!` When a real ball is bowled, code takes the next pattern for that kind of ball and fills the blanks. That needs no AI call, so the line is part of the ball from the start and can't be late.
  The danger is a word that claims something the ball data doesn't say, such as "fifty", "yorker" or "again". So `lines.json` holds the best 172 patterns the AI wrote while the app was built, and `commentary.fits` only accepts a new one when it uses the words of these, with the same words next to the names. Milestones ("That's 50 for Shah, off 31 balls!") are added by code, from the ball's own scoreboard.
- **Ask the match.** `questions.py` finds which of 42 lookups fit the question: by rules when every word is known, otherwise by asking the AI. The AI sees the question, the list of lookups and the names of the players and teams, never the score. It answers with names of lookups, and `clean` drops every name, player or over that doesn't exist. `stats.py` then works out the answer from stored balls. No matching lookup means a refusal, and typical questions that no ball can answer, such as "Who will win?", are refused by a rule. The worst a hostile question can do is get a true answer to a different question.
- **Summary.** Code works out up to eight facts about the innings, such as the best bowler, the biggest over and the powerplay. The AI picks three by number, and the score must be one of them.
- **Moderation.** The AI answers block or allow, nothing else. The message is passed as data, with an instruction to ignore commands inside it.

## Living with the free AI plan

Groq's free plan gives each model 10 calls a minute and 100 a day, but a ball is bowled every 2.5 seconds. One call per ball would use up a model's day in four minutes. So the AI works ahead, and four things keep the number of calls low:

- Commentary needs one call every 30 minutes, mostly for the balls that come most often, and none once there are 500 patterns.
- Rules answer the easy questions. More than 350 typical ones, in English and Hinglish, are a unit test.
- A question the AI has understood once is remembered, and answered with the newest numbers. When many fans ask the same at the same moment, they share one call.
- Chat messages the AI has approved before cost no new call.

`ai.py` uses three models, and each has a main job: `gpt-oss-120b` helps fans who wait, `gpt-oss-20b` picks highlights, and `qwen3.8-27b` writes commentary. When a model has no calls left, Groq says for how many seconds, and `ask()` leaves it alone that long and tries the next one. A model that is too slow is left alone for a minute.

When none of them answers, every job has a version without AI. Most important is chat: every message first passes a word filter that also catches "f.u.c.k", "1d10t" and common Hindi abuse. Then that filter decides alone, and the message carries `"checked_by": "filter"`.

## Accounts

Passwords are stored as Argon2id hashes with OWASP's minimum settings (19 MB, two rounds). One thread does all hashing, so many sign-ups at once can't use up the memory or the CPU. Accounts from before 26 December had PBKDF2 hashes and get a new hash at their next login. Sign-up has no role field, and a request that sends one is rejected. The role is read from the database on every request, never from the token. Ten wrong passwords lock an email for five minutes.

## Two servers (G1)

Set `REDIS_URL` on every server, `SIMULATOR_ENABLED=false` on all but one, and `PAUSE_MINUTES=0`.

- Each server passes balls, chat and AI text to the others through Redis pub/sub, marked with its own ID so it can ignore its own echo.
- Redis can lose messages, so it is only used for speed. A gap in `seq` closes the fan's connection with code 1013, and the reconnect fills it from Postgres.
- `tests/bonus.py` runs two servers and checks that fans on both get the same balls in both directions.

## Always on, for free

Render stops a free server after 15 minutes without visitors, and starting it again takes about a minute. So the server visits its own address every 10 minutes. The match itself pauses when nobody has used the site for 15 minutes, because free database hours are limited: at the smallest size Neon's free plan covers about 400 hours a month. The next visitor starts the match again within one ball.

A forgotten tab would keep the match running all the same, so the page hangs up after 30 minutes in the background. Outgoing data is limited too: Render's free plan includes 5 GB a month. One ball costs 2.4 KB on its way to the database and 1.25 KB for each fan who is watching. A month with 8 hours of play a day therefore needs 0.9 GB for the database, and 0.45 GB for each fan who watches all of it.

## What breaks first at 100,000 fans

Measured with this code on a test machine:

| | Result |
|---|---|
| CPU | About 55 microseconds per fan per ball |
| Memory | About 40 KB per fan |
| A tenth of a core (Render's free plan) | 1,000 fans get each ball within 0.3 s. At 1,500 it takes up to 2.2 s |

1. **CPU for sending breaks first.** One Python process uses one core. 100,000 fans need about 5.5 seconds of CPU per ball, and there is one second. So at least 6 to 10 processes behind a load balancer, connected through Redis. The database does not notice: it gets one small transaction per ball, however many fans there are, and replays come from memory.
2. **Then the prediction lock.** All predictions for a match go through one row lock, one after the other. Tens of thousands in one over would need a queue that saves them in batches before the over starts.
3. **Then the network.** 1.25 KB per ball to 100,000 fans is 125 MB every 2.5 seconds. Smaller messages would come next.
4. **Everyone arriving at once.** After a network failure all fans return together. The page already waits a random time that grows with each failed try. For the start of a big match, the page's files belong on a CDN, so that the servers only send balls.

## What broke, and what changed

The same tests before and after, with the server limited to a tenth of a CPU core and 50 fans watching.

| Problem | Before | Fix | After |
|---|---|---|---|
| One request for the full history (3,400 balls) | Live balls up to 24 s late | History in memory as ready-made text, sent in pieces | 0.04 s |
| 10 sign-ups at the same moment | Live balls up to 2.2 s late, slowest sign-up 67 s | Argon2id on one thread instead of PBKDF2 with 600,000 rounds | 0.1 s, slowest sign-up 3.5 s |
| 50 fans who all start from ball 0 | Not caught up after 45 s | The same history, and no WebSocket compression | 16 s |
| 30 people open the page together | Live balls up to 1.4 s late, the last page live after 25 s | Page files from memory, and one request for everything the page needs | 0.2 s, last page live after 4 s |

## Trade-offs

- **SQL in threads, not an async driver.** The code is easier to read and test. There is only one small transaction per ball, so it is fast enough.
- **The full history is kept.** The brief asks for every ball after `seq`. A ball takes 1.4 KB in Postgres, so a match that ran day and night would add 50 MB a day. The pause keeps that small. The price is paid by a client that asks for everything: 11 MB for the first 9,000 balls. If matches had to stay for months, old ones would move to compressed files.
- **Chat stays open without AI.** A cleverly worded insult could get through while no AI answers. Closing the chat for every fan would be worse.
- **The AI doesn't see the match situation.** It can't write "what a moment to hit a six". In return, a line is never wrong and never late, and code adds the milestones.
- **The commentary check is strict.** Only about one in three good new lines passes it. A dull repeat is better than a clumsy or untrue line, and the picked lines already give enough variety for a whole match.
- **Sign-in tokens live in the browser's local storage,** so a fan stays signed in. A foreign script could read them there. So the page's security policy only lets our own scripts run, and text from fans is never inserted as HTML.
- **One free server.** Everything a fan needs is in one process, which is simple and fast. Growing means more processes and Redis, which is built and tested.
