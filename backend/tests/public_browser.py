"""Check the live site in a real browser: python -m tests.public_browser

It only reads: no account, no chat message, and one question that needs no AI.
"""
import time

from playwright.sync_api import expect, sync_playwright

from tests.browser_ui import WICKET_PUSH, Fan

SITE = "https://krikbuzz-live-nfux.onrender.com"

with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    fan = Fan(browser, SITE, viewport={"width": 375, "height": 812}, is_mobile=True, has_touch=True)
    page = fan.page
    expect(page.locator("#feed li[id]").nth(11)).to_be_visible(timeout=20_000)
    newest = fan.balls()
    assert newest == list(range(newest[0], newest[0] - len(newest), -1)), "the commentary has a gap"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    print("ok  live, with", len(newest), "balls up to ball", newest[0])

    fan.go("ask")
    page.click("#mic")  # a stand-in for the microphone says "what is the score"
    expect(page.locator("#answers li").first).to_contain_text("From the stored balls", timeout=20_000)
    print("ok  answer to a spoken question:", page.locator("#answers p").nth(1).inner_text())

    page.evaluate("navigator.serviceWorker.ready.then(() => true)")
    assert len(page.request.get(SITE + "/api/push/key").json()["key"]) == 87
    assert fan.context.service_workers[0].evaluate(WICKET_PUSH) == ["Wicket!", "Demo 44/1", "wicket-42"]
    print("ok  wicket alert, shown in this browser only")

    time.sleep(2)
    fan.context.set_offline(True)
    page.reload()
    expect(page.locator("#status")).to_have_text("You're offline")
    fan.go("card")
    expect(page.locator("#scorecards table").first).to_be_visible()
    print("ok  scorecard without a network:", page.locator("#scorecards h3").first.inner_text().replace("\n", " "))
    fan.context.set_offline(False)
    fan.is_live()
    assert not fan.errors, fan.errors
    print("ok  live again after the network came back")
    browser.close()
