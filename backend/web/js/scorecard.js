// Both innings in full, with a runs-per-over chart. Also works offline from the saved copy.

import { match, on } from "./match.js";
import { $, el } from "./dom.js";

export function startScorecard() {
  on("info", draw);
}

function draw() {
  const cards = [...(match.info?.scorecards ?? [])].reverse(); // the innings being played comes first
  if (!cards.length) return;
  $("scorecards").replaceChildren(
    ...(match.info.last_result ? [el("p", { class: "hint" }, `Last match: ${match.info.last_result}.`)] : []),
    ...cards.map(innings));
}

function innings(card) {
  const colour = match.info.teams.find((team) => team.name === card.team)?.colour;
  return el("article", { class: "innings", style: colour && `--team:${colour}` },
    el("h3", {}, el("span", {}, card.team), el("b", {}, `${card.runs}/${card.wickets}`), el("span", {}, `${card.overs} overs`)),
    chart(card),
    table(["Batter", "R", "B", "4s", "6s", "SR"], card.batters.map((batter) => [
      el("span", {}, el("b", {}, batter.name),
        el("small", {}, batter.out ?? (batter.name === card.striker && !card.complete ? "on strike" : "not out"))),
      el("b", {}, String(batter.runs)), batter.balls, batter.fours, batter.sixes,
      batter.balls ? (100 * batter.runs / batter.balls).toFixed(0) : "0"])),
    el("p", { class: "hint" }, `Extras ${card.extras}. Run rate ${card.rate.toFixed(2)}.` +
      (card.complete || !card.partnership ? "" : ` Partnership ${card.partnership.runs} off ${card.partnership.balls}.`)),
    table(["Bowler", "O", "R", "W", "Econ"], card.bowlers.map((bowler) => [
      el("b", {}, bowler.name), `${Math.floor(bowler.balls / 6)}.${bowler.balls % 6}`, bowler.runs,
      el("b", {}, String(bowler.wickets)), bowler.balls ? (bowler.runs * 6 / bowler.balls).toFixed(2) : "0.00"])));
}

function table(headings, rows) {
  const cell = (value, place, tag) => el(tag, tag === "th" ? { scope: "col" } : {}, value instanceof Node ? value : String(value));
  return el("table", {},
    el("thead", {}, el("tr", {}, ...headings.map((text, place) => cell(text, place, "th")))),
    el("tbody", {}, ...rows.map((row) => el("tr", {}, ...row.map((value, place) => cell(value, place, "td"))))));
}

// One bar per over. A dot above the bar is a wicket.
function chart(card) {
  const overs = card.over_by_over, most = Math.max(12, ...overs.map(([runs]) => runs));
  return el("div", { class: "chart", role: "img", "aria-label": `Runs in each over: ${overs.map(([runs]) => runs).join(", ")}` },
    ...Array.from({ length: 20 }, (_, over) => {
      const [runs, wickets] = overs[over] ?? [0, 0];
      return el("span", { class: over < overs.length ? "column-bar" : "column-bar todo" },
        el("i", {}, "\u25CF".repeat(Math.min(3, wickets))), over < overs.length && el("em", {}, String(runs)),
        el("u", { style: `height:${(runs / most) * 74}%` }));
    }));
}
