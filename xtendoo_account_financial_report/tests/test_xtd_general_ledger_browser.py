import os
from unittest.mock import patch

from odoo import fields
from odoo.tests import HttpCase, tagged
from odoo.tests.common import ChromeBrowser

from .common import create_posted_move, grant_accounting, prepare_company


@tagged("post_install", "-at_install")
class TestXtdGeneralLedgerBrowser(HttpCase):
    """The menu entry opens the ledger; accounts unfold with their lines."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        prepare_company(cls.env)
        grant_accounting(cls.env, cls.env.ref("base.user_admin"))
        today = fields.Date.context_today(cls.env.user)
        create_posted_move(cls.env, today)
        create_posted_move(cls.env, today.replace(year=today.year - 1))

    def test_open_unfold_and_filter(self):
        prefix = os.environ.get("XTD_SCREENSHOT_PREFIX")
        original = ChromeBrowser._wait_code_ok

        def wait_code_ok(browser, *args, **kwargs):
            original(browser, *args, **kwargs)
            if prefix:
                browser.take_screenshot(prefix=prefix).result(timeout=20)

        code = """
            (async () => {
                const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
                const until = async (fn, what) => {
                    for (let i = 0; i < 300; i++) {
                        if (fn()) { return; }
                        await sleep(200);
                    }
                    throw new Error('Timeout waiting for ' + what);
                };
                const count = (sel) => document.querySelectorAll(sel).length;
                await until(() => count('.o_xt_gl_account') > 0, 'accounts');
                if (count('.o_xt_gl_line') !== 0) { throw new Error('Lines must be lazy'); }
                document.querySelector('.o_xt_gl_account').click();
                await until(() => count('.o_xt_gl_line') > 0 || count('.o_xt_gl_initial') > 0, 'lines');
                await until(() => count('.o_xt_gl_loading') === 0, 'lines loaded');
                if (!count('.o_xt_gl_initial')) { throw new Error('Initial balance row missing'); }
                // Search narrows the accounts, clearing restores them.
                const all = count('.o_xt_gl_account');
                const search = document.querySelector('.o_xt_gl_search');
                search.value = 'zzzz-no-account-has-this';
                search.dispatchEvent(new Event('input', {bubbles: true}));
                await until(() => count('.o_xt_gl_account') === 0, 'search');
                search.value = '';
                search.dispatchEvent(new Event('input', {bubbles: true}));
                await until(() => count('.o_xt_gl_account') === all, 'clear search');
                // Unfold a account that has movements to show real lines.
                document.querySelector('.o_xt_gl_account').click();
                await until(() => count('.o_xt_gl_initial') > 0, 'unfold again');
                await until(() => count('.o_xt_gl_loading') === 0, 'reloaded');
                // Comparison adds a balance column per earlier period.
                const select = document.querySelector('.o_xt_gl_comparison');
                select.value = 'previous_year';
                select.dispatchEvent(new Event('change', {bubbles: true}));
                await until(() => count('.o_xt_gl_comparison_box') === 1, 'comparison header');
                await until(() => count('.o_xt_gl_comparison_cell') > 0, 'comparison cells');
                if (!sessionStorage.getItem(Object.keys(sessionStorage).find((k) => k.startsWith('xtendoo_general_ledger.options')))) {
                    throw new Error('Options were not stored for the session');
                }
                console.log('test successful');
            })().catch((error) => console.error(error.message || error));
        """
        with patch.object(ChromeBrowser, "_wait_code_ok", wait_code_ok):
            self.browser_js(
                "/odoo/action-xtendoo_account_financial_report.action_xtd_general_ledger",
                code,
                ready="",
                login="admin",
                timeout=120,
            )
