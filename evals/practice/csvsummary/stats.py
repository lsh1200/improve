"""Numbers for the summary."""


def revenue(order):
    return order["qty"] * order["unit_price"]


def total_revenue(orders):
    return sum(revenue(o) for o in orders)


def totals_by(orders, key):
    totals = {}
    for o in orders:
        totals[o[key]] = totals.get(o[key], 0.0) + revenue(o)
    return totals


def median(values):
    values = sorted(values)
    if not values:
        return 0.0
    mid = len(values) // 2
    if len(values) % 2:
        return values[mid]
    return (values[mid - 1] + values[mid]) / 2
