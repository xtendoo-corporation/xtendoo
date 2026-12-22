from odoo.tests import tagged
from odoo.tests.common import new_test_user

from odoo.addons.xtd_ai.tests.common import AI_GROUPS
from odoo.addons.xtd_ai.tests.common_records import XtdAiRecordsCase

MODEL = "product.supplierinfo"


@tagged("post_install", "-at_install")
class TestRecordsSupplierinfo(XtdAiRecordsCase):
    """Write whitelist: vendor prices (product.supplierinfo)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.buyer = new_test_user(
            env, "xtd_wr_buyer", groups=AI_GROUPS + ",purchase.group_purchase_manager"
        )
        cls.nobody = new_test_user(env, "xtd_wr_nobuy", groups=AI_GROUPS)
        cls.vendor = env["res.partner"].create({"name": "Proveedor Precio SL"})
        cls.vendor2 = env["res.partner"].create({"name": "Proveedor Precio Dos SL"})
        cls.template = env["product.template"].create({"name": "Cable Precio XT"})
        cls.eur = env.ref("base.EUR")

    def setUp(self):
        super().setUp()
        self.set_confirm(self.buyer, False)
        self.set_profile("balanced")

    def info(self, **vals):
        return self.env[MODEL].create(
            {
                "partner_id": self.vendor.id,
                "product_tmpl_id": self.template.id,
                "min_qty": 1,
                "price": 2.0,
                **vals,
            }
        )

    def test_create_without_money_is_n1_and_undoable(self):
        res = self.create_rec(
            self.buyer,
            MODEL,
            [
                ("partner_id", "Proveedor Precio SL"),
                ("product_tmpl_id", "Cable Precio XT"),
                ("delay", 4),
                ("product_code", "CBL-9"),
            ],
        )
        self.assertEqual(res["status"], "ok", res)
        info = self.env[MODEL].browse(res["data"]["id"])
        self.assertEqual(
            (info.partner_id, info.product_tmpl_id), (self.vendor, self.template)
        )
        self.assertEqual((info.delay, info.product_code), (4, "CBL-9"))
        undo = self.env["xtd.ai.undo"].with_user(self.buyer)
        self.assertEqual(undo._xtd_ai_undo_state(MODEL, info.id), "available")
        self.assertTrue(undo._xtd_ai_undo(MODEL, info.id)["undone"])
        self.assertFalse(info.exists())

    def test_create_with_price_is_a_card_even_in_agile(self):
        self.set_profile("agile")
        res = self.create_rec(
            self.buyer,
            MODEL,
            [
                ("partner_id", "Proveedor Precio SL"),
                ("product_tmpl_id", "Cable Precio XT"),
                ("price", "3,5"),
                ("min_qty", 10),
            ],
        )
        self.assertEqual(res["status"], "pending_confirmation", res)
        self.assertFalse(self.env[MODEL].search([("price", "=", 3.5)]))
        self.confirm(self.buyer, res)
        info = self.env[MODEL].search(
            [("partner_id", "=", self.vendor.id), ("min_qty", "=", 10)]
        )
        self.assertEqual(info.price, 3.5)

    def test_create_prudent_is_a_card(self):
        self.set_profile("prudent")
        res = self.create_rec(
            self.buyer,
            MODEL,
            [
                ("partner_id", "Proveedor Precio SL"),
                ("product_tmpl_id", "Cable Precio XT"),
            ],
        )
        self.assertEqual(res["status"], "pending_confirmation", res)

    def test_create_requires_product_and_rejects_duplicates(self):
        res = self.create_rec(
            self.buyer, MODEL, [("partner_id", "Proveedor Precio SL")]
        )
        self.assert_error(res, "validation")
        existing = self.info()
        res = self.create_rec(
            self.buyer,
            MODEL,
            [
                ("partner_id", "Proveedor Precio SL"),
                ("product_tmpl_id", "Cable Precio XT"),
                ("min_qty", 1),
            ],
        )
        self.assert_error(res, "validation")
        self.assertIn(str(existing.id), res["error"]["message"])
        # another vendor or another minimum is not a duplicate
        res = self.create_rec(
            self.buyer,
            MODEL,
            [
                ("partner_id", "Proveedor Precio Dos SL"),
                ("product_tmpl_id", "Cable Precio XT"),
                ("min_qty", 1),
            ],
        )
        self.assertIn(res["status"], ("ok", "pending_confirmation"), res)

    def test_update_levels(self):
        info = self.info()
        res = self.update_rec(
            self.buyer,
            MODEL,
            info,
            [("delay", 7), ("min_qty", 5), ("product_code", "X1")],
        )
        self.assertEqual(res["status"], "ok", res)
        self.assertEqual((info.delay, info.min_qty, info.product_code), (7, 5, "X1"))
        self.assertIn("undo_edit", res["records"][0])
        for field, value in (
            ("price", "1.9"),
            ("discount", 5),
            ("currency_id", self.company.currency_id.name),
        ):
            res = self.update_rec(self.buyer, MODEL, info, [(field, value)])
            self.assertEqual(res["status"], "pending_confirmation", (field, res))
        self.assertEqual(info.price, 2.0)
        self.confirm(
            self.buyer, self.update_rec(self.buyer, MODEL, info, [("price", "1.9")])
        )
        self.assertEqual(info.price, 1.9)

    def test_update_forbidden_and_invalid(self):
        info = self.info()
        for field, value in (
            ("partner_id", "Proveedor Precio Dos SL"),
            ("product_tmpl_id", "Cable Precio XT"),
            ("company_id", self.company2.id),
            ("date_end", "2030-01-01"),
        ):
            res = self.update_rec(self.buyer, MODEL, info, [(field, value)])
            self.assert_error(res, "forbidden")
        for field, value in (("discount", 120), ("price", -1), ("delay", "abc")):
            res = self.update_rec(self.buyer, MODEL, info, [(field, value)])
            self.assert_error(res, "validation")
        self.assertEqual(info.partner_id, self.vendor)

    def test_without_permission(self):
        info = self.info()
        res = self.update_rec(self.nobody, MODEL, info, [("delay", 3)])
        self.assert_error(res)
        res = self.create_rec(
            self.nobody,
            MODEL,
            [
                ("partner_id", "Proveedor Precio SL"),
                ("product_tmpl_id", "Cable Precio XT"),
            ],
        )
        self.assert_error(res)
        self.assertNotEqual(info.delay, 3)

    def test_other_company_record_is_out_of_reach(self):
        info = self.info(company_id=self.company2.id)
        res = self.update_rec(self.buyer, MODEL, info, [("delay", 3)])
        self.assert_error(res)
        self.assertNotEqual(info.delay, 3)
