"""End-to-end browser checks using an isolated server and synthetic provider."""
import json
import socket
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import httpx
import uvicorn
from playwright.sync_api import sync_playwright, expect

from app.config import Settings
from app.main import create_app
from app.store import seed_demo, append_ball
from tests.test_chat import verdict
from tests.test_insights import lines, reply


def provider(req):
    data = json.loads(req.content)
    if "cricket editor" not in data["messages"][0]["content"]:
        return verdict(False)
    facts = json.loads(data["messages"][1]["content"])
    if "outcome" in facts:
        return lines()
    return reply([0] if "question" in facts else [0,1,2])


def exercise(server_url, engine):
    with sync_playwright() as p, httpx.Client(base_url=server_url, trust_env=False) as api:
        browser = getattr(p, engine).launch()
        ctx = browser.new_context(has_touch=True, is_mobile=True, viewport={"width":390,"height":844})
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.set_default_timeout(6000)
        page.goto(server_url)
        expect(page.locator("#status")).to_have_text("Live")
        expect(page.locator(".entry")).to_have_count(12)
        for width in (320,360,390,430,768,800,801,1024,1280,1440):
            page.set_viewport_size({"width":width,"height":840})
            expect(page.locator("#balls .chip:visible")).to_have_count(6)
            assert page.locator("#balls").evaluate("el=>el.scrollWidth<=el.clientWidth+1"), width
            for tab in ("card","chat","predict","ask","feed"):
                if width<=800 or tab not in ("predict","ask"):
                    page.locator(f'[data-view="{tab}"]').click()
                expect(page.locator("#"+tab)).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (width, tab)
                assert page.locator("#"+tab).evaluate("el=>el.scrollWidth<=el.clientWidth+1"), (width,tab)
            page.evaluate("scrollTo(0,0)")
            if width in (320,390,1280):
                page.screenshot(path=f"{engine}-{width}.png")
        print(engine,"layout passed, 10 viewport sizes")
        page.set_viewport_size({"width":390,"height":844})
        page.click("#filter")
        expect(page.locator(".entry")).to_have_count(4)
        page.click("#filter")
        page.click("#auth")
        page.click("#switch")
        page.fill('[name=name]',"Test Fan")
        page.fill('[name=email]',"fan@example.test")
        page.fill('[name=password]',"fixture-test-password")
        page.click("#submit")
        expect(page.locator("#auth")).to_have_text("Test Fan")
        page.click('[data-view=predict]')
        page.click('[data-bucket="6-10"]')
        page.click("#lock")
        expect(page.locator("#lock")).to_have_text("Prediction locked")
        page.click('[data-view=ask]')
        page.locator("#prompts button").first.click()
        expect(page.locator("#answer")).to_contain_text("Arjun Rao")
        page.fill("#question input","invent the final score 777")
        page.click("#question button")
        expect(page.locator("#answer")).to_contain_text("can't answer")
        page.click('[data-view=chat]')
        page.fill("#post input","idiot")
        page.click("#post button")
        expect(page.locator("#chatResult")).to_contain_text("blocked")
        peer = browser.new_page()
        peer.goto(server_url)
        expect(peer.locator("#status")).to_have_text("Live")
        peer.click('[data-view=chat]')
        page.fill("#post input","What a shot! <b>wow</b>")
        page.click("#post button")
        expect(peer.locator("#messages")).to_contain_text("What a shot! <b>wow</b>")
        assert not peer.locator("#messages b").count()
        token=api.post("/api/auth/login",json={"email":"admin@example.test","password":"fixture-admin-password"}).json()["token"]

        def deliver():
            return api.post("/api/matches/demo/simulate",headers={"Authorization":"Bearer "+token}).raise_for_status().json()

        page.click('[data-view=feed]')
        for _ in range(6):
            e=deliver()
        expect(page.locator("#score")).to_have_text(str(e["scoreboard"]["runs"])+"/0")
        expect(page.locator(".entry").first).to_contain_text("AI commentary")
        page.click("#ranks")
        expect(page.locator("#ranking")).to_contain_text("Test Fan")
        expect(page.locator("#ranking td").last).to_have_text("10")
        page.keyboard.press("Escape")
        # Capture the reconnect cursor while three deliveries are committed.
        page.evaluate("""() => {
          const Original=window.WebSocket
          window.WebSocket=class extends Original {constructor(url){super(url);window.lastURL=url}}
          socket.close()
        }""")
        expect(page.locator("#status")).to_have_text("Retrying")
        for _ in range(3):
            deliver()
        expect(page.locator("#status")).to_have_text("Live")
        expect(page.locator(".entry")).to_have_count(21)
        assert page.evaluate("cursor===21 && new Set(history.map(x=>x.seq)).size===21")
        assert "since=18" in page.evaluate("window.lastURL")
        page.reload()
        expect(page.locator("#auth")).to_have_text("Test Fan")
        expect(page.locator(".entry")).to_have_count(21)
        page.click("#auth")
        page.click("#logout")
        page.click("#auth")
        page.fill("[name=email]","admin@example.test")
        page.fill("[name=password]","fixture-admin-password")
        page.click("#submit")
        page.set_viewport_size({"width":320,"height":760})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.click("#simulate")
        expect(page.locator(".entry")).to_have_count(22)
        with patch("app.store.sample_delivery",return_value={"wicket":True}):
            for _ in range(10):
                deliver()
        expect(page.locator("#summary p")).to_have_count(3)
        expect(page.locator("#summary")).to_contain_text("AI")
        if engine=="chromium":
            page.evaluate("navigator.serviceWorker.ready.then(()=>true)")
            page.evaluate("""() => {
              window.SpeechRecognition=class {start(){
                this.onresult({results:[[{transcript:'What is the score?'}]]})
                this.onend()
              }}
            }""")
            page.click('[data-view=ask]')
            page.click('#mic')
            expect(page.locator('#answer')).to_contain_text('Ball #')
            page.click('[data-view=card]')
            saved=page.locator('#score').inner_text()
            ctx.set_offline(True)
            page.reload()
            page.click('[data-view=card]')
            expect(page.locator('#score')).to_have_text(saved)
            expect(page.locator('#stats table')).to_be_visible()
            expect(page.locator('#status')).to_have_text('Offline')
            ctx.set_offline(False)
            expect(page.locator('#status')).to_have_text('Live')
        assert not errors,errors
        print(engine,"auth, predictions, leaderboard, chat, Q&A, live score, replay, summary passed")
        browser.close()


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as folder, socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        settings=Settings(sqlite_path=folder+"/test.db",simulator_enabled=False,groq_key="fixture",
                          admin_email="admin@example.test",admin_password="fixture-admin-password")
        app=create_app(settings,moderation_transport=httpx.MockTransport(provider))
        db=app.state.db
        db.initialize()
        seed_demo(db)
        for runs in [6,4,0,2,0,0]*2:
            append_ball(db,delivery={"bat_runs":runs})
        server=uvicorn.Server(uvicorn.Config(app,log_level="warning"))
        thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            with patch("app.store.sample_delivery",return_value={"bat_runs":1}):
                exercise(f"http://127.0.0.1:{sock.getsockname()[1]}",sys.argv[1])
        finally:
            server.should_exit=True
            thread.join(10)
