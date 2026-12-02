"""Unit tests for /api/card and /api/chain."""

from fastapi.testclient import TestClient


def test_card_returns_2_0_schema(client: TestClient):
    r = client.get("/api/card")
    assert r.status_code == 200
    card = r.json()
    assert card["schema_version"] == "2.0"
    assert "stepwise_chain" in card
    assert "risk_calibration" in card
    assert card["risk_calibration"]["threat_profile"] in {
        "honest-but-curious-server", "malicious-server", "malicious-client",
        "malicious-coalition", "external-only",
    }


def test_chain_list_is_ordered(client: TestClient):
    r = client.get("/api/chain")
    assert r.status_code == 200
    blocks = r.json()
    rounds = [b["round"] for b in blocks]
    assert rounds == sorted(rounds), "chain blocks must be returned in round order"


def test_chain_verify_returns_shape(client: TestClient):
    r = client.post("/api/chain/verify")
    assert r.status_code == 200
    j = r.json()
    assert "ok" in j
    assert "n_blocks" in j
    assert "errors" in j
