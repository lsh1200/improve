import unittest

from csvsummary import stats


class StatsTest(unittest.TestCase):
    def test_median_odd_and_even(self):
        self.assertEqual(stats.median([3, 1, 2]), 2)
        self.assertEqual(stats.median([4, 1, 3, 2]), 2.5)

    def test_median_empty(self):
        self.assertEqual(stats.median([]), 0.0)

    def test_totals_by_product(self):
        orders = [{"product": "A", "qty": 2, "unit_price": 1.5}, {"product": "A", "qty": 1, "unit_price": 1.0},
                  {"product": "B", "qty": 1, "unit_price": 4.0}]
        self.assertEqual(stats.totals_by(orders, "product"), {"A": 4.0, "B": 4.0})


if __name__ == "__main__":
    unittest.main()
