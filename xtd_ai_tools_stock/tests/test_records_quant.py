from odoo.tests import tagged
from odoo.tests.common import new_test_user

from odoo.addons.xtd_ai.tests.common import AI_GROUPS
from odoo.addons.xtd_ai.tests.common_records import XtdAiRecordsCase


@tagged("post_install", "-at_install")
class TestRecordsQuant(XtdAiRecordsCase):
    """Write whitelist: counted quantity of a quant; applying is the user's."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.keeper = new_test_user(
            env, "xtd_qt_keeper", groups=AI_GROUPS + ",stock.group_stock_user"
        )
        cls.nobody = new_test_user(env, "xtd_qt_nobody", groups=AI_GROUPS)
        cls.product = env["product.product"].create(
            {"name": "Pieza Contada", "type": "consu", "is_storable": True}
        )
        cls.location = (
            env["stock.warehouse"]
            .search([("company_id", "=", cls.company.id)], limit=1)
            .lot_stock_id
        )
        env["stock.quant"]._update_available_quantity(cls.product, cls.location, 10)
        cls.quant = env["stock.quant"].search(
            [
                ("product_id", "=", cls.product.id),
                ("location_id", "=", cls.location.id),
            ]
        )

    def setUp(self):
        super().setUp()
        self.set_confirm(self.keeper, False)
        self.set_profile("agile")

    def count(self, qty, user=None):
        return self.update_rec(
            user or self.keeper,
            "stock.quant",
            self.quant,
            [("inventory_quantity", qty)],
        )

    def test_count_is_always_a_card_and_moves_nothing(self):
        res = self.count(7)
        preview = self.preview(res)
        self.assertIn("-3", str(preview["lines"]))
        self.assertFalse(self.quant.inventory_quantity_set)
        self.confirm(self.keeper, res)
        self.assertEqual(self.quant.inventory_quantity, 7)
        self.assertTrue(self.quant.inventory_quantity_set)
        self.assertEqual(self.quant.quantity, 10)

    def test_only_the_counted_quantity(self):
        for field in ("quantity", "inventory_quantity_auto_apply", "location_id"):
            res = self.update_rec(
                self.keeper, "stock.quant", self.quant, [(field, "1")]
            )
            self.assert_error(res, "forbidden")
        self.assertEqual(self.quant.quantity, 10)

    def test_count_edit_is_not_undoable(self):
        undo = self.env["xtd.ai.undo"].with_user(self.keeper)
        reason = undo._xtd_ai_undo_edit_reason(
            "stock.quant",
            self.quant.id,
            {
                "before": {"inventory_quantity": 0.0},
                "after": {"inventory_quantity": 0.0},
            },
        )
        self.assertTrue(reason)

    def test_user_without_rights(self):
        res = self.count(1, self.nobody)
        self.assertEqual(res["status"], "error", res)

    def test_apply_is_a_handoff_in_every_profile(self):
        res = self.tool_call(
            self.keeper, "apply_inventory_count", {"quant": self.quant.id}
        )
        self.assert_error(res, "validation")
        self.confirm(self.keeper, self.count(4))
        for profile in ("prudent", "balanced", "agile"):
            self.set_profile(profile)
            res = self.tool_call(
                self.keeper, "apply_inventory_count", {"quant": self.quant.id}
            )
            self.assertEqual(res["status"], "handoff", res)
        self.assertEqual(self.quant.quantity, 10)
