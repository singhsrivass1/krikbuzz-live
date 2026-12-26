// Sign in, or play as a guest with just a name.

import { api, onUserChange, signInWithEmail, signOut, signUp, signUpGuest, user } from "./api.js";
import { $ } from "./dom.js";

let afterSignIn = null;

export function startAccount() {
  $("account-button").addEventListener("click", () => open());
  $("guest-form").addEventListener("submit", (event) => submit(event, () => signUpGuest($("guest-name").value.trim())));
  $("email-form").addEventListener("submit", (event) => submit(event, () => {
    const email = $("email").value.trim(), password = $("password").value, name = $("new-name").value.trim();
    if (event.submitter?.value !== "signup") return signInWithEmail(email, password);
    if (!name) throw new Error("Add a name for your new account.");
    return signUp(name, email, password);
  }));
  $("sign-out").addEventListener("click", () => { signOut(); $("account").close(); });
  $("add-ball").addEventListener("click", async () => {
    $("account-error").textContent = "";
    try { await api("/api/matches/demo/simulate", {}); } catch (error) { $("account-error").textContent = error.message; }
  });
  $("account").addEventListener("close", () => { afterSignIn = null; });
  onUserChange(draw);
  draw(user());
}

// Actions that need an account call this. The action runs right after signing in.
export function withAccount(action) {
  if (user()) return action();
  open();
  afterSignIn = action;
}

function open() {
  $("account-error").textContent = "";
  if (!$("account").open) $("account").showModal();
}

async function submit(event, work) {
  event.preventDefault();
  const button = event.submitter ?? event.target.querySelector("button");
  button.disabled = true;
  $("account-error").textContent = "";
  try {
    await work();
    const next = afterSignIn;
    event.target.reset();
    $("account").close();
    next?.();
  } catch (error) {
    $("account-error").textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

function draw(who) {
  $("account-button").textContent = who ? who.name : "Sign in";
  $("signed-out").hidden = Boolean(who);
  $("signed-in").hidden = !who;
  $("hello").textContent = who ? `Signed in as ${who.name}` : "";
  $("add-ball").hidden = who?.role !== "admin";
}
