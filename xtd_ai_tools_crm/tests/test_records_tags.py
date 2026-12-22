from odoo.tests import tagged
from odoo.tests.common import new_test_user

from odoo.addons.xtd_ai.tests.common import AI_GROUPS
from odoo.addons.xtd_ai.tests.common_records import XtdAiRecordsCase
from odoo.addons.xtd_ai.tests.tag_mixin import TagChecks


@tagged("post_install", "-at_install")
class TestRecordsCrmTags(TagChecks, XtdAiRecordsCase):
    """Write whitelist: opportunity labels (crm.tag)."""

    tag_model = "crm.tag"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tag_user = new_test_user(
            cls.env,
            "xtd_wr_crm_tag",
            groups=AI_GROUPS + ",sales_team.group_sale_manager",
        )
        cls.tag_user_denied = new_test_user(
            cls.env, "xtd_wr_crm_none", groups=AI_GROUPS
        )

    def setUp(self):
        super().setUp()
        self.set_confirm(self.tag_user, False)
        self.set_profile("balanced")

    def tag_used(self, tag):
        self.env["crm.lead"].create(
            {
                "name": "Opp etiquetada",
                "type": "opportunity",
                "tag_ids": [(6, 0, tag.ids)],
            }
        )
