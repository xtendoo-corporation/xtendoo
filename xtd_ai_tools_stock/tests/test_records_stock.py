from odoo.tests import tagged
from odoo.tests.common import new_test_user

from odoo.addons.xtd_ai.tests.common import AI_GROUPS
from odoo.addons.xtd_ai.tests.common_records import XtdAiRecordsCase


@tagged("post_install", "-at_install")
class TestRecordsStock(XtdAiRecordsCase):
    """Write whitelist: pickings (plan data) and replenishment rules."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.keeper = new_test_user(
            env, "xtd_wr_keeper", groups=AI_GROUPS + ",stock.group_stock_manager"
        )
        cls.nobody = new_test_user(env, "xtd_wr_nobody", groups=AI_GROUPS)
        cls.partner = env["res.partner"].create({"name": "Cliente Albarán SL"})
        cls.product = env["product.product"].create(
            {"name": "Pieza Regla", "type": "consu", "is_storable": True}
        )
        cls.product2 = env["product.product"].create(
            {"name": "Pieza Regla Dos", "type": "consu", "is_storable": True}
        )
        cls.service = env["product.product"].create(
            {"name": "Servicio Regla", "type": "service"}
        )
        cls.warehouse = env["stock.warehouse"].search(
            [("company_id", "=", cls.company.id)], limit=1
        )

    def setUp(self):
        super().setUp()
        self.set_confirm(self.keeper, False)
        self.set_profile("balanced")
        wh = self.warehouse
        self.picking = self.env["stock.picking"].create(
            {
                "picking_type_id": wh.out_type_id.id,
                "partner_id": self.partner.id,
                "location_id": wh.lot_stock_id.id,
                "location_dest_id": self.env.ref("stock.stock_location_customers").id,
                "origin": "S0001",
            }
        )

    def orderpoint(self, product=None, **vals):
        return self.env["stock.warehouse.orderpoint"].create(
            {
                "product_id": (product or self.product).id,
                "warehouse_id": self.warehouse.id,
                "location_id": self.warehouse.lot_stock_id.id,
                "product_min_qty": 1,
                "product_max_qty": 5,
                **vals,
            }
        )

    # -- stock.picking -----------------------------------------------------
    def test_picking_plan_fields_are_n1_with_undo(self):
        res = self.update_rec(
            self.keeper,
            "stock.picking",
            self.picking,
            [
                ("origin", "Pedido web 77"),
                ("note", "Entregar por la tarde"),
                ("scheduled_date", "2030-03-04 09:30"),
            ],
        )
        self.assertEqual(res["status"], "ok", res)
        self.assertEqual(self.picking.origin, "Pedido web 77")
        self.assertIn("Entregar", self.picking.note)
        self.assertEqual(self.picking.scheduled_date.minute, 30)
        self.assertIn("undo_edit", res["records"][0])
        undo = self.env["xtd.ai.undo"].with_user(self.keeper)
        reason = undo._xtd_ai_undo_edit_reason(
            "stock.picking", self.picking.id, res["records"][0]["undo_edit"]
        )
        self.assertFalse(reason)

    def test_picking_forbidden_fields(self):
        for field, value in (
            ("partner_id", self.partner.id),
            ("location_id", self.warehouse.lot_stock_id.id),
            ("location_dest_id", self.warehouse.lot_stock_id.id),
            ("picking_type_id", self.warehouse.in_type_id.id),
            ("move_ids", "1"),
            ("state", "done"),
            ("company_id", self.company2.id),
            ("unknown_field", "x"),
        ):
            res = self.update_rec(
                self.keeper, "stock.picking", self.picking, [(field, value)]
            )
            self.assert_error(res, "forbidden")
        self.assertEqual(self.picking.partner_id, self.partner)

    def test_picking_cannot_be_created_or_edited_when_done_or_cancelled(self):
        res = self.create_rec(self.keeper, "stock.picking", [("origin", "X")])
        self.assert_error(res)
        for state in ("done", "cancel"):
            self.picking.state = state
            res = self.update_rec(
                self.keeper, "stock.picking", self.picking, [("note", "x")]
            )
            self.assert_error(res)
        self.assertFalse(self.picking.note)

    def test_picking_without_permission(self):
        res = self.update_rec(
            self.nobody, "stock.picking", self.picking, [("note", "x")]
        )
        self.assert_error(res)
        self.assertFalse(self.picking.note)

    def test_picking_validate_is_not_a_field_write(self):
        res = self.update_rec(
            self.keeper, "stock.picking", self.picking, [("state", "assigned")]
        )
        self.assert_error(res, "forbidden")

    def test_picking_long_text_rejected(self):
        res = self.update_rec(
            self.keeper, "stock.picking", self.picking, [("origin", "x" * 300)]
        )
        self.assert_error(res, "validation")

    # -- stock.warehouse.orderpoint -----------------------------------------
    def test_orderpoint_create_is_a_card_and_manual_by_default(self):
        res = self.create_rec(
            self.keeper,
            "stock.warehouse.orderpoint",
            [
                ("product_id", "Pieza Regla"),
                ("product_min_qty", 2),
                ("product_max_qty", 10),
            ],
        )
        self.assertEqual(res["status"], "pending_confirmation", res)
        self.confirm(self.keeper, res)
        rule = self.env["stock.warehouse.orderpoint"].search(
            [("product_id", "=", self.product.id)]
        )
        self.assertEqual(len(rule), 1)
        self.assertEqual((rule.product_min_qty, rule.product_max_qty), (2, 10))
        self.assertEqual(rule.trigger, "manual")
        self.assertEqual(rule.warehouse_id, self.warehouse)

    def test_orderpoint_prudent_is_still_a_card(self):
        self.set_profile("prudent")
        res = self.create_rec(
            self.keeper,
            "stock.warehouse.orderpoint",
            [
                ("product_id", "Pieza Regla"),
                ("product_min_qty", 1),
                ("product_max_qty", 3),
            ],
        )
        self.assertEqual(res["status"], "pending_confirmation", res)

    def test_orderpoint_edit_levels(self):
        rule = self.orderpoint()
        route = self.env["stock.route"].search(
            [("product_selectable", "=", True)], limit=1
        )
        if route:
            res = self.update_rec(
                self.keeper,
                "stock.warehouse.orderpoint",
                rule,
                [("route_id", route.name)],
            )
            self.assertEqual(res["status"], "ok", res)
            self.assertEqual(rule.route_id, route)
        for field, value in (
            ("product_min_qty", 2),
            ("product_max_qty", 9),
            ("trigger", "auto"),
        ):
            res = self.update_rec(
                self.keeper, "stock.warehouse.orderpoint", rule, [(field, value)]
            )
            self.assertEqual(res["status"], "pending_confirmation", (field, res))
        self.assertEqual(rule.product_min_qty, 1)
        fields = self.env["xtd.ai.record.registry"]._xtd_ai_specs()[
            "stock.warehouse.orderpoint"
        ]["fields"]
        self.assertEqual(fields["replenishment_uom_id"]["risk"], "money")
        self.confirm(
            self.keeper,
            self.update_rec(
                self.keeper,
                "stock.warehouse.orderpoint",
                rule,
                [("product_min_qty", 2)],
            ),
        )
        self.assertEqual(rule.product_min_qty, 2)

    def test_orderpoint_forbidden_fields_on_update(self):
        rule = self.orderpoint()
        for field, value in (
            ("warehouse_id", self.warehouse.id),
            ("product_id", self.product2.id),
            ("location_id", self.warehouse.lot_stock_id.id),
            ("company_id", self.company2.id),
            ("active", "no"),
        ):
            res = self.update_rec(
                self.keeper, "stock.warehouse.orderpoint", rule, [(field, value)]
            )
            self.assert_error(res, "forbidden")

    def test_orderpoint_validations(self):
        rule = self.orderpoint()
        res = self.update_rec(
            self.keeper, "stock.warehouse.orderpoint", rule, [("product_min_qty", 50)]
        )
        self.assert_error(res, "validation")
        res = self.update_rec(
            self.keeper, "stock.warehouse.orderpoint", rule, [("product_max_qty", -1)]
        )
        self.assert_error(res, "validation")
        # duplicate rule for the same product and warehouse
        res = self.create_rec(
            self.keeper,
            "stock.warehouse.orderpoint",
            [
                ("product_id", "Pieza Regla"),
                ("product_min_qty", 1),
                ("product_max_qty", 3),
            ],
        )
        self.assert_error(res, "validation")
        # a service is not storable
        res = self.create_rec(
            self.keeper,
            "stock.warehouse.orderpoint",
            [
                ("product_id", "Servicio Regla"),
                ("product_min_qty", 1),
                ("product_max_qty", 3),
            ],
        )
        self.assert_error(res)
        # min greater than max on create
        res = self.create_rec(
            self.keeper,
            "stock.warehouse.orderpoint",
            [
                ("product_id", "Pieza Regla Dos"),
                ("product_min_qty", 9),
                ("product_max_qty", 3),
            ],
        )
        self.assert_error(res, "validation")

    def test_orderpoint_other_company_warehouse_refused(self):
        other = self.env["stock.warehouse"].search(
            [("company_id", "=", self.company2.id)], limit=1
        )
        if not other:
            self.skipTest("no warehouse in the second company")
        res = self.create_rec(
            self.keeper,
            "stock.warehouse.orderpoint",
            [
                ("product_id", "Pieza Regla Dos"),
                ("warehouse_id", other.name),
                ("product_min_qty", 1),
                ("product_max_qty", 3),
            ],
        )
        self.assert_error(res)

    def test_orderpoint_without_permission(self):
        res = self.create_rec(
            self.nobody,
            "stock.warehouse.orderpoint",
            [
                ("product_id", "Pieza Regla"),
                ("product_min_qty", 1),
                ("product_max_qty", 3),
            ],
        )
        self.assert_error(res)
        rule = self.orderpoint()
        res = self.update_rec(
            self.nobody, "stock.warehouse.orderpoint", rule, [("route_id", "x")]
        )
        self.assert_error(res)

    def test_orderpoint_undo_create(self):
        res = self.create_rec(
            self.keeper,
            "stock.warehouse.orderpoint",
            [
                ("product_id", "Pieza Regla"),
                ("product_min_qty", 1),
                ("product_max_qty", 3),
            ],
        )
        self.confirm(self.keeper, res)
        rule = self.env["stock.warehouse.orderpoint"].search(
            [("product_id", "=", self.product.id)]
        )
        undo = self.env["xtd.ai.undo"].with_user(self.keeper)
        self.assertEqual(
            undo._xtd_ai_undo_state("stock.warehouse.orderpoint", rule.id), "available"
        )
        out = undo._xtd_ai_undo("stock.warehouse.orderpoint", rule.id)
        self.assertTrue(out["undone"], out)
        self.assertFalse(rule.exists())

    def test_picking_of_another_company_is_out_of_reach(self):
        wh2 = self.env["stock.warehouse"].search(
            [("company_id", "=", self.company2.id)], limit=1
        )
        if not wh2:
            self.skipTest("no warehouse in the second company")
        other = self.env["stock.picking"].create(
            {
                "picking_type_id": wh2.out_type_id.id,
                "location_id": wh2.lot_stock_id.id,
                "location_dest_id": self.env.ref("stock.stock_location_customers").id,
            }
        )
        res = self.update_rec(self.keeper, "stock.picking", other, [("note", "x")])
        self.assert_error(res)
        self.assertFalse(other.note)
