// Small helpers for building the page. Text is always set as text, never as HTML,
// so a chat message or a name can't inject code.

export const $ = (id) => document.getElementById(id);

export function el(tag, options = {}, ...children) {
  const { class: name, ...rest } = options;
  const node = document.createElement(tag);
  if (name) node.className = name;
  for (const [key, value] of Object.entries(rest)) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value != null && value !== false) node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.filter((child) => child != null && child !== false));
  return node;
}

export const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;

export const clock = (time) => new Date(time).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

// How a ball is written in a scorer's book.
export function symbol(ball) {
  if (ball.wicket) return "W";
  if (ball.extra) return ball.extra === "wide" ? "wd" : "nb";
  return ball.bat_runs === 0 ? "\u2022" : String(ball.bat_runs);
}

export function ballKind(ball) {
  if (ball.wicket) return "wicket";
  if (ball.extra) return "extra";
  return { 0: "dot", 4: "four", 6: "six" }[ball.bat_runs] ?? "run";
}

export function announce(text) {
  $("announcer").textContent = text;
}
