import json
import os
from datetime import date
from unittest.mock import patch
from urllib.parse import quote

from odoo.tests import HttpCase, tagged
from odoo.tests.common import ChromeBrowser

from .common import create_posted_move, prepare_company


@tagged("post_install", "-at_install")
class TestReportHtml(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        prepare_company(cls.env)
        create_posted_move(cls.env, "2026-05-15")

    def _report_url(self, wizard_model, report_name, **values):
        wizard = self.env[wizard_model].create(values)
        action = wizard.button_export_html()
        return (
            f"/report/html/{report_name}"
            f"?options={quote(json.dumps(action['data'], default=str))}"
            f"&context={quote(json.dumps(action['context'], default=str))}"
        )

    def _open(self, url, code, ready):
        """Open the report in headless Chrome; save a screenshot when the
        XTD_SCREENSHOT_PREFIX environment variable is set (manual review)."""
        prefix = os.environ.get("XTD_SCREENSHOT_PREFIX")
        original = ChromeBrowser._wait_code_ok

        def wait_code_ok(browser, *args, **kwargs):
            original(browser, *args, **kwargs)
            if prefix:
                browser.take_screenshot(prefix=prefix).result(timeout=20)

        with patch.object(ChromeBrowser, "_wait_code_ok", wait_code_ok):
            self.browser_js(url, code, ready=ready, login="admin", timeout=180)

    def test_general_ledger_html_is_styled(self):
        url = self._report_url(
            "general.ledger.report.wizard",
            "account_financial_report.general_ledger",
            date_from=date(2026, 5, 1),
            date_to=date(2026, 5, 31),
        )
        self._open(
            url,
            code="""
                new Promise((resolve, reject) => {
                    // The report page is heavy (it embeds the backend assets).
                    const start = Date.now();
                    const poll = () => {
                        if (document.querySelector('.o_account_financial_reports_page')) {
                            setTimeout(resolve, 1000);
                        } else if (Date.now() - start > 100000) {
                            reject(new Error('The report page did not render'));
                        } else {
                            setTimeout(poll, 500);
                        }
                    };
                    poll();
                }).then(() => {
                    const page = document.querySelector('.o_account_financial_reports_page');
                    if (!page.classList.contains('xtd_afr_html')) {
                        throw new Error('The on-screen style marker is missing');
                    }
                    if (getComputedStyle(document.querySelector('.act_as_table')).tableLayout !== 'fixed') {
                        throw new Error('The Xtendoo stylesheet is not applied');
                    }
                    const info = {
                        js: page.classList.contains('xtd_js'),
                        toolbar: !!page.querySelector('.xtd_toolbar'),
                        blocks: page.querySelectorAll('.page > .page_break').length,
                        heads: page.querySelectorAll('.xtd_head').length,
                    };
                    if (!info.js || !info.toolbar || !info.heads) {
                        throw new Error('Folding not set up: ' + JSON.stringify(info));
                    }
                    const block = page.querySelector('.page_break.xtd_folded');
                    const lines = block.querySelector(':scope > .act_as_table:not(.xtd_head)');
                    if (lines && getComputedStyle(lines).display !== 'none') {
                        throw new Error('Folded account still shows its lines: ' + lines.className + ' | ' + block.className + ' | ' + [...block.children].map(c => c.className + ':' + getComputedStyle(c).display).join(','));
                    }
                    block.querySelector('.xtd_head').click();
                    if (block.classList.contains('xtd_folded')) {
                        throw new Error('Clicking the account row does not unfold it');
                    }
                    page.querySelector('.xtd_collapse_all').click();
                    if (page.querySelectorAll('.page_break:not(.xtd_folded)').length) {
                        throw new Error('Collapse all does not fold every account');
                    }
                    window.scrollTo(0, %(scroll)s);
                    console.log('test successful');
                })
            """ % {"scroll": int(os.environ.get("XTD_SCROLL", 0))},
            ready="",
        )
