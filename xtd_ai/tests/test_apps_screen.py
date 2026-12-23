from odoo.tests import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval


@tagged("post_install", "-at_install")
class TestAppsScreen(TransactionCase):
    def test_only_the_agent_shows_in_apps(self):
        """Searching 'xtd_ai' in Apps finds «Agente IA», not its extensions."""
        action = self.env.ref("base.open_module_tree")
        found = self.env["ir.module.module"].web_search_read(
            safe_eval(action.domain) + [("name", "ilike", "xtd_ai")], {"name": {}}
        )
        names = [r["name"] for r in found["records"]]
        self.assertIn("xtd_ai", names)
        self.assertFalse([n for n in names if n.startswith("xtd_ai_tools_")])

    def test_update_list_keeps_the_extensions(self):
        modules = self.env["ir.module.module"]
        domain = [("name", "=like", "xtd_ai%")]
        before = modules.search(domain)
        modules.update_list()
        self.assertEqual(modules.search(domain), before)
        self.assertIn("xtd_ai_tools_account", before.mapped("name"))
