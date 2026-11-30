from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestEmployeePin(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.employee = cls.env["hr.employee"].create({"name": "Operario PDA", "pin": "4321"})
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.env.company.id)], limit=1
        )
        cls.product = cls.env["product.product"].create(
            {"name": "Prod PIN", "is_storable": True, "barcode": "PINPROD01"}
        )

    def _receipt(self):
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": self.warehouse.in_type_id.id,
                "location_id": self.env.ref("stock.stock_location_suppliers").id,
                "location_dest_id": self.warehouse.lot_stock_id.id,
            }
        )
        self.env["stock.move"].create(
            {
                "picking_id": picking.id,
                "product_id": self.product.id,
                "product_uom_qty": 2,
                "location_id": picking.location_id.id,
                "location_dest_id": picking.location_dest_id.id,
            }
        )
        picking.action_confirm()
        picking.move_ids.quantity = 2
        picking.move_ids.picked = True
        return picking

    def test_correct_pin_identifies_the_employee(self):
        result = self.env["hr.employee"].xt_barcode_check_pin(" 4321 ")
        self.assertEqual(result, {"id": self.employee.id, "name": "Operario PDA"})

    def test_wrong_or_empty_pin_is_rejected(self):
        for pin in ("0000", "", None, "   "):
            with self.assertRaises(UserError):
                self.env["hr.employee"].xt_barcode_check_pin(pin)

    def test_validation_records_the_identified_employee(self):
        picking = self._receipt()
        picking.with_context(xt_barcode_employee_id=self.employee.id).button_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual(picking.xt_barcode_employee_id, self.employee)

    def test_validation_without_pin_context_leaves_it_empty(self):
        picking = self._receipt()
        picking.button_validate()
        self.assertFalse(picking.xt_barcode_employee_id)

    def test_report_action_prints_the_delivery_slip(self):
        picking = self._receipt()
        action = picking.xt_barcode_report_action()
        self.assertEqual(action["type"], "ir.actions.report")
        self.assertTrue(action["report_name"])
