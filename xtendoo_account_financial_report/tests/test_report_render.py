from datetime import date

from odoo.tests import TransactionCase, tagged

from .common import create_posted_move, prepare_company


@tagged("post_install", "-at_install")
class TestReportRender(TransactionCase):
    """The on-screen style must never leak into the PDF output."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        prepare_company(cls.env)
        create_posted_move(cls.env, "2026-05-15")

    def _render(self, report_type):
        wizard = self.env["general.ledger.report.wizard"].create(
            {"date_from": date(2026, 5, 1), "date_to": date(2026, 5, 31)}
        )
        data = wizard.button_export_html()["data"]
        data["report_type"] = report_type
        html, _fmt = self.env["ir.actions.report"]._render_qweb_html(
            "account_financial_report.general_ledger", [wizard.id], data
        )
        return html.decode() if isinstance(html, bytes) else html

    def test_html_report_gets_style_marker_and_stylesheet(self):
        html = self._render("html")

        self.assertIn("xtd_afr_html", html)
        self.assertIn("xtendoo_account_financial_report/static/src/css/report_html.css", html)
        # The OCA classes the stylesheet relies on are still there.
        self.assertIn("o_account_financial_reports_page", html)

    def test_pdf_report_is_untouched(self):
        html = self._render("pdf")

        self.assertNotIn("xtd_afr_html", html)
        self.assertNotIn("xtendoo_account_financial_report/static", html)
        self.assertIn("o_account_financial_reports_page", html)


@tagged("post_install", "-at_install")
class TestReportWeight(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        prepare_company(cls.env)
        create_posted_move(cls.env, "2026-05-15")

    def test_minify_keeps_inline_spacing_and_raw_blocks(self):
        from ..models.ir_actions_report import minify_html

        html = (
            "<div>\n    <span>a</span>\n    -   <span>b</span>\n</div>"
            "<script>var a = 1;\n\n   // c\n   var b = 2;</script>"
            "<pre>x\n\n  y</pre><p>z   w</p>"
        )

        result = minify_html(html)

        self.assertIn("<span>a</span> - <span>b</span>", result)
        self.assertIn("<script>var a = 1;\n\n   // c\n   var b = 2;</script>", result)
        self.assertIn("<pre>x\n\n  y</pre>", result)
        self.assertIn("<p>z w</p>", result)

    def test_general_ledger_wizard_defaults_are_light(self):
        wizard = self.env["general.ledger.report.wizard"].create(
            {"date_from": date(2026, 5, 1), "date_to": date(2026, 5, 31)}
        )

        self.assertEqual(wizard.grouped_by, "none")
        self.assertTrue(wizard.hide_account_at_0)
        self.assertFalse(wizard.show_cost_center)
        # The heavy layouts are still one click away.
        wizard.grouped_by = "partners"
        wizard.hide_account_at_0 = False
        self.assertEqual(wizard.grouped_by, "partners")

    def test_on_screen_html_is_smaller_than_the_pdf_source(self):
        wizard = self.env["general.ledger.report.wizard"].create(
            {"date_from": date(2026, 5, 1), "date_to": date(2026, 5, 31)}
        )
        data = wizard.button_export_html()["data"]
        report_model = self.env["ir.actions.report"]
        name = "account_financial_report.general_ledger"

        html, _fmt = report_model._render_qweb_html(name, [wizard.id], dict(data))
        pdf_source, _fmt = report_model._render_qweb_html(
            name, [wizard.id], dict(data, report_type="pdf")
        )

        self.assertLess(len(html), len(pdf_source))
        self.assertIn("act_as_table", str(html))


@tagged("post_install", "-at_install")
class TestGeneralLedgerMenu(TransactionCase):
    def test_menu_opens_interactive_ledger(self):
        menu = self.env.ref("account_financial_report.menu_general_ledger_wizard")
        self.assertEqual(menu.action.tag, "xtendoo_general_ledger")

    def test_classic_entry_keeps_the_wizard(self):
        menu = self.env.ref("xtendoo_account_financial_report.menu_general_ledger_filters")
        self.assertEqual(menu.action.res_model, "general.ledger.report.wizard")
