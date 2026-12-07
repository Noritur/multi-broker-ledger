import unittest
from datetime import date, datetime, timezone
from decimal import Decimal as D

from ledger.model import PricedTrade, Trade
from ledger.pnl import calculate_pnl


def priced(side, qty, price, fee='0', ticker='TSLA', broker='A', row=1):
    t = Trade(f'{broker}-{row}', broker, datetime(2026, 4, 1, tzinfo=timezone.utc), ticker, side, D(qty), D(price), 'USD', D(fee), f'{broker}.csv', row, f'raw {row}')
    return PricedTrade(t, D(price), D(fee), D(1), date(2026, 4, 1))


class PnlTests(unittest.TestCase):
    def test_tsla_oversell_and_fees(self):
        rows, anomalies = calculate_pnl([priced('BUY', '30', '213.78', '2.57'), priced('SELL', '50', '216.19', '4.32', row=2)])
        row = rows[0]
        self.assertEqual((row.buys, row.sells, row.quantity_bought, row.quantity_sold), (1, 1, D(30), D(50)))
        self.assertEqual((row.realized_pnl_usd, row.fees_usd, row.open_quantity), (D('65.41'), D('6.89'), D(0)))
        self.assertEqual((anomalies[0].reason, anomalies[0].source_row, anomalies[0].raw), ('sell_exceeds_holdings', 2, 'raw 2'))

    def test_fifo_across_brokers_and_partial_lots(self):
        rows, anomalies = calculate_pnl([priced('BUY', '2', '10'), priced('BUY', '3', '20', broker='C'), priced('SELL', '4', '30', broker='B')])
        self.assertEqual(rows[0].realized_pnl_usd, D('60'))
        self.assertEqual(rows[0].open_quantity, D('1'))
        self.assertFalse(anomalies)

    def test_oversell_not_matched_against_future_buy_and_all_fees_count(self):
        rows, anomalies = calculate_pnl([priced('SELL', '2', '30', '1'), priced('BUY', '3', '20', '2'), priced('SELL', '1', '25', '0.5')])
        self.assertEqual(rows[0].realized_pnl_usd, D('1.5'))
        self.assertEqual(rows[0].open_quantity, D(2))
        self.assertEqual(rows[0].quantity_sold, D(3))
        self.assertEqual(len(anomalies), 1)

    def test_tickers_sorted_and_empty(self):
        self.assertEqual(calculate_pnl([]), ([], []))
        rows, _ = calculate_pnl([priced('BUY', '1', '2', ticker='Z'), priced('BUY', '1', '2', ticker='A')])
        self.assertEqual([r.ticker for r in rows], ['A', 'Z'])
