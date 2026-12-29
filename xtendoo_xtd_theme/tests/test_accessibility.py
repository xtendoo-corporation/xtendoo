# -*- coding: utf-8 -*-

import re

from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from .test_compiled_css import _compile, _declarations


def _contrast(first, second):
    def luminance(value):
        channels = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@tagged("post_install", "-at_install")
class TestXtdAccessibilityCss(TransactionCase):
    def test_muted_text_reaches_aa_contrast(self):
        css = _compile(self.env, "web.assets_web")
        muted = re.search(r"--xtd-muted:\s*(#[0-9a-f]{6})", css).group(1)

        self.assertGreaterEqual(_contrast(muted, "#ffffff"), 4.5)

    def test_keyboard_focus_is_outlined(self):
        for bundle, scope in (
            ("web.assets_web", ".o_web_client"),
            ("web.assets_frontend", ".xtd_login_body"),
            ("point_of_sale.assets_prod", ".pos"),
        ):
            css = _compile(self.env, bundle)
            selector = (
                "%s :is(a, button, input, select, textarea, summary, [tabindex]):focus-visible" % scope
            )
            rules = [
                declarations
                for match, declarations in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
                if scope + " :is(" in match and ":focus-visible" in match
            ] or _declarations(css, selector)
            self.assertTrue(any("outline:2px solid" in r for r in rules), bundle)


@tagged("post_install", "-at_install")
class TestXtdAccessibilityHtml(HttpCase):
    def test_login_names_and_landmarks(self):
        self.authenticate(None, None)
        page = self.url_open("/web/login").text

        self.assertRegex(page, r'<div[^>]*id="wrap"')
        self.assertEqual(page.count("<main"), 1)
        self.assertIn('<h1 class="h2">Bienvenido</h1>', page)
        self.assertRegex(page, r'<button type="button" class="password-toggle[^>]*aria-label=')

    def test_backend_allows_zoom(self):
        new_test_user(self.env, login="xtd_a11y", password="xtd_a11y")
        self.authenticate("xtd_a11y", "xtd_a11y")
        page = self.url_open("/odoo").text

        self.assertNotIn("user-scalable=no", page)
