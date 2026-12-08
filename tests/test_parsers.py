import json
import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from ledger.model import Anomaly
from ledger.parsers import parse_input


A_HEADER = "Date,Symbol,Side,Quantity,Price,Commission"
B_HEADER = "Trade Date;Instrument;Direction;Quantity;Price;Currency;Fee"
ARCHIVE_DATA = Path(__file__).resolve().parents[1] / "data"


class ParserTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.data = Path(temporary.name)
        self.write("broker_a.csv", A_HEADER + "\n")
        self.write("broker_b.csv", B_HEADER + "\n")
        self.write("broker_c.json", '{"orders": []}')

    def write(self, name, contents):
        (self.data / name).write_bytes(contents.encode("utf-8"))

    def test_csv_raw_records_and_physical_row_numbers(self):
        bad = '04/06/2026,CDR,BUY,1,"0\r\n1",1.00'
        accepted = '04/07/2026," cdr.PL ", b , 2 ,243.41'
        self.write("broker_a.csv", f"\ufeff{A_HEADER}\r\n\r\n \t\r\n{bad}\r\n{accepted}")
        trades, anomalies = parse_input(self.data)

        [trade] = trades
        self.assertEqual(
            (trade.source_file, trade.source_row, trade.trade_id), ("broker_a.csv", 6, "A-6")
        )
        self.assertEqual(trade.raw, accepted)
        self.assertEqual(trade.executed_at_utc, datetime(2026, 4, 7, tzinfo=timezone.utc))
        self.assertEqual((trade.ticker, trade.side, trade.currency), ("CDR", "BUY", "USD"))
        self.assertEqual(
            (trade.quantity, trade.price, trade.fee), (Decimal(2), Decimal("243.41"), Decimal(0))
        )
        self.assertEqual(anomalies, [Anomaly("broker_a.csv", 4, "unparseable_number", bad)])

    def test_broker_b_localized_numbers_and_missing_fee_column(self):
        row = '06.04.2026; brk.b.US ; s ;1\u202f200,5;"1\r\n179,46"; pln '
        self.write("broker_b.csv", f"{B_HEADER.removesuffix(';Fee')}\r\n{row}\r\n")
        trades, anomalies = parse_input(self.data)

        [trade] = trades
        self.assertEqual(anomalies, [])
        self.assertEqual((trade.trade_id, trade.raw), ("B-2", row))
        self.assertEqual(trade.executed_at_utc, datetime(2026, 4, 6, tzinfo=timezone.utc))
        self.assertEqual((trade.ticker, trade.side, trade.currency), ("BRK.B", "SELL", "PLN"))
        self.assertEqual(trade.quantity, Decimal("1200.5"))
        self.assertEqual(trade.price, Decimal("1179.46"))
        self.assertEqual(trade.fee, Decimal(0))

    def test_broker_b_grouping_in_quantity_price_and_fee(self):
        rejected = [
            "06.04.2026;SAP.DE;BUY;1 2 3,4;100;USD;1",
            "06.04.2026;SAP.DE;BUY;5;12 34,56;USD;1",
            "06.04.2026;SAP.DE;BUY;5;100;USD;1,2 345",
        ]
        accepted = "06.04.2026;SAP.DE;BUY;1 200,50;237.24;USD;-1\u00a0234,56"
        self.write("broker_b.csv", "\n".join([B_HEADER, *rejected, accepted]))

        trades, anomalies = parse_input(self.data)

        self.assertEqual(anomalies, [
            Anomaly("broker_b.csv", n, "unparseable_number", raw)
            for n, raw in enumerate(rejected, start=2)
        ])
        [trade] = trades
        self.assertEqual(trade.trade_id, "B-5")
        self.assertEqual((trade.quantity, trade.price, trade.fee),
                         (Decimal("1200.50"), Decimal("237.24"), Decimal("-1234.56")))

    def test_json_preserves_raw_precision_whitespace_and_fill_ordinals(self):
        precise_fill = (
            '{\r\n\t"executed_at": "2026-04-06T00:15:00+02:00", '
            '"quantity": 9007199254740993, "price": 1.234567890123456789e+1, '
            '"fee": null, "extra":{"note": "},] \\\"ignored\\\""}\r\n}'
        )
        invalid_fill = '{"executed_at":"2026-04-06", "quantity":"1O", "price":30}'
        date_only_fill = (
            '{"executed_at":"2026-04-06", "quantity":1, "price":30, "fee":"-1.20"}'
        )
        self.write(
            "broker_c.json",
            r'{"metadata":{"orders":["text"]},"ord\u0065rs":['
            '{"fills":[\r\n' + precise_fill + ',\t' + invalid_fill + '],'
            '"symbol":" AZN.GB ","side":" b ","currency":" gbp "},'
            '{"symbol":"CDR","side":"Sell","currency":"PLN","fills":[' + date_only_fill + ']}]}',
        )
        trades, anomalies = parse_input(self.data)

        first, second = trades
        self.assertEqual((first.trade_id, second.trade_id), ("C-1", "C-3"))
        self.assertEqual((first.raw, second.raw), (precise_fill, date_only_fill))
        self.assertEqual((first.ticker, first.side, first.currency), ("AZN", "BUY", "GBP"))
        self.assertEqual(first.executed_at_utc, datetime(2026, 4, 5, 22, 15, tzinfo=timezone.utc))
        self.assertEqual(second.executed_at_utc, datetime(2026, 4, 6, tzinfo=timezone.utc))
        self.assertEqual(first.quantity, Decimal("9007199254740993"))
        self.assertEqual(first.price, Decimal("12.34567890123456789"))
        self.assertEqual((first.fee, second.fee), (Decimal(0), Decimal("-1.20")))
        self.assertEqual(anomalies, [Anomaly("broker_c.json", 2, "unparseable_number", invalid_fill)])

    def test_first_validation_error_is_reported_for_a_record(self):
        rows_and_reasons = [
            ("bad;;hold;0;-1;XXX;bad", "bad_date"),
            ("06.04.2026; .PL ;hold;0;-1;XXX;bad", "missing_ticker"),
            ("06.04.2026;CDR;hold;0;-1;XXX;bad", "bad_side"),
            ("06.04.2026;CDR;B;0;-1;XXX;bad", "unknown_currency"),
            ("06.04.2026;CDR;B;-0;NaN;PLN;bad", "non_positive_quantity"),
            ("06.04.2026;CDR;B;1;-1;PLN;bad", "non_positive_price"),
            ("06.04.2026;CDR;B;NaN;-1;PLN;1", "unparseable_number"),
            ("06.04.2026;CDR;B;1;Infinity;PLN;1", "unparseable_number"),
            ("06.04.2026;CDR;B;1;20;PLN;1_2", "unparseable_number"),
        ]
        self.write("broker_b.csv", B_HEADER + "\n" + "\n".join(row for row, _ in rows_and_reasons))
        naive_timestamp = '{"executed_at":"2026-04-06T12:30:01", "quantity":1, "price":2}'
        self.write("broker_c.json", '{"orders":[{"fills":[' + naive_timestamp + ']}]}')
        trades, anomalies = parse_input(self.data)

        self.assertEqual(trades, [])
        self.assertEqual(
            anomalies,
            [
                Anomaly("broker_b.csv", number, reason, row)
                for number, (row, reason) in enumerate(rows_and_reasons, start=2)
            ]
            + [Anomaly("broker_c.json", 1, "bad_date", naive_timestamp)],
        )

    def test_dedup_uses_kept_trades_in_input_order_and_includes_exactly_one_second(self):
        self.write("broker_a.csv", A_HEADER + "\n04/06/2026,CDR,BUY,10,20,1\n")

        def fill(at, quantity=10, price=20, fee=1):
            return {
                "fill_id": "same", "executed_at": at, "quantity": quantity, "price": price, "fee": fee
            }

        def order(fills, symbol="CDR.PL", side="B", currency="USD"):
            return {"symbol": symbol, "side": side, "currency": currency, "fills": fills}

        self.write("broker_c.json", json.dumps({"orders": [
            order([
                fill("2026-04-06T00:00:00Z", fee=True),
                fill("2026-04-06T00:00:00Z"),
                fill("2026-04-06T00:00:01Z", quantity=11),
            ]),
            order([
                fill("2026-04-06T02:00:01+02:00", fee=2),
                fill("2026-04-06T00:00:01.000001Z"),
                fill("2026-04-05T23:59:59Z"),
                fill("2026-04-05T23:59:58.999999Z"),
                fill("2026-04-06T00:00:00.500Z", price=21),
            ], symbol=" cdr.GB ", currency="EUR"),
            order([fill("2026-04-06T00:00:00.500Z")], side="S"),
        ]}))
        trades, anomalies = parse_input(self.data)

        self.assertEqual(
            [trade.trade_id for trade in trades],
            ["A-2", "C-2", "C-3", "C-5", "C-7", "C-8", "C-9"],
        )
        self.assertEqual(
            [(row.source_row, row.reason) for row in anomalies],
            [(1, "unparseable_number"), (4, "duplicate"), (6, "duplicate")],
        )

    def test_invalid_export_structure_raises_with_filename(self):
        valid = '{"orders": []}'
        invalid_documents = ("{}", '{"orders": {}}', '{"orders": [{}]}', valid + "{}", '{"orders": [1,]}')
        for document in invalid_documents:
            with self.subTest(document=document):
                self.write("broker_c.json", document)
                with self.assertRaisesRegex(ValueError, "broker_c.json"):
                    parse_input(self.data)

        self.write("broker_a.csv", A_HEADER + '\n"unclosed')
        with self.assertRaisesRegex(ValueError, "broker_a.csv"):
            parse_input(self.data)
        (self.data / "broker_a.csv").unlink()
        with self.assertRaises(FileNotFoundError):
            parse_input(self.data)


@unittest.skipUnless(
    all((ARCHIVE_DATA / name).is_file() for name in ("broker_a.csv", "broker_b.csv", "broker_c.json")),
    "unpack the original data.zip to test the broker exports",
)
class OriginalExportTests(unittest.TestCase):
    def test_original_exports_preserve_counts_and_control_records(self):
        trades, anomalies = parse_input(ARCHIVE_DATA)
        self.assertEqual((len(trades), len(anomalies)), (159, 13))
        by_id = {trade.trade_id: trade for trade in trades}
        by_source = {(row.source_file, row.source_row): row for row in anomalies}

        self.assertEqual(by_id["A-38"].raw, "05/05/2026,NVDA,BUY,16,143.41,1.00")
        cdr = by_id["B-5"]
        self.assertEqual((cdr.ticker, cdr.currency, cdr.price), ("CDR", "PLN", Decimal("243.41")))
        azn = [trade for trade in trades if 6 <= trade.source_row <= 11 and trade.broker == "C"]
        self.assertEqual(
            [(trade.trade_id, trade.quantity) for trade in azn], [("C-6", 10), ("C-8", 15), ("C-11", 5)]
        )
        self.assertEqual(
            azn[0].executed_at_utc, datetime(2026, 4, 13, 10, 49, 2, tzinfo=timezone.utc)
        )

        expected_anomalies = (
            ("broker_a.csv", 33, "bad_date", "13/45/2026"),
            ("broker_a.csv", 45, "non_positive_quantity", ",0,"),
            ("broker_b.csv", 15, "non_positive_price", ";-5;"),
            ("broker_b.csv", 40, "unknown_currency", ";XYZ;"),
            ("broker_b.csv", 42, "missing_ticker", ";;"),
            ("broker_c.json", 7, "duplicate", "C-1003-1"),
            ("broker_c.json", 9, "duplicate", "C-1003-1"),
            ("broker_c.json", 10, "duplicate", "C-1003-1"),
            ("broker_c.json", 19, "unparseable_number", '"1O"'),
            ("broker_c.json", 24, "bad_side", "C-1012-1"),
        )
        for source_file, source_row, reason, raw_fragment in expected_anomalies:
            with self.subTest(source_file=source_file, source_row=source_row):
                anomaly = by_source[source_file, source_row]
                self.assertEqual(anomaly.reason, reason)
                self.assertIn(raw_fragment, anomaly.raw)


if __name__ == "__main__":
    unittest.main()
