# Implementation notes

## Reading the exports

The three files contain 172 nonblank records and fills. Of these, 159 enter the ledger, six are duplicates and seven fail validation. One accepted sale is also flagged for exceeding holdings.

Blank CSV lines advance the physical line number. A CSV record that spans several lines uses its first line as the source row. JSON fills are numbered across all orders. The anomaly report preserves the original CSV record (without the terminal newline) or JSON fill, including its internal whitespace.

Date-only values mean midnight UTC. Timed fills need an explicit offset. The final dot-delimited ticker suffix is treated as an exchange code. Missing fees default to zero. When a row has several errors, the first check to fail determines its reason. The check order is date, ticker, side, currency, quantity, price, fee, then duplication. Unreadable files and malformed file structures stop the run.

## Pricing and matching

The EUR-base Frankfurter response gives units of each currency per euro. Dividing USD per euro by PLN per euro yields USD per PLN. For example, the PLN purchase on April 6 uses the April 2 ECB publication. USD trades keep their UTC trade date. Calculations use decimal arithmetic. The CSV writer applies half-even rounding.

FIFO pools lots across brokers. The first TSLA sale covers 30 of its 50 shares. Later buys start new lots. Across the full file, TSLA has 25 shares open, USD 11.19 in fees and USD 196.71 in realized P&L.

## Time and next step

Implementation through fresh-clone verification took about 10 minutes of elapsed time after planning. Two AI agents worked on imports and finance in parallel. All 21 tests passed offline on Python 3.11. The real run used one Frankfurter request. All three regenerated CSVs matched the committed files byte for byte, and a separate calculation checked every ticker against the original exports and historical rates.

For repeatable offline runs, the next change would be to save the dated ECB response alongside a run and allow replay from that snapshot. The current CLI fetches historical rates for each run that contains non-USD trades.
