"""Convert trade prices and fees using Frankfurter's historical ECB rates."""

from bisect import bisect_right
from datetime import timedelta
from decimal import Decimal, InvalidOperation
import json
from urllib.error import URLError
from urllib.request import urlopen

from .model import PricedTrade

_URL = "https://api.frankfurter.dev/v1/{start}..{end}?base=EUR&symbols=USD,PLN,CHF,GBP"
_MAX_REQUESTS = 10


def _fetch_rates(start, end):
    url = _URL.format(start=start.isoformat(), end=end.isoformat())
    try:
        with urlopen(url, timeout=30) as response:
            data = json.load(response, parse_float=Decimal, parse_int=Decimal)
    except (OSError, URLError) as exc:
        raise OSError(f"Frankfurter request failed: {exc}") from exc
    except (ValueError, UnicodeError) as exc:
        raise ValueError("Invalid Frankfurter JSON response") from exc
    if not isinstance(data, dict) or data.get("base") != "EUR" or not isinstance(data.get("rates"), dict):
        raise ValueError("Invalid Frankfurter response: expected EUR rates")
    from datetime import date
    result = {}
    for key, values in data["rates"].items():
        try:
            day = date.fromisoformat(key)
            if not start <= day <= end or not isinstance(values, dict):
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


def price_trades(trades):
    """Return priced trades in input order; fail if historical rates are unavailable."""
    trades = list(trades)
    foreign = [t for t in trades if t.currency != "USD"]
    rates = {}
    if foreign:
        start = min(t.executed_at_utc.date() for t in foreign) - timedelta(days=14)
        end = max(t.executed_at_utc.date() for t in foreign)
        for attempt in range(_MAX_REQUESTS):
            rates.update(_fetch_rates(start, end))
            days = sorted(rates)
            missing = []
            for trade in foreign:
                i = bisect_right(days, trade.executed_at_utc.date())
                if not any("USD" in rates[d] and (trade.currency == "EUR" or trade.currency in rates[d]) for d in reversed(days[:i])):
                    missing.append(trade)
            if not missing:
                break
            if attempt == _MAX_REQUESTS - 1:
                currencies = ", ".join(sorted({t.currency for t in missing}))
                raise ValueError(f"No previous Frankfurter rate for: {currencies}")
            end = start - timedelta(days=1)
            start = end - timedelta(days=29)
        days = sorted(rates)
    result = []
    for trade in trades:
        day = trade.executed_at_utc.date()
        if trade.currency == "USD":
            rate, fx_date = Decimal(1), day
        else:
            i = bisect_right(days, day)
            fx_date = next(d for d in reversed(days[:i]) if "USD" in rates[d] and (trade.currency == "EUR" or trade.currency in rates[d]))
            rate = rates[fx_date]["USD"] / (Decimal(1) if trade.currency == "EUR" else rates[fx_date][trade.currency])
        result.append(PricedTrade(trade, trade.price * rate, trade.fee * rate, rate, fx_date))
    return result
