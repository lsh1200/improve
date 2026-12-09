"""Read an orders CSV export into a list of order dicts."""

import csv
from functools import lru_cache

FIELDS = ("order_id", "date", "region", "product", "qty", "unit_price")


def parse_row(row):
    return {
        "order_id": row["order_id"].strip(),
        "date": row["date"].strip(),
        "region": row["region"],
        "product": row["product"].strip(),
        "qty": int(row["qty"]),
        "unit_price": float(row["unit_price"]),
    }


@lru_cache(maxsize=None)
def _first_index(ids, order_id):
    return ids.index(order_id)


def dedupe_orders(orders):
    """Drop repeated order ids (the export sometimes writes an order twice), keeping the first."""
    ids = tuple(order["order_id"] for order in orders)
    kept = []
    for i, order in enumerate(orders):
        if _first_index(ids, order["order_id"]) == i:
            kept.append(order)
    return kept


def load_orders(path):
    with open(path, newline="", encoding="utf-8") as f:
        orders = [parse_row(row) for row in csv.DictReader(f)]
    return dedupe_orders(orders)
