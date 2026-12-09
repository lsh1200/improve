"""Command line: python -m csvsummary data/orders.csv"""

import argparse

from .load import load_orders
from .report import build_summary


def main(argv=None):
    parser = argparse.ArgumentParser(prog="csvsummary", description="Summarise an orders CSV export.")
    parser.add_argument("path", help="orders CSV file")
    args = parser.parse_args(argv)
    print(build_summary(load_orders(args.path)))
    return 0
