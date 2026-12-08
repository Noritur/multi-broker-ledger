# Multi-broker trade ledger

A Python CLI that normalizes three broker exports, converts trades to USD with ECB rates, and calculates FIFO realized P&L.
Download `data.zip` from the take-home task page. From the repository root, use Python 3.11+ (standard library only).
```sh
python -m zipfile -e /path/to/data.zip .
python -m unittest discover -s tests
python -m ledger --input data/ --out output/
```
The CLI uses Frankfurter for non-USD trades. See the [generated reports](output/) and [assumptions](NOTES.md).
