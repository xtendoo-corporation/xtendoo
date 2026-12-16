import ast
from datetime import date
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestMisReportInteractive(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.service = cls.env["mis.report.interactive"]
        cls.report = cls.env.ref("l10n_es_mis_report.mis_report_es_balance_abreviado")

    def _options(self, **values):
        options = {
            "report_id": self.report.id,
            "date_from": "2026-01-01",
            "date_to": "2026-12-31",
            "period_type": "custom",
            "comparison": "none",
        }
        options.update(values)
        return options

    def test_get_options_defaults_to_current_fiscal_year(self):
        instance_model = self.env["mis.report.instance"]
        instance_count = instance_model.search_count([])
        with patch("odoo.fields.Date.context_today", return_value=date(2026, 7, 25)):
            options = self.service.get_options({"report_id": self.report.id})

        self.assertEqual(options["date_from"], "2026-01-01")
        self.assertEqual(options["date_to"], "2026-12-31")
        self.assertIn(self.report.id, [report["id"] for report in options["reports"]])
        self.assertEqual(instance_model.search_count([]), instance_count)

    def test_get_options_does_not_preselect_or_generate_report(self):
        instance_model = self.env["mis.report.instance"]
        instance_count = instance_model.search_count([])

        options = self.service.get_options()

        self.assertFalse(options["report_id"])
        self.assertEqual(instance_model.search_count([]), instance_count)
        with self.assertRaises(UserError):
            self.service.get_report_data(options)

    def test_menu_is_visible_to_accounting_users(self):
        accounting_user = self.env["res.users"].create(
            {
                "name": "MIS Accounting User",
                "login": "mis_accounting_user",
                "group_ids": [
                    Command.set([self.env.ref("account.group_account_user").id])
                ],
            }
        )
        menu = self.env.ref("xtendoo_mis_report_menu.menu_interactive_mis_report")

        visible_menu_ids = (
            self.env["ir.ui.menu"].with_user(accounting_user)._visible_menu_ids()
        )
        manager_menu_ids = (
            self.env["ir.ui.menu"]
            .with_user(self.env.ref("base.user_admin"))
            ._visible_menu_ids()
        )

        self.assertEqual(menu.parent_id, self.env.ref("account.menu_finance_reports"))
        self.assertIn(menu.id, visible_menu_ids)
        self.assertIn(menu.id, manager_menu_ids)

    def test_saved_reports_menu_and_action_are_removed(self):
        self.assertFalse(
            self.env.ref("xtendoo_mis_report_menu.menu_saved_mis_reports", False)
        )
        self.assertFalse(
            self.env.ref("xtendoo_mis_report_menu.action_saved_mis_reports", False)
        )
        self.assertFalse(hasattr(self.service, "save_report"))
        self.assertNotIn("can_save", self.service.get_options({}))

    def test_period_presets_use_date_to_as_reference(self):
        month = self.service.get_options(
            self._options(period_type="month", date_to="2026-02-12")
        )
        quarter = self.service.get_options(
            self._options(period_type="quarter", date_to="2026-05-12")
        )
        closing = self.service.get_options(
            self._options(period_type="closing", date_to="2026-05-12")
        )

        self.assertEqual(
            (month["date_from"], month["date_to"]), ("2026-02-01", "2026-02-28")
        )
        self.assertEqual(
            (quarter["date_from"], quarter["date_to"]), ("2026-04-01", "2026-06-30")
        )
        self.assertEqual(
            (closing["date_from"], closing["date_to"]), ("2026-05-12", "2026-05-12")
        )

    def test_get_report_data_reuses_temporary_instance(self):
        result = self.service.get_report_data(self._options())
        instance = self.env["mis.report.instance"].browse(
            result["options"]["instance_id"]
        )

        second_result = self.service.get_report_data(
            self._options(instance_id=instance.id, date_to="2026-06-30")
        )

        self.assertTrue(instance.temporary)
        self.assertEqual(instance.interactive_owner_id, self.env.user)
        self.assertTrue(instance.no_auto_expand_accounts)
        self.assertEqual(second_result["options"]["instance_id"], instance.id)
        self.assertEqual(len(instance.period_ids), 1)
        self.assertEqual(instance.period_ids.manual_date_to, date(2026, 6, 30))
        self.assertFalse(
            any(
                str(cell.get("cell_id", "")).startswith("account_")
                for row in result["report"]["body"]
                for cell in row["cells"]
            )
        )

    def test_advanced_options_are_applied_to_instance(self):
        journal = self.env["account.journal"].search(
            [("company_id", "=", self.env.company.id)], limit=1
        )
        result = self.service.get_report_data(
            self._options(
                journal_ids=journal.ids,
                hide_zero=True,
                landscape_pdf=True,
                display_columns_description=True,
                wide_display_by_default=True,
                allow_account_details=False,
            )
        )
        instance = self.env["mis.report.instance"].browse(
            result["options"]["instance_id"]
        )

        self.assertEqual(
            Domain(ast.literal_eval(instance.analytic_domain)),
            Domain("journal_id", "in", journal.ids),
        )
        self.assertTrue(result["options"]["hide_zero"])
        self.assertTrue(instance.landscape_pdf)
        self.assertTrue(instance.display_columns_description)
        self.assertTrue(instance.wide_display_by_default)
        self.assertTrue(instance.no_auto_expand_accounts)
        self.assertFalse(any(row["expandable"] for row in result["report"]["body"]))

    def test_uses_companies_from_active_environment(self):
        options = self.service.get_options(
            self._options(company_ids=[self.env.company.id + 1000])
        )

        self.assertEqual(options["company_ids"], sorted(self.env.companies.ids))

    def _company_with_currency(self, name, currency_xmlid):
        currency = self.env.ref(currency_xmlid)
        currency.active = True
        return self.env["res.company"].create(
            {"name": name, "currency_id": currency.id}
        )

    def test_mixed_currencies_use_active_company_currency(self):
        eur_company = self._company_with_currency("MIS EUR Company", "base.EUR")
        usd_company = self._company_with_currency("MIS USD Company", "base.USD")
        service = self.service.with_company(eur_company).with_context(
            allowed_company_ids=[eur_company.id, usd_company.id]
        )

        result = service.get_report_data(self._options())

        instance = self.env["mis.report.instance"].browse(
            result["options"]["instance_id"]
        )
        self.assertTrue(instance.multi_company)
        self.assertEqual(instance.company_ids, eur_company | usd_company)
        self.assertEqual(instance.currency_id, eur_company.currency_id)

    def test_single_currency_leaves_currency_empty(self):
        eur_company = self._company_with_currency("MIS EUR Company", "base.EUR")
        service = self.service.with_company(eur_company).with_context(
            allowed_company_ids=[eur_company.id]
        )

        result = service.get_report_data(self._options())

        instance = self.env["mis.report.instance"].browse(
            result["options"]["instance_id"]
        )
        self.assertFalse(instance.multi_company)
        self.assertEqual(instance.company_id, eur_company)
        self.assertFalse(instance.currency_id)

    def test_rejects_journal_from_unavailable_company(self):
        other_company = self.env["res.company"].create({"name": "Other Company"})
        other_journal = self.env["account.journal"].create(
            {
                "name": "Other Bank",
                "code": "OTHR",
                "type": "bank",
                "company_id": other_company.id,
            }
        )

        service = self.service.with_context(allowed_company_ids=[self.env.company.id])
        with self.assertRaises(AccessError):
            service.get_options(self._options(journal_ids=other_journal.ids))

    def test_comparison_creates_actual_and_variance_periods(self):
        result = self.service.get_report_data(self._options(comparison="previous_year"))
        instance = self.env["mis.report.instance"].browse(
            result["options"]["instance_id"]
        )

        self.assertEqual(
            instance.period_ids.mapped("source"),
            ["actuals", "actuals", "sumcol", "cmpcol"],
        )
        self.assertEqual(
            instance.period_ids.mapped("name"),
            ["Período actual", "Comparación", "Variación", "Variación %"],
        )
        self.assertEqual(instance.period_ids[1].manual_date_from, date(2025, 1, 1))
        self.assertEqual(instance.period_ids[1].manual_date_to, date(2025, 12, 31))

    def test_reused_instance_removes_comparison_periods(self):
        result = self.service.get_report_data(self._options(comparison="previous_year"))
        instance = self.env["mis.report.instance"].browse(
            result["options"]["instance_id"]
        )

        self.service.get_report_data(
            self._options(instance_id=instance.id, comparison="none")
        )

        self.assertEqual(instance.period_ids.mapped("source"), ["actuals"])

    def test_account_details_restore_summary_mode(self):
        result = self.service.get_report_data(self._options())
        instance = self.env["mis.report.instance"].browse(
            result["options"]["instance_id"]
        )
        expandable_row = next(
            row for row in result["report"]["body"] if row["expandable"]
        )

        details = self.service.get_account_details(
            instance.id, expandable_row["kpi_id"]
        )

        self.assertTrue(instance.no_auto_expand_accounts)
        self.assertTrue(all(row["cells"] for row in details))
        self.assertTrue(
            all(
                cell["cell_id"].split("#")[1]
                for row in details
                for cell in row["cells"]
                if cell.get("cell_id")
            )
        )

    def test_rejects_inverted_dates(self):
        with self.assertRaises(UserError):
            self.service.get_options(
                self._options(date_from="2026-12-31", date_to="2026-01-01")
            )

    def test_rejects_instance_owned_by_another_user(self):
        instance = (
            self.env["mis.report.instance"]
            .sudo()
            .create(
                {
                    "name": "Other session",
                    "report_id": self.report.id,
                    "temporary": True,
                    "interactive_owner_id": self.env.ref("base.user_admin").id,
                }
            )
        )

        with self.assertRaises(AccessError):
            self.service.get_report_data(self._options(instance_id=instance.id))

    def test_hide_zero_keeps_headings_with_amounts_and_drops_empty_rows(self):
        def row(label, val, indent=0):
            return {
                "label": label,
                "style": f"text-indent: {indent}em" if indent else "",
                "cells": [{"val": val}],
            }

        body = [
            row("A) Con importe", 10),
            row("I. Vacía", None, 1),
            row("II. Cero", 0, 1),
            row("B) Título", None),
            row("1. Hija con importe", 5, 1),
            row("C) Título vacío", None),
            row("1. Hija vacía", None, 1),
        ]
        labels = [r["label"] for r in self.service._hide_zero_rows(body)]
        self.assertEqual(
            labels, ["A) Con importe", "B) Título", "1. Hija con importe"]
        )

    def test_hide_zero_is_optional(self):
        shown = self.service.get_report_data(self._options(hide_zero=False))
        hidden = self.service.get_report_data(self._options(hide_zero=True))
        self.assertLessEqual(len(hidden["report"]["body"]), len(shown["report"]["body"]))

