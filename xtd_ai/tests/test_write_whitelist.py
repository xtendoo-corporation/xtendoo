"""The write whitelist as a whole (wave 1 of the expansion): no red line in any
spec, every model declares what the checklist asks for and the read-only
catalog lists exactly what the registry declares."""

from odoo.exceptions import AccessError
from odoo.tests import tagged

from ..models.xtd_ai_policy import POLICY_TABLE
from ..models.xtd_ai_record_registry import (
    RED_LINE_FIELDS,
    RED_LINE_MODELS,
    is_red_line_field,
    is_red_line_model,
)
from .common import XtdAiCase

WAVE_1 = {
    "stock.picking": "xtd_ai_tools_stock",
    "stock.warehouse.orderpoint": "xtd_ai_tools_stock",
    "product.supplierinfo": "xtd_ai_tools_purchase",
    "calendar.event": "xtd_ai_tools_calendar",
    "crm.tag": "xtd_ai_tools_crm",
    "project.tags": "xtd_ai_tools_project",
    "res.partner.category": "xtd_ai",
    "project.project": "xtd_ai_tools_project",
}
WAVE_2 = {
    "stock.quant": "xtd_ai_tools_stock",
    "product.pricelist.item": "xtd_ai_tools_sale",
    "mrp.production": "xtd_ai_tools_mrp",
    "hr.leave": "xtd_ai_tools_hr_leave",
    "helpdesk.ticket": "xtd_ai_tools_helpdesk",
    "maintenance.request": "xtd_ai_tools_maintenance",
}
# relational values the agent may resolve even though the model is on a red line
_ALLOWED_RED_LINE_TARGETS = ("res.users", "account.tax", "account.account")


@tagged("post_install", "-at_install")
class TestWriteWhitelist(XtdAiCase):
    def specs(self):
        return self.env["xtd.ai.record.registry"]._xtd_ai_record_specs()

    def test_no_spec_is_a_red_line_model(self):
        for model in self.specs():
            self.assertFalse(is_red_line_model(model), model)
            self.assertNotIn(model, RED_LINE_MODELS)

    def test_no_writable_field_is_a_red_line_field(self):
        for model, spec in self.specs().items():
            for fname, fspec in spec["fields"].items():
                writable = fspec["risk"] != "forbidden" or (
                    fspec.get("risk_update", fspec["risk"]) != "forbidden"
                )
                if writable and is_red_line_field(fname):
                    self.fail(f"{model}.{fname} is a red-line field and writable")
        for fname in RED_LINE_FIELDS:
            for model, spec in self.specs().items():
                fspec = spec["fields"].get(fname)
                if fspec:
                    self.assertEqual(fspec["risk"], "forbidden", (model, fname))

    def test_no_relation_points_to_a_red_line_model(self):
        for model, spec in self.env["xtd.ai.record.registry"]._xtd_ai_specs().items():
            for fname, fspec in spec["fields"].items():
                if fspec["risk"] == "forbidden":
                    continue
                field = self.env[model]._fields[fname]
                comodel = field.comodel_name
                if comodel and is_red_line_model(comodel):
                    self.assertIn(comodel, _ALLOWED_RED_LINE_TARGETS, (model, fname))

    def test_wave_1_models_are_registered_by_their_bridge(self):
        specs = self.env["xtd.ai.record.registry"]._xtd_ai_specs()
        installed = self.env["ir.module.module"]._installed()
        for model, module in (WAVE_1 | WAVE_2).items():
            if module not in installed:
                continue  # each bridge is optional
            self.assertIn(model, specs, f"{model} ({module})")

    def test_spec_checklist(self):
        toolbox = self.env["xtd.ai.toolbox"]
        skills = set(toolbox._xtd_ai_skill_files())
        undo = self.env["xtd.ai.undo"]
        for model, spec in self.env["xtd.ai.record.registry"]._xtd_ai_specs().items():
            self.assertTrue(spec.get("label"), model)
            self.assertIn(spec.get("skill"), skills, model)
            self.assertTrue(spec.get("create") or spec.get("update"), model)
            if spec.get("create"):
                self.assertIn(
                    spec.get("create_class"),
                    ("create_master", "create_draft", "confirm"),
                    model,
                )
                self.assertIn(spec["create_class"], POLICY_TABLE)
            for key in ("check", "effects", "defaults", "external", "op_class"):
                if spec.get(key):
                    self.assertTrue(
                        hasattr(self.env["xtd.ai.record.registry"], spec[key]),
                        (model, key),
                    )
            if spec.get("undo_create"):
                self.assertIn(model, undo._xtd_ai_undo_models())
                self.assertTrue(
                    hasattr(undo, f"_xtd_ai_undo_reason_{model.replace('.', '_')}"),
                    f"{model}: undo reason missing",
                )
            for fname, fspec in spec["fields"].items():
                self.assertIn(fspec["risk"], ("low", "money", "forbidden"))
                if fspec["risk"] != "forbidden":
                    self.assertTrue(fspec.get("label"), (model, fname))

    def test_money_fields_are_never_direct(self):
        # edit_money is a card in every profile
        self.assertEqual(set(POLICY_TABLE["edit_money"]), {"N2"})

    def test_catalog_lists_the_registry(self):
        catalog = self.env["xtd.ai.write.catalog"].with_user(self.manager).create({})
        html = str(catalog.content)
        for model in self.env["xtd.ai.record.registry"]._xtd_ai_specs():
            self.assertIn(f"<code>{model}</code>", html)
        # red lines are not in the list
        for model in RED_LINE_MODELS:
            self.assertNotIn(f"<code>{model}</code>", html)
        action = self.env["xtd.ai.write.catalog"].with_user(self.manager).action_open()
        self.assertEqual(action["res_model"], "xtd.ai.write.catalog")

    def test_catalog_is_not_for_plain_users(self):
        with self.assertRaises(AccessError):
            self.env["xtd.ai.write.catalog"].with_user(self.user2).create({})
