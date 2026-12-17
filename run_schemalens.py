"""Starts SchemaLens and opens it in Microsoft Edge once the server is ready.
Set SCHEMALENS_NO_BROWSER=1 to skip opening a browser."""
import os, sys, time, socket, threading, subprocess, webbrowser
os.environ.setdefault('USE_TF', '0')
os.environ.setdefault('USE_TORCH', '1')
HOST, PORT = '127.0.0.1', 8000
URL = f'http://{HOST}:{PORT}'

EDGE_PATHS = [
    r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
    r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
    '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
    '/usr/bin/microsoft-edge',
]

def open_in_edge():
    for _ in range(120):                      # wait up to 60 s for the server
        try:
            socket.create_connection((HOST, PORT), timeout=0.5).close(); break
        except OSError:
            time.sleep(0.5)
    for path in EDGE_PATHS:
        if os.path.exists(path):
            subprocess.Popen([path, URL]); return
    if sys.platform == 'win32':
        try:
            subprocess.Popen(['cmd', '/c', 'start', '', 'msedge', URL]); return
        except Exception:
            pass
    webbrowser.open(URL)                      # Edge not found: default browser

if __name__ == '__main__':
    import uvicorn
    if os.environ.get('SCHEMALENS_NO_BROWSER') != '1':
        threading.Thread(target=open_in_edge, daemon=True).start()
    uvicorn.run('integration_api:app', host=HOST, port=PORT)
