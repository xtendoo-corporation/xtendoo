from odoo import Command
from odoo.tests import tagged
from odoo.tests.common import new_test_user

from odoo.addons.xtd_ai.tests.common import AI_GROUPS, XtdAiCase

TOOL = "create_purchase_rfq_from_orderpoints"


@tagged("post_install", "-at_install")
class TestRfqFromOrderpoints(XtdAiCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.buyer = new_test_user(
            cls.env,
            "xtd_ai_rfqo_buyer",
            groups=AI_GROUPS + ",purchase.group_purchase_user",
            company_ids=[Command.set(cls.company.ids)],
        )
        cls.vendor = cls.env["res.partner"].create({"name": "Proveedor Reglas Uno SL"})
        cls.other_vendor = cls.env["res.partner"].create(
            {"name": "Proveedor Reglas Dos SL"}
        )
        cls.warehouse = cls.env["stock.warehouse"].create(
            {"name": "Almacen Reglas", "code": "ARG", "company_id": cls.company.id}
        )
        cls.product = cls._product("Pieza Regla A", "RA-1", cls.vendor)
        cls.product_b = cls._product("Pieza Regla B", "RB-1", cls.vendor)
        cls.product_other = cls._product("Pieza Regla C", "RC-1", cls.other_vendor)
        cls.rule = cls._rule(cls.product, 5.0, 12.0)
        cls.rule_b = cls._rule(cls.product_b, 2.0, 6.0)
        cls.rule_other = cls._rule(cls.product_other, 1.0, 4.0)

    @classmethod
    def _product(cls, name, code, vendor):
        product = cls.env["product.product"].create(
            {
                "name": name,
                "default_code": code,
                "type": "consu",
                "is_storable": True,
                "purchase_ok": True,
            }
        )
        cls.env["product.supplierinfo"].create(
            {
                "partner_id": vendor.id,
                "product_tmpl_id": product.product_tmpl_id.id,
                "price": 3.0,
            }
        )
        return product

    @classmethod
    def _rule(cls, product, minimum, maximum, **extra):
        return cls.env["stock.warehouse.orderpoint"].create(
            {
                "product_id": product.id,
                "warehouse_id": cls.warehouse.id,
                "location_id": cls.warehouse.lot_stock_id.id,
                "product_min_qty": minimum,
                "product_max_qty": maximum,
                "trigger": "auto",
                **extra,
            }
        )

    def run_for_buyer(self):
        if "_run" not in self.__dict__:
            self._run = self.start_run(self.buyer)[0]
        return self._run

    def create_po(self, **extra):
        self.set_confirm(self.buyer, False)
        args = {
            "vendor": "Proveedor Reglas Uno",
            "warehouse": "ARG",
        }
        args.update(extra)
        tool = "create_purchase_rfq" if "lines" in args else TOOL
        return self.call(self.buyer, self.run_for_buyer(), tool, args)[
            "structuredContent"
        ]

    def lines_by_product(self, order):
        return {ln.product_id: ln for ln in order.order_line}

    # ------------------------------------------------------------------
    def test_buyer_without_manufacturing_rights(self):
        if "mrp.production" not in self.env:
            self.skipTest("mrp not installed")
        self.assertFalse(
            self.env["mrp.production"].with_user(self.buyer).has_access("read")
        )
        res = self.create_po()
        self.assertEqual(res["status"], "ok", res)

    def test_quantities_come_from_the_rules(self):
        res = self.create_po()
        self.assertEqual(res["status"], "ok", res)
        order = self.env["purchase.order"].browse(res["data"]["id"])
        self.assertEqual(order.state, "draft")
        self.assertEqual(order.partner_id, self.vendor)
        self.assertEqual(order.picking_type_id, self.warehouse.in_type_id)
        lines = self.lines_by_product(order)
        # no stock: up to the maximum of each rule
        self.assertEqual(set(lines), {self.product, self.product_b})
        self.assertEqual(lines[self.product].product_qty, 12.0)
        self.assertEqual(lines[self.product_b].product_qty, 6.0)
        self.assertEqual(lines[self.product].orderpoint_id, self.rule)
        self.assertTrue(res["data"]["from_orderpoints"])

    def test_only_products_below_minimum(self):
        self.env["stock.quant"]._update_available_quantity(
            self.product, self.warehouse.lot_stock_id, 50
        )
        res = self.create_po()
        order = self.env["purchase.order"].browse(res["data"]["id"])
        self.assertEqual(set(self.lines_by_product(order)), {self.product_b})

    def test_quantity_up_to_maximum_with_some_stock(self):
        self.env["stock.quant"]._update_available_quantity(
            self.product, self.warehouse.lot_stock_id, 3
        )
        res = self.create_po()
        order = self.env["purchase.order"].browse(res["data"]["id"])
        self.assertEqual(self.lines_by_product(order)[self.product].product_qty, 9.0)

    def test_what_is_already_ordered_is_not_ordered_again(self):
        first = self.create_po()
        self.assertEqual(first["status"], "ok", first)
        second = self.create_po()
        self.assertEqual(second["error"]["code"], "validation", second)

    def test_nothing_to_order(self):
        quant = self.env["stock.quant"]
        for product in (self.product, self.product_b):
            quant._update_available_quantity(
                product, self.warehouse.lot_stock_id, 100
            )
        res = self.create_po()
        self.assertEqual(res["error"]["code"], "validation", res)
        self.assertFalse(
            self.env["purchase.order"].search([("partner_id", "=", self.vendor.id)])
        )

    def test_other_vendor_gets_only_its_products(self):
        res = self.create_po(vendor="Proveedor Reglas Dos")
        order = self.env["purchase.order"].browse(res["data"]["id"])
        self.assertEqual(set(self.lines_by_product(order)), {self.product_other})
        self.assertEqual(order.order_line.product_qty, 4.0)

    def test_manual_rules_are_ignored(self):
        self.rule.trigger = "manual"
        res = self.create_po()
        order = self.env["purchase.order"].browse(res["data"]["id"])
        self.assertEqual(set(self.lines_by_product(order)), {self.product_b})

    def test_rules_out_of_dates_are_ignored(self):
        if "date_start" not in self.env["stock.warehouse.orderpoint"]._fields:
            self.skipTest("xtendoo_stock_orderpoint_period not installed")
        self.rule.write({"date_start": "2020-01-01", "date_end": "2020-01-31"})
        res = self.create_po()
        order = self.env["purchase.order"].browse(res["data"]["id"])
        self.assertEqual(set(self.lines_by_product(order)), {self.product_b})

    def test_arguments_are_validated(self):
        # the rules tool takes no lines and needs the warehouse
        for args in (
            {"vendor": "Proveedor Reglas Uno", "warehouse": "ARG", "lines": []},
            {"vendor": "Proveedor Reglas Uno"},
            {"vendor": "Proveedor Reglas Uno", "warehouse": "ARG", "from_orderpoints": True},
        ):
            self.set_confirm(self.buyer, False)
            res = self.call(self.buyer, self.run_for_buyer(), TOOL, args)[
                "structuredContent"
            ]
            self.assertEqual(res["error"]["code"], "validation", args)
        # the lines tool no longer has the flag and needs the lines
        for args in (
            {"vendor": "Proveedor Reglas Uno", "from_orderpoints": True},
            {"vendor": "Proveedor Reglas Uno"},
        ):
            res = self.call(
                self.buyer, self.run_for_buyer(), "create_purchase_rfq", args
            )["structuredContent"]
            self.assertEqual(res["error"]["code"], "validation", args)

    def test_schemas_are_easy_for_a_strict_model(self):
        """The reason of the split: no optional flag decides the behaviour."""
        toolbox = self.env["xtd.ai.toolbox"]
        tools = toolbox._xtd_ai_tools()
        rules = toolbox._xtd_ai_schema(tools[TOOL])
        self.assertEqual(rules["required"], ["vendor", "warehouse"])
        self.assertNotIn("lines", rules["properties"])
        lines = toolbox._xtd_ai_schema(tools["create_purchase_rfq"])
        self.assertNotIn("from_orderpoints", lines["properties"])
        self.assertIn("lines", lines["required"])
        self.assertEqual(tools[TOOL]["kind"], "draft")

    def test_explicit_lines_still_work(self):
        res = self.create_po(lines=[{"product": "RA-1", "quantity": 7}])
        self.assertEqual(res["status"], "ok", res)
        order = self.env["purchase.order"].browse(res["data"]["id"])
        self.assertEqual(order.order_line.product_qty, 7.0)
        self.assertEqual(order.picking_type_id, self.warehouse.in_type_id)

    def test_confirmation_card_shows_the_calculated_lines(self):
        self.set_confirm(self.buyer, True)
        res = self.call(
            self.buyer,
            self.run_for_buyer(),
            TOOL,
            {"vendor": "Proveedor Reglas Uno", "warehouse": "ARG"},
        )["structuredContent"]
        self.assertEqual(res["status"], "pending_confirmation", res)
        self.assertIn("2 líneas", res["summary"])
        action = self.env["xtd.ai.pending_action"].browse(res["pending_action_id"])
        quantities = sorted(line["quantity"] for line in action.preview["lines"])
        self.assertEqual(quantities, [6.0, 12.0])
        self.assertFalse(
            self.env["purchase.order"].search([("partner_id", "=", self.vendor.id)])
        )
