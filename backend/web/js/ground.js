// The ground, seen from above, with a line for every shot of the current over.
// The bowler runs in from the top. For a right-handed batter the off side is on the right.

import { $ } from "./dom.js";

const SVG = "http://www.w3.org/2000/svg";
const CENTRE = 200, ROPE = 186;
const BATTER = { x: 200, y: 228 };

// Degrees clockwise from straight back over the bowler's head.
const ANGLES = {
  "long-off": 20, "mid-off": 26, "extra cover": 48, "deep cover": 62, cover: 66, point: 94,
  "third man": 150, "fine leg": 208, "deep square leg": 258, "square leg": 266, "deep mid-wicket": 300,
  "mid-wicket": 306, "mid-on": 334, "long-on": 340,
};
const REACH = { 0: 0.3, 1: 0.62, 2: 0.8, 3: 0.9, 4: 1, 6: 1.12 }; // share of the way to the rope

const calm = matchMedia("(prefers-reduced-motion: reduce)");
let shots;

function shape(tag, attributes, parent) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  parent.append(node);
  return node;
}

export function drawGround() {
  const ground = $("ground");
  shape("circle", { cx: CENTRE, cy: CENTRE, r: 198, class: "outside" }, ground);
  shape("circle", { cx: CENTRE, cy: CENTRE, r: ROPE, class: "grass" }, ground);
  // Mown bands, cut to the shape of the field.
  const clip = shape("clipPath", { id: "field" }, ground);
  shape("circle", { cx: CENTRE, cy: CENTRE, r: ROPE }, clip);
  const bands = shape("g", { "clip-path": "url(#field)" }, ground);
  for (let y = 14; y < 400; y += 62) shape("rect", { x: 0, y, width: 400, height: 31, class: "band" }, bands);
  shape("circle", { cx: CENTRE, cy: CENTRE, r: ROPE, class: "rope" }, ground);
  shape("ellipse", { cx: CENTRE, cy: CENTRE, rx: 88, ry: 104, class: "ring" }, ground);
  shape("rect", { x: 191, y: 164, width: 18, height: 72, class: "pitch" }, ground);
  for (const y of [170, 230]) shape("path", { d: `M193 ${y}h14`, class: "crease-line" }, ground);
  shots = shape("g", { class: "shots" }, ground);
}

// Where a shot stops, measured along its angle from the batter to the rope.
function landing(zone, share) {
  const angle = (ANGLES[zone] ?? 0) * Math.PI / 180;
  const dx = Math.sin(angle), dy = -Math.cos(angle);
  const fromCentre = BATTER.y - CENTRE;
  const toRope = -fromCentre * dy + Math.sqrt((fromCentre * dy) ** 2 + ROPE ** 2 - fromCentre ** 2);
  return { x: BATTER.x + dx * toRope * share, y: BATTER.y + dy * toRope * share };
}

export function clearShots() {
  shots.replaceChildren();
}

export function drawShot(ball, animate) {
  shots.querySelectorAll(".newest").forEach((node) => node.classList.remove("newest"));
  if (ball.extra || !ball.zone) return; // wides, no-balls and bowled batters: nothing to draw
  const caught = Boolean(ball.wicket);
  const end = landing(ball.zone, caught ? 0.86 : REACH[ball.bat_runs]);
  // Sixes and catches go through the air, so their line bends.
  const high = ball.bat_runs === 6 || caught;
  const bend = high ? { x: (BATTER.x + end.x) / 2 + (end.y - BATTER.y) * 0.16, y: (BATTER.y + end.y) / 2 - (end.x - BATTER.x) * 0.16 } : null;
  const d = bend ? `M${BATTER.x} ${BATTER.y}Q${bend.x} ${bend.y} ${end.x} ${end.y}` : `M${BATTER.x} ${BATTER.y}L${end.x} ${end.y}`;
  const kind = caught ? "caught" : `runs-${ball.bat_runs}`;
  const line = shape("path", { d, class: `shot newest ${kind}` }, shots);
  const mark = caught
    ? shape("path", { d: `M${end.x - 6} ${end.y - 6}l12 12m0-12l-12 12`, class: "cross newest" }, shots)
    : shape("circle", { cx: end.x, cy: end.y, r: ball.bat_runs >= 4 ? 7 : 4, class: `mark newest ${kind}` }, shots);
  if (!animate || calm.matches || document.hidden) return;
  const length = line.getTotalLength(), time = high ? 900 : 550;
  line.animate([{ strokeDasharray: length, strokeDashoffset: length }, { strokeDasharray: length, strokeDashoffset: 0 }],
               { duration: time, easing: "cubic-bezier(.2,.7,.3,1)" });
  mark.animate([{ opacity: 0 }, { opacity: 0, offset: 0.99 }, { opacity: 1 }], { duration: time });
}
