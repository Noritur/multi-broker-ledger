import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class LedgerCliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        self.out = self.root / "output"
        self.command = [sys.executable, "-m", "ledger", "--input", str(self.data), "--out", str(self.out)]

    def read_report(self, name):
        with (self.out / name).open(encoding="utf-8", newline="") as stream:
            return list(csv.DictReader(stream))

    def test_cli_writes_repeatable_reports_with_physical_provenance(self):
        # The same-day sale A-10 sorts ahead of A-2, so the opening sale is unmatched.
        rows = ["Date,Symbol,Side,Quantity,Price,Commission", "04/01/2026,TST,BUY,2,10.12345,0.10"]
        rows.extend([""] * 7)
        rows.extend(["04/01/2026,TST,SELL,1,50,0.40", "04/01/2026,TST,SELL,1,50,0.40"])
        (self.data / "broker_a.csv").write_text("\n".join(rows) + "\n", encoding="utf-8-sig")
        (self.data / "broker_b.csv").write_text(
            "Trade Date;Instrument;Direction;Quantity;Price;Currency;Fee\n", encoding="utf-8"
        )
        fill = {"fill_id": "f1", "executed_at": "2026-04-02T00:15:00+02:00", "quantity": "1", "price": 20}
        order = {"symbol": "TST", "side": "S", "currency": "USD", "fills": [fill]}
        (self.data / "broker_c.json").write_text(json.dumps({"orders": [order]}), encoding="utf-8")

        first = subprocess.run(self.command, text=True, capture_output=True)
        self.assertEqual(first.returncode, 0, first.stderr)
        ledger = self.read_report("ledger.csv")
        self.assertEqual([r["trade_id"] for r in ledger], ["A-10", "A-2", "C-1"])
        self.assertEqual(ledger[1]["price_usd"], "10.1234")
        self.assertEqual(ledger[2]["executed_at_utc"], "2026-04-01T22:15:00Z")
        self.assertEqual(ledger[2]["fx_rate"], "1.000000")
        self.assertEqual(self.read_report("pnl.csv"), [{
            "ticker": "TST", "buys": "1", "sells": "2", "quantity_bought": "2.00",
            "quantity_sold": "2.00", "realized_pnl_usd": "9.38", "fees_usd": "0.50",
            "open_quantity": "1.00",
        }])
        anomalies = self.read_report("anomalies.csv")
        self.assertEqual([(a["source_row"], a["reason"]) for a in anomalies],
                         [("10", "sell_exceeds_holdings"), ("11", "duplicate")])
        self.assertEqual(anomalies[1]["raw"], rows[-1])

        before = {p.name: p.read_bytes() for p in self.out.iterdir()}
        subprocess.run(self.command, check=True, capture_output=True)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.out.iterdir()})

    def test_share_class_matches_across_brokers_without_merging_classes(self):
        (self.data / "broker_a.csv").write_text(
            "Date,Symbol,Side,Quantity,Price,Commission\n"
            "04/01/2026,BRK.A,BUY,1,80,0\n"
            "04/01/2026,BRK.B,BUY,1,100,0\n", encoding="utf-8"
        )
        (self.data / "broker_b.csv").write_text(
            "Trade Date;Instrument;Direction;Quantity;Price;Currency;Fee\n"
            "02.04.2026;brk.b.us;Sell;1;120,00;USD;0\n", encoding="utf-8"
        )
        (self.data / "broker_c.json").write_text('{"orders":[]}', encoding="utf-8")

        subprocess.run(self.command, check=True, capture_output=True)

        self.assertEqual(self.read_report("anomalies.csv"), [])
        self.assertEqual(
            [(row["ticker"], row["realized_pnl_usd"], row["open_quantity"])
             for row in self.read_report("pnl.csv")],
            [("BRK.A", "0.00", "1.00"), ("BRK.B", "20.00", "0.00")],
        )

    def test_missing_input_reports_error_and_preserves_previous_output(self):
        self.out.mkdir()
        report = self.out / "ledger.csv"
        report.write_text("previous report", encoding="utf-8")
        run = subprocess.run(self.command, text=True, capture_output=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("ledger:", run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        self.assertEqual(report.read_text(encoding="utf-8"), "previous report")
