import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rules import calc_points


def run_review() -> dict:
    assert_active = False
    try:
        assert False, "assert работает в обычном режиме"
    except AssertionError:
        assert_active = True

    negative_rejected = False
    try:
        calc_points(-10, rule_version=2)
    except ValueError:
        negative_rejected = True

    return {
        "optimize_flag": not __debug__,
        "assert_active": assert_active,
        "explicit_guard_active": negative_rejected,
    }


if __name__ == "__main__":
    info = run_review()
    print(info)
    if not info["explicit_guard_active"]:
        raise SystemExit(1)
