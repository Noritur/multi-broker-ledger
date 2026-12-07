import json
import unittest
from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal as D
from http.client import IncompleteRead
from io import BytesIO
from unittest.mock import patch
from urllib.error import URLError

from ledger.fx import _fetch_rates, price_trades
from ledger.model import Trade


def trade(currency, day=6):
    return Trade('id', 'B', datetime(2026, 4, day, tzinfo=timezone.utc), 'CDR', 'BUY', D('2'), D('10'), currency, D('0.5'), 'b.csv', 2, 'raw')


def response(rates):
    return BytesIO(json.dumps({'base': 'EUR', 'rates': rates}).encode())


class FxTests(unittest.TestCase):
    def test_weekend_cross_rate_eur_and_usd_order(self):
        with patch('ledger.fx.urlopen', return_value=response({'2026-04-02': {'USD': 1.1525, 'PLN': 4.2855}})) as request:
            rows = price_trades([trade('PLN'), trade('USD'), trade('EUR')])
        rate = D('1.1525') / D('4.2855')
        self.assertEqual(rows[0].fx_rate, rate)
        self.assertEqual(rows[0].price_usd, D('10') * rate)
        self.assertEqual(rows[0].fee_usd, D('.5') * rate)
        self.assertEqual(rows[0].fx_date, date(2026, 4, 2))
        self.assertEqual(rows[1].fx_date, date(2026, 4, 6))
        self.assertEqual(rows[1].fx_rate, D(1))
        self.assertEqual(rows[2].fx_rate, D('1.1525'))
        self.assertEqual(request.call_count, 1)

    def test_usd_bypasses_network(self):
        with patch('ledger.fx.urlopen') as request:
            self.assertEqual(len(price_trades([trade('USD')])), 1)
            request.assert_not_called()

    def test_missing_rate_extends_and_uses_previous(self):
        with patch('ledger.fx.urlopen', side_effect=[response({}), response({'2026-03-20': {'USD': 1.2, 'PLN': 4}})]) as request:
            row = price_trades([trade('PLN')])[0]
        self.assertEqual(row.fx_date, date(2026, 3, 20))
        self.assertEqual(request.call_count, 2)

    def test_missing_currency_fails_after_ten_requests(self):
        with patch('ledger.fx.urlopen', side_effect=lambda *a, **k: response({'2026-04-02': {'USD': 1.2}}) if a[0].find('2026-04-06') >= 0 else response({})) as request:
            with self.assertRaisesRegex(ValueError, 'PLN'):
                price_trades([trade('PLN')])
        self.assertEqual(request.call_count, 10)

    def test_frankfurter_returns_prior_publication_before_range_start(self):
        with patch('ledger.fx.urlopen', return_value=response({'2026-04-02': {'USD': 1.1525, 'PLN': 4.2855}})):
            rates = _fetch_rates(date(2026, 4, 4), date(2026, 4, 6))
        self.assertIn(date(2026, 4, 2), rates)
        with patch('ledger.fx.urlopen', return_value=response({'2026-04-07': {'USD': 1.2}})):
            with self.assertRaises(ValueError):
                _fetch_rates(date(2026, 4, 4), date(2026, 4, 6))

    def test_minimum_date_missing_rate_is_clear_error(self):
        earliest = replace(trade('EUR'), executed_at_utc=datetime.min.replace(tzinfo=timezone.utc))
        with patch('ledger.fx.urlopen', return_value=response({})) as request:
            with self.assertRaisesRegex(ValueError, 'No previous Frankfurter rate'):
                price_trades([earliest])
        self.assertEqual(request.call_count, 1)

    def test_incomplete_response_is_network_error(self):
        with patch('ledger.fx.urlopen', side_effect=IncompleteRead(b'partial')):
            with self.assertRaisesRegex(OSError, 'Frankfurter request failed'):
                price_trades([trade('EUR')])

    def test_bad_response_and_network_failure(self):
        for body in [b'not json', b'{"base":"EUR","rates":{"2026-04-02":{"USD":0}}}']:
            with self.subTest(body=body), patch('ledger.fx.urlopen', return_value=BytesIO(body)):
                with self.assertRaises(ValueError):
                    price_trades([trade('EUR')])
        with patch('ledger.fx.urlopen', side_effect=URLError('offline')):
            with self.assertRaisesRegex(OSError, 'Frankfurter'):
                price_trades([trade('EUR')])
