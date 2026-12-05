import json
import socket
import sys
import threading

import pytest

from simulator.allocator_client import (
    AllocatorError,
    ContractValidator,
    FirstFitAllocator,
    TcpAllocatorClient,
)
from simulator.config import REPO_ROOT, ConfigLoader
from simulator.fake_allocator_host import FakeAllocatorHost, FakeAllocatorProtocol
from simulator.requests_io import Request

EXAMPLE = REPO_ROOT / "config" / "example.config.json"
STATE_E1 = {"elevator_id": "E1", "time_s": 0.0, "floor": 0, "queue": [], "persons": 0, "load_kg": 0.0}


@pytest.fixture
def raw():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


@pytest.fixture
def raw_e1_low(raw):
    """E1 serves only 0..5, so requests between 10..20 must go to E2."""
    raw["building"]["elevators"][0]["floors"] = {"min": 0, "max": 5}
    return raw


# ---------- FirstFitAllocator ----------

def test_first_fit_picks_first_car_in_config_order(raw):
    a = FirstFitAllocator()
    a.configure(raw)
    assert a.request(Request(0, "R1", 12, 15)) == "E1"


def test_first_fit_skips_cars_that_do_not_serve(raw_e1_low):
    a = FirstFitAllocator()
    a.configure(raw_e1_low)
    assert a.request(Request(0, "R1", 12, 15)) == "E2"
    assert a.request(Request(0, "R2", 0, 3)) == "E1"


def test_first_fit_errors(raw_e1_low):
    a = FirstFitAllocator()
    with pytest.raises(AllocatorError, match="no config"):
        a.request(Request(0, "R1", 0, 3))
    a.configure(raw_e1_low)
    with pytest.raises(AllocatorError, match="no elevator"):
        a.request(Request(0, "R1", 3, 15))          # E1 has no 15, E2 has no 3
    with pytest.raises(AllocatorError, match="unknown elevator"):
        a.report_state({**STATE_E1, "elevator_id": "E9"})


# ---------- protocol (exact reply lines: a reference for the C++ ProtocolHandler) ----------

@pytest.fixture
def protocol(raw):
    p = FakeAllocatorProtocol()
    assert p.handle_line(json.dumps({"type": "config", "body": raw})) == '{"type":"ack"}'
    return p


def test_protocol_golden_lines(protocol):
    assert protocol.handle_line(json.dumps({"type": "state", "body": STATE_E1})) == '{"type":"ack"}'
    req = {"request_id": "R1", "time_s": 3.1, "src": 0, "dst": 7}
    assert protocol.handle_line(json.dumps({"type": "request", "body": req})) == \
        '{"type":"response","body":{"request_id":"R1","elevator_id":"E1"}}'


@pytest.mark.parametrize("line,msg", [
    ("not json", "invalid JSON"),
    ('{"type":"dance","body":{}}', "unknown message type"),
    ('{"type":"request","body":{"request_id":"R1","time_s":1,"src":0,"dst":2,"extra":1}}', "Request breaks"),
    ('{"type":"state","body":{"elevator_id":"E9","time_s":0,"floor":0,"queue":[]}}', "unknown elevator"),
    ('{"type":"request","body":{},"more":1}', "message must be"),
])
def test_protocol_errors(protocol, line, msg):
    reply = json.loads(protocol.handle_line(line))
    assert reply["type"] == "error" and msg in reply["body"]["message"]


def test_protocol_request_before_config():
    reply = json.loads(FakeAllocatorProtocol().handle_line('{"type":"state","body":{}}'))
    assert reply["type"] == "error" and "before config" in reply["body"]["message"]


# ---------- TCP client against the fake host ----------

@pytest.fixture
def host():
    with FakeAllocatorHost() as h:
        yield h


def test_tcp_round_trip(host, raw_e1_low):
    with TcpAllocatorClient(port=host.port, validate=True) as client:
        client.configure(raw_e1_low)
        client.report_state(STATE_E1)
        assert client.request(Request(1.5, "R1", 12, 15)) == "E2"
        assert client.request(Request(2.0, "R2", 0, 3)) == "E1"


def test_tcp_server_error_becomes_allocator_error(host, raw):
    with TcpAllocatorClient(port=host.port) as client:
        client.configure(raw)
        with pytest.raises(AllocatorError, match="unknown elevator"):
            client.report_state({**STATE_E1, "elevator_id": "E9"})


def test_tcp_validate_rejects_bad_body_before_sending(host, raw):
    with TcpAllocatorClient(port=host.port, validate=True) as client:
        client.configure(raw)
        with pytest.raises(AllocatorError, match="ElevatorState breaks"):
            client.report_state({**STATE_E1, "speed": 3})


def test_tcp_request_before_configure(host):
    with TcpAllocatorClient(port=host.port) as client:
        with pytest.raises(AllocatorError, match="configure"):
            client.request(Request(0, "R1", 0, 3))


def test_tcp_connection_refused():
    with socket.socket() as s:                    # find a port nobody listens on
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with pytest.raises(AllocatorError, match="cannot connect"):
        TcpAllocatorClient(port=port)


def _one_shot_server(reply: str):
    """Accept one client, answer every line with `reply`."""
    srv = socket.create_server(("127.0.0.1", 0))

    def run():
        conn, _ = srv.accept()
        with conn, conn.makefile("rb") as f:
            for _ in f:
                conn.sendall((reply + "\n").encode())
        srv.close()
    threading.Thread(target=run, daemon=True).start()
    return srv.getsockname()[1]


def test_tcp_rejects_response_for_other_request(raw):
    port = _one_shot_server('{"type":"response","body":{"request_id":"R9","elevator_id":"E1"}}')
    with TcpAllocatorClient(port=port) as client:
        client._building = ConfigLoader().from_dict(raw).building   # skip configure (server only answers R9)
        with pytest.raises(AllocatorError, match="'R9'"):
            client.request(Request(0, "R1", 0, 3))


def test_tcp_rejects_car_that_does_not_serve(raw):
    port = _one_shot_server('{"type":"response","body":{"request_id":"R1","elevator_id":"E2"}}')
    with TcpAllocatorClient(port=port) as client:
        client._building = ConfigLoader().from_dict(raw).building
        with pytest.raises(AllocatorError, match="does not serve"):
            client.request(Request(0, "R1", 0, 3))            # E2 has no floor 3


def test_launch_local_starts_and_stops_a_host_process(raw):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    client = TcpAllocatorClient.launch_local([sys.executable, "-m", "simulator", "fake-allocator"],
                                             port=port, strategy="first_fit")
    process = client._process
    try:
        client.configure(raw)
        assert client.request(Request(0, "R1", 0, 3)) == "E1"
    finally:
        client.close()
    assert process.poll() is not None                     # stopped


def test_contract_validator_accepts_contract_examples():
    v = ContractValidator()
    v.validate("Request", {"request_id": "R1", "time_s": 3.1, "src": 0, "dst": 7})
    v.validate("Response", {"request_id": "R1", "elevator_id": "E1"})
    v.validate("ElevatorState", STATE_E1)
