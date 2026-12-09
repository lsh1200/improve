"""Read an orders CSV export into a list of order dicts."""

import csv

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


def dedupe_orders(orders):
    """Drop repeated order ids (the export sometimes writes an order twice), keeping the first."""
    seen = []
    kept = []
    for order in orders:
        if order["order_id"] not in seen:
            seen.append(order["order_id"])
            kept.append(order)
    return kept


def load_orders(path):
    with open(path, newline="", encoding="utf-8") as f:
        rows = csv.reader(f)
        next(rows)  # header
        orders = [parse_row(dict(zip(FIELDS, row))) for row in rows]
    return dedupe_orders(orders)
