# -*- coding: utf-8 -*-

import re

from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestXtdLogin(HttpCase):
    def setUp(self):
        super().setUp()
        self.authenticate(None, None)  # visitante con la base de datos en la sesión

    def test_signup_asks_for_the_person_name(self):
        self.env["ir.config_parameter"].sudo().set_param("auth_signup.invitation_scope", "b2c")

        page = self.url_open("/web/signup").text

        self.assertIn("Nombre y apellidos", page)
        self.assertNotIn("Nombre de tu empresa", page)

    def test_login_footer_is_part_of_the_page_flow(self):
        page = self.url_open("/web/login").text

        wrapper = page.index("xtd-login-wrapper")
        self.assertGreater(page.index("xtd-login-footer-links"), wrapper)

    def test_login_can_scroll_on_short_screens(self):
        bundle = self.env["ir.qweb"]._get_asset_bundle("web.assets_frontend", css=True, js=False)
        css = "\n".join(a.raw.decode("utf-8") for a in bundle.css())

        for selector in (r"body\.xtd_login_body", r"\.xtd-login-wrapper"):
            rule = re.search(selector + r"\s*\{[^}]*\}", css).group(0)
            self.assertNotIn("position: fixed", rule)
            self.assertNotRegex(rule, r"(?<!-)height:\s*100vh")
        body = re.search(r"body\.xtd_login_body\s*\{[^}]*\}", css).group(0)
        self.assertRegex(body, r"overflow-y:\s*auto")
