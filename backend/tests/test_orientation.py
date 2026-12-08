"""Pure checks for the 180-degree orientation pairing and verdict symmetry."""
import pytest

from domain import orientation as ori


def test_rotation_permutation_is_self_inverse_reversal():
    assert ori.ROTATE_180_PERM == (5, 4, 3, 2, 1, 0)
    points = [10.0, 20, 30, 40, 50, 60]
    once = ori.rotate_180(points)
    assert once == [60, 50, 40, 30, 20, 10]
    assert ori.rotate_180(once) == points


@pytest.mark.parametrize("spelling,expected", [
    ("A", "A"), ("a", "A"), ("0", "A"), ("0deg", "A"),
    ("180", "B"), ("180DEG", "B"), ("swap", "B"), ("换边", "B"), ("对调", "B"),
    ("right", "B"), ("left", "A"), ("RT-B", "B"),
])
def test_normalize_orientation_aliases(spelling, expected):
    assert ori.normalize_orientation(spelling) == expected


def test_rotation_flips_raw_side_bias_but_canonical_restores_it():
    a = [120.0, 114, 138, 132, 111, 107]  # seeded loaded reference base
    b_raw = ori.rotate_180(a)  # the same pad seen after the 180 swap
    assert ori.side_bias(b_raw) == pytest.approx(-ori.side_bias(a))
    assert ori.canonicalize(b_raw, "B") == pytest.approx(a)
    assert ori.side_bias(ori.canonicalize(b_raw, "B")) == pytest.approx(ori.side_bias(a))


def _slot(points, *, latched=True, level=0):
    return {"meter_points": points, "brackets_latched": latched,
            "level_delta_mm": level, "tray_ref": "T1", "submitted_by": "operator"}


def _good_pair():
    empty_a = [6.0, 5, 6, 5, 5, 6]
    loaded_a = [120.0, 114, 138, 132, 111, 107]
    slots = {
        ("A", "empty"): _slot(empty_a),
        ("B", "empty"): _slot(ori.rotate_180(empty_a)),
        ("A", "loaded"): _slot(loaded_a),
        ("B", "loaded"): _slot(ori.rotate_180(loaded_a)),
    }
    refs = {
        "empty": [ori.side_bias(empty_a)] * 24,
        "loaded": [ori.side_bias(loaded_a)] * 24,
    }
    return slots, refs


def test_rotated_pair_yields_pass_and_two_readings():
    slots, refs = _good_pair()
    result = ori.evaluate_pair(slots, refs)
    assert result["verdict"] == "pass", [c for c in result["checks"] if not c["passed"]]
    assert len(result["two_readings"]) == 2
    a, b = result["two_readings"]
    assert a["orientation"] == "A" and b["orientation"] == "B"
    # The two raw readings show the sign flip the supervisor was confused by,
    # while the canonical biases agree.
    assert a["raw_bias_loaded"] == pytest.approx(ori.side_bias([120, 114, 138, 132, 111, 107]))
    assert b["raw_bias_loaded"] == pytest.approx(-a["raw_bias_loaded"])
    assert a["canonical_bias_loaded"] == pytest.approx(b["canonical_bias_loaded"])


def test_verdict_is_independent_of_slot_insertion_order():
    slots, refs = _good_pair()
    import itertools
    verdicts = set()
    for order in itertools.permutations(slots.keys()):
        reordered = {k: slots[k] for k in order}
        verdicts.add(ori.evaluate_pair(reordered, refs)["verdict"])
    assert verdicts == {"pass"}


def test_strong_one_sided_bias_fails_in_both_orientations():
    slots, refs = _good_pair()
    biased = [120.0 + 30, 114, 138 + 30, 132, 111 + 30, 107]
    slots[("A", "loaded")] = _slot(biased)
    slots[("B", "loaded")] = _slot(ori.rotate_180(biased))
    result = ori.evaluate_pair(slots, refs)
    assert result["verdict"] == "fail"
    failed_codes = {c["code"] for c in result["checks"] if not c["passed"]}
    assert "side_bias_loaded" in failed_codes


def test_unlatched_or_tilted_witness_fails():
    slots, refs = _good_pair()
    slots[("A", "empty")] = _slot([6.0, 5, 6, 5, 5, 6], latched=False)
    result = ori.evaluate_pair(slots, refs)
    assert result["verdict"] == "fail"
    assert any(c["code"] == "witness_A_empty" and not c["passed"] for c in result["checks"])

    slots, refs = _good_pair()
    slots[("B", "loaded")] = _slot(ori.rotate_180([120.0, 114, 138, 132, 111, 107]), level=9)
    result = ori.evaluate_pair(slots, refs)
    assert result["verdict"] == "fail"


def test_missing_slots_reports_collecting():
    slots, refs = _good_pair()
    del slots[("B", "loaded")]
    assert ori.evaluate_pair(slots, refs)["verdict"] == "collecting"


def test_model_score_is_recorded_but_verdict_is_gate_driven():
    slots, refs = _good_pair()
    scores = {"empty": {"residual": 0.1, "threshold": 0.45},
              "loaded": {"residual": 9.9, "threshold": 1.0}}
    result = ori.evaluate_pair(slots, refs, scores)
    # The deterministic orientation-invariant gates pass ...
    assert result["verdict"] == "pass"
    model_check = next(c for c in result["checks"]
                       if c["code"] == "kernel_reconstruction_loaded")
    assert model_check["passed"] is False and model_check["blocking"] is False
    # ... while a failing blocking bias gate still overrides the model evidence.
    biased = [120.0 + 40, 114, 138 + 40, 132, 111 + 40, 107]
    slots[("A", "loaded")] = _slot(biased)
    slots[("B", "loaded")] = _slot(ori.rotate_180(biased))
    result = ori.evaluate_pair(slots, refs, scores)
    assert result["verdict"] == "fail"
