from odoo import Command
from odoo.tests import tagged
from odoo.tests.common import new_test_user

from odoo.addons.xtd_ai.tests.common import AI_GROUPS, XtdAiCase


@tagged("post_install", "-at_install")
class TestFillPurchaseOrder(XtdAiCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.buyer = new_test_user(
            cls.env,
            "xtd_ai_fill_buyer",
            groups=AI_GROUPS
            + ",purchase.group_purchase_user,base.group_partner_manager",
        )
        cls.vendor = cls.env["res.partner"].create(
            {"name": "Proveedor Fill SL", "vat": "ESB11111111", "supplier_rank": 1}
        )
        cls.provisional = cls.env["res.partner"].create({"name": "Provisional Fill"})
        cls.product = cls.env["product.product"].create(
            {"name": "Caja Fill", "default_code": "CF-1", "type": "consu"}
        )

    # ------------------------------------------------------------------
    def draft_order(self, partner=None, lines=()):
        return self.env["purchase.order"].create(
            {
                "partner_id": (partner or self.provisional).id,
                "order_line": [Command.create(line) for line in lines],
            }
        )

    def fill_args(self, order, **extra):
        return {
            "order_id": order.id,
            "partner_id": self.vendor.id,
            "vendor_reference": "PRO-77",
            "date_planned": "2030-02-01",
            "lines": [
                {
                    "product_id": self.product.id,
                    "quantity": 10,
                    "price_unit": 2.5,
                    "discount": 10,
                },
                {
                    "description": "Cinta especial 50 mm",
                    "quantity": 5,
                    "price_unit": 1.2,
                },
            ],
        } | extra

    def fill(self, user, order, **extra):
        runs = self.__dict__.setdefault("_runs", {})
        if user.id not in runs:
            runs[user.id] = self.start_run(user)[0]
        return self.call(
            user, runs[user.id], "fill_purchase_order", self.fill_args(order, **extra)
        )["structuredContent"]

    def confirm(self, user, structured):
        result = (
            self.env(su=True)["xtd.ai.pending_action"]
            .browse(structured["pending_action_id"])
            .with_user(user)
            .action_confirm()
        )
        self.assertEqual(result["state"], "confirmed", result)
        return result

    # ------------------------------------------------------------------
    def test_fill_empty_order_replaces_provisional_vendor(self):
        # confirmation of writes is off, yet filling always asks (N2)
        self.set_confirm(self.buyer, False)
        order = self.draft_order()
        structured = self.fill(self.buyer, order)
        self.assertEqual(structured["status"], "pending_confirmation", structured)
        self.assertIn(self.vendor.name, structured["summary"])
        self.assertIn("PRO-77", structured["summary"])
        self.assertIn("Provisional Fill", structured["summary"])
        # nothing written until the user confirms
        self.assertFalse(order.order_line)
        self.assertEqual(order.partner_id, self.provisional)

        self.confirm(self.buyer, structured)
        order.invalidate_recordset()
        self.assertEqual(order.state, "draft")
        self.assertEqual(order.partner_id, self.vendor)
        self.assertEqual(order.partner_ref, "PRO-77")
        product_line = order.order_line.filtered(lambda line: not line.display_type)
        note = order.order_line - product_line
        self.assertEqual(product_line.product_id, self.product)
        self.assertEqual(product_line.product_qty, 10)
        self.assertEqual(product_line.price_unit, 2.5)
        self.assertEqual(product_line.discount, 10)
        self.assertEqual(product_line.date_planned.date().isoformat(), "2030-02-01")
        self.assertEqual(note.display_type, "line_note")
        self.assertIn("Cinta especial 50 mm", note.name)
        self.assertAlmostEqual(order.amount_untaxed, 22.5)

    def test_new_vendor_is_created_with_the_order(self):
        self.set_confirm(self.buyer, False)
        order = self.draft_order()
        structured = self.fill(
            self.buyer,
            order,
            partner_id=0,
            new_partner={"name": "Envases Nuevos SL", "vat": "ESB22222222"},
        )
        self.assertEqual(structured["status"], "pending_confirmation", structured)
        self.assertIn("Crea también el proveedor", structured["summary"])
        self.assertFalse(
            self.env["res.partner"].search([("name", "=", "Envases Nuevos SL")])
        )
        self.confirm(self.buyer, structured)
        order.invalidate_recordset()
        self.assertEqual(order.partner_id.name, "Envases Nuevos SL")
        self.assertEqual(order.partner_id.supplier_rank, 1)

    def test_new_vendor_duplicate_is_refused(self):
        self.set_confirm(self.buyer, False)
        order = self.draft_order()
        structured = self.fill(
            self.buyer,
            order,
            partner_id=0,
            new_partner={"name": "Otro", "vat": "ESB11111111"},
        )
        self.assertEqual(structured["status"], "error", structured)
        self.assertIn(str(self.vendor.id), structured["error"]["message"])

    def test_order_with_lines_needs_a_choice_and_keeps_its_vendor(self):
        self.set_confirm(self.buyer, False)
        order = self.draft_order(
            partner=self.vendor,
            lines=[{"product_id": self.product.id, "product_qty": 1, "price_unit": 1}],
        )
        structured = self.fill(self.buyer, order)
        self.assertEqual(structured["status"], "error", structured)
        self.assertIn("on_existing_lines", structured["error"]["message"])

        structured = self.fill(
            self.buyer,
            order,
            partner_id=self.provisional.id,
            on_existing_lines="append",
        )
        self.assertEqual(structured["status"], "error", structured)
        self.assertIn("no cambio de proveedor", structured["error"]["message"])

        structured = self.fill(self.buyer, order, on_existing_lines="replace")
        self.confirm(self.buyer, structured)
        order.invalidate_recordset()
        self.assertEqual(len(order.order_line), 2)
        self.assertNotIn(1.0, order.order_line.mapped("price_unit"))

    def test_only_draft_orders(self):
        self.set_confirm(self.buyer, False)
        order = self.draft_order(
            partner=self.vendor,
            lines=[{"product_id": self.product.id, "product_qty": 1, "price_unit": 1}],
        )
        order.button_confirm()
        structured = self.fill(self.buyer, order, on_existing_lines="append")
        self.assertEqual(structured["status"], "error", structured)
        self.assertEqual(structured["error"]["code"], "forbidden")
