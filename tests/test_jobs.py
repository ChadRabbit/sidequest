

def test_quick_kinds_use_their_own_lane():
    from sidequest.jobs import _QUICK_KINDS

    assert {"grade", "hint"} <= _QUICK_KINDS
    assert "plan_rest" not in _QUICK_KINDS and "plan" not in _QUICK_KINDS
