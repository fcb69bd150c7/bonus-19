import unittest
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from debug.k4_filter import filter_lots_after, filter_lots_before


SAMPLE_LOTS = [
    {"id": 1, "receipt_no": "R1", "available_points": 6, "expires_date": "2027-03-08"},
    {"id": 2, "receipt_no": "R2", "available_points": 9, "expires_date": "2027-03-10"},
    {"id": 3, "receipt_no": "R3", "available_points": 3, "expires_date": "2027-03-20"},
    {"id": 4, "receipt_no": "R4", "available_points": 0, "expires_date": "2027-03-08"},
]


class TestK4Change(unittest.TestCase):
    def test_before_returns_all_positive(self):
        rows = filter_lots_before(SAMPLE_LOTS)
        self.assertEqual([r["receipt_no"] for r in rows], ["R1", "R2", "R3"])

    def test_after_filters_expiring_within_days(self):
        rows = filter_lots_after(SAMPLE_LOTS, as_of_date="2027-03-07", expiring_within_days=3)
        self.assertEqual([r["receipt_no"] for r in rows], ["R1", "R2"])


if __name__ == "__main__":
    unittest.main()
