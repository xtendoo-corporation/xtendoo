import json

import odoo.tests
from odoo.tests.common import new_test_user


@odoo.tests.tagged("post_install", "-at_install")
class TestUserSkillHoot(odoo.tests.HttpCase):
    def test_parser_and_autocomplete_hoot(self):
        """Hoot tests of the /command parser (static/tests/*.test.js)."""
        self.browser_js(
            "/web/tests?headless&loglevel=2&preset=desktop&timeout=15000&filter=%22%40xtd_ai_user_skill%22",
            "",
            "",
            login="admin",
            timeout=600,
            success_signal="[HOOT] Test suite succeeded",
            error_checker=lambda message: "[HOOT]" not in message,
        )


@odoo.tests.tagged("post_install", "-at_install")
class TestUserSkillUi(odoo.tests.HttpCase):
    def test_slash_opens_the_autocomplete(self):
        """The web client boots with the patched chat and `/` lists the skills."""
        user = new_test_user(
            self.env,
            "xtd_skill_ui",
            groups="base.group_user,xtd_ai.group_xtd_ai_user",
        )
        self.env["xtd.ai.user.skill"].with_user(user).create(
            {
                "name": "Leer facturas de prueba",
                "command": "lee-prueba",
                "instructions": "Busca las facturas y dime cuántas hay.",
                "tool_names": ["search_partners"],
            }
        )
        self.browser_js(
            "/odoo",
            """
            (async () => {
            const toggle = document.querySelector('.o_main_navbar .o_xtd_ai_toggle');
            if (!toggle) {
                console.error('xtd_ai systray button missing');
                return;
            }
            toggle.click();
            const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
            let input = null;
            for (let i = 0; i < 60 && !input; i++) {
                input = document.querySelector('textarea.o_xtd_ai_input');
                await sleep(250);
            }
            if (!input) {
                console.error('chat input missing');
                return;
            }
            await sleep(500);
            input.value = '/lee';
            input.dispatchEvent(new Event('input', {bubbles: true}));
            let menu = null;
            for (let i = 0; i < 40 && !menu; i++) {
                menu = document.querySelector('.o_xtd_ai_skill_menu');
                await sleep(250);
            }
            if (!menu || !menu.textContent.includes('lee-prueba')) {
                console.error('autocomplete missing: ' + (menu && menu.textContent));
                return;
            }
            console.log('test successful');
            })();
            """,
            "odoo.isReady",
            login="xtd_skill_ui",
            timeout=180,
        )

    def test_try_button_opens_the_chat_with_the_command(self):
        """«Probar en el chat»: client action of ``action_try``."""
        user = new_test_user(
            self.env,
            "xtd_skill_try",
            groups="base.group_user,xtd_ai.group_xtd_ai_user",
        )
        skill = (
            self.env["xtd.ai.user.skill"]
            .with_user(user)
            .create(
                {
                    "name": "Probar",
                    "command": "prueba-boton",
                    "instructions": "Busca los contactos y dime cuántos hay.",
                    "tool_names": ["search_partners"],
                }
            )
        )
        self.browser_js(
            "/odoo",
            """
            (async () => {
            const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
            const env = odoo.__WOWL_DEBUG__.root.env;
            await env.services.action.doAction(ACTION);
            let value = null;
            for (let i = 0; i < 60 && value !== '/prueba-boton '; i++) {
                const input = document.querySelector('textarea.o_xtd_ai_input');
                value = input && input.value;
                await sleep(250);
            }
            if (value !== '/prueba-boton ') {
                console.error('draft not filled: ' + value);
                return;
            }
            console.log('test successful');
            })();
            """.replace("ACTION", json.dumps(skill.action_try())),
            "odoo.isReady",
            login="xtd_skill_try",
            timeout=60,
        )
