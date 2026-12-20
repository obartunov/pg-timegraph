"""Loopback server. Static paths and data operations only."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from research import HERE,api
import scenarios
import tour


class Handler(BaseHTTPRequestHandler):
    def send(self,data,typ):
        self.send_response(200)
        self.send_header('Content-type',typ+'; charset=utf-8')
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Content-Security-Policy',"default-src 'self'; frame-ancestors 'none'; object-src 'none'")
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        pages={'/':('index.html','text/html'),'/app.js':('app.js','text/javascript'),
               '/style.css':('style.css','text/css')}
        page=pages.get(self.path)
        if not page:
            return self.send_error(404)
        self.send((HERE/'web'/page[0]).read_bytes(),page[1])

    def do_POST(self):
        if self.path!='/api' or self.headers.get_content_type()!='application/json':
            return self.send_error(400)
        try:
            size=int(self.headers.get('Content-Length',0))
            if not 0<size<=2000000:
                return self.send_error(413)
            d=json.loads(self.rfile.read(size))
            op,args=d['op'],d.get('args')
            if op=='tour':
                r=tour.build()
            elif op=='menu':
                r=scenarios.menu()
            elif op=='observe':
                r=scenarios.observe(args)
            elif op=='reveal':
                r=scenarios.reveal(args)
            else:
                r=api(op,args)
        except (ValueError,TypeError,KeyError,AttributeError,IndexError,RecursionError) as e:
            r=dict(status='MALFORMED',reason=str(e))
        self.send(json.dumps(r,ensure_ascii=False).encode(),'application/json')


def server(port=8766):
    return ThreadingHTTPServer(('127.0.0.1',port),Handler)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8766)
    with server(parser.parse_args().port) as http:
        print(f'MW-002 · http://127.0.0.1:{http.server_port}',flush=True)
        http.serve_forever()
