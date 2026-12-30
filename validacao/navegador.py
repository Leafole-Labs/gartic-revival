from playwright.sync_api import sync_playwright
from pathlib import Path
import os
out=Path('data/visual')
out.mkdir(exist_ok=True)
base=os.getenv("REVIVAL_ORIGIN","http://127.0.0.1:8080")
pw=sync_playwright().start()
browser=pw.chromium.launch(channel=os.getenv("REVIVAL_BROWSER","chrome"),headless=True)
p=browser.new_page()
errors=[]
p.on('pageerror',lambda error: errors.append(error))
routes=['/','/sobre/','/contato/','/destaques/','/cadastro/']
def shot(name):
 path=out/(name+'.png')
 p.screenshot(path=path)
p.set_default_timeout(8000)
for width in [1366,360,768,800,1024,1066]:
 p.set_viewport_size(dict(width=width,height=940))
 for i,r in enumerate(routes):
  p.goto(base+r,wait_until='networkidle')
  assert p.evaluate("document.body.scrollWidth")<=width,(width,r)
  assert p.evaluate("Array.from(document.images).every(x=>x.naturalWidth>0)")
  if width==1366:print(r,p.locator('#rooms').bounding_box(),p.locator('aside').bounding_box()['width'])
  if width in (1366,360):shot(str(width)+'-'+str(i))
  if width==800 and i==0:shot('tablet')
print("30 layouts OK")
p.set_viewport_size(dict(width=1366,height=940))
p.set_default_timeout(8000)
p.set_default_timeout(8000)
p.goto(base)

p.click('[data-tab="1"]')
assert p.locator('[data-tab="1"]').get_attribute("aria-pressed")=="true"
p.click('[data-tab="0"]')
p.fill('#filter','animais')
p.locator('[data-room]').first.click()
p.click('#info')
p.locator('dialog').get_by_text('Animais').first.wait_for()
assert 'Animais' in p.inner_text('dialog')
shot('info')
p.keyboard.press('Escape')
p.locator('nav summary').nth(1).hover()
p.click('nav a[href="/destaques/"]')
p.wait_for_selector('article .gallery')
p.click('nav a[href="/cadastro/"]')
assert not p.locator('.fields').evaluate('f=>f.checkValidity()')
p.click('nav a[href="/contato/"]')
p.wait_for_selector('textarea')
p.click('nav a[href="/sobre/"]')
p.click('.topics a[href="#history"]')
p.wait_for_url('**/#history')
p.click('.logo')
p.wait_for_url(base+'/')
p.goto(base+'/diagnostico/')
p.get_by_text('Conectado',exact=True).wait_for()
assert not errors,errors
print("Portal e diagnostico OK")
browser.close()
pw.stop()
