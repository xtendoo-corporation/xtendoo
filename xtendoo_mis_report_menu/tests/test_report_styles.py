from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestReportStyles(TransactionCase):
    def _backend_css(self):
        bundle = self.env["ir.qweb"]._get_asset_bundle(
            "web.assets_backend", css=True, js=False
        )
        return bundle.css().raw.decode()

    def _xt_rules(self, css):
        return "\n".join(
            line for line in css.splitlines() if ".o_xt_mis_report" in line
        )

    def test_scss_compiles_into_backend_bundle(self):
        css = self._backend_css()
        self.assertIn(".o_xt_mis_report .o_list_renderer", css)
        # Odoo Community no define variables CSS de Bootstrap 5.3: usarlas deja
        # el estilo inválido (sin fondo, sin rojo). Deben ser valores reales.
        self.assertNotIn("var(--bs-", self._xt_rules(css))

    def test_section_bands_override_mis_builder_inline_background(self):
        css = self._backend_css()
        self.assertIn('[style*="background-color"]', css)
        self.assertIn("!important", css)

    def test_sticky_header_and_negative_amounts_styles(self):
        css = self._backend_css()
        self.assertRegex(self._xt_rules(css), r"thead\s*\{[^}]*position: sticky")
        self.assertIn("o_xt_negative", css)
        self.assertRegex(
            self._xt_rules(css),
            r"o_xt_negative\s*\{[^}]*color: #[0-9a-f]{6} !important",
        )

    def test_headers_have_opaque_grey_background(self):
        rules = self._xt_rules(self._backend_css())
        color = r"background-color: #[0-9a-fA-F]{6} !important"
        self.assertRegex(rules, r"thead th\s*\{[^}]*" + color)
        self.assertRegex(rules, r'\[style\*="background-color"\]\s*\{[^}]*' + color)
