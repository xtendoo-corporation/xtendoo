from odoo.tests import tagged

from .common_records import XtdAiRecordsCase
from .tag_mixin import TagChecks


@tagged("post_install", "-at_install")
class TestRecordsPartnerCategory(TagChecks, XtdAiRecordsCase):
    """Write whitelist: contact labels (res.partner.category)."""

    tag_model = "res.partner.category"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tag_user = cls.user  # base.group_partner_manager
        cls.tag_user_denied = cls.user2  # no partner manager
        cls.partner = cls.env["res.partner"].create({"name": "Contacto Etiquetado"})

    def setUp(self):
        super().setUp()
        self.set_confirm(self.tag_user, False)
        self.set_profile("balanced")

    def tag_used(self, tag):
        self.partner.category_id = tag
