// Predict the runs in the next over, and see who is leading.

import { api, onUserChange, user } from "./api.js";
import { withAccount } from "./account.js";
import { ballsBowled, currentCard, match, on } from "./match.js";
import { $, el, plural } from "./dom.js";

let picks = new Map(); // "cycle-innings-over" -> { bucket, points, void }
let drawn = "", busy = false, hintText = "";

const keyOf = (item) => `${item.cycle}-${item.innings}-${item.over}`;
const label = (bucket) => bucket.replace("-", "\u2013");

export function startPredict() {
  $("buckets").addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (button) withAccount(() => pick(button.dataset.bucket));
  });
  on("info", draw);
  on("connected", refresh);
  on("ball", ({ ball, old }) => { if (!old && ball.over_finished) showResult(ball); });
  onUserChange(() => { picks = new Map(); refresh(); });
}

// The fan's own picks, after connecting and after signing in.
async function refresh() {
  if (user()) {
    try {
      const { predictions } = await api("/api/matches/demo/predictions");
      picks = new Map(predictions.map((item) => [keyOf(item), item]));
    } catch { /* the page still works, and a second pick for the same over is refused by the server */ }
  }
  draw();
}

async function pick(bucket) {
  const target = match.info?.next_over;
  if (!target || busy || picks.has(keyOf(target))) return;
  if (user().role !== "fan") return hint("Only fans can predict. Sign in as a fan, or play as a guest.");
  busy = true;
  hint("Saving your pick");
  try {
    const saved = await api("/api/matches/demo/predictions", { ...target, bucket });
    picks.set(keyOf(saved), saved);
    hint("");
  } catch (error) {
    hint(error.status === 409 ? "That over just started, so its predictions are locked. Pick the next one." : error.message);
  } finally {
    busy = false;
    draw();
  }
}

function hint(text) {
  hintText = text;
  drawHint();
}

function draw() {
  const target = match.info?.next_over;
  if (!target) return;
  const mine = picks.get(keyOf(target)), offline = match.state === "offline";
  const newMatch = target.cycle !== match.info.cycle, newInnings = !newMatch && target.innings !== match.info.innings;
  $("predict-text").textContent = `How many runs in over ${target.over + 1}${newMatch ? " of the next match" : newInnings ? " of the next innings" : ""}? ` +
    (mine ? "" : `Locks when the over starts${ballsLeft()}.`);
  for (const button of $("buckets").children) {
    button.disabled = Boolean(mine) || busy || offline;
    button.setAttribute("aria-pressed", mine?.bucket === button.dataset.bucket);
  }
  if (mine) hintText = "";
  drawHint();
  drawTable();
}

function ballsLeft() {
  const legal = ballsBowled(currentCard()?.overs ?? "0.0") % 6;
  return legal ? `, ${plural(6 - legal, "ball")} from now` : "";
}

function drawHint() {
  const mine = match.info && picks.get(keyOf(match.info.next_over));
  $("predict-hint").textContent = hintText || (mine ? `Locked: ${label(mine.bucket)} runs. Good luck.`
    : "10 points for the right answer, 3 for the one next to it.");
}

function showResult(ball) {
  const mine = picks.get(keyOf(ball));
  if (!mine) return;
  const order = ["0-5", "6-10", "11+"];
  const points = { 0: 10, 1: 3, 2: 0 }[Math.abs(order.indexOf(mine.bucket) - order.indexOf(ball.result_bucket))];
  hint(`Over ${ball.over + 1} went for ${plural(ball.over_runs, "run")}. You picked ${label(mine.bucket)}: ${points ? `+${points} points` : "no points this time"}.`);
}

function drawTable() {
  const { cycle, standings } = match.info, me = user()?.id;
  const wanted = JSON.stringify([standings, cycle, me]);
  if (wanted === drawn) return;
  drawn = wanted;
  const rows = standings.leaderboard.map((row, place) => ({ ...row, rank: place + 1 }));
  const shown = rows.slice(0, 10), mine = rows.find((row) => row.user_id === me);
  if (mine && !shown.includes(mine)) shown.push(mine);
  const last = rows.length > 0 && standings.cycle < cycle;
  $("board").replaceChildren(
    ...(last ? [el("p", { class: "hint" }, "Final table of the last match. Predict an over to start the new one.")] : []),
    rows.length
      ? el("ol", { class: "board" }, ...shown.map((row) => el("li", { class: row.user_id === me ? "me" : null },
          el("span", { class: "rank" }, String(row.rank)), el("span", { class: "name" }, row.name),
          el("span", { class: "overs" }, plural(row.scored, "over")), el("b", {}, `${row.points} pts`))))
      : el("p", { class: "empty" }, "No points in this match yet. Predict the next over to lead the table."));
}
