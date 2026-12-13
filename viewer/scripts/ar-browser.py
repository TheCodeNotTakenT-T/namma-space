"""Optional offline AR integration check. From repo root, run
python viewer/scripts/ar-browser.py with Python Playwright, Chrome, viewer
dependencies and the classroom replay from tests/ar_views.py --walk in output/ar-walk.
Only the overlay is captured. No camera hardware or live service is used.
"""
from playwright.sync_api import sync_playwright
from pathlib import Path
import json
import subprocess
import time
from urllib.request import urlopen
root=Path('output/ar-walk')
server=subprocess.Popen(['node','node_modules/vite/bin/vite.js','--port','5196','--host','127.0.0.1','--strictPort'],cwd='viewer')
try:
  for _ in range(80):
    if server.poll() is not None:
      raise RuntimeError('Local Vite failed to start')
    try:
      with urlopen('http://127.0.0.1:5196/@vite/client',timeout=.4):
        break
    except OSError:
      time.sleep(.1)
  else:
    raise RuntimeError('Vite did not start on port 5196')
  with sync_playwright() as api:
    browser=api.chromium.launch(channel='chrome',args=['--enable-unsafe-swiftshader','--use-angle=swiftshader','--disable-background-networking'])
    try:
      page=browser.new_page(viewport=dict(width=800,height=450))
      errors=[]
      page.on('pageerror',lambda error:errors.append(str(error)))
      page.on('console',lambda m:print(m.type,m.text[:180],flush=True) if m.type in ['error','warning'] and 'WebSocket' not in m.text and '[vite]' not in m.text else None)
      page.route('**/*',lambda r:r.continue_() if r.request.url.startswith("http://127.0.0.1:5196/") else r.abort())
      page.route('**/fixture*',lambda r:r.fulfill(content_type="text/html",body='<body style="background:#333; margin:0; --ink:#131415; --ink-raised:#222;--paper:white; --signal:#ffd400; --signal-ink:#171610;--font-ui:sans-serif; --font-sign:sans-serif;"></body>'))
      page.route('**/ar.json',lambda r:r.fulfill(path=root/'ar.json'))
      page.route('**/pixels',lambda r:r.fulfill(path=root/'1.gray'))
      page.goto('http://127.0.0.1:5196/fixture?ar=xr')
      page.evaluate(Path(__file__).with_suffix(".mjs").read_text("utf-8"),json.loads((root/'truth.json').read_text())[1])
      try:
        page.locator('.cam-pins button:visible').first.wait_for(timeout=16000)
        print(page.locator('body').inner_text(),flush=True)
        page.locator('.cam-pins button:visible').filter(has_text="Display").click(timeout=5000)
        page.wait_for_timeout(500)
        print("pin",page.locator('.cam-sign').inner_text(),flush=True)
        page.locator('.cam-search input').fill('door')
        page.locator('.cam-results button').first.click(timeout=3000)
        page.wait_for_timeout(500)
        print("search",page.locator('.cam-sign').inner_text(),flush=True)
        assert "Door 1" in page.locator('.cam-sign').inner_text()
        assert '2.6 m' in page.locator('.cam-sign').inner_text()
        page.screenshot(path='output/xr-fixture.png')
        page.get_by_role("button",name="Tag",exact=True).click(timeout=4000)
        page.mouse.click(402,309)
        page.get_by_label('Place name',exact=True).fill('New point',timeout=4000)
        page.wait_for_timeout(180)
        assert page.locator('.cam-preview').is_visible()
        page.get_by_role("button",name="Save",exact=True).click(timeout=4000)
        page.locator('.cam-pins button:visible').filter(has_text="New point").wait_for(timeout=4000)
        print('saved',page.evaluate('testTag.name'),flush=True)
        page.evaluate('advance()')
        page.wait_for_timeout(620)
        print('after step',page.locator('.cam-sign').inner_text(),flush=True)
        assert '1.6 m' in page.locator('.cam-sign').inner_text() or '1.7 m' in page.locator('.cam-sign').inner_text()
        page.evaluate('window.showDoor=true')
        page.locator('.cam-door').get_by_text('No camera map',exact=False).wait_for(timeout=2300)
        page.evaluate('window.hasMap=true')
        page.locator('.cam-door button').wait_for(timeout=2300)
        page.locator('.cam-search input').fill('reception')
        page.locator('.cam-results button').first.click(timeout=3000)
        page.wait_for_timeout(280)
        print('remote',page.locator('.cam-sign').inner_text(),flush=True)
        assert 'Gate' in page.locator('.cam-sign').inner_text()
        page.evaluate('advance()')
        page.wait_for_function("window.crossed",timeout=3000)
        page.wait_for_timeout(400)
        assert page.locator('.cam-pins button:visible').count()==0
        page.evaluate('resume()')
        page.locator('.cam-pins button:visible').filter(has_text="Reception").wait_for(timeout=8500)
        print('entered',page.locator('body').inner_text(),flush=True)
        assert "Reception" in page.locator('.cam-sign').inner_text()
        assert page.locator('.cam-pins button:visible').count()==1
        page.evaluate('window.xrPaused=true')
        page.wait_for_timeout(500)
        assert page.locator('.cam-pins button:visible').count()==0
        page.get_by_text('Exit AR',exact=True).click(timeout=3000)
        assert page.locator('.cam').count()==0
        page.set_viewport_size(dict(width=360,height=720))
        page.evaluate('manualStart()')
        place=page.get_by_role("button",name="Place",exact=True)
        place.wait_for(timeout=5500)
        assert page.get_by_role('button',name='Tag',exact=True).count()==0
        leave=page.get_by_text('Exit AR',exact=True)
        for btn in [place,leave]:
          box=btn.bounding_box()
          assert box['y']+box['height']<170 and box['height']>=44
        page.screenshot(path='output/xr-manual.png')
        print('manual',page.locator('body').inner_text(),flush=True)
        place.click(timeout=3000)
        page.get_by_text("Reset",exact=True).wait_for(timeout=3000)
        assert page.locator('.cam-pins button:visible').count()==0
        leave.click(timeout=4000)
        page.set_viewport_size(dict(width=800,height=450))
        page.evaluate('prepareCamera();manualStart()')
        page.get_by_role("button",name="Camera AR",exact=True).click(timeout=5000)
        page.wait_for_timeout(1000)
        print('early camera request',page.evaluate("!!window.raced"),flush=True)
        assert not page.evaluate("!!window.raced")
        assert page.locator('video.wf-ar-video:visible').count()==1
        leave.click(timeout=3000)
        assert page.evaluate("streamEnded()")
        page.evaluate("cameraStart(true)")
        page.locator('.cam-pins button:visible').first.wait_for(timeout=10000)
        print('rejected XR fallback matched',flush=True)
        leave.click(timeout=3000)
        assert page.evaluate("streamEnded()")
        page.evaluate("cameraStart(false)")
        page.locator('.cam-pins button:visible').first.wait_for(timeout=11000)
        page.locator('.cam-search input:visible').fill('door')
        page.locator('.cam-results button:visible').first.click(timeout=3000)
        page.wait_for_timeout(350)
        print("sensor",page.locator('body').inner_text(),flush=True)
        assert 'Door 1' in page.locator('.cam-sign:visible').inner_text(timeout=3500)
        page.get_by_text('Exit AR',exact=True).click(timeout=3000)
        assert page.evaluate("streamEnded()")
        assert not errors, errors
      except Exception:
        print(page.locator('body').inner_text(),flush=True)
        raise
    finally:browser.close()
finally:
  server.terminate();server.wait()
