"""Cross-broker FIFO realized P&L, including all trade fees."""

from collections import deque
from decimal import Decimal

from .model import Anomaly, PnlRow, PricedTrade


def calculate_pnl(priced_trades: list[PricedTrade]) -> tuple[list[PnlRow], list[Anomaly]]:
    """Consume trades chronologically and return ticker rows and oversell anomalies."""
    positions = {}
    anomalies = []
    for priced in priced_trades:
        trade = priced.trade
        if trade.ticker not in positions:
            positions[trade.ticker] = {
                'lots': deque(), 'buys': 0, 'sells': 0,
                'bought': Decimal(0), 'sold': Decimal(0),
                'matched': Decimal(0), 'gross': Decimal(0), 'fees': Decimal(0),
            }
        state = positions[trade.ticker]
        state['fees'] += priced.fee_usd
        if trade.side == 'BUY':
            state['buys'] += 1
            state['bought'] += trade.quantity
            state['lots'].append([trade.quantity, priced.price_usd])
        elif trade.side == 'SELL':
            state['sells'] += 1
            state['sold'] += trade.quantity
            remaining = trade.quantity
            while remaining > 0 and state['lots']:
                lot = state['lots'][0]
                matched = min(remaining, lot[0])
                state['gross'] += matched * (priced.price_usd - lot[1])
                state['matched'] += matched
                remaining -= matched
                lot[0] -= matched
                if lot[0] == 0:
                    state['lots'].popleft()
            if remaining > 0:
                anomalies.append(Anomaly(trade.source_file, trade.source_row, 'sell_exceeds_holdings', trade.raw))
        else:
            raise ValueError(f'Unexpected trade side: {trade.side}')
    rows = [PnlRow(ticker, state['buys'], state['sells'], state['bought'], state['sold'],
                   state['gross'] - state['fees'], state['fees'], state['bought'] - state['matched'])
            for ticker, state in sorted(positions.items())]
    return rows, anomalies
