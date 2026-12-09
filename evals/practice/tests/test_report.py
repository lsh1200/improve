import os
import unittest

from csvsummary.load import load_orders
from csvsummary.report import build_summary

DATA = os.path.join(os.path.dirname(__file__), "..", "data", "orders.csv")


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.orders = load_orders(DATA)
        self.summary = build_summary(self.orders)

    def test_counts_each_order_once(self):
        self.assertIn("Orders: 40", self.summary)

    def test_region_totals_add_up_to_revenue(self):
        lines = self.summary.splitlines()
        start = lines.index("By region:") + 1
        regions = [float(l.split(":")[1]) for l in lines[start:start + 4]]
        revenue = float(next(l for l in lines if l.startswith("Revenue:")).split(":")[1])
        self.assertAlmostEqual(sum(regions), revenue, places=2)

    def test_product_lines_sorted(self):
        lines = self.summary.splitlines()
        products = [l.strip().split(":")[0] for l in lines[lines.index("By product:") + 1:]]
        self.assertEqual(products, sorted(products))


if __name__ == "__main__":
    unittest.main()
