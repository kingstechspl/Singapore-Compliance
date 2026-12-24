
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

REPORT = (
    Path(__file__).resolve().parents[1]
    / "singapore_compliance"
    / "singapore_compliance"
    / "report"
    / "gst_f5_summary_report"
    / "gst_f5_summary_report.py"
)


class AttrDict(dict):
    __getattr__ = dict.get


class GSTF5RegressionTests(unittest.TestCase):

    def run_report(self, purchases, output_tax=180, settings=None):
        if settings is None:
            settings = {
                "box_1": "SR9",
                "box_5": "TX9",
                "box_5_1": "ZP",
                "box_5_2": "IM9",
                "box_5_3": "EXTRA",
            }

        frappe = types.ModuleType("frappe")
        frappe._ = lambda value: value
        frappe.get_cached_value = lambda *args: "SGD"

        def sql(query, params=None, **kwargs):
            params = params or {}

            if "tabPurchase Invoice" in query:
                accounts = params.get("accounts", ())
                return [
                    row.copy()
                    for row in purchases
                    if row["gst_code"] in accounts
                ]

            if "tabSales Invoice" in query:
                if not output_tax:
                    return []
                return [{
                    "gst_code": "SR9",
                    "amount": output_tax,
                    "taxless_total": 2000,
                }]

            return []

        frappe.db = types.SimpleNamespace(
            get_all=lambda *args, **kwargs: [settings],
            sql=sql,
        )

        financial = types.ModuleType(
            "erpnext.accounts.report.financial_statements"
        )
        financial.get_data = lambda *args, **kwargs: []
        financial.get_period_list = lambda *args, **kwargs: []

        modules = {
            "frappe": frappe,
            "erpnext": types.ModuleType("erpnext"),
            "erpnext.accounts": types.ModuleType("erpnext.accounts"),
            "erpnext.accounts.report": types.ModuleType(
                "erpnext.accounts.report"
            ),
            "erpnext.accounts.report.financial_statements": financial,
        }

        with patch.dict(sys.modules, modules):
            spec = importlib.util.spec_from_file_location(
                "gst_f5_under_test", REPORT
            )
            report = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(report)
            report.get_account_data = lambda *args: 0

            return report.get_data(AttrDict(
                company="Maxim",
                from_date="2026-10-01",
                to_date="2026-12-31",
            ))

    def purchase(self, name, account, value, tax):
        return {
            "invoice_name": name,
            "gst_code": account,
            "taxless_total": value,
            "amount": tax,
        }

    def box(self, rows, number):
        return next(
            row["amount"]
            for row in rows
            if f"Box {number} " in row["transaction_type"]
        )

    def test_reported_tx9_im9_case(self):
        rows = self.run_report([
            self.purchase("PI-1", "TX9", 600, 54),
            self.purchase("PI-2", "IM9", 400, 36),
        ])
        self.assertEqual(self.box(rows, 5), 1000)
        self.assertEqual(self.box(rows, 7), 90)
        self.assertEqual(self.box(rows, 8), 90)

    def test_zero_rated_purchase(self):
        rows = self.run_report([
            self.purchase("PI-1", "ZP", 500, 0)
        ])
        self.assertEqual(self.box(rows, 5), 500)
        self.assertEqual(self.box(rows, 7), 0)

    def test_fourth_input_account(self):
        rows = self.run_report([
            self.purchase("PI-1", "EXTRA", 100, 9)
        ])
        self.assertEqual(self.box(rows, 5), 100)
        self.assertEqual(self.box(rows, 7), 9)

    def test_invoice_deduplication(self):
        rows = self.run_report([
            self.purchase("PI-1", "TX9", 1000, 54),
            self.purchase("PI-1", "IM9", 1000, 36),
        ])
        self.assertEqual(self.box(rows, 5), 1000)
        self.assertEqual(self.box(rows, 7), 90)

    def test_equal_input_output(self):
        rows = self.run_report([
            self.purchase("PI-1", "TX9", 1000, 90)
        ], output_tax=90)
        self.assertEqual(self.box(rows, 8), 0)

    def test_zero_input_tax(self):
        rows = self.run_report([])
        self.assertEqual(self.box(rows, 8), 180)

    def test_zero_output_tax(self):
        rows = self.run_report([
            self.purchase("PI-1", "IM9", 400, 36)
        ], output_tax=0)
        self.assertEqual(self.box(rows, 8), 36)

    def test_purchase_only_settings(self):
        rows = self.run_report([
            self.purchase("PI-1", "IM9", 400, 36)
        ], output_tax=0, settings={"box_5_2": "IM9"})
        self.assertEqual(self.box(rows, 5), 400)
        self.assertEqual(self.box(rows, 7), 36)

    def test_no_input_accounts(self):
        rows = self.run_report([], settings={"box_1": "SR9"})
        self.assertEqual(self.box(rows, 5), 0)
        self.assertEqual(self.box(rows, 7), 0)

    def test_report_labels(self):
        rows = self.run_report([])
        labels = [row["transaction_type"] for row in rows]
        self.assertTrue(any("Box 2" in x and "zero-rated" in x for x in labels))
        self.assertTrue(any("Box 3" in x and "exempt" in x for x in labels))


if __name__ == "__main__":
    unittest.main()
