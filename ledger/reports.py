"""Write the three ledger reports with rounding only at the CSV boundary."""

import csv
from collections.abc import Iterable
from pathlib import Path
from tempfile import TemporaryDirectory

from .model import Anomaly, PnlRow, PricedTrade

LEDGER_COLUMNS = (
    "trade_id", "broker", "executed_at_utc", "ticker", "side", "quantity",
    "price", "currency", "fee", "price_usd", "fee_usd", "fx_rate", "fx_date",
    "source_file", "source_row",
)
PNL_COLUMNS = (
    "ticker", "buys", "sells", "quantity_bought", "quantity_sold",
    "realized_pnl_usd", "fees_usd", "open_quantity",
)
ANOMALY_COLUMNS = ("source_file", "source_row", "reason", "raw")


def _ledger_row(priced: PricedTrade) -> tuple:
    trade = priced.trade
    return (
        trade.trade_id, trade.broker, trade.executed_at_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        trade.ticker, trade.side, format(trade.quantity, "f"), format(trade.price, "f"),
        trade.currency, format(trade.fee, "f"), f"{priced.price_usd:z.4f}",
        f"{priced.fee_usd:z.4f}", f"{priced.fx_rate:z.6f}", priced.fx_date.isoformat(),
        trade.source_file, trade.source_row,
    )


def _pnl_row(row: PnlRow) -> tuple:
    return (
        row.ticker, row.buys, row.sells, f"{row.quantity_bought:z.2f}",
        f"{row.quantity_sold:z.2f}", f"{row.realized_pnl_usd:z.2f}",
        f"{row.fees_usd:z.2f}", f"{row.open_quantity:z.2f}",
    )


def _write_csv(path: Path, header: tuple[str, ...], rows: Iterable[tuple]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def write_reports(
    out: Path, trades: list[PricedTrade], pnl: list[PnlRow], anomalies: list[Anomaly]
) -> None:
    out.mkdir(parents=True, exist_ok=True)
    by_source = sorted(anomalies, key=lambda a: (a.source_file, a.source_row, a.reason))
    with TemporaryDirectory(dir=out) as staging:
        tmp = Path(staging)
        _write_csv(tmp / "ledger.csv", LEDGER_COLUMNS, map(_ledger_row, trades))
        _write_csv(tmp / "pnl.csv", PNL_COLUMNS, map(_pnl_row, sorted(pnl, key=lambda p: p.ticker)))
        _write_csv(
            tmp / "anomalies.csv", ANOMALY_COLUMNS,
            ((a.source_file, a.source_row, a.reason, a.raw) for a in by_source),
        )
        files = list(tmp.iterdir())
        for file in files:
            if (out / file.name).is_dir():
                raise IsADirectoryError(f"expected a CSV file at {out / file.name}")
        for file in files:
            file.replace(out / file.name)
