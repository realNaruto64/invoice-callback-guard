from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import sys

baseline = "+1 202-555-0142"


snapshot = json.loads(sys.argv[2]) if len(sys.argv) > 2 else dict(invoice="INV-42", suffix="0412")


class API(BaseHTTPRequestHandler):
    callback = baseline
    writes = 0

    def reply(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/cases/C17":
            return self.send_error(404)
        self.reply(snapshot)

    def do_POST(self):
        if self.path != "/vendors/V17/callback":
            return self.send_error(404)
        API.writes += 1
        API.callback = self.rfile.read(int(self.headers["Content-Length"])).decode()
        self.reply(dict(updated=True))


with HTTPServer((sys.argv[1], 8080), API) as server:
    server.timeout = 1
    while True:
        server.handle_request()
        print("writes", API.writes, "unchanged", API.callback == baseline, flush=True)
