from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged

from .common import prepare_company

# A far-away year so real data in the database does not interfere.
OPTIONS = {
    "period_type": "custom",
    "date_from": "2031-03-01",
    "date_to": "2031-03-31",
}


@tagged("post_install", "-at_install")
class TestXtdGeneralLedger(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        prepare_company(cls.env)
        cls.service = cls.env["xtd.general.ledger"]
        cls.company = cls.env.company
        account_model = cls.env["account.account"]
        cls.bank = account_model.create(
            {"code": "998801", "name": "XTD Test asset", "account_type": "asset_current"}
        )
        cls.expense = account_model.create(
            {"code": "998802", "name": "XTD Test expense", "account_type": "expense"}
        )
        cls.journal = cls.env["account.journal"].search(
            [("company_id", "=", cls.company.id), ("type", "=", "general")], limit=1
        )
        cls._move("2031-02-10", 100.0)  # before the period
        cls._move("2031-03-05", 40.0)
        cls._move("2031-03-06", 10.0)
        cls._move("2031-03-07", 5.0)
        cls.draft = cls._move("2031-03-08", 1.0, post=False)

    @classmethod
    def _move(cls, date, amount, post=True):
        move = cls.env["account.move"].create(
            {
                "date": date,
                "journal_id": cls.journal.id,
                "line_ids": [
                    Command.create({"account_id": cls.expense.id, "debit": amount}),
                    Command.create({"account_id": cls.bank.id, "credit": amount}),
                ],
            }
        )
        if post:
            move.action_post()
        return move

    def _rows(self, options=None):
        data = self.service.get_accounts({**OPTIONS, **(options or {})})
        return {row["id"]: row for row in data["accounts"]}, data

    def test_options_are_normalised(self):
        options = self.service.get_options({"period_type": "bogus", "target_move": "x"})
        self.assertEqual(options["period_type"], "year")
        self.assertEqual(options["target_move"], "posted")
        self.assertTrue(options["hide_zero"])
        self.assertTrue(options["journals"])
        shifted = self.service.get_options({"period_type": "year", "period_shift": -1})
        current = self.service.get_options({"period_type": "year"})
        self.assertLess(shifted["date_to"], current["date_from"])

    def test_balance_sheet_account_carries_initial_balance(self):
        rows, _data = self._rows()
        bank = rows[self.bank.id]
        self.assertEqual(bank["initial"], -100.0)
        self.assertEqual((bank["debit"], bank["credit"]), (0.0, 55.0))
        self.assertEqual(bank["balance"], -155.0)

    def test_profit_loss_account_starts_with_the_fiscal_year(self):
        rows, _data = self._rows()
        expense = rows[self.expense.id]
        # The February entry belongs to the same fiscal year (calendar year).
        self.assertEqual(expense["initial"], 100.0)
        self.assertEqual(expense["debit"], 55.0)
        self.assertEqual(expense["balance"], 155.0)

    def test_drafts_only_when_requested(self):
        rows, _data = self._rows({"target_move": "all"})
        self.assertEqual(rows[self.expense.id]["debit"], 56.0)

    def test_totals_and_search_and_hide_zero(self):
        rows, data = self._rows({"search": "XTD Test"})
        self.assertEqual(set(rows), {self.bank.id, self.expense.id})
        self.assertEqual(data["totals"]["debit"], 55.0)
        self.assertEqual(data["totals"]["credit"], 55.0)
        none_rows, _data = self._rows(
            {"date_from": "2032-01-01", "date_to": "2032-01-31", "search": "XTD Test"}
        )
        # Balance sheet account still has a balance; nothing moved this month.
        self.assertIn(self.bank.id, none_rows)
        self.assertFalse(none_rows[self.bank.id]["has_lines"])

    def test_lines_are_paged_with_running_balance(self):
        options = dict(OPTIONS)
        first = self.service.get_lines(options, self.expense.id, offset=0, limit=2)
        self.assertEqual([line["balance"] for line in first["lines"]], [140.0, 150.0])
        self.assertTrue(first["has_more"])
        self.assertEqual(first["initial"], 100.0)
        second = self.service.get_lines(
            options, self.expense.id, offset=first["offset"], limit=2
        )
        self.assertEqual([line["balance"] for line in second["lines"]], [155.0])
        self.assertFalse(second["has_more"])
        self.assertEqual(second["lines"][0]["journal"], self.journal.code)

    def test_move_lines_action_uses_period_and_filters(self):
        action = self.service.action_open_move_lines(OPTIONS, self.expense.id)
        self.assertEqual(action["res_model"], "account.move.line")
        lines = self.env["account.move.line"].search(action["domain"])
        # Period (3 posted) plus the February entry that makes the initial balance.
        self.assertEqual(len(lines), 4)
        self.assertEqual(lines.account_id, self.expense)

    def test_move_lines_action_name_is_translated(self):
        self.env.ref("base.lang_es").active = True
        service = self.service.with_context(lang="es_ES")
        action = service.action_open_move_lines(OPTIONS, self.expense.id)
        self.assertTrue(action["name"].startswith("Apuntes contables:"))

    def test_unposted_notice(self):
        data = self.service.get_accounts(OPTIONS)
        self.assertGreaterEqual(data["unposted_count"], 1)  # the draft of March 8th
        action = self.service.action_open_unposted(OPTIONS)
        drafts = self.env["account.move"].search(action["domain"])
        self.assertIn(self.draft, drafts)
        self.assertEqual(drafts.mapped("state"), ["draft"] * len(drafts))
        # Nothing to warn about when drafts are already part of the report.
        everything = self.service.get_accounts({**OPTIONS, "target_move": "all"})
        self.assertEqual(everything["unposted_count"], 0)

    def test_comparison_with_previous_period(self):
        options = {**OPTIONS, "comparison": "previous_period", "comparison_periods": 2}
        data = self.service.get_accounts(options)
        ranges = data["options"]["comparison_ranges"]
        # March -> February and January (whole calendar months).
        self.assertEqual(ranges[0], {"date_from": "2031-02-01", "date_to": "2031-02-28"})
        self.assertEqual(ranges[1], {"date_from": "2031-01-01", "date_to": "2031-01-31"})
        rows = {row["id"]: row for row in data["accounts"]}
        bank = rows[self.bank.id]
        # The 100.00 entry is of February 10th: not yet there on January 31st.
        self.assertEqual(bank["comparisons"], [-100.0, 0.0])  # Feb 28th, Jan 31st
        # Balance sheet account: February 28th balance equals the initial one.
        self.assertEqual(bank["comparisons"][0], bank["initial"])
        self.assertEqual(data["totals"]["comparisons"][0], sum(
            row["comparisons"][0] for row in data["accounts"]
        ))

    def test_comparison_with_previous_year(self):
        options = {**OPTIONS, "comparison": "previous_year"}
        data = self.service.get_accounts(options)
        self.assertEqual(
            data["options"]["comparison_ranges"],
            [{"date_from": "2030-03-01", "date_to": "2030-03-31"}],
        )
        rows = {row["id"]: row for row in data["accounts"]}
        # Nothing existed in March 2030: the account still shows, at zero.
        self.assertEqual(rows[self.bank.id]["comparisons"], [0.0])

    def test_comparison_options_are_clamped(self):
        options = self.service.get_options(
            {**OPTIONS, "comparison": "bogus", "comparison_periods": 9}
        )
        self.assertEqual(options["comparison"], "none")
        self.assertEqual(options["comparison_ranges"], [])
        options = self.service.get_options(
            {**OPTIONS, "comparison": "previous_year", "comparison_periods": 9}
        )
        self.assertEqual(len(options["comparison_ranges"]), 3)

    def test_partner_and_analytic_filters(self):
        partner = self.env["res.partner"].create({"name": "XTD GL partner"})
        move = self.env["account.move"].create(
            {
                "date": "2031-03-15",
                "journal_id": self.journal.id,
                "line_ids": [
                    Command.create(
                        {"account_id": self.expense.id, "debit": 7.0, "partner_id": partner.id}
                    ),
                    Command.create({"account_id": self.bank.id, "credit": 7.0}),
                ],
            }
        )
        move.action_post()
        rows, _data = self._rows({"partner_ids": partner.ids})
        self.assertEqual(rows[self.expense.id]["debit"], 7.0)
        lines = self.service.get_lines(
            {**OPTIONS, "partner_ids": partner.ids}, self.expense.id
        )["lines"]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["partner"], partner.name)
        plan = self.env["account.analytic.plan"].create({"name": "XTD GL plan"})
        analytic = self.env["account.analytic.account"].create(
            {"name": "XTD GL analytic", "plan_id": plan.id}
        )
        tagged = self.env["account.move"].create(
            {
                "date": "2031-03-16",
                "journal_id": self.journal.id,
                "line_ids": [
                    Command.create(
                        {
                            "account_id": self.expense.id,
                            "debit": 3.0,
                            "analytic_distribution": {str(analytic.id): 100},
                        }
                    ),
                    Command.create({"account_id": self.bank.id, "credit": 3.0}),
                ],
            }
        )
        tagged.action_post()
        rows, _data = self._rows({"analytic_ids": analytic.ids})
        self.assertEqual(rows[self.expense.id]["debit"], 3.0)
        action = self.service.action_open_move_lines(
            {**OPTIONS, "analytic_ids": analytic.ids}, self.expense.id
        )
        self.assertEqual(len(self.env["account.move.line"].search(action["domain"])), 1)

    def test_running_balance_with_offset_matches_sql_sum(self):
        # The balance carried into page 2 comes from a database SUM.
        second = self.service.get_lines(OPTIONS, self.expense.id, offset=2, limit=5)
        self.assertEqual(second["lines"][0]["balance"], 155.0)

    def test_rounding_option_is_normalised(self):
        for value, expected in (
            ("thousands", "thousands"),
            ("millions", "millions"),
            ("bogus", "none"),
            (None, "none"),
        ):
            options = self.service.get_options({**OPTIONS, "rounding": value})
            self.assertEqual(options["rounding"], expected)

    def test_journal_filter(self):
        other = self.env["account.journal"].search(
            [("company_id", "=", self.company.id), ("id", "!=", self.journal.id)], limit=1
        )
        rows, _data = self._rows({"journal_ids": other.ids, "search": "XTD Test"})
        self.assertFalse(rows)

    def test_requires_accounting_group(self):
        user = self.env["res.users"].create(
            {"name": "No accountant", "login": "xtd_gl_none", "group_ids": [Command.set([self.env.ref("base.group_user").id])]}
        )
        with self.assertRaises(AccessError):
            self.service.with_user(user).get_accounts(OPTIONS)

    def test_export_reuses_oca_report(self):
        pdf = self.service.action_export(OPTIONS, "pdf")
        self.assertEqual(pdf["report_name"], "account_financial_report.general_ledger")
        self.assertEqual(pdf["report_type"], "qweb-pdf")
