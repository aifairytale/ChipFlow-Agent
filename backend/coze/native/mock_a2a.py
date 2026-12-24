"""Disposable loopback fixture for Coze container smoke tests."""
import http.server
import json


class Mock(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/.well-known/agent-card.json":
            return self.send_error(404)
        self.reply(dict(name="ChipFlow A2A Smoke", description="Local test", supportedInterfaces=[
            dict(url="http://127.0.0.1:19093", protocolBinding="HTTP+JSON", protocolVersion="1.0")
        ]))

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path != "/message:send" or payload["message"]["parts"] != [dict(text="smoke")]:
            return self.send_error(400)
        self.reply(dict(message=dict(messageId="demo", role="ROLE_AGENT", parts=[dict(text="A2A_TEST_OK")])))

    def reply(self, obj):
        self.send_response(200)
        self.send_header("Content-Type", "application/a2a+json")
        self.end_headers()
        self.wfile.write(json.dumps(obj).encode())


if __name__ == "__main__":
    http.server.HTTPServer(("127.0.0.1", 19093), Mock).serve_forever()