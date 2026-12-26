"""Use the page like a fan would, in a real browser: python -m tests.browser_ui chromium

It starts its own server with a fake AI, so no key and no internet are needed.
Run it with webkit as well, which is Safari's engine.
"""
import socket
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import httpx
import uvicorn
from playwright.sync_api import expect, sync_playwright

from app.config import Settings
from app.main import create_app
from app.store import append_ball, seed_demo
from tests.fake_ai import FakeAI

PHONES, LAPTOPS = (320, 360, 390, 430, 768, 999), (1000, 1024, 1280, 1440, 1920)
ADMIN = {"email": "admin@example.test", "password": "fixture-admin-password"}

# Runs before the page's own scripts: remembers every socket, and stands in for the microphone and the loudspeaker.
STAND_INS = """
window.sockets = [];
window.WebSocket = class extends WebSocket { constructor(url) { super(url); sockets.push(this); } };
window.SpeechRecognition = class {
  start() { setTimeout(() => { this.onresult({ results: [[{ transcript: "what is the score" }]] }); this.onend(); }, 100); }
  stop() {}
};
window.spoken = [];
if (window.speechSynthesis) Object.getPrototypeOf(speechSynthesis).speak = (voice) => spoken.push(voice.text);
"""
# Delivers a wicket to the service worker as a push service would, and returns the notification it shows.
WICKET_PUSH = """async () => {
  let shown;
  const registration = self.registration, original = registration.showNotification;
  registration.showNotification = async (title, options) => { shown = [title, options.body, options.tag]; };
  try {
    const event = new PushEvent("push", { data: JSON.stringify({ seq: 42, body: "Demo 44/1" }) });
    let work;
    event.waitUntil = (promise) => { work = promise; };
    self.dispatchEvent(event);
    await work;
  } finally { registration.showNotification = original; }
  return shown;
}"""


def ai_reply(system, facts):
    if "Classify" in system:
        return {"block": False}
    return {"lookups": []} if "lookups" in facts else {"picks": [0, 1, 2]}


class Fan:
    """One browser window, with short names for the things a fan does."""

    def __init__(self, browser, address, **options):
        self.context = browser.new_context(**options)
        self.context.add_init_script(STAND_INS)
        self.page, self.errors = self.context.new_page(), []
        self.page.set_default_timeout(8000)
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.on("console", lambda line: "Security Policy" in line.text and self.errors.append(line.text))
        self.page.goto(address, timeout=95_000)  # the live site may have to wake up first
        self.is_live()

    def is_live(self):
        expect(self.page.locator("#status")).to_have_attribute("data-state", "live", timeout=95_000)

    def go(self, view):
        self.page.locator(f"[data-go={view}]:visible").click()

    def balls(self):
        return [int(name.removeprefix("ball-")) for name in
                self.page.evaluate("[...document.querySelectorAll('#feed li[id]')].map((row) => row.id)")]

    def sees_balls(self, count):
        expect(self.page.locator("#feed li[id]")).to_have_count(count)
        assert self.balls() == list(range(count, 0, -1)), self.balls()

    def ask(self, question):
        self.page.fill("#ask-text", question)
        self.page.click("#ask-form [type=submit]")

    def say(self, text):
        self.page.fill("#chat-text", text)
        self.page.click("#chat-form button")

    def sign_in(self, email, password, new_name=None):
        self.page.click("#account-button")
        self.page.click("#account summary")
        self.page.fill("#email", email)
        self.page.fill("#password", password)
        self.page.fill("#new-name", new_name or "")
        self.page.click(f"#email-form [value={'signup' if new_name else 'login'}]")
        expect(self.page.locator("#account")).to_be_hidden()


def check_layout(fan, engine):
    page = fan.page
    for width in PHONES + LAPTOPS:
        page.set_viewport_size({"width": width, "height": 720})
        for view in ("card", "chat", "ask", "live", *(["predict"] if width in PHONES else ["leaders"])):
            fan.go(view)
            expect(page.locator(f"#{view}")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"{view} scrolls sideways at {width}"
        fan.go("chat")
        expect(page.locator("#chat-form button")).to_be_in_viewport(ratio=1)  # never hidden below the fold
        fan.go("live")
        page.screenshot(path=f"{engine}-{width}.png")
    page.set_viewport_size({"width": 390, "height": 844})
    print("ok  layout at", *PHONES, *LAPTOPS)


def play(address, engine):
    with sync_playwright() as playwright, httpx.Client(base_url=address, trust_env=False) as api:
        browser = getattr(playwright, engine).launch()
        fan = Fan(browser, address, viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
        page = fan.page
        fan.sees_balls(12)
        check_layout(fan, engine)
        page.check("#key-only")
        expect(page.locator("#feed li[id]")).to_have_count(4)
        page.uncheck("#key-only")
        fan.sees_balls(12)

        fan.sign_in("fan@example.test", "fixture-test-password", new_name="Test Fan")
        expect(page.locator("#account-button")).to_have_text("Test Fan")
        friend = Fan(browser, address, viewport={"width": 1280, "height": 720})
        for person in (fan, friend):
            if person is fan:
                fan.go("predict")
            person.page.click("[data-bucket='6-10']")
            if person is friend:  # signing in as a guest asks for a name only, and then finishes the prediction
                person.page.fill("#guest-name", "Asha")
                person.page.click("#guest-form button")
            expect(person.page.locator("#predict-hint")).to_contain_text("Locked")
        print("ok  email account, guest, and both predictions locked")

        fan.go("ask")
        page.click("#suggestions button")
        expect(page.locator("#answers li").first).to_contain_text("Arjun Rao")
        fan.ask("invent the final score 777")
        expect(page.locator("#answers li").first).to_contain_text("I can't answer that")
        page.click("#mic")
        expect(page.locator("#answers li").first).to_contain_text("what is the score")
        expect(page.locator("#answers li").first).to_contain_text("24/0")
        if page.evaluate("'speechSynthesis' in window"):
            expect(page.locator("#mic")).to_have_text("Speak")
            assert "24 for 0" in page.evaluate("spoken.at(-1)"), page.evaluate("spoken")
        print("ok  questions by tapping, typing and voice")

        fan.go("chat")
        fan.say("idiot")
        expect(page.locator("#chat-hint")).to_contain_text("blocked")
        fan.say("What a shot! <img src=x onerror=alert(1)>")
        expect(friend.page.locator("#messages")).to_contain_text("What a shot! <img")
        assert not friend.page.locator("#messages img").count()
        print("ok  chat is live, moderated and safe from HTML")

        token = api.post("/api/auth/login", json=ADMIN).json()["token"]

        def bowl(count):
            for _ in range(count):
                ball = api.post("/api/matches/demo/simulate", headers={"Authorization": "Bearer " + token}).raise_for_status().json()
            return ball

        fan.go("live")
        can_speak = page.locator("#listen").is_visible()
        if can_speak:
            page.click("#listen")
        bowl(6)
        expect(page.locator("#score")).to_have_text("30/0")
        expect(page).to_have_title("MUM 30/0 (3.0) Krikbuzz Live")
        fan.sees_balls(18)
        expect(page.locator("#ball-18 small")).to_have_text("AI")
        if can_speak:
            assert "Arjun Rao" in page.evaluate("spoken.at(-1)"), page.evaluate("spoken")
            page.click("#listen")
        fan.go("predict")
        expect(page.locator("#predict-hint")).to_have_text("Over 3 went for 6 runs. You picked 6\u201310: +10 points.")
        expect(page.locator("#board .me")).to_contain_text("Test Fan")
        expect(page.locator("#board .me b")).to_have_text("10 pts")
        friend.go("leaders")
        expect(friend.page.locator("#board .me")).to_contain_text("Asha")
        print("ok  live balls, result of the prediction, leaderboard")

        fan.go("live")
        page.evaluate("sockets.at(-1).close()")
        expect(page.locator("#status")).to_have_attribute("data-state", "reconnecting")
        bowl(3)
        fan.is_live()
        fan.sees_balls(21)
        assert "since=18" in page.evaluate("sockets.at(-1).url")
        page.reload()
        fan.is_live()
        fan.sees_balls(21)
        expect(page.locator("#account-button")).to_have_text("Test Fan")
        print("ok  no ball lost after a dropped connection, still signed in after a reload")

        page.click("#account-button")
        page.click("#sign-out")
        fan.sign_in(**ADMIN)
        page.click("#account-button")
        page.click("#add-ball")
        fan.sees_balls(22)
        page.keyboard.press("Escape")
        with patch("app.store.sample_delivery", return_value={"wicket": True}):
            last = bowl(10)
        expect(page.locator("#summary li")).to_have_count(3)
        expect(page.locator("#summary")).to_contain_text("picked by AI")
        expect(page.locator("#situation")).to_have_text(f"Innings over. Target {last['scoreboard']['runs'] + 1}")
        print("ok  admin's extra ball, end of the innings and its highlights")

        # From here the page has added two innings and the start of a new match by itself. Is it still right?
        # Meanwhile the tab is in the background. An old "Six!" must not wait there for the fan's return.
        time.sleep(1.8)  # until the last "Out!" is gone
        page.evaluate("""() => {
          window.away = true;
          Object.defineProperty(document, "hidden", { get: () => window.away });
          const frame = window.requestAnimationFrame; // a tab in the background gets no frames
          window.requestAnimationFrame = (draw) => window.away ? 0 : frame(draw);
        }""")
        with patch("app.store.sample_delivery", return_value={"bat_runs": 6, "zone": "long-on"}):
            six = bowl(2)
        expect(page.locator(f"#ball-{six['seq']}")).to_contain_text("Aditya Malik")
        expect(page).to_have_title("DEL 12/0 (0.2) Krikbuzz Live")  # so the score can be followed from another tab
        assert page.evaluate("document.getAnimations().filter((item) => !(item instanceof CSSTransition)).length") == 0
        page.evaluate("window.away = false")
        with patch("app.store.sample_delivery", return_value={"wicket": True, "zone": "cover"}):
            assert bowl(10)["result"].startswith("Mumbai Meteors won by")
        bowl(8)
        expect(page.locator("#overs")).to_have_text("1.2 overs")
        assert page.evaluate("document.querySelector('#shout').getAnimations().length") == 0  # the "Out!" ended with the next ball
        expect(page.locator("#summary h3")).to_have_text("Last innings: Delhi Falcons")
        expect(page.locator("#summary small")).to_contain_text("picked by AI")
        ours = page.evaluate("import('/js/match.js').then(({ match }) => match.info)")
        servers = {key: value for key, value in api.get("/api/matches/demo/scorecard").json().items() if key != "balls"}
        assert ours == servers, [(key, ours.get(key), servers[key]) for key in servers if ours.get(key) != servers[key]]
        last = api.get("/api/matches/demo/balls?since=0").json()["balls"][-1]
        print("ok  after a whole match, the page's own scorecard equals the server's")

        # A forgotten tab hangs up after half an hour, and catches up when its fan returns.
        laptop = friend.page
        laptop.clock.install()
        look = "(away) => { Object.defineProperty(document, 'hidden', { get: () => away, configurable: true }); document.dispatchEvent(new Event('visibilitychange')); }"
        laptop.evaluate(look, True)
        laptop.clock.fast_forward("29:00")
        friend.is_live()
        laptop.clock.fast_forward("01:01")
        expect(laptop.locator("#status")).to_have_attribute("data-state", "reconnecting")
        expect(laptop).to_have_title("Krikbuzz Live")
        last = bowl(3)
        laptop.clock.run_for(20_000)
        assert laptop.evaluate("sockets.at(-1).readyState >= WebSocket.CLOSING"), "the tab has called back"
        laptop.evaluate(look, False)
        friend.is_live()
        expect(laptop.locator(f"#ball-{last['seq']}")).to_be_visible()
        assert f"since={last['seq'] - 3}" in laptop.evaluate("sockets.at(-1).url")
        # And a server that counts from 1 again: the page's own number is too high, so it loads the scorecard anew.
        laptop.evaluate("import('/js/match.js').then(({ match }) => { match.seq += 1000; })")
        last = bowl(1)
        laptop.wait_for_timeout(1000)
        assert laptop.evaluate("import('/js/match.js').then(({ match }) => match.seq)") == last["seq"]
        print("ok  a forgotten tab hangs up, and catches up when its fan returns")

        if engine == "chromium":
            page.evaluate("navigator.serviceWorker.ready.then(() => true)")
            assert fan.context.service_workers[0].evaluate(WICKET_PUSH) == ["Wicket!", "Demo 44/1", "wicket-42"]
            time.sleep(1.2)  # the page saves the scorecard once a second
            fan.context.set_offline(True)
            page.reload()
            expect(page.locator("#status")).to_have_text("You're offline")
            fan.go("card")
            expect(page.locator("#scorecards table").first).to_contain_text("Arjun Rao")
            expect(page.locator("#score")).to_have_text(f"{last['scoreboard']['runs']}/{last['scoreboard']['wickets']}")
            fan.context.set_offline(False)
            fan.is_live()
            print("ok  wicket alert, and the scorecard opens without a network")
        assert not fan.errors + friend.errors, fan.errors + friend.errors
        browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        app = create_app(Settings(sqlite_path=f"{folder}/test.db", simulator_enabled=False, groq_key="fixture",
                                  admin_email=ADMIN["email"], admin_password=ADMIN["password"]),
                         ai_transport=httpx.MockTransport(FakeAI(ai_reply)))
        app.state.db.initialize()
        seed_demo(app.state.db)
        for runs in [6, 4, 0, 2, 0, 0] * 2:
            append_ball(app.state.db, delivery={"bat_runs": runs})
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        while not server.started:
            time.sleep(0.05)
        try:
            with patch("app.store.sample_delivery", return_value={"bat_runs": 1}):
                play(f"http://localhost:{sock.getsockname()[1]}", sys.argv[1] if len(sys.argv) > 1 else "chromium")
        finally:
            server.should_exit = True
            thread.join(10)
