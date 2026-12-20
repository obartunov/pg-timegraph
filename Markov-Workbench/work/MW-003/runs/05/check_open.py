"""Run from work/MW-003 with python3 -B - < runs/05/check_open.py."""
import subprocess
import threading
from serve import server

with server(0) as http:
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        subprocess.run(["node", "runs/05/check_open.js", f"http://127.0.0.1:{http.server_port}"], check=True)
    finally:
        http.shutdown()
        thread.join()
