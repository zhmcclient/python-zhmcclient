#!/usr/bin/env python

"""
A very simple BCPII demon for testing.
"""

import sys
import os
import json
import socketserver
from datetime import datetime
from http.server import BaseHTTPRequestHandler

from zhmcclient._bcpii._config import DEFAULT_BCPII_SOCKET_PATH

SOCKET_PATH = DEFAULT_BCPII_SOCKET_PATH

HEADERS_TO_LOG = ["Host", "X-API-Target-Name"]


class UnixHTTPServer(socketserver.UnixStreamServer):

    def get_request(self):
        # Unix sockets have no client address; BaseHTTPRequestHandler
        # expects one for logging, so we fake it.
        request, _ = super().get_request()
        return request, ("local", 0)


class Handler(BaseHTTPRequestHandler):

    def log_message(self, format, *args):
        """
        Override that suppresses the default log output:
        local - - [12/Nov/2026 12:29:45] "GET /api/version HTTP/1.1" 200 -
        """
        pass

    def _log_details(self, body):
        """
        Print log output for an incoming request.
        """
        ts = datetime.now().strftime("%H:%M:%S")
        print(f"{ts} {self.command} {self.path}")
        for name in HEADERS_TO_LOG:
            value = self.headers.get(name)
            if value is not None:
                print(f"  {name}: {value}")
        if body:
            print(f"  body: {body.decode('utf-8', errors='replace')}")

    def _read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        return self.rfile.read(length) if length else b""

    def _send_json(self, status, obj):
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        body = self._read_body()
        self._log_details(body)
        self._send_json(200, {"received": len(body), "status": "ok"})

    def do_POST(self):
        body = self._read_body()
        self._log_details(body)
        self._send_json(200, {"received": len(body), "status": "ok"})

    def do_DELETE(self):
        body = self._read_body()
        self._log_details(body)
        self._send_json(200, {"received": len(body), "status": "ok"})


def main():

    if os.path.exists(SOCKET_PATH):
        os.unlink(SOCKET_PATH)

    with UnixHTTPServer(SOCKET_PATH, Handler) as server:
        print(f"Listening on {SOCKET_PATH}")
        server.serve_forever()


if __name__ == "__main__":
    sys.exit(main())
