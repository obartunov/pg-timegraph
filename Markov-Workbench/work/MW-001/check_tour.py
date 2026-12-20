from serve import server
import threading, subprocess
from pathlib import Path
import sys
import json
from tour import tour
from research import api

saved=json.loads(Path('tour.json').read_text())
assert saved==tour()
for req in saved['view']['view']['history']:
    ref=api('project',req)
    value=subprocess.check_output([sys.executable,'-B','research.py','project'],input=json.dumps(req).encode())
    assert json.loads(value)==ref
print('PASS Python = CLI at each of 20 steps',flush=True)
with server(0) as http:
    thread=threading.Thread(target=http.serve_forever,daemon=True)
    thread.start()
    try:
        subprocess.run(['node','tour_test.js',f'http://127.0.0.1:{http.server_port}','tour.json'],check=True)
    finally:
        http.shutdown()
        thread.join()
