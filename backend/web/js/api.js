// Talks to the server, and remembers who is signed in.

const KEY = "krikbuzz-session";
let session = read(KEY);
const listeners = [];

export function read(key) {
  try { return JSON.parse(localStorage.getItem(key)); } catch { return null; }
}

export function save(key, value) {
  try {
    if (value == null) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(value));
  } catch { /* private browsing: the page still works, it just forgets */ }
}

export const user = () => session?.user ?? null;
export const onUserChange = (listener) => listeners.push(listener);

function setSession(value) {
  session = value;
  save(KEY, value);
  listeners.forEach((listener) => listener(user()));
}

async function request(path, body, seconds, method = body ? "POST" : "GET") {
  const response = await fetch(path, {
    method,
    signal: AbortSignal.timeout(seconds * 1000),
    headers: {
      ...(body && { "Content-Type": "application/json" }),
      ...(session && { Authorization: `Bearer ${session.token}` }),
    },
    body: body && JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const text = typeof data.detail === "string" ? data.detail
      : response.status === 422 ? "Please check what you typed." : "The server had a problem. Try again.";
    throw Object.assign(new Error(text), { status: response.status });
  }
  return data;
}

// Every call goes through here. A guest whose sign-in ran out is signed in again quietly.
export async function api(path, body, seconds = 12, method = undefined) {
  try {
    return await request(path, body, seconds, method);
  } catch (error) {
    if (error.status === 401 && session) {
      const guest = session.guest;
      setSession(null);
      if (guest) {
        await signIn(guest.email, guest.password, guest);
        return request(path, body, seconds, method);
      }
    }
    if (error.status) throw error;
    throw new Error(navigator.onLine ? "The server did not answer. Try again." : "You're offline.");
  }
}

async function signIn(email, password, guest) {
  const data = await request("/api/auth/login", { email, password }, 20);
  setSession({ ...data, guest });
}

export const signInWithEmail = (email, password) => signIn(email, password);

export async function signUp(name, email, password, guest) {
  const data = await request("/api/auth/signup", { name, email, password }, 20);
  setSession({ ...data, guest });
}

// A guest is a normal fan account with a random email and password, kept in this browser only.
export function signUpGuest(name) {
  const random = crypto.getRandomValues(new Uint32Array(4)).join("");
  const guest = { email: `guest-${random}@guest.krikbuzz.live`, password: `guest-${random}` };
  return signUp(name, guest.email, guest.password, guest);
}

export const signOut = () => setSession(null);
