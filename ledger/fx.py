"""Convert trade prices and fees using Frankfurter's historical ECB rates."""

from bisect import bisect_right
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import json
from http.client import HTTPException
from urllib.error import URLError
from urllib.request import urlopen

from .model import PricedTrade, Trade

_URL = "https://api.frankfurter.dev/v1/{start}..{end}?base=EUR&symbols=USD,PLN,CHF,GBP"
_MAX_REQUESTS = 10


def _fetch_rates(start: date, end: date) -> dict[date, dict[str, Decimal]]:
    url = _URL.format(start=start.isoformat(), end=end.isoformat())
    try:
        with urlopen(url, timeout=30) as response:
            data = json.load(response, parse_float=Decimal, parse_int=Decimal)
    except (OSError, URLError, HTTPException) as exc:
        raise OSError(f"Frankfurter request failed: {exc}") from exc
    except (ValueError, UnicodeError) as exc:
        raise ValueError("Invalid Frankfurter JSON response") from exc
    if not isinstance(data, dict) or data.get("base") != "EUR" or not isinstance(data.get("rates"), dict):
        raise ValueError("Invalid Frankfurter response: expected EUR rates")
    result = {}
    for key, values in data["rates"].items():
        try:
            day = date.fromisoformat(key)
            if day > end or not isinstance(values, dict):
                raise ValueError
            converted = {}
            for currency, value in values.items():
                if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
                    raise ValueError
                number = Decimal(value)
                if not number.is_finite() or number <= 0:
                    raise ValueError
                converted[currency] = number
            result[day] = converted
        except (ValueError, TypeError, InvalidOperation) as exc:
            raise ValueError("Invalid Frankfurter response: malformed rate or date") from exc
    return result


def price_trades(trades: list[Trade]) -> list[PricedTrade]:
    """Return priced trades in input order; fail if historical rates are unavailable."""
    trades = list(trades)
    foreign = [t for t in trades if t.currency != "USD"]
    rates = {}
    if foreign:
        first_day = min(t.executed_at_utc.date() for t in foreign)
        start = first_day - timedelta(days=min(14, (first_day - date.min).days))
        end = max(t.executed_at_utc.date() for t in foreign)
        for attempt in range(_MAX_REQUESTS):
            rates.update(_fetch_rates(start, end))
            rate_days = {currency: sorted(day for day, values in rates.items()
                                          if "USD" in values and (currency == "EUR" or currency in values))
                         for currency in {t.currency for t in foreign}}
            missing = [trade for trade in foreign
                       if not bisect_right(rate_days[trade.currency], trade.executed_at_utc.date())]
            if not missing:
                break
            if attempt == _MAX_REQUESTS - 1 or start == date.min:
                currencies = ", ".join(sorted({t.currency for t in missing}))
                raise ValueError(f"No previous Frankfurter rate for: {currencies}")
            end = start - timedelta(days=1)
            start = end - timedelta(days=min(29, (end - date.min).days))
    result = []
    for trade in trades:
        day = trade.executed_at_utc.date()
        if trade.currency == "USD":
            rate, fx_date = Decimal(1), day
        else:
            days = rate_days[trade.currency]
            fx_date = days[bisect_right(days, day) - 1]
            rate = rates[fx_date]["USD"] / (Decimal(1) if trade.currency == "EUR" else rates[fx_date][trade.currency])
        result.append(PricedTrade(trade, trade.price * rate, trade.fee * rate, rate, fx_date))
    return result
