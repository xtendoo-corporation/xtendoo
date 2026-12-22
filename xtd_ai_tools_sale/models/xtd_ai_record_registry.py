from odoo import api, models

from odoo.addons.xtd_ai.tools.errors import XtdAiToolError

_DRAFT = [("state", "=", "draft")]
# the price field that each way of computing a rule reads
_PRICE_MODE = {
    "fixed_price": "fixed",
    "percent_price": "percentage",
    "price_discount": "formula",
    "price_surcharge": "formula",
}


class XtdAiRecordRegistry(models.AbstractModel):
    _inherit = "xtd.ai.record.registry"

    @api.model
    def _xtd_ai_record_specs(self):
        specs = super()._xtd_ai_record_specs()
        specs["sale.order"] = {
            "label": self.env._("presupuesto"),
            "skill": "ventas",
            "create": False,
            "update": True,
            "domain": _DRAFT,
            "fields": {
                "client_order_ref": {
                    "label": self.env._("Referencia del cliente"),
                    "risk": "low",
                },
                "validity_date": {"label": self.env._("Válido hasta"), "risk": "low"},
                "commitment_date": {
                    "label": self.env._("Fecha de entrega"),
                    "risk": "low",
                },
                "note": {"label": self.env._("Condiciones / nota"), "risk": "low"},
                "partner_id": {"risk": "forbidden"},
                "pricelist_id": {"risk": "forbidden"},
                "payment_term_id": {"risk": "forbidden"},
                "fiscal_position_id": {"risk": "forbidden"},
            },
        }
        specs["sale.order.line"] = {
            "label": self.env._("línea de presupuesto"),
            "skill": "ventas",
            "create": False,
            "update": True,
            "domain": [("order_id.state", "=", "draft")],
            "fields": {
                "product_uom_qty": {"label": self.env._("Cantidad"), "risk": "low"},
                "name": {"label": self.env._("Descripción"), "risk": "low"},
                "price_unit": {"label": self.env._("Precio unitario"), "risk": "money"},
                "discount": {
                    "label": self.env._("Descuento (%)"),
                    "risk": "low",
                    "money_above": "_xtd_ai_discount_threshold",
                },
                "tax_ids": {
                    "label": self.env._("Impuestos"),
                    "risk": "money",
                    "domain": "_xtd_ai_domain_sale_taxes",
                },
                "product_id": {"risk": "forbidden"},
            },
        }
        specs["product.pricelist.item"] = {
            "label": self.env._("regla de tarifa"),
            "skill": "ventas",
            "create": True,
            "update": True,
            "create_class": "create_master",
            "undo_create": True,
            "check": "_xtd_ai_check_pricelist_item",
            "defaults": "_xtd_ai_defaults_pricelist_item",
            "effects": "_xtd_ai_effects_pricelist_item",
            "fields": {
                "pricelist_id": {"label": self.env._("Tarifa"), "risk": "money", "required": True, "update": False},
                "product_tmpl_id": {"label": self.env._("Producto"), "risk": "money", "update": False},
                "product_id": {"label": self.env._("Variante"), "risk": "money", "update": False},
                "categ_id": {"label": self.env._("Categoría de producto"), "risk": "money", "update": False},
                "min_quantity": {"label": self.env._("Cantidad mínima"), "risk": "money"},
                "compute_price": {"label": self.env._("Tipo de precio"), "risk": "money"},
                "fixed_price": {"label": self.env._("Precio fijo"), "risk": "money"},
                "percent_price": {"label": self.env._("Descuento (%)"), "risk": "money"},
                "price_discount": {"label": self.env._("Descuento sobre la base (%)"), "risk": "money"},
                "price_surcharge": {"label": self.env._("Recargo fijo"), "risk": "money"},
                "date_start": {"label": self.env._("Desde"), "risk": "money"},
                "date_end": {"label": self.env._("Hasta"), "risk": "money"},
                "applied_on": {"risk": "forbidden"},
                "base": {"risk": "forbidden"},
                "base_pricelist_id": {"risk": "forbidden"},
                "price_round": {"risk": "forbidden"},
                "price_markup": {"risk": "forbidden"},
                "price_min_margin": {"risk": "forbidden"},
                "price_max_margin": {"risk": "forbidden"},
            },
        }
        return specs

    @api.model
    def _xtd_ai_check_pricelist_item(self, item, vals):
        if None in vals.values():
            return  # only the field names: nothing to compare yet
        given = [f for f in _PRICE_MODE if f in vals]
        modes = {_PRICE_MODE[f] for f in given}
        mode = vals.get("compute_price") or (item.compute_price if item else None)
        if len(modes) > 1 or (mode and modes and modes != {mode}):
            raise XtdAiToolError(
                "validation",
                self.env._(
                    "El precio no cuadra con el tipo de regla: «fixed» usa "
                    "fixed_price, «percentage» percent_price y «formula» "
                    "price_discount o price_surcharge."
                ),
            )
        if vals.get("percent_price", 0) > 100 or vals.get("price_discount", 0) > 100:
            raise XtdAiToolError(
                "validation", self.env._("El descuento no puede superar el 100 %.")
            )
        if item:
            if "compute_price" in vals and not modes:
                raise XtdAiToolError(
                    "validation",
                    self.env._("Al cambiar el tipo de regla, indica también el precio."),
                )
            return
        if not given:
            raise XtdAiToolError(
                "validation", self.env._("Indica el precio o el descuento de la regla.")
            )
        products = [f for f in ("product_tmpl_id", "product_id", "categ_id") if f in vals]
        if "categ_id" in products and len(products) > 1:
            raise XtdAiToolError(
                "validation",
                self.env._("La regla es de un producto o de una categoría, no ambos."),
            )
        twin = self.env["product.pricelist.item"].search(
            [
                ("pricelist_id", "=", vals.get("pricelist_id")),
                ("product_tmpl_id", "=", self._xtd_ai_pricelist_template(vals)),
                ("product_id", "=", vals.get("product_id", False)),
                ("categ_id", "=", vals.get("categ_id", False)),
                ("min_quantity", "=", vals.get("min_quantity", 0)),
                ("date_start", "=", vals.get("date_start", False)),
                ("date_end", "=", vals.get("date_end", False)),
            ],
            limit=1,
        )
        if twin:
            raise XtdAiToolError(
                "validation",
                self.env._(
                    "Ya existe esa regla en la tarifa (id %s): edítala en lugar de "
                    "crear otra.",
                    twin.id,
                ),
            )

    @api.model
    def _xtd_ai_pricelist_template(self, vals):
        if vals.get("product_tmpl_id") or not vals.get("product_id"):
            return vals.get("product_tmpl_id", False)
        return self.env["product.product"].browse(vals["product_id"]).product_tmpl_id.id

    @api.model
    def _xtd_ai_defaults_pricelist_item(self, vals):
        # Odoo's default is «fixed»: a discount given without it would be ignored
        mode = next(_PRICE_MODE[f] for f in _PRICE_MODE if f in vals)
        return {} if "compute_price" in vals else {"compute_price": mode}

    @api.model
    def _xtd_ai_effects_pricelist_item(self, item, vals):
        effects = [
            self.env._(
                "Cambia el precio de los presupuestos y pedidos nuevos de los "
                "clientes con esta tarifa; las líneas ya hechas no cambian."
            )
        ]
        if not item and not (
            {"product_tmpl_id", "product_id", "categ_id"} & set(vals)
        ):
            effects.append(self.env._("Se aplica a TODOS los productos."))
        return effects
