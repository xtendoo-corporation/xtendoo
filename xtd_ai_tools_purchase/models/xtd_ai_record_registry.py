from odoo import api, models

from odoo.addons.xtd_ai.tools.errors import XtdAiToolError

_DRAFT = [("state", "=", "draft")]


class XtdAiRecordRegistry(models.AbstractModel):
    _inherit = "xtd.ai.record.registry"

    @api.model
    def _xtd_ai_record_specs(self):
        specs = super()._xtd_ai_record_specs()
        specs["purchase.order"] = {
            "label": self.env._("petición de presupuesto"),
            "skill": "compras",
            "create": False,
            "update": True,
            "domain": _DRAFT,
            "fields": {
                "partner_ref": {
                    "label": self.env._("Referencia del proveedor"),
                    "risk": "low",
                },
                "date_planned": {"label": self.env._("Fecha prevista"), "risk": "low"},
                "note": {"label": self.env._("Nota"), "risk": "low"},
                "partner_id": {"risk": "forbidden"},
                "payment_term_id": {"risk": "forbidden"},
                "fiscal_position_id": {"risk": "forbidden"},
            },
        }
        specs["purchase.order.line"] = {
            "label": self.env._("línea de compra"),
            "skill": "compras",
            "create": False,
            "update": True,
            "domain": [("order_id.state", "=", "draft")],
            "fields": {
                "product_qty": {"label": self.env._("Cantidad"), "risk": "low"},
                "name": {"label": self.env._("Descripción"), "risk": "low"},
                "date_planned": {"label": self.env._("Fecha prevista"), "risk": "low"},
                "price_unit": {"label": self.env._("Precio unitario"), "risk": "money"},
                "discount": {
                    "label": self.env._("Descuento (%)"),
                    "risk": "low",
                    "money_above": "_xtd_ai_discount_threshold",
                },
                "tax_ids": {
                    "label": self.env._("Impuestos"),
                    "risk": "money",
                    "domain": "_xtd_ai_domain_purchase_taxes",
                },
                "product_id": {"risk": "forbidden"},
            },
        }
        specs["product.supplierinfo"] = {
            "label": self.env._("precio de proveedor"),
            "skill": "compras",
            "create": True,
            "update": True,
            "create_class": "create_master",
            "undo_create": True,
            "check": "_xtd_ai_check_supplierinfo",
            "defaults": "_xtd_ai_defaults_supplierinfo",
            "effects": "_xtd_ai_effects_supplierinfo",
            "fields": {
                "partner_id": {
                    "label": self.env._("Proveedor"),
                    "risk": "low",
                    "required": True,
                    "update": False,
                },
                "product_tmpl_id": {
                    "label": self.env._("Producto"),
                    "risk": "low",
                    "update": False,
                },
                "product_id": {
                    "label": self.env._("Variante"),
                    "risk": "low",
                    "update": False,
                },
                "delay": {
                    "label": self.env._("Plazo de entrega (días)"),
                    "risk": "low",
                },
                "product_code": {
                    "label": self.env._("Código del proveedor"),
                    "risk": "low",
                },
                "product_name": {
                    "label": self.env._("Nombre del proveedor"),
                    "risk": "low",
                },
                "min_qty": {"label": self.env._("Cantidad mínima"), "risk": "low"},
                # prices and discounts feed every purchase and replenishment
                "price": {"label": self.env._("Precio"), "risk": "money"},
                "discount": {"label": self.env._("Descuento (%)"), "risk": "money"},
                "currency_id": {"label": self.env._("Moneda"), "risk": "money"},
                "date_start": {"risk": "forbidden"},
                "date_end": {"risk": "forbidden"},
                "company_id": {"risk": "forbidden"},
            },
        }
        return specs

    @api.model
    def _xtd_ai_defaults_supplierinfo(self, vals):
        defaults = {}
        if vals.get("product_id") and not vals.get("product_tmpl_id"):
            product = self.env["product.product"].browse(vals["product_id"])
            defaults["product_tmpl_id"] = product.product_tmpl_id.id
        return defaults

    @api.model
    def _xtd_ai_check_supplierinfo(self, info, vals):
        if None in vals.values():
            return
        if not info and not (vals.get("product_tmpl_id") or vals.get("product_id")):
            raise XtdAiToolError(
                "validation", self.env._("Indica el producto del precio de proveedor.")
            )
        if not info:
            product = self.env["product.product"].browse(vals.get("product_id") or [])
            template = (
                self.env["product.template"].browse(vals["product_tmpl_id"])
                if vals.get("product_tmpl_id")
                else product.product_tmpl_id
            )
            if (
                product
                and vals.get("product_tmpl_id")
                and (product.product_tmpl_id != template)
            ):
                raise XtdAiToolError(
                    "validation",
                    self.env._("La variante no es del producto indicado."),
                )
            twin = self.env["product.supplierinfo"].search(
                [
                    ("partner_id", "=", vals.get("partner_id")),
                    ("product_tmpl_id", "=", template.id),
                    ("product_id", "=", product.id or False),
                    ("min_qty", "=", vals.get("min_qty", 0.0)),
                    ("company_id", "in", [self.env.company.id, False]),
                ],
                limit=1,
            )
            if twin:
                raise XtdAiToolError(
                    "validation",
                    self.env._(
                        "Ya existe un precio de ese proveedor para el producto y la "
                        "cantidad mínima (id %s): edítalo en lugar de crear otro.",
                        twin.id,
                    ),
                )

    @api.model
    def _xtd_ai_effects_supplierinfo(self, info, vals):
        effects = []
        if {"price", "discount", "currency_id"} & set(vals):
            effects.append(
                self.env._(
                    "Se usará en las compras y reabastecimientos nuevos; los "
                    "pedidos ya hechos no cambian."
                )
            )
        if not info:
            effects.append(
                self.env._("Aparecerá como proveedor del producto en sus compras.")
            )
        return effects
