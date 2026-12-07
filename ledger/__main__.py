"""Entry point for python -m ledger."""

import argparse
from pathlib import Path

from .fx import price_trades
from .parsers import parse_input
from .pnl import calculate_pnl
from .reports import write_reports


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a USD trade ledger from three broker exports.")
    parser.add_argument("--input", type=Path, required=True, help="directory with the three broker files")
    parser.add_argument("--out", type=Path, required=True, help="directory for the three CSV reports")
    args = parser.parse_args()
    try:
        trades, anomalies = parse_input(args.input)
        trades.sort(key=lambda t: (t.executed_at_utc, t.trade_id))
        priced = price_trades(trades)
        pnl, oversells = calculate_pnl(priced)
        anomalies.extend(oversells)
        write_reports(args.out, priced, pnl, anomalies)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"ledger: {exc}\n")
    print(f"Wrote {len(priced)} trades, {len(pnl)} tickers and {len(anomalies)} anomalies to {args.out}")


if __name__ == "__main__":
    main()
