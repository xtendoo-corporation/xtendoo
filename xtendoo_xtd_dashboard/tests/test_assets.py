# -*- coding: utf-8 -*-

import re

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestXtdDashboardAssets(TransactionCase):
    def _css(self, name):
        bundle = self.env["ir.qweb"]._get_asset_bundle(name, css=True, js=False)
        attachments = bundle.css()
        self.assertFalse(bundle.css_errors, "\n".join(bundle.css_errors))
        return "\n".join(a.raw.decode("utf-8") for a in attachments)

    def test_only_overdue_activities_are_red(self):
        css = self._css("web.assets_web")

        self.assertRegex(css, r"\.xtd-due--overdue\s*\{[^}]*#b02a37")
        self.assertRegex(css, r"\.xtd-due--planned\s*\{[^}]*--xtdd-muted")

    def test_dark_bundle_redefines_dashboard_colours(self):
        css = self._css("web.assets_web_dark")

        self.assertTrue(re.search(r"--xtdd-invoiced:\s*#8ee2a2", css))

    def test_dark_bundle_keeps_add_button_and_trend_readable(self):
        css = self._css("web.assets_web_dark")

        self.assertRegex(css, r"\.kpi-card__create\s*\{\s*background:\s*var\(--xtdd-accent\)")
        self.assertRegex(css, r"\.kpi-card__trend\.text-success\s*\{[^}]*#75d69c")
