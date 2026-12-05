"""A Python stand-in for the C++ allocator host (HLD §2.4 protocol, FirstFit decisions).

Uses:
- tests of `TcpAllocatorClient` and of the simulator over a real socket;
- running the whole system before the C++ host exists:
      python -m simulator fake-allocator --port 5555
- a reference for the C++ `ProtocolHandler`: `handle_line()` shows the exact reply for every input.

One client at a time, one line in → one line out.
"""
from __future__ import annotations

import json
import socket
import threading

from simulator.allocator_client import AllocatorError, ContractValidator, FirstFitAllocator
from simulator.requests_io import Request

ACK = '{"type":"ack"}'


def _error(message: str) -> str:
    return json.dumps({"type": "error", "body": {"message": message}}, separators=(",", ":"))


class FakeAllocatorProtocol:
    """Protocol logic only (no sockets): one request line → one reply line, never raises."""

    def __init__(self):
        self._alloc = FirstFitAllocator()
        self._validator = ContractValidator()
        self._configured = False

    def handle_line(self, line: str) -> str:
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as e:
            return _error(f"invalid JSON: {e}")
        if not isinstance(msg, dict) or set(msg) - {"type", "body"} or "type" not in msg:
            return _error('message must be {"type": ..., "body": ...}')
        msg_type, body = msg["type"], msg.get("body")
        try:
            if msg_type == "config":
                self._alloc.configure(body)
                self._configured = True
                return ACK
            if not self._configured:
                return _error(f"{msg_type!r} before config")
            if msg_type == "state":
                self._validator.validate("ElevatorState", body)
                self._alloc.report_state(body)
                return ACK
            if msg_type == "request":
                self._validator.validate("Request", body)
                req = Request(time_s=body["time_s"], request_id=body["request_id"],
                              src=body["src"], dst=body["dst"])
                elevator_id = self._alloc.request(req)
                return json.dumps({"type": "response",
                                   "body": {"request_id": req.request_id, "elevator_id": elevator_id}},
                                  separators=(",", ":"))
            return _error(f"unknown message type {msg_type!r}")
        except (AllocatorError, ValueError, TypeError) as e:
            return _error(str(e))


class FakeAllocatorHost:
    """TCP server. `port=0` picks a free port (see `.port`)."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0):
        self._server = socket.create_server((host, port))
        self.port = self._server.getsockname()[1]
        self._thread: threading.Thread | None = None
        self._stopping = False

    def start(self) -> "FakeAllocatorHost":
        """Serve in a background thread (for tests)."""
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()
        return self

    def serve_forever(self) -> None:
        while not self._stopping:
            try:
                conn, _ = self._server.accept()
            except OSError:
                return                                    # server socket closed by stop()
            with conn, conn.makefile("rb") as rfile:
                protocol = FakeAllocatorProtocol()        # fresh state per client
                for raw in rfile:
                    reply = protocol.handle_line(raw.decode("utf-8", errors="replace"))
                    try:
                        conn.sendall((reply + "\n").encode("utf-8"))
                    except OSError:
                        break

    def stop(self) -> None:
        self._stopping = True
        self._server.close()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()
