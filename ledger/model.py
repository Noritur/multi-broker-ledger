"""Records passed between the import, pricing and reporting steps."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal


@dataclass(frozen=True)
class Trade:
    trade_id: str
    broker: str
    executed_at_utc: datetime
    ticker: str
    side: str
    quantity: Decimal
    price: Decimal
    currency: str
    fee: Decimal
    source_file: str
    source_row: int
    raw: str


@dataclass(frozen=True)
class Anomaly:
    source_file: str
    source_row: int
    reason: str
    raw: str


@dataclass(frozen=True)
class PricedTrade:
    trade: Trade
    price_usd: Decimal
    fee_usd: Decimal
    fx_rate: Decimal
    fx_date: date


@dataclass(frozen=True)
class PnlRow:
    ticker: str
    buys: int
    sells: int
    quantity_bought: Decimal
    quantity_sold: Decimal
    realized_pnl_usd: Decimal
    fees_usd: Decimal
    open_quantity: Decimal
