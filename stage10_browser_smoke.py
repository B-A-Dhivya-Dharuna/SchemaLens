"""Live browser smoke of updated Semantic view; no external model required."""
import os,sys,tempfile,subprocess,time,urllib.request,json
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parent
checkpoint=json.loads((ROOT/'KB_EXPANSION_CHECKPOINT.json').read_text())
with tempfile.TemporaryDirectory() as tmp:
    env=os.environ|{'SCHEMALENS_STORE':str(Path(tmp)/'store.sqlite3')}
    url='http://127.0.0.1:8765'
    proc=subprocess.Popen([sys.executable,'-m','uvicorn','integration_api:app','--host','127.0.0.1','--port','8765'],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try: urllib.request.urlopen(url+'/',timeout=1).close(); break
            except Exception: time.sleep(.1)
        else: raise RuntimeError('HTTP startup failed')
        with sync_playwright() as p:
            b=p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH','/usr/bin/chromium'),args=['--no-sandbox'])
            page=b.new_page(viewport={'width':1440,'height':1000}); page.set_default_timeout(8000)
            errors=[]; page.on('pageerror',lambda e:errors.append(str(e)))
            page.route('https://fonts.googleapis.com/**',lambda r:r.abort()); page.route('https://fonts.gstatic.com/**',lambda r:r.abort())
            page.goto(url+'/?api=http',wait_until='domcontentloaded'); expect(page.locator('#view h1')).to_have_text('Welcome back!')
            page.locator('#nav a[href="#semantic"]').click(); expect(page.locator('#view h1')).to_have_text('Semantic')
            expect(page.locator('#view')).to_contain_text(f"{checkpoint['trusted']} / {checkpoint['total']}"); expect(page.locator('#view')).to_contain_text('CK:'); expect(page.locator('#view')).to_contain_text('PK:')
            page.locator('[data-act=stog]').first.click(); expect(page.locator('#view details[open]').first).to_contain_text('Evidence grade:')
            assert not errors,errors
            print('Live Chromium: startup, semantic coverage, key labels, accordion and evidence grade passed.')
            b.close()
    finally: proc.terminate(); proc.wait(timeout=10)
