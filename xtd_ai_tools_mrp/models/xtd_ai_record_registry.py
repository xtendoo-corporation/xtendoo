from odoo import api, models

from odoo.addons.xtd_ai.tools.errors import XtdAiToolError


class XtdAiRecordRegistry(models.AbstractModel):
    _inherit = "xtd.ai.record.registry"

    @api.model
    def _xtd_ai_record_specs(self):
        specs = super()._xtd_ai_record_specs()
        specs["mrp.production"] = {
            "label": self.env._("orden de fabricación"),
            "skill": "fabricacion",
            "create": True,
            "update": True,
            "create_class": "create_draft",
            "undo_create": True,
            # once confirmed the order has reservations and work orders
            "domain": [("state", "=", "draft")],
            "check": "_xtd_ai_check_production",
            "fields": {
                "product_id": {
                    "label": self.env._("Producto a fabricar"),
                    "risk": "low",
                    "required": True,
                    "update": False,
                },
                "product_qty": {
                    "label": self.env._("Cantidad"),
                    "risk": "low",
                    "required": True,
                },
                "date_start": {"label": self.env._("Fecha programada"), "risk": "low"},
                "bom_id": {
                    "label": self.env._("Lista de materiales"),
                    "risk": "low",
                    "update": False,
                },
                "origin": {"label": self.env._("Origen"), "risk": "low"},
                "location_src_id": {"risk": "forbidden"},
                "location_dest_id": {"risk": "forbidden"},
                "picking_type_id": {"risk": "forbidden"},
                "qty_producing": {"risk": "forbidden"},
                "lot_producing_ids": {"risk": "forbidden"},
                "user_id": {"risk": "forbidden"},
            },
        }
        return specs

    @api.model
    def _xtd_ai_check_production(self, production, vals):
        if None in vals.values():
            return  # only the field names: nothing to compare yet
        if "product_qty" in vals and vals["product_qty"] <= 0:
            raise XtdAiToolError(
                "validation", self.env._("La cantidad debe ser mayor que cero.")
            )
        bom = self.env["mrp.bom"].browse(vals.get("bom_id"))
        if not bom:
            return
        product = self.env["product.product"].browse(vals.get("product_id"))
        if (
            bom.type != "normal"
            or bom.product_tmpl_id != product.product_tmpl_id
            or (bom.product_id and bom.product_id != product)
        ):
            raise XtdAiToolError(
                "validation",
                self.env._("Esa lista de materiales no fabrica ese producto."),
            )
