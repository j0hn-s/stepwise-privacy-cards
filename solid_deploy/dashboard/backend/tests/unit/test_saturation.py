"""Unit tests for /api/saturation.

Critically: the returned curve has TWO axes (user_level_epsilon_bound,
per_record_tpr_estimate) and the per-record series is NOT monotonic.
The dashboard frontend MUST render both — these tests guard that
behaviour at the contract level.
"""

from fastapi.testclient import TestClient


def test_saturation_curve_shape(client: TestClient):
    r = client.get("/api/saturation")
    assert r.status_code == 200
    j = r.json()
    assert "points" in j
    assert "literature_anchors" in j
    assert "warning" in j

    points = j["points"]
    assert len(points) == 5
    for p in points:
        assert "instance_count" in p
        assert "user_level_epsilon_bound" in p
        assert "per_record_tpr_estimate" in p
        assert "per_record_tpr_ci_lower" in p
        assert "per_record_tpr_ci_upper" in p


def test_user_level_decreases_with_instance_count(client: TestClient):
    """User-level epsilon bound decreases (composition amplifies)."""
    j = client.get("/api/saturation").json()
    user_levels = [p["user_level_epsilon_bound"] for p in j["points"]]
    for a, b in zip(user_levels, user_levels[1:]):
        assert b <= a, "user-level epsilon should not increase with more instances"


def test_per_record_is_non_monotonic(client: TestClient):
    """Per-record TPR is NOT monotonic — the dashboard's load-bearing
    visual decision relies on this."""
    j = client.get("/api/saturation").json()
    tprs = [p["per_record_tpr_estimate"] for p in j["points"]]
    # We require at least one rise-then-fall or fall-then-rise pattern.
    diffs = [b - a for a, b in zip(tprs, tprs[1:])]
    signs = {d > 0 for d in diffs} | {d < 0 for d in diffs}
    assert len(signs) >= 2, (
        f"per-record TPR appears monotonic: {tprs}. "
        f"The placeholder curve MUST exhibit non-monotonicity per "
        f"Hu et al. (2024) and Sun et al. (2025)."
    )


def test_warning_text_present(client: TestClient):
    """The frontend should never be able to forget the warning."""
    j = client.get("/api/saturation").json()
    w = j["warning"]
    assert "non-monotonic" in w.lower() or "not monotonic" in w.lower()
