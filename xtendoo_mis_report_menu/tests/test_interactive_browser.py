import os
from unittest.mock import patch

from odoo.tests import HttpCase, tagged
from odoo.tests.common import ChromeBrowser


@tagged("post_install", "-at_install")
class TestInteractiveReportBrowser(HttpCase):
    """End-to-end run of the screen in headless Chrome against the real server."""

    def test_open_report_navigate_and_fold(self):
        report = self.env.ref("l10n_es_mis_report.mis_report_es_balance_abreviado")
        prefix = os.environ.get("XTD_SCREENSHOT_PREFIX")
        original = ChromeBrowser._wait_code_ok

        def wait_code_ok(browser, *args, **kwargs):
            original(browser, *args, **kwargs)
            if prefix:
                browser.take_screenshot(prefix=prefix).result(timeout=20)

        code = """
            (async () => {
                const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
                const until = async (check, what) => {
                    for (let i = 0; i < 200; i++) {
                        if (check()) { return; }
                        await sleep(100);
                    }
                    throw new Error('Timeout waiting for: ' + what);
                };
                const idle = () => !document.querySelector('.o_xt_mis_report .fa-spin');
                const rows = () => document.querySelectorAll('.o_xt_mis_report .o_list_table tbody > tr').length;

                await until(() => document.querySelector("select[name='report_id']"), 'screen');
                const select = document.querySelector("select[name='report_id']");
                select.value = '%(report_id)s';
                select.dispatchEvent(new Event('change', {bubbles: true}));
                await until(() => rows() > 5 && idle(), 'report rows');

                const initialRows = rows();
                const label = () => document.querySelector('.o_xt_period_label').textContent;
                const firstLabel = label();

                // Previous period reloads the report without losing the selection.
                document.querySelector('.o_xt_period_prev').click();
                await until(() => label() !== firstLabel && idle() && rows() > 5, 'previous period');
                if (select.value !== '%(report_id)s') {
                    throw new Error('The report selection was lost');
                }

                // Folding every branch hides rows; unfolding restores them.
                document.querySelector('.o_xt_fold_all').click();
                await until(() => rows() < initialRows, 'fold all');
                document.querySelector('.o_xt_unfold_all').click();
                await until(() => rows() === initialRows, 'unfold all');

                // Searching narrows the list.
                const search = document.querySelector('.o_xt_search');
                search.value = 'zzzz-no-line-has-this';
                search.dispatchEvent(new Event('input', {bubbles: true}));
                await until(() => rows() === 0, 'search');
                search.value = '';
                search.dispatchEvent(new Event('input', {bubbles: true}));
                await until(() => rows() === initialRows, 'clear search');

                // The state survives a reload of the page (sessionStorage).
                if (!sessionStorage.getItem(Object.keys(sessionStorage).find((k) => k.startsWith('xtendoo_mis_report.options')))) {
                    throw new Error('Options were not stored for the session');
                }
                console.log('test successful');
            })().catch((error) => console.error(error.message || error));
        """ % {"report_id": report.id}

        with patch.object(ChromeBrowser, "_wait_code_ok", wait_code_ok):
            self.browser_js(
                "/odoo/action-xtendoo_mis_report_menu.action_interactive_mis_report",
                code,
                ready="",
                login="admin",
                timeout=120,
            )
