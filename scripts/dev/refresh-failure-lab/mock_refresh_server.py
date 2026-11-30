#!/usr/bin/env python3
"""Scenario-driven mock of the MCP refresh endpoint for refresh-failure labs.

The scenario is the first path segment of the request, so the lab points
mcp_url at http://127.0.0.1:<port>/<scenario> and the CLI refreshes against
/<scenario>/oauth2/refreshToken. Prints the EagleEye-TraceId (= refresh_id
without dashes) so client log lines can be matched to mock requests.
"""
import json
import socket
import struct
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SCENARIOS = {
    "http_500": (500, {"errorCode": "internalError", "errorMsg": "mock 500"}),
    "http_504": (504, {"errorCode": "gatewayTimeout", "errorMsg": "mock 504"}),
    "http_408": (408, {"errorCode": "requestTimeout", "errorMsg": "mock 408"}),
    "http_429": (429, {"errorCode": "rateLimited", "errorMsg": "mock 429"}),
    "http_401": (401, {"errorCode": "unauthorized", "errorMsg": "mock 401"}),
    "biz_invalid_grant": (200, {"errorCode": "invalid_grant", "errorMsg": "mock refresh token expired"}),
    "biz_rejected": (200, {"errorCode": "invalidParameter.authCode.notFound", "errorMsg": "mock legacy rejection"}),
    "biz_unknown": (200, {"errorCode": "mockUnknownCode", "errorMsg": "mock unknown business code"}),
    "missing_token": (200, {"expiresIn": 7200}),
}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        scenario = self.path.strip("/").split("/")[0]
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        trace = self.headers.get("EagleEye-TraceId", "-")
        print(f"[mock] scenario={scenario} trace_id={trace}", flush=True)

        if scenario == "slow":
            time.sleep(30)  # outlives the 15s auth status refresh context
        if scenario == "reset":
            # RST without any response bytes.
            self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            self.close_connection = True
            self.connection.close()
            return
        if scenario == "bad_json":
            payload = b"{{{not-json"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        status, body = SCENARIOS.get(scenario, (404, {"errorCode": "noSuchScenario", "errorMsg": scenario}))
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"[mock] listening on 127.0.0.1:{port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()