"""Loopback-only UI. Request bodies contain data only, no user paths or code."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from research import api
from scenarios import menu, observe, simulate

WEB = Path(__file__).resolve().parent/'web'


class Handler(BaseHTTPRequestHandler):
    def send(self,data,content):
        self.send_response(200)
        self.send_header('Content-Type',content+'; charset=utf-8')
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Security-Policy',"default-src 'self'; object-src 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        pages = {'/':('index.html','text/html'),'/app.js':('app.js','text/javascript'),
                 '/style.css':('style.css','text/css')}
        page = pages.get(urlsplit(self.path).path)
        if not page:
            return self.send_error(404)
        self.send((WEB/page[0]).read_bytes(),page[1])

    def do_POST(self):
        if self.path!='/api' or self.headers.get_content_type()!='application/json':
            return self.send_error(400)
        try:
            size = int(self.headers.get('Content-Length','0'))
            if not 0<size<=2_000_000:
                return self.send_error(413)
            d = json.loads(self.rfile.read(size))
            op, args = d['op'], d.get('args')
            if op=='demo.menu':
                value = menu()
            elif op=='demo.observe':
                value = observe(args)
            elif op=='demo.reveal':
                observe(args)
                value = simulate(args['scene'],args['point'])
            else:
                value = api(op,args)
        except (ValueError,TypeError,KeyError,IndexError,AttributeError,RecursionError) as e:
            value = dict(status='MALFORMED',reason=str(e))
        self.send(json.dumps(value,ensure_ascii=False).encode(),'application/json')


def server(port=8765):
    return ThreadingHTTPServer(('127.0.0.1',port),Handler)


if __name__=='__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8765)
    with server(parser.parse_args().port) as http:
        print('MW-001 · http://127.0.0.1:%s/' % http.server_port,flush=True)
        http.serve_forever()
