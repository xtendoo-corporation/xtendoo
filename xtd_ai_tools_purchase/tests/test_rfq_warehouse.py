from odoo import Command
from odoo.tests import tagged
from odoo.tests.common import new_test_user

from odoo.addons.xtd_ai.tests.common import AI_GROUPS, XtdAiCase


@tagged("post_install", "-at_install")
class TestRfqWarehouse(XtdAiCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.buyer = new_test_user(
            cls.env,
            "xtd_ai_rfqw_buyer",
            groups=AI_GROUPS + ",purchase.group_purchase_user",
            company_ids=[Command.set((cls.company | cls.company2).ids)],
        )
        cls.vendor = cls.env["res.partner"].create({"name": "Proveedor Almacen SL"})
        cls.product = cls.env["product.product"].create(
            {"name": "Pieza Almacen", "default_code": "PA-1", "type": "consu"}
        )
        cls.wh_a = cls._warehouse("Almacen Uno", "WA1", cls.company)
        cls.wh_b = cls._warehouse("Almacen Dos", "WA2", cls.company)
        cls.wh_c2 = cls._warehouse("Almacen Otra", "WC2", cls.company2)

    @classmethod
    def _warehouse(cls, name, code, company):
        return cls.env["stock.warehouse"].create(
            {"name": name, "code": code, "company_id": company.id}
        )

    def run_for_buyer(self):
        if "_run" not in self.__dict__:
            self._run = self.start_run(self.buyer)[0]
        return self._run

    def create_rfq(self, **extra):
        self.set_confirm(self.buyer, False)
        run = self.run_for_buyer()
        args = {
            "vendor": "Proveedor Almacen",
            "lines": [{"product": "PA-1", "quantity": 2}],
        }
        args.update(extra)
        cids = [self.company.id, self.company2.id]
        return self.call(self.buyer, run, "create_purchase_rfq", args, cids=cids)[
            "structuredContent"
        ]

    def test_receipt_type_of_the_warehouse(self):
        res = self.create_rfq(warehouse="Almacen Dos")
        self.assertEqual(res["status"], "ok", res)
        order = self.env["purchase.order"].browse(res["data"]["id"])
        self.assertEqual(order.picking_type_id, self.wh_b.in_type_id)
        self.assertEqual(order.state, "draft")
        self.assertEqual(res["data"]["warehouse"], "Almacen Dos")

    def test_warehouse_by_code_and_id(self):
        res = self.create_rfq(warehouse="wa1")
        order = self.env["purchase.order"].browse(res["data"]["id"])
        self.assertEqual(order.picking_type_id, self.wh_a.in_type_id)
        res = self.create_rfq(warehouse=str(self.wh_b.id))
        order = self.env["purchase.order"].browse(res["data"]["id"])
        self.assertEqual(order.picking_type_id, self.wh_b.in_type_id)

    def test_warehouse_company_is_used_when_not_given(self):
        res = self.create_rfq(warehouse="WC2")
        self.assertEqual(res["status"], "ok", res)
        order = self.env["purchase.order"].browse(res["data"]["id"])
        self.assertEqual(order.company_id, self.company2)
        self.assertEqual(order.picking_type_id, self.wh_c2.in_type_id)

    def test_warehouse_of_another_company_is_refused(self):
        res = self.create_rfq(warehouse="WC2", company=str(self.company.id))
        # inside company 1 the warehouse of company 2 does not exist
        self.assertEqual(res["error"]["code"], "not_found", res)
        self.assertFalse(
            self.env["purchase.order"].search(
                [("partner_id", "=", self.vendor.id), ("picking_type_id", "=", self.wh_c2.in_type_id.id)]
            )
        )

    def test_unknown_warehouse(self):
        res = self.create_rfq(warehouse="No existe")
        self.assertEqual(res["error"]["code"], "not_found", res)

    def test_without_warehouse_keeps_default_type(self):
        res = self.create_rfq()
        order = self.env["purchase.order"].browse(res["data"]["id"])
        self.assertTrue(order.picking_type_id)

    def test_pending_summary_mentions_where_it_is_delivered(self):
        self.set_confirm(self.buyer, True)
        run = self.run_for_buyer()
        res = self.call(
            self.buyer,
            run,
            "create_purchase_rfq",
            {
                "vendor": "Proveedor Almacen",
                "lines": [{"product": "PA-1", "quantity": 1}],
                "warehouse": "Almacen Uno",
            },
            cids=[self.company.id, self.company2.id],
        )["structuredContent"]
        self.assertEqual(res["status"], "pending_confirmation", res)
        self.assertIn("Almacen Uno", res["summary"])
