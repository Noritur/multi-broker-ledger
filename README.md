# Multi-broker trade ledger

A Python CLI that normalizes three broker exports, converts trades to USD with ECB rates, and calculates FIFO realized P&L.
Requires Python 3.11+ and its standard library. Run these commands from the repository root.
```sh
python -m zipfile -e /path/to/data.zip .
python -m unittest discover -s tests
python -m ledger --input data/ --out output/
```
The CLI uses Frankfurter for non-USD trades. See the [generated reports](output/) and [assumptions](NOTES.md).
