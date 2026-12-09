import os
import tempfile
import unittest

from csvsummary.load import dedupe_orders, load_orders

HEADER = "order_id,date,region,product,qty,unit_price\n"


def order(order_id, qty=1):
    return {"order_id": order_id, "date": "2026-11-01", "region": "North", "product": "Notebook",
            "qty": qty, "unit_price": 3.2}


class LoadTest(unittest.TestCase):
    def test_parses_numbers(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "o.csv")
            with open(path, "w", encoding="utf-8") as f:
                f.write(HEADER + "A1,2026-11-01,South,Stapler,3,8.75\n")
            [o] = load_orders(path)
        self.assertEqual((o["order_id"], o["qty"], o["unit_price"]), ("A1", 3, 8.75))

    def test_dedupe_keeps_first_of_each_id(self):
        kept = dedupe_orders([order("A1", 1), order("A2"), order("A1", 9)])
        self.assertEqual([(o["order_id"], o["qty"]) for o in kept], [("A1", 1), ("A2", 1)])


if __name__ == "__main__":
    unittest.main()
