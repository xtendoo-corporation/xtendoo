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
        # A fresh database has no document layout: reports would ask for it.
        if not cls.env.company.external_report_layout_id:
            cls.env.company.external_report_layout_id = cls.env.ref(
                "web.external_layout_standard"
            )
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

    def test_period_shift_moves_each_period_type(self):
        def dates(**values):
            options = self.service.get_options(self._options(**values))
            return options["date_from"], options["date_to"]

        self.assertEqual(
            dates(period_type="month", date_to="2026-03-15", period_shift=-1),
            ("2026-02-01", "2026-02-28"),
        )
        self.assertEqual(
            dates(period_type="month", date_to="2026-12-15", period_shift=1),
            ("2027-01-01", "2027-01-31"),
        )
        self.assertEqual(
            dates(period_type="quarter", date_to="2026-02-15", period_shift=-1),
            ("2025-10-01", "2025-12-31"),
        )
        self.assertEqual(
            dates(period_type="year", date_to="2026-06-30", period_shift=-1),
            ("2025-01-01", "2025-12-31"),
        )
        self.assertEqual(
            dates(period_type="closing", date_to="2026-05-12", period_shift=1),
            ("2026-05-13", "2026-05-13"),
        )
        self.assertEqual(
            dates(
                period_type="custom",
                date_from="2026-01-01",
                date_to="2026-01-31",
                period_shift=1,
            ),
            ("2026-02-01", "2026-03-03"),
        )

    def test_period_shift_is_not_persisted_and_ignores_garbage(self):
        options = self.service.get_options(
            self._options(period_type="year", period_shift="abc")
        )
        self.assertNotIn("period_shift", options)
        self.assertEqual(options["date_from"], "2026-01-01")

    def test_period_type_without_dates_starts_from_today(self):
        with patch("odoo.fields.Date.context_today", return_value=date(2026, 7, 25)):
            options = self.service.get_options(
                {"period_type": "month", "date_from": False, "date_to": False}
            )
        self.assertEqual(
            (options["date_from"], options["date_to"]), ("2026-07-01", "2026-07-31")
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

    def test_multiple_comparison_periods(self):
        result = self.service.get_report_data(
            self._options(comparison="previous_year", comparison_periods=2)
        )
        instance = self.env["mis.report.instance"].browse(
            result["options"]["instance_id"]
        )

        self.assertEqual(result["options"]["comparison_periods"], 2)
        self.assertEqual(
            instance.period_ids.mapped("name"),
            [
                "Período actual",
                "Comparación 1",
                "Comparación 2",
                "Variación",
                "Variación %",
            ],
        )
        self.assertEqual(instance.period_ids[2].manual_date_from, date(2024, 1, 1))
        # Variation is computed against the nearest comparison.
        self.assertEqual(
            instance.period_ids[3].source_sumcol_ids.mapped("period_to_sum_id"),
            instance.period_ids[0] | instance.period_ids[1],
        )

    def test_previous_period_comparisons_are_chained(self):
        ranges = self.service._get_comparison_dates(
            date(2026, 4, 1), date(2026, 6, 30), "previous_period", 2
        )
        self.assertEqual(
            ranges,
            [
                (date(2026, 1, 1), date(2026, 3, 31)),
                (date(2025, 10, 1), date(2025, 12, 31)),
            ],
        )
        self.assertEqual(
            self.service._get_comparison_dates(
                date(2026, 3, 10), date(2026, 3, 19), "previous_period", 2
            ),
            [
                (date(2026, 2, 28), date(2026, 3, 9)),
                (date(2026, 2, 18), date(2026, 2, 27)),
            ],
        )

    def test_comparison_count_is_clamped(self):
        for raw, expected in ((0, 1), (None, 1), ("x", 1), (99, 12), ("3", 3)):
            options = self.service.get_options(
                self._options(comparison="previous_year", comparison_periods=raw)
            )
            self.assertEqual(options["comparison_periods"], expected)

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

    def test_hierarchy_metadata_describes_tree_and_zero_rows(self):
        def row(label, val, indent=0):
            return {
                "label": label,
                "style": f"text-indent: {indent}em" if indent else "",
                "cells": [{"val": val}],
            }

        body = [
            row("A) Título", None),
            row("I. Vacía", None, 1),
            row("II. Con importe", 5, 1),
            row("1. Detalle", 0, 2),
            row("B) Otro título", None),
        ]
        self.service._add_hierarchy_metadata(body)

        self.assertEqual([r["index"] for r in body], [0, 1, 2, 3, 4])
        self.assertEqual([r["level"] for r in body], [0, 1, 1, 2, 0])
        self.assertEqual(
            [r["parent_index"] for r in body], [None, 0, 0, 2, None]
        )
        self.assertEqual(
            [r["has_children"] for r in body], [True, False, True, False, False]
        )
        self.assertEqual(
            [r["is_zero"] for r in body], [True, True, False, True, True]
        )

    def test_report_data_includes_hierarchy_and_keeps_all_rows_with_hide_zero(self):
        shown = self.service.get_report_data(self._options(hide_zero=False))
        hidden = self.service.get_report_data(self._options(hide_zero=True))

        # Hiding empty lines is done in the browser: the server sends every row.
        self.assertEqual(len(hidden["report"]["body"]), len(shown["report"]["body"]))
        self.assertTrue(hidden["options"]["hide_zero"])
        self.assertTrue(
            all(
                {"index", "level", "parent_index", "has_children", "is_zero"} <= set(r)
                for r in hidden["report"]["body"]
            )
        )

    def _forecast_report(self):
        """A report treated as a forecast, with its saved instance."""
        report = self.env["mis.report"].create({"name": "Forecast report"})
        kpi = self.env["mis.report.kpi"].create(
            {
                "report_id": report.id,
                "name": "one",
                "description": "One",
                "expression": "1",
                "sequence": 1,
            }
        )
        instance = self.env["mis.report.instance"].create(
            {
                "name": "Saved forecast",
                "report_id": report.id,
                "company_id": self.env.company.id,
                "temporary": False,
                "date": "2026-06-01",
            }
        )
        self.env["mis.report.instance.period"].create(
            {
                "name": "Next week",
                "report_instance_id": instance.id,
                "mode": "relative",
                "type": "w",
                "offset": 1,
                "duration": 1,
            }
        )
        return report, kpi, instance

    def test_reports_with_alternative_sources_are_forecast_reports(self):
        report, _kpi, _instance = self._forecast_report()
        with patch.object(
            type(self.service), "_get_unsupported_reports", return_value=report
        ):
            options = self.service.get_options({"report_id": report.id})
            normal = self.service.get_options({"report_id": self.report.id})

        self.assertIn(report.id, [item["id"] for item in options["reports"]])
        self.assertTrue(options["forecast"])
        self.assertFalse(normal["forecast"])

    def test_forecast_report_runs_on_a_copy_of_its_saved_instance(self):
        report, _kpi, saved = self._forecast_report()
        with patch.object(
            type(self.service), "_get_unsupported_reports", return_value=report
        ):
            result = self.service.get_report_data(
                {"report_id": report.id, "comparison": "previous_year"}
            )
            first_id = result["options"]["instance_id"]
            again = self.service.get_report_data(result["options"])

        instance = self.env["mis.report.instance"].browse(again["options"]["instance_id"])
        self.assertNotEqual(instance, saved)
        self.assertTrue(instance.temporary)
        self.assertEqual(instance.interactive_owner_id, self.env.user)
        self.assertEqual(instance.period_ids.mapped("name"), ["Next week"])
        self.assertEqual(instance.name, report.name)  # title of the PDF
        self.assertEqual(result["unposted_count"], 0)
        self.assertFalse(result["options"]["allow_account_details"])
        # The saved instance is untouched and the previous copy is discarded.
        self.assertEqual(saved.period_ids.mapped("name"), ["Next week"])
        self.assertFalse(self.env["mis.report.instance"].browse(first_id).exists())
        self.assertTrue(result["report"]["body"])

    def test_forecast_report_exports_pdf_xlsx_and_mail(self):
        report, _kpi, _saved = self._forecast_report()
        with patch.object(
            type(self.service), "_get_unsupported_reports", return_value=report
        ):
            result = self.service.get_report_data({"report_id": report.id})
        instance = self.env["mis.report.instance"].browse(
            result["options"]["instance_id"]
        )

        pdf_action = instance.print_pdf()
        pdf, _fmt = self.env["ir.actions.report"]._get_report_from_name(
            pdf_action["report_name"]
        )._render_qweb_pdf(
            pdf_action["report_name"], instance.ids, data=pdf_action.get("data")
        )
        # In tests Odoo returns the HTML instead of running wkhtmltopdf.
        self.assertIn(report.name.encode(), pdf)
        self.assertNotIn(b"(copy)", pdf)
        xlsx_action = instance.export_xls()
        xlsx, _fmt = self.env["ir.actions.report"]._get_report_from_name(
            xlsx_action["report_name"]
        )._render_xlsx(
            xlsx_action["report_name"], instance.ids, data=xlsx_action.get("data")
        )
        self.assertTrue(xlsx.startswith(b"PK"))
        mail = self.service.action_send_by_mail(instance.id)
        self.assertEqual(mail["context"]["default_subject"], report.name)

    def test_user_messages_are_translated_to_spanish(self):
        self.env.ref("base.lang_es").active = True
        service = self.service.with_context(lang="es_ES")
        with self.assertRaises(UserError) as error:
            service.get_report_data({})
        self.assertEqual(str(error.exception), "Selecciona un informe antes de generarlo.")
        result = service.get_report_data(self._options())
        mail = service.action_send_by_mail(result["options"]["instance_id"])
        self.assertEqual(mail["name"], "Enviar el informe por correo")

    def test_forecast_report_needs_a_saved_instance(self):
        report = self.env["mis.report"].create({"name": "Forecast without instance"})
        with patch.object(
            type(self.service), "_get_unsupported_reports", return_value=report
        ):
            with self.assertRaises(UserError):
                self.service.get_report_data({"report_id": report.id})

    def test_switching_from_forecast_to_a_normal_report_still_works(self):
        report, _kpi, _saved = self._forecast_report()
        with patch.object(
            type(self.service), "_get_unsupported_reports", return_value=report
        ):
            forecast = self.service.get_report_data({"report_id": report.id})
            options = dict(forecast["options"], report_id=self.report.id)
            normal = self.service.get_report_data(
                self._options(instance_id=options["instance_id"])
            )

        self.assertFalse(normal["options"]["forecast"])
        instance = self.env["mis.report.instance"].browse(normal["options"]["instance_id"])
        self.assertEqual(instance.report_id, self.report)

    def test_journals_carry_their_company_name(self):
        options = self.service.get_options()

        self.assertTrue(options["journals"])
        self.assertTrue(all(journal["company_name"] for journal in options["journals"]))

    def test_send_by_mail_opens_composer_with_pdf_attached(self):
        result = self.service.get_report_data(self._options())
        instance_id = result["options"]["instance_id"]

        action = self.service.action_send_by_mail(instance_id)

        self.assertEqual(action["res_model"], "mail.compose.message")
        self.assertEqual(action["target"], "new")
        context = action["context"]
        self.assertEqual(context["default_subject"], self.report.name)
        self.assertEqual(context["default_res_ids"], [instance_id])
        attachment = self.env["ir.attachment"].browse(
            context["default_attachment_ids"][0][2]
        )
        self.assertEqual(attachment.mimetype, "application/pdf")
        self.assertEqual(attachment.name, f"{self.report.name}.pdf")
        self.assertTrue(attachment.raw)

    def test_send_by_mail_rejects_foreign_instance(self):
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
            self.service.action_send_by_mail(instance.id)


    def test_unposted_entries_notice(self):
        journal = self.env["account.journal"].search(
            [("company_id", "=", self.env.company.id), ("type", "=", "general")],
            limit=1,
        )
        # A far-away period so real drafts do not interfere.
        options = self._options(date_from="2033-01-01", date_to="2033-12-31")
        before = self.service.get_report_data(options)["unposted_count"]
        draft = self.env["account.move"].create(
            {"date": "2033-05-05", "journal_id": journal.id, "move_type": "entry"}
        )
        result = self.service.get_report_data(options)
        self.assertEqual(result["unposted_count"], before + 1)
        action = self.service.action_open_unposted(options)
        self.assertIn(draft, self.env["account.move"].search(action["domain"]))
        # Drafts that are already part of the report are not announced.
        counted = self.service.get_report_data({**options, "target_move": "all"})
        self.assertEqual(counted["unposted_count"], 0)

    def test_partner_and_analytic_filters_reach_the_instance(self):
        partner = self.env["res.partner"].create({"name": "XTD MIS partner"})
        plan = self.env["account.analytic.plan"].create({"name": "XTD MIS plan"})
        analytic = self.env["account.analytic.account"].create(
            {"name": "XTD MIS analytic", "plan_id": plan.id}
        )
        options = self._options(partner_ids=partner.ids, analytic_ids=analytic.ids)
        result = self.service.get_report_data(options)
        self.assertEqual(result["options"]["partner_ids"], partner.ids)
        self.assertEqual(result["options"]["analytic_ids"], analytic.ids)
        instance = self.env["mis.report.instance"].browse(result["options"]["instance_id"])
        self.assertIn("partner_id", instance.analytic_domain)
        self.assertIn("analytic_distribution", instance.analytic_domain)
        # Unknown ids are dropped instead of failing.
        cleaned = self.service.get_options(
            self._options(partner_ids=[partner.id, 999999999], analytic_ids=["x"])
        )
        self.assertEqual(cleaned["partner_ids"], partner.ids)
        self.assertEqual(cleaned["analytic_ids"], [])

    def test_pdf_title_has_period_and_comparison_is_landscape(self):
        result = self.service.get_report_data(self._options())
        instance = self.env["mis.report.instance"].browse(result["options"]["instance_id"])
        self.assertNotIn("Interactive", instance.name)
        self.assertIn(self.report.name, instance.name)
        self.assertIn("2026", instance.name)
        self.assertFalse(instance.landscape_pdf)
        compared = self.service.get_report_data(
            self._options(comparison="previous_year")
        )
        instance = self.env["mis.report.instance"].browse(compared["options"]["instance_id"])
        self.assertTrue(instance.landscape_pdf)

    def test_rounding_option_is_normalised(self):
        for value, expected in (
            ("thousands", "thousands"),
            ("millions", "millions"),
            ("bogus", "none"),
            (None, "none"),
        ):
            options = self.service.get_options(self._options(rounding=value))
            self.assertEqual(options["rounding"], expected)
