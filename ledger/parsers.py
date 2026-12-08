"""Import the three broker formats while retaining source record text."""

import csv
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .model import Anomaly, Trade


_DATE_FORMATS = {"A": "%m/%d/%Y", "B": "%d.%m.%Y"}
_SIDES = {"B": "BUY", "BUY": "BUY", "S": "SELL", "SELL": "SELL"}
_CURRENCIES = {"USD", "EUR", "PLN", "CHF", "GBP"}
_EXCHANGE_SUFFIXES = {"US", "NL", "PL", "CH", "DE", "GB"}
_GROUPED_NUMBER = re.compile(r"[+-]?\d{1,3}(?:\s+\d{3})+(?:[.,]\d*)?(?:[eE][+-]?\d+)?")
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_ONE_SECOND = timedelta(seconds=1)


@dataclass(frozen=True)
class _Record:
    broker: str
    source_file: str
    source_row: int
    raw: str
    executed_at: object
    ticker: object
    side: object
    quantity: object
    price: object
    currency: object
    fee: object


class _InvalidTrade(ValueError):
    """The exception message is the row's anomaly reason."""


def _csv_records(path: Path, broker: str, delimiter: str) -> Iterator[_Record]:
    if broker == "A":
        date_column, ticker_column, side_column, fee_column = (
            "Date", "Symbol", "Side", "Commission"
        )
        required = {date_column, ticker_column, side_column, "Quantity", "Price"}
    else:
        date_column, ticker_column, side_column, fee_column = (
            "Trade Date", "Instrument", "Direction", "Fee"
        )
        required = {date_column, ticker_column, side_column, "Quantity", "Price", "Currency"}

    with path.open(encoding="utf-8-sig", newline="") as source:
        lines = source.readlines()
    reader = csv.reader(lines, delimiter=delimiter, strict=True)
    try:
        header = [column.strip() for column in next(reader, [])]
        if (
            reader.line_num != 1
            or not required.issubset(header)
            or len(set(header)) != len(header)
        ):
            raise ValueError(f"{path.name}: invalid header")

        previous_line = reader.line_num
        for values in reader:
            source_row = previous_line + 1
            raw = "".join(lines[previous_line:reader.line_num]).rstrip("\r\n")
            previous_line = reader.line_num
            if not raw.strip():
                continue
            if len(values) > len(header):
                raise ValueError(f"{path.name}:{source_row}: more fields than header columns")

            row = dict(zip(header, values))
            yield _Record(
                broker=broker,
                source_file=path.name,
                source_row=source_row,
                raw=raw,
                executed_at=row.get(date_column),
                ticker=row.get(ticker_column),
                side=row.get(side_column),
                quantity=row.get("Quantity"),
                price=row.get("Price"),
                currency="USD" if broker == "A" else row.get("Currency"),
                fee=row.get(fee_column),
            )
    except csv.Error as error:
        raise ValueError(f"{path.name}:{reader.line_num}: {error}") from error


class _JsonSource:
    """Walk the outer containers and use the standard decoder for their values."""

    def __init__(self, source: str) -> None:
        self.source = source
        self.position = 0
        self.decoder = json.JSONDecoder(
            parse_float=Decimal, parse_int=Decimal, parse_constant=Decimal
        )

    def _skip_space(self) -> None:
        while self.position < len(self.source) and self.source[self.position] in " \t\r\n":
            self.position += 1

    def _take(self, token: str) -> bool:
        self._skip_space()
        if self.source.startswith(token, self.position):
            self.position += len(token)
            return True
        return False

    def _expect(self, token: str) -> None:
        if not self._take(token):
            raise ValueError(f"expected {token!r} at character {self.position + 1}")

    def _items(self, opening: str, closing: str) -> Iterator[None]:
        self._expect(opening)
        if self._take(closing):
            return
        while True:
            yield
            if self._take(closing):
                return
            self._expect(",")

    def object_keys(self) -> Iterator[str]:
        for _ in self._items("{", "}"):
            key = self.value()
            if not isinstance(key, str):
                raise ValueError(f"expected an object key at character {self.position + 1}")
            self._expect(":")
            yield key

    def array_items(self) -> Iterator[None]:
        return self._items("[", "]")

    def value(self) -> object:
        self._skip_space()
        value, self.position = self.decoder.raw_decode(self.source, self.position)
        return value

    def value_with_raw(self) -> tuple[object, str]:
        self._skip_space()
        start = self.position
        value = self.value()
        return value, self.source[start:self.position]

    def finish(self) -> None:
        self._skip_space()
        if self.position != len(self.source):
            raise ValueError(f"extra JSON data at character {self.position + 1}")


def _json_order(document: _JsonSource) -> tuple[dict[str, object], list[tuple[object, str]]]:
    fields = {}
    fills = None
    for key in document.object_keys():
        if key == "fills":
            fills = [document.value_with_raw() for _ in document.array_items()]
        else:
            fields[key] = document.value()
    if fills is None:
        raise ValueError("order is missing its fills array")
    return fields, fills


def _json_records(path: Path) -> Iterator[_Record]:
    # Keep CRLF and other original whitespace inside each fill's source text.
    with path.open(encoding="utf-8-sig", newline="") as source:
        document = _JsonSource(source.read())
    orders = None
    try:
        for key in document.object_keys():
            if key == "orders":
                orders = [_json_order(document) for _ in document.array_items()]
            else:
                document.value()
        document.finish()
        if orders is None:
            raise ValueError("export is missing its orders array")
    except (ValueError, InvalidOperation, RecursionError) as error:
        raise ValueError(f"{path.name}: {error}") from error

    source_row = 0
    for order, fills in orders:
        for fill, raw in fills:
            source_row += 1
            fields = fill if isinstance(fill, dict) else {}
            yield _Record(
                broker="C",
                source_file=path.name,
                source_row=source_row,
                raw=raw,
                executed_at=fields.get("executed_at"),
                ticker=order.get("symbol"),
                side=order.get("side"),
                quantity=fields.get("quantity"),
                price=fields.get("price"),
                currency=order.get("currency"),
                fee=fields.get("fee"),
            )


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _utc_datetime(value: object, broker: str) -> datetime:
    text = _text(value)
    try:
        if broker in _DATE_FORMATS:
            return datetime.strptime(text, _DATE_FORMATS[broker]).replace(tzinfo=timezone.utc)
        try:
            day = date.fromisoformat(text)
        except ValueError:
            timestamp = datetime.fromisoformat(text)
            if timestamp.tzinfo is None:
                raise ValueError("timestamp is missing a UTC offset")
            return timestamp.astimezone(timezone.utc)
        return datetime.combine(day, time.min, tzinfo=timezone.utc)
    except (ValueError, OverflowError) as error:
        raise _InvalidTrade("bad_date") from error


def _number(value: object, broker: str) -> Decimal:
    if isinstance(value, Decimal):
        number = value
    else:
        text = _text(value)
        if broker == "B":
            groups = text.split()
            if len(groups) > 1 and not _GROUPED_NUMBER.fullmatch(text):
                raise _InvalidTrade("unparseable_number")
            text = "".join(groups).replace(",", ".")
        if not text or "_" in text:
            raise _InvalidTrade("unparseable_number")
        try:
            number = Decimal(text)
        except InvalidOperation as error:
            raise _InvalidTrade("unparseable_number") from error

    if not number.is_finite():
        raise _InvalidTrade("unparseable_number")
    return number


def _normalize(record: _Record) -> Trade:
    executed_at = _utc_datetime(record.executed_at, record.broker)
    ticker = _text(record.ticker).upper()
    symbol, dot, suffix = ticker.rpartition(".")
    if dot and suffix in _EXCHANGE_SUFFIXES:
        ticker = symbol.rstrip()
    if not ticker:
        raise _InvalidTrade("missing_ticker")
    side = _SIDES.get(_text(record.side).upper())
    if side is None:
        raise _InvalidTrade("bad_side")
    currency = _text(record.currency).upper()
    if currency not in _CURRENCIES:
        raise _InvalidTrade("unknown_currency")
    quantity = _number(record.quantity, record.broker)
    if quantity <= 0:
        raise _InvalidTrade("non_positive_quantity")
    price = _number(record.price, record.broker)
    if price <= 0:
        raise _InvalidTrade("non_positive_price")
    fee = record.fee
    if fee is None or (isinstance(fee, str) and not fee.strip()):
        fee = Decimal(0)
    else:
        fee = _number(fee, record.broker)
    return Trade(
        trade_id=f"{record.broker}-{record.source_row}",
        broker=record.broker,
        executed_at_utc=executed_at,
        ticker=ticker,
        side=side,
        quantity=quantity,
        price=price,
        currency=currency,
        fee=fee,
        source_file=record.source_file,
        source_row=record.source_row,
        raw=record.raw,
    )


def _broker_records(input_dir: Path) -> Iterator[_Record]:
    yield from _csv_records(input_dir / "broker_a.csv", "A", ",")
    yield from _csv_records(input_dir / "broker_b.csv", "B", ";")
    yield from _json_records(input_dir / "broker_c.json")


def parse_input(input_dir: Path) -> tuple[list[Trade], list[Anomaly]]:
    """Return accepted trades and rejected records in broker and source order."""
    trades: list[Trade] = []
    anomalies: list[Anomaly] = []
    accepted_times: dict[tuple[str, str, str, Decimal, Decimal, int], datetime] = {}
    for record in _broker_records(input_dir):
        try:
            trade = _normalize(record)
        except _InvalidTrade as error:
            anomalies.append(Anomaly(record.source_file, record.source_row, str(error), record.raw))
            continue

        timestamp = trade.executed_at_utc
        key = (trade.broker, trade.ticker, trade.side, trade.quantity, trade.price)
        elapsed = timestamp - _EPOCH
        second = elapsed.days * 86_400 + elapsed.seconds
        # A bucket can hold one accepted timestamp. Only its immediate neighbors
        # can contain a match within one second.
        nearby_times = (
            accepted_times.get((*key, nearby_second))
            for nearby_second in (second - 1, second, second + 1)
        )
        if any(
            previous is not None and abs(timestamp - previous) <= _ONE_SECOND
            for previous in nearby_times
        ):
            anomalies.append(Anomaly(record.source_file, record.source_row, "duplicate", record.raw))
        else:
            accepted_times[(*key, second)] = timestamp
            trades.append(trade)

    return trades, anomalies
