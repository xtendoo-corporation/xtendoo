from odoo.tests import tagged
from odoo.tests.common import new_test_user

from odoo.addons.xtd_ai.tests.common import AI_GROUPS
from odoo.addons.xtd_ai.tests.common_records import XtdAiRecordsCase


@tagged("post_install", "-at_install")
class TestRecordsMrp(XtdAiRecordsCase):
    """Write whitelist: draft manufacturing orders; confirming is the user's."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.maker = new_test_user(
            env, "xtd_mo_maker", groups=AI_GROUPS + ",mrp.group_mrp_user"
        )
        cls.nobody = new_test_user(env, "xtd_mo_nobody", groups=AI_GROUPS)
        cls.product = env["product.product"].create(
            {"name": "Mesa Agente", "type": "consu"}
        )
        cls.other = env["product.product"].create(
            {"name": "Silla Agente", "type": "consu"}
        )
        cls.other_bom = env["mrp.bom"].create(
            {"product_tmpl_id": cls.other.product_tmpl_id.id, "product_qty": 1}
        )

    def setUp(self):
        super().setUp()
        self.set_confirm(self.maker, False)
        self.set_profile("balanced")

    def orders(self):
        return self.env["mrp.production"].search(
            [("product_id", "=", self.product.id)]
        )

    def new_order(self, *extra, qty=3, user=None):
        return self.create_rec(
            user or self.maker,
            "mrp.production",
            [("product_id", self.product.id), ("product_qty", qty), *extra],
        )

    def test_create_leaves_a_draft(self):
        res = self.new_order()
        if res["status"] == "pending_confirmation":
            self.confirm(self.maker, res)
        self.assertEqual(self.orders().state, "draft")
        self.assertEqual(self.orders().product_qty, 3)

    def test_refusals(self):
        self.assert_error(self.new_order(qty=0), "validation")
        self.assert_error(
            self.new_order(("bom_id", self.other_bom.id)), "validation"
        )
        self.assert_error(self.new_order(("state", "confirmed")), "forbidden")
        self.assertFalse(self.orders())

    def test_user_without_rights(self):
        res = self.new_order(user=self.nobody)
        self.assertEqual(res["status"], "error", res)

    def test_confirm_is_a_handoff_in_every_profile(self):
        order = self.env["mrp.production"].create(
            {"product_id": self.product.id, "product_qty": 1}
        )
        for profile in ("prudent", "balanced", "agile"):
            self.set_profile(profile)
            res = self.tool_call(
                self.maker, "confirm_manufacturing_order", {"order": order.id}
            )
            self.assertEqual(res["status"], "handoff", res)
        self.assertEqual(order.state, "draft")

    def test_confirmed_order_is_not_editable(self):
        order = self.env["mrp.production"].create(
            {"product_id": self.product.id, "product_qty": 1}
        )
        order.action_confirm()
        res = self.update_rec(
            self.maker, "mrp.production", order, [("product_qty", 9)]
        )
        self.assertEqual(res["status"], "error", res)
        self.assertEqual(order.product_qty, 1)
