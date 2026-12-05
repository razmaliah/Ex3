"""The simulator's only link to the allocator (low-level design §3.2.7, protocol: HLD §2.4).

- `TcpAllocatorClient` talks to a real allocator (C++ PC host or ESP32) over TCP:
  one JSON line `{"type": ..., "body": ...}` out, one line back (lock-step).
- `FirstFitAllocator` is an in-process fake for tests: the first car (config order) that serves src and dst.
- `ContractValidator` checks message bodies against the contract schema (testing strategy §4.3).
"""
from __future__ import annotations

import json
import socket
import subprocess
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Sequence

import jsonschema

from simulator.config import DEFAULT_SCHEMA_PATH, BuildingSpec, ConfigLoader
from simulator.requests_io import Request


class AllocatorError(RuntimeError):
    """The allocator replied with an error, broke the protocol, or could not be reached."""


class ContractValidator:
    """Validate a message body against one `$defs` entry of the contract schema."""

    def __init__(self, schema_path: Path = DEFAULT_SCHEMA_PATH):
        schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
        self._validators = {
            name: jsonschema.Draft202012Validator({"$ref": f"#/$defs/{name}", "$defs": schema["$defs"]})
            for name in schema["$defs"]
        }

    def validate(self, name: str, body: object) -> None:
        errors = list(self._validators[name].iter_errors(body))
        if errors:
            raise AllocatorError(f"{name} breaks the contract: " + "; ".join(e.message for e in errors))


class AllocatorClient(ABC):
    @abstractmethod
    def configure(self, raw_config: dict) -> None:
        """Send the SimulationConfig; resets the allocator's state."""

    @abstractmethod
    def report_state(self, state: dict) -> None:
        """Send one ElevatorState."""

    @abstractmethod
    def request(self, request: Request) -> str:
        """Send a Request, return the chosen elevator_id (final, contract §10)."""

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def check_response(building: BuildingSpec, request: Request, elevator_id: str) -> None:
    """Contract §13.8: the chosen car exists and serves both src and dst."""
    try:
        spec = building.elevator(elevator_id)
    except KeyError:
        raise AllocatorError(f"{request.request_id}: allocator chose unknown elevator {elevator_id!r}") from None
    if not (spec.serves(request.src) and spec.serves(request.dst)):
        raise AllocatorError(f"{request.request_id}: {elevator_id} does not serve {request.src} and {request.dst}")


# ---------------------------------------------------------------------------
# In-process fake
# ---------------------------------------------------------------------------

class FirstFitAllocator(AllocatorClient):
    """Fake for tests and as a reference: the first car (config order) that serves src and dst."""

    def __init__(self):
        self._building: BuildingSpec | None = None

    @property
    def building(self) -> BuildingSpec:
        if self._building is None:
            raise AllocatorError("no config received yet")
        return self._building

    def configure(self, raw_config: dict) -> None:
        try:
            self._building = ConfigLoader().from_dict(raw_config).building
        except ValueError as e:
            raise AllocatorError(str(e)) from None

    def report_state(self, state: dict) -> None:
        try:
            self.building.elevator(state["elevator_id"])
        except KeyError:
            raise AllocatorError(f"unknown elevator {state.get('elevator_id')!r}") from None

    def request(self, request: Request) -> str:
        for e in self.building.elevators:
            if e.serves(request.src) and e.serves(request.dst):
                return e.id
        raise AllocatorError(f"{request.request_id}: no elevator serves {request.src} and {request.dst}")


# ---------------------------------------------------------------------------
# TCP client
# ---------------------------------------------------------------------------

class TcpAllocatorClient(AllocatorClient):
    def __init__(self, host: str = "127.0.0.1", port: int = 5555, timeout_s: float = 5.0,
                 validate: bool = False, connect_timeout_s: float | None = None):
        """`validate=True` checks every body sent and received against the contract schema.
        `connect_timeout_s`: keep retrying the connection this long (e.g. while a host process starts)."""
        self._validator = ContractValidator() if validate else None
        self._process: subprocess.Popen | None = None
        self._building: BuildingSpec | None = None
        self._sock = self._connect(host, port, timeout_s, connect_timeout_s or 0.0)
        self._rfile = self._sock.makefile("rb")

    @classmethod
    def launch_local(cls, command: Sequence[str] | Path | str, port: int = 5555, strategy: str = "marginal",
                     startup_timeout_s: float = 10.0, **kwargs) -> "TcpAllocatorClient":
        """Start an allocator host process (`<command> --port P --strategy S`) and connect to it.
        The process is stopped by close()."""
        cmd = [str(command)] if isinstance(command, (str, Path)) else [str(c) for c in command]
        process = subprocess.Popen(cmd + ["--port", str(port), "--strategy", strategy])
        try:
            client = cls(port=port, connect_timeout_s=startup_timeout_s, **kwargs)
        except Exception:
            process.kill()
            process.wait()
            raise
        client._process = process
        return client

    def configure(self, raw_config: dict) -> None:
        self._building = ConfigLoader().from_dict(raw_config).building
        self._expect_ack(self._send("config", raw_config))

    def report_state(self, state: dict) -> None:
        self._check("ElevatorState", state)
        self._expect_ack(self._send("state", state))

    def request(self, request: Request) -> str:
        if self._building is None:
            raise AllocatorError("configure() must be called before request()")
        body = request.to_message()
        self._check("Request", body)
        reply = self._send("request", body)
        if reply.get("type") != "response" or not isinstance(reply.get("body"), dict):
            raise AllocatorError(f"expected a response to {request.request_id}, got {reply!r}")
        self._check("Response", reply["body"])
        if reply["body"].get("request_id") != request.request_id:
            raise AllocatorError(f"response is for {reply['body'].get('request_id')!r}, "
                                 f"expected {request.request_id!r}")
        elevator_id = reply["body"]["elevator_id"]
        check_response(self._building, request, elevator_id)
        return elevator_id

    def close(self) -> None:
        try:
            self._rfile.close()
            self._sock.close()
        finally:
            if self._process is not None:
                self._process.terminate()
                try:
                    self._process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._process.kill()
                self._process = None

    # ---------- internals ----------

    @staticmethod
    def _connect(host: str, port: int, timeout_s: float, retry_s: float) -> socket.socket:
        deadline = time.monotonic() + retry_s
        while True:
            try:
                sock = socket.create_connection((host, port), timeout=timeout_s)
                sock.settimeout(timeout_s)
                return sock
            except OSError as e:
                if time.monotonic() >= deadline:
                    raise AllocatorError(f"cannot connect to allocator at {host}:{port}: {e}") from None
                time.sleep(0.05)

    def _send(self, msg_type: str, body: dict | None) -> dict:
        message = {"type": msg_type, "body": body}
        line = json.dumps(message, separators=(",", ":"), ensure_ascii=False) + "\n"
        try:
            self._sock.sendall(line.encode("utf-8"))
            reply_line = self._rfile.readline()
        except OSError as e:                    # includes socket.timeout
            raise AllocatorError(f"no reply to {msg_type}: {e}") from None
        if not reply_line:
            raise AllocatorError(f"allocator closed the connection after {msg_type}")
        try:
            reply = json.loads(reply_line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise AllocatorError(f"reply is not JSON: {reply_line[:200]!r}") from None
        if not isinstance(reply, dict):
            raise AllocatorError(f"reply is not a JSON object: {reply!r}")
        if reply.get("type") == "error":
            raise AllocatorError(f"allocator error after {msg_type}: {(reply.get('body') or {}).get('message')}")
        return reply

    @staticmethod
    def _expect_ack(reply: dict) -> None:
        if reply != {"type": "ack"}:
            raise AllocatorError(f"expected {{'type': 'ack'}}, got {reply!r}")

    def _check(self, name: str, body: dict) -> None:
        if self._validator is not None:
            self._validator.validate(name, body)
