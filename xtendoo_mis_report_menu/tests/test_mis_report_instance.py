from datetime import date
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestMisReportInstance(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.report_template = cls.env.ref(
            "l10n_es_mis_report.mis_report_es_balance_abreviado"
        )
        cls.report_model = cls.env["mis.report.instance"]

    def _open_balance_report(self):
        with patch("odoo.fields.Date.context_today", return_value=date(2026, 7, 25)):
            return self.report_model.action_open_es_balance_abreviado()

    def test_open_report_creates_current_year_instance_and_period(self):
        action = self._open_balance_report()

        instance = self.report_model.search(
            [
                ("report_id", "=", self.report_template.id),
                ("date_from", "=", "2026-01-01"),
                ("date_to", "=", "2026-12-31"),
                ("company_id", "=", self.env.company.id),
                ("temporary", "=", False),
            ]
        )
        self.assertEqual(len(instance), 1)
        self.assertEqual(instance.period_ids.mode, "fix")
        self.assertEqual(instance.period_ids.manual_date_from, instance.date_from)
        self.assertEqual(instance.period_ids.manual_date_to, instance.date_to)
        self.assertEqual(action["res_model"], "mis.report.instance")
        self.assertEqual(
            action["domain"],
            [
                ("report_id", "=", self.report_template.id),
                ("temporary", "=", False),
            ],
        )

    def test_open_report_reuses_existing_current_year_instance(self):
        self._open_balance_report()
        self._open_balance_report()

        instances = self.report_model.search(
            [
                ("report_id", "=", self.report_template.id),
                ("date_from", "=", "2026-01-01"),
                ("date_to", "=", "2026-12-31"),
                ("company_id", "=", self.env.company.id),
                ("temporary", "=", False),
            ]
        )
        self.assertEqual(len(instances), 1)
        self.assertEqual(len(instances.period_ids), 1)

    def test_missing_template_returns_notification(self):
        action = self.report_model._open_report_list(
            "xtendoo_mis_report_menu.missing_template", "Missing"
        )

        self.assertEqual(action["type"], "ir.actions.client")
        self.assertEqual(action["tag"], "display_notification")
        self.assertTrue(action["params"]["sticky"])
