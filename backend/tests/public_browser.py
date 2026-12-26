"""Read-only live-site check. Uses a synthetic transcript and never grants device access."""
from playwright.sync_api import sync_playwright, expect

with sync_playwright() as p:
    browser = p.chromium.launch()
    ctx = browser.new_context(viewport={"width":375, "height":812},is_mobile=True)
    page = ctx.new_page()
    page.set_default_timeout(20000)
    page.goto("https://krikbuzz-live-nfux.onrender.com/",timeout=95000)
    expect(page.locator("#status")).to_have_text("Live",timeout=95000)
    expect(page.locator(".entry").first).to_be_visible(timeout=20000)
    page.evaluate("navigator.serviceWorker.ready.then(()=>true)")
    page.wait_for_function("navigator.serviceWorker.controller !== null")
    assert page.evaluate("!!document.querySelector('link[rel=manifest]')")
    expect(page.locator("#alerts")).to_be_visible()
    page.evaluate("""() => {
      window.SpeechRecognition=class {start(){
        this.onresult({results:[[{transcript:'What is the score?'}]]})
        this.onend()
      }}
    }""")
    page.click('[data-view=ask]')
    page.click('#mic')
    expect(page.locator('#answer')).to_contain_text('Ball #',timeout=15000)
    print('Synthetic speech transcript returned a grounded answer',page.locator('#answer').inner_text())
    page.click('[data-view=card]')
    ctx.set_offline(True)
    page.reload()
    page.click('[data-view=card]')
    expect(page.locator('#stats table')).to_be_visible()
    expect(page.locator('#status')).to_have_text('Offline')
    print('Offline scorecard',page.locator('#score').inner_text())
    ctx.set_offline(False)
    expect(page.locator('#status')).to_have_text('Live',timeout=25000)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    print("Reconnected; mobile layout passed")
    # Only this disposable browser receives a synthetic event. No OS permission needed.
    assert len(page.request.get(page.url.rstrip("/")+"/api/push/key").json()["key"]) == 87
    notification = ctx.service_workers[0].evaluate("""async () => {
      let shown
      const reg = self.registration
      const original = reg.showNotification
      try {
        reg.showNotification = async (title,options) => {shown = [title,options.body,options.tag]}
        const event = new PushEvent('push',{data:JSON.stringify({seq:42,body:"Demo 44/1"})})
        event.waitUntil = promise => { self.check = promise }
        self.dispatchEvent(event)
        await self.check
        return shown
      } finally {reg.showNotification = original}
    }""")
    assert notification == ["Wicket!", "Demo 44/1", "wicket-42"], notification
    print("Public push key and synthetic service-worker wicket notification passed")
    browser.close()
