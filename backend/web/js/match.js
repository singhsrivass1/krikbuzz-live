// The match as this page knows it: one scorecard, then every ball over the WebSocket.
//
// `seq` is the last ball we applied. After a lost connection we send it back as "since",
// and the server first sends every ball we missed, in order.

import { api, read, save } from "./api.js";

const SAVED = "krikbuzz-last-match";
const KEEP = 150; // balls kept for the commentary
const TOO_LONG_AWAY = 60 * 60_000; // after an hour, start again from the current score instead of replaying it all
const FORGOTTEN = 30 * 60_000; // after half an hour in the background, a tab hangs up

export const match = { seq: 0, info: null, balls: [], state: "loading", savedAt: null, listening: false };

const listeners = {};
export const on = (event, listener) => (listeners[event] ??= []).push(listener);
const emit = (event, value) => (listeners[event] ?? []).forEach((listener) => listener(value));

let socket, retryTimer, retries = 0, saveTimer, drawTimer, forgottenTimer, lastBallAt = 0;

export function start() {
  const saved = read(SAVED); // shows a scorecard at once, also with no network
  if (saved) {
    match.savedAt = saved.at;
    try { show(saved.info, saved.balls); } catch { /* saved by another version of this page */ }
  }
  addEventListener("online", reconnectNow);
  addEventListener("offline", () => { setState("offline"); socket?.close(); });
  document.addEventListener("visibilitychange", () => {
    watchForForgottenTab();
    if (!document.hidden && match.state !== "live") reconnectNow();
  });
  watchForForgottenTab(); // it may have been opened in the background
  load();
}

// A forgotten tab would keep the match running day and night, until the free database hours are used up.
// When the fan comes back, the missed balls are replayed as after any lost connection.
function watchForForgottenTab() {
  clearInterval(forgottenTimer);
  if (document.hidden) forgottenTimer = setInterval(() => {
    if (match.listening) return; // somebody hears the commentary
    hangUp();
    setState("reconnecting");
  }, FORGOTTEN);
}

function hangUp() {
  clearTimeout(retryTimer);
  const old = socket;
  socket = null; // so that closing it doesn't start a new connection
  old?.close();
}

function setState(state) {
  if (state === match.state) return;
  match.state = state;
  emit("state", state);
}

// Draw the match as it stood at one moment. Later balls are added to this by addBall().
function show(info, balls) {
  match.info = info;
  match.balls = balls;
  emit("reset");
  emit("info");
  emit("summary", info.summary);
  balls.forEach((ball) => emit("ball", { ball, old: true, quiet: true }));
}

// Step 1: the full scorecard as it stands now, with the last 40 balls.
async function load() {
  clearTimeout(retryTimer);
  const slow = setTimeout(() => match.state !== "offline" && setState("waking"), 4000);
  try {
    const { balls, ...info } = await api("/api/matches/demo/scorecard", null, 75); // a server that was asleep needs up to a minute
    match.seq = info.seq;
    show(info, balls);
    connect();
  } catch {
    setState(navigator.onLine ? "waking" : "offline");
    retry(load);
  } finally {
    clearTimeout(slow);
  }
}

// Step 2: the live connection.
function connect() {
  clearTimeout(retryTimer);
  if (lastBallAt && Date.now() - lastBallAt > TOO_LONG_AWAY) {
    lastBallAt = 0;
    return load();
  }
  const address = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`;
  const mine = socket = new WebSocket(`${address}?matchId=demo&since=${match.seq}`);
  mine.onopen = () => {
    retries = 0;
    setState("live");
    emit("connected");
  };
  mine.onmessage = (event) => mine === socket && receive(JSON.parse(event.data));
  mine.onclose = () => {
    if (mine !== socket) return;
    setState(navigator.onLine ? "reconnecting" : "offline");
    retry(connect);
  };
}

function retry(step) {
  // Wait longer after each failure, with some randomness so fans don't all return together.
  const wait = Math.min(10_000, 500 * 2 ** retries++) * (0.5 + Math.random() / 2);
  retryTimer = setTimeout(step, wait);
}

function reconnectNow() {
  if (socket?.readyState <= WebSocket.OPEN) return; // connected, or already connecting
  retries = 0;
  if (match.seq && match.balls.length) connect();
  else load();
}

function receive(message) {
  if (message.type === "ball") addBall(message);
  else if (message.type === "summary") setSummary(message); // the AI has picked the highlights of an innings
  else emit(message.type, message); // chat
}

function setSummary(summary) {
  if (summary.ball_seq < (match.info.summary?.ball_seq ?? 0)) return; // a newer innings has ended since
  match.info.summary = summary;
  emit("summary", summary);
}

function addBall(ball) {
  if (ball.seq <= match.seq) { // the server never sends a ball twice, so it has started counting from 1 again
    hangUp();
    return load();
  }
  if (ball.seq !== match.seq + 1) return socket.close(); // a gap: reconnect, and the server sends what is missing
  const burst = Date.now() - lastBallAt < 300; // missed balls arrive together
  lastBallAt = Date.now();
  match.seq = ball.seq;
  match.balls.push(ball);
  if (match.balls.length > KEEP) match.balls.shift();
  applyToCard(ball);
  emit("ball", { ball, old: false, quiet: burst }); // quiet: no animation and no voice for this one
  if (ball.summary) setSummary({ ball_seq: ball.seq, innings: ball.innings, summary: ball.summary, summary_source: ball.summary_source });
  drawSoon();
  saveSoon();
}

// Draws once, however many balls arrived together. It uses a timer because a tab in the background
// gets no animation frames, and its title should still show the score.
function drawSoon() {
  drawTimer ??= setTimeout(() => { drawTimer = null; emit("info"); }, 16);
}

export const currentCard = () => match.info?.scorecards.at(-1);
export const ballsBowled = (overs) => { const [full, balls] = String(overs).split("."); return full * 6 + Number(balls); };

function find(list, name, fresh) {
  let item = list.find((other) => other.name === name);
  if (!item) list.push(item = { name, ...fresh });
  return item;
}

const NEW_BATTER = { runs: 0, balls: 0, fours: 0, sixes: 0, out: null };

function applyToCard(ball) {
  const { info } = match, board = ball.scoreboard, newMatch = info.cycle !== ball.cycle;
  let card = currentCard();
  if (newMatch || card.innings !== ball.innings) {
    card = { innings: ball.innings, team: board.batting_team, extras: 0, batters: [], bowlers: [], over_by_over: [],
             partnership: { runs: 0, balls: 0 } };
    info.scorecards = newMatch ? [card] : [info.scorecards[0], card];
    if (newMatch) Object.assign(info, { cycle: ball.cycle, last_result: info.result });
  }
  const batter = find(card.batters, ball.batter, NEW_BATTER), faced = ball.extra !== "wide";
  batter.runs += ball.bat_runs;
  if (faced) batter.balls += 1;
  if (ball.bat_runs === 4) batter.fours += 1;
  if (ball.bat_runs === 6) batter.sixes += 1;
  if (ball.wicket) batter.out = ball.how_out;
  const bowler = find(card.bowlers, ball.bowler, { runs: 0, balls: 0, wickets: 0 });
  bowler.runs += ball.runs;
  if (ball.legal) bowler.balls += 1;
  if (ball.wicket) bowler.wickets += 1;
  card.extras += ball.runs - ball.bat_runs;
  card.partnership = ball.wicket ? { runs: 0, balls: 0 }
    : { runs: card.partnership.runs + ball.runs, balls: card.partnership.balls + (faced ? 1 : 0) };
  const before = card.over_by_over[ball.over] ?? [0, 0];
  card.over_by_over[ball.over] = [ball.over_runs, before[1] + (ball.wicket ? 1 : 0)];
  [card.striker, card.non_striker] = ball.crease;
  ball.crease.forEach((name) => find(card.batters, name, NEW_BATTER));
  Object.assign(card, { runs: board.runs, wickets: board.wickets, overs: board.overs, rate: board.run_rate,
                        target: board.target, complete: board.complete });
  Object.assign(info, { seq: ball.seq, innings: ball.innings, next_over: ball.prediction_window, result: ball.result ?? null });
  if (ball.leaderboard) info.standings = { cycle: ball.cycle, leaderboard: ball.leaderboard }; // at the end of an over
}

function saveSoon() {
  saveTimer ??= setTimeout(() => {
    saveTimer = null;
    match.savedAt = Date.now();
    save(SAVED, { info: match.info, balls: match.balls.slice(-30), at: match.savedAt });
  }, 1000);
}
