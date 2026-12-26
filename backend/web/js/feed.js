// Ball-by-ball commentary, newest first, with the innings summary on top.

import { api } from "./api.js";
import { addInsight, match, on } from "./match.js";
import { chip, words } from "./hero.js";
import { $, el, plural } from "./dom.js";

const ROWS = 90;
const onlyKey = () => $("key-only").checked;
const isKey = (ball) => ball.wicket || ball.bat_runs >= 4;

export function startFeed() {
  on("reset", () => $("feed").replaceChildren());
  on("ball", ({ ball }) => {
    add(ball);
    if (ball.summary) drawSummary({ ...ball, ball_seq: ball.seq });
  });
  on("words", (ball) => { const old = document.getElementById(`ball-${ball.seq}`); old?.replaceWith(row(ball)); });
  on("summary", drawSummary);
  on("connected", loadWords);
  $("key-only").addEventListener("change", () => {
    $("feed").replaceChildren();
    match.balls.forEach(add);
    if (!$("feed").children.length) {
      $("feed").append(el("li", { class: "empty" }, "No wickets or boundaries in the last few overs."));
    }
  });
}

function add(ball) {
  if (onlyKey() && !isKey(ball)) return;
  const feed = $("feed");
  feed.querySelector(".empty")?.remove();
  feed.prepend(row(ball));
  if (ball.over_finished && !onlyKey()) feed.prepend(endOfOver(ball));
  while (feed.children.length > ROWS) feed.lastChild.remove();
}

function row(ball) {
  return el("li", { id: `ball-${ball.seq}`, class: ball.wicket ? "wicket" : null },
    el("span", { class: "when" }, `${ball.over}.${ball.ball}`), chip(ball),
    el("p", {}, el("span", { class: "sr-only" }, `${words(ball)}. `), ball.commentary, " ",
      ball.commentary_source !== "fallback" && el("small", { title: "The words are by AI. Every name and number comes from the ball data." }, "AI")));
}

function endOfOver(ball) {
  const { batting_team: team, runs, wickets } = ball.scoreboard;
  const short = match.info.teams.find((item) => item.name === team)?.short ?? team;
  return el("li", { class: "over-end" }, el("b", {}, `End of over ${ball.over + 1}`),
    el("span", {}, plural(ball.over_runs, "run")), el("span", {}, `${short} ${runs}/${wickets}`));
}

// After connecting: the AI's words for the balls on this page, and the newest innings summary.
async function loadWords() {
  try {
    const [{ insights }, { summaries }] = await Promise.all([
      api(`/api/matches/demo/insights?since=${Math.max(0, match.info.seq - 60)}&limit=200`), api("/api/matches/demo/summaries")]);
    insights.forEach((insight) => addInsight({ ...insight, summary: null }));
    if (summaries.length) drawSummary(summaries[0]);
  } catch { /* new balls bring their own */ }
}

let shown = 0;
const SOURCES = { groq_selection: "Highlights picked by AI. Every number comes from the ball data.",
                  cached_order: "Highlights in an order picked by AI. Every number comes from the ball data." };

function drawSummary({ ball_seq: seq, innings, summary, summary_source: source }) {
  if (seq < shown) return;
  shown = seq;
  const team = match.info.teams[innings - 1]?.name; // the first team in the list always bats first
  $("summary").replaceChildren(el("article", { class: "summary" },
    el("h3", {}, team ? `Last innings: ${team}` : "The last innings"),
    el("ul", {}, ...summary.map((text) => el("li", {}, text))),
    el("small", {}, SOURCES[source] ?? "From the ball data.")));
}
