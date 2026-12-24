
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


class AttrDict(dict):
    __getattr__ = dict.get


class TestCompanySetup(unittest.TestCase):

    def setUp(self):
        self.rows = []
        self.doc = Mock()
        self.doc.flags = types.SimpleNamespace()
        self.doc.get.side_effect = lambda *args: self.rows
        self.doc.append.side_effect = (
            lambda field, row: self.rows.append(AttrDict(row))
        )

        self.frappe = types.ModuleType("frappe")
        self.frappe._ = lambda value: value
        self.frappe._dict = AttrDict
        self.frappe.get_single = Mock(return_value=self.doc)
        self.frappe.throw = Mock(side_effect=RuntimeError)

        self.frappe.db = Mock()
        self.frappe.db.exists.return_value = True

        self.frappe.db.get_value.side_effect = (
            lambda doctype, filters, field:
            filters["account_name"] + " - " + filters["company"]
        )

        jobs = types.ModuleType("frappe.utils.background_jobs")
        jobs.enqueue = Mock()

        self.modules = patch.dict(sys.modules, {
            "frappe": self.frappe,
            "frappe.utils": types.ModuleType("frappe.utils"),
            "frappe.utils.background_jobs": jobs,
        })

        self.modules.start()
        self.addCleanup(self.modules.stop)

        spec = importlib.util.spec_from_file_location(
            "setup_under_test",
            ROOT / "singapore_compliance/events/setup.py",
        )

        self.setup = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.setup)

    def configure(self, company):
        self.setup.update_gst_settings(
            AttrDict(company_name=company)
        )

    def test_initialise_company_settings(self):
        self.configure("Company A")
        self.assertEqual(len(self.rows), 1)
        self.assertEqual(self.rows[0].company, "Company A")
        self.assertEqual(
            self.rows[0].box_5_2, "Input-GST-IM9 - Company A"
        )
        self.doc.save.assert_called_once()

    def test_all_nine_account_lookups(self):
        self.configure("Company A")
        calls = self.frappe.db.get_value.call_args_list
        self.assertEqual(len(calls), 9)

        for call in calls:
            self.assertEqual(call.args[1]["company"], "Company A")

    def test_duplicate_prevention(self):
        self.configure("Company A")
        self.configure("Company A")
        self.assertEqual(len(self.rows), 1)
        self.doc.save.assert_called_once()

    def test_multiple_companies(self):
        self.configure("Company A")
        self.configure("Company B")

        self.assertEqual(len(self.rows), 2)
        self.assertEqual(
            self.rows[0].box_5, "Input-GST-TX9 - Company A"
        )
        self.assertEqual(
            self.rows[1].box_5, "Input-GST-TX9 - Company B"
        )

    def test_preserve_manual_settings(self):
        self.rows.append(AttrDict(
            company="Company A",
            box_5="Custom GST Account",
        ))

        self.configure("Company A")

        self.assertEqual(len(self.rows), 1)
        self.assertEqual(
            self.rows[0].box_5, "Custom GST Account"
        )
        self.doc.save.assert_not_called()

    def test_missing_doctype(self):
        self.frappe.db.exists.return_value = False

        with self.assertRaises(RuntimeError):
            self.configure("Company A")

        self.doc.save.assert_not_called()

    def test_doctype_existence_check(self):
        self.configure("Company A")
        self.frappe.db.exists.assert_called_once_with(
            "DocType", "Singapore GST Settings"
        )

    def test_existing_company_install_hook(self):
        self.frappe.db.get_list.return_value = [
            "Company A", "Company B"
        ]

        setup_module = types.ModuleType(
            "singapore_compliance.events.setup"
        )

        setup_module.create_charts_of_accounts = Mock()
        setup_module.update_gst_settings = Mock()

        with patch.dict(sys.modules, {
            "singapore_compliance.events.setup": setup_module
        }):
            spec = importlib.util.spec_from_file_location(
                "install_under_test",
                ROOT / "singapore_compliance/install.py",
            )

            install = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(install)
            install.setup_ledgers_and_template()

        self.assertEqual(
            setup_module.create_charts_of_accounts.call_count, 2
        )
        self.assertEqual(
            setup_module.update_gst_settings.call_count, 2
        )

        companies = [
            call.args[0].company_name
            for call in
            setup_module.update_gst_settings.call_args_list
        ]

        self.assertEqual(companies, ["Company A", "Company B"])


if __name__ == "__main__":
    unittest.main()
