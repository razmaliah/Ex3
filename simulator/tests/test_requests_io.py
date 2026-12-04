import pytest

from simulator.config import REPO_ROOT, ConfigLoader
from simulator.requests_io import (
    Request,
    RequestsError,
    read_requests_csv,
    validate_requests,
    write_requests_csv,
)


@pytest.fixture(scope="module")
def building():
    return ConfigLoader().load(REPO_ROOT / "config" / "example.config.json").building


def _write(tmp_path, text):
    p = tmp_path / "requests.csv"
    p.write_text(text, encoding="utf-8")
    return p


def test_contract_example_reads(tmp_path, building):
    p = _write(tmp_path, "request_id,time_s,src,dst\nR1,3.10,0,7\nR2,9.85,0,12\n")
    assert read_requests_csv(p, building) == [Request(3.10, "R1", 0, 7), Request(9.85, "R2", 0, 12)]


def test_round_trip_sorts_and_formats(tmp_path):
    reqs = [Request(5.0, "R2", 3, 0), Request(1.234, "R1", 0, 3)]
    p = tmp_path / "out.csv"
    write_requests_csv(p, reqs)
    assert p.read_text(encoding="utf-8") == "request_id,time_s,src,dst\nR1,1.23,0,3\nR2,5.00,3,0\n"


def test_sort_order_is_time_then_id():
    assert sorted([Request(1.0, "R2", 0, 1), Request(1.0, "R1", 0, 1), Request(0.5, "R3", 0, 1)]) == [
        Request(0.5, "R3", 0, 1), Request(1.0, "R1", 0, 1), Request(1.0, "R2", 0, 1)]


def test_to_message_matches_contract():
    assert Request(3.1, "R1", 0, 7).to_message() == {"request_id": "R1", "time_s": 3.1, "src": 0, "dst": 7}


def test_wrong_header(tmp_path):
    with pytest.raises(RequestsError, match="header"):
        read_requests_csv(_write(tmp_path, "id,time,src,dst\nR1,1,0,1\n"))


def test_bad_number(tmp_path):
    with pytest.raises(RequestsError, match="line 2"):
        read_requests_csv(_write(tmp_path, "request_id,time_s,src,dst\nR1,abc,0,1\n"))


def test_missing_file(tmp_path):
    with pytest.raises(RequestsError, match="not found"):
        read_requests_csv(tmp_path / "nope.csv")


@pytest.mark.parametrize("reqs,msg", [
    ([Request(1, "R1", 3, 3)], "src == dst"),
    ([Request(1, "R1", 0, 1), Request(2, "R1", 0, 2)], "duplicate"),
    ([Request(2, "R1", 0, 1), Request(1, "R2", 0, 2)], "not sorted"),
    ([Request(-1, "R1", 0, 1)], "negative"),
])
def test_validation_errors(reqs, msg):
    with pytest.raises(RequestsError, match=msg):
        validate_requests(reqs)


def test_unservable_pair(building):
    # in the example config every floor pair is served by E1, so use a floor outside the building
    with pytest.raises(RequestsError, match="no elevator"):
        validate_requests([Request(1, "R1", 0, 30)], building)
