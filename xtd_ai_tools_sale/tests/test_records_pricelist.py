from odoo import Command
from odoo.tests import tagged
from odoo.tests.common import new_test_user

from odoo.addons.xtd_ai.tests.common import AI_GROUPS
from odoo.addons.xtd_ai.tests.common_records import XtdAiRecordsCase


@tagged("post_install", "-at_install")
class TestRecordsPricelist(XtdAiRecordsCase):
    """Write whitelist: pricelist rules, always a card."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.boss = new_test_user(
            env, "xtd_pl_boss", groups=AI_GROUPS + ",sales_team.group_sale_manager"
        )
        cls.seller = new_test_user(
            env, "xtd_pl_seller", groups=AI_GROUPS + ",sales_team.group_sale_salesman"
        )
        cls.boss.group_ids = [Command.link(env.ref("product.group_product_pricelist").id)]
        cls.pricelist = env["product.pricelist"].create({"name": "Tarifa Agente"})
        cls.product = env["product.template"].create({"name": "Cinta Tarifa"})

    def setUp(self):
        super().setUp()
        self.set_confirm(self.boss, False)
        self.set_profile("agile")

    def rules(self):
        return self.env["product.pricelist.item"].search(
            [("pricelist_id", "=", self.pricelist.id)]
        )

    def new_rule(self, *extra, user=None):
        return self.create_rec(
            user or self.boss,
            "product.pricelist.item",
            [("pricelist_id", self.pricelist.id), *extra],
        )

    def test_create_is_a_card_in_every_profile(self):
        for profile in ("prudent", "balanced", "agile"):
            self.set_profile(profile)
            res = self.new_rule(
                ("product_tmpl_id", self.product.id), ("percent_price", "10")
            )
            self.assertEqual(res["status"], "pending_confirmation", res)
        self.assertFalse(self.rules())
        self.confirm(self.boss, res)
        rule = self.rules()
        self.assertEqual(rule.compute_price, "percentage")
        self.assertEqual(rule.percent_price, 10)
        self.assertEqual(rule.applied_on, "1_product")

    def test_twin_rule_points_to_edit(self):
        values = (("product_tmpl_id", self.product.id), ("fixed_price", "5"))
        self.confirm(self.boss, self.new_rule(*values))
        self.assert_error(self.new_rule(*values), "validation")
        self.assertEqual(len(self.rules()), 1)

    def test_global_rule_warns(self):
        preview = self.preview(self.new_rule(("fixed_price", "3")))
        self.assertIn("TODOS", str(preview["lines"]))

    def test_refusals(self):
        self.assert_error(self.new_rule(), "validation")
        self.assert_error(
            self.new_rule(("percent_price", "10"), ("fixed_price", "3")), "validation"
        )
        self.assert_error(self.new_rule(("percent_price", "120")), "validation")
        self.assert_error(
            self.new_rule(("fixed_price", "3"), ("base", "standard_price")),
            "forbidden",
        )

    def test_update_is_a_card_and_pricelist_is_fixed(self):
        rule = self.env["product.pricelist.item"].create(
            {"pricelist_id": self.pricelist.id, "fixed_price": 8}
        )
        other = self.env["product.pricelist"].create({"name": "Otra"})
        res = self.update_rec(
            self.boss,
            "product.pricelist.item",
            rule,
            [("pricelist_id", other.id)],
        )
        self.assert_error(res, "forbidden")
        res = self.update_rec(
            self.boss, "product.pricelist.item", rule, [("fixed_price", "9")]
        )
        self.confirm(self.boss, res)
        self.assertEqual(rule.fixed_price, 9)
        res = self.update_rec(
            self.boss, "product.pricelist.item", rule, [("percent_price", "9")]
        )
        self.assert_error(res, "validation")

    def test_user_without_rights(self):
        res = self.new_rule(("fixed_price", "3"), user=self.seller)
        self.assert_error(res)
