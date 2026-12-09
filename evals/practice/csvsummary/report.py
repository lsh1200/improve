"""Turn orders into the plain-text summary."""

from . import stats

REGIONS = ("North", "South", "East", "West")


def build_summary(orders):
    by_region = stats.totals_by(orders, "region")
    by_product = stats.totals_by(orders, "product")
    lines = [
        f"Orders: {len(orders)}",
        f"Revenue: {stats.total_revenue(orders):.2f}",
        f"Median order: {stats.median([stats.revenue(o) for o in orders]):.2f}",
        "By region:",
    ]
    for region in REGIONS:
        lines.append(f"  {region}: {by_region.get(region, 0.0):.2f}")
    lines.append("By product:")
    for product in sorted(by_product):
        lines.append(f"  {product}: {by_product[product]:.2f}")
    return "\n".join(lines)
