from odoo import api, models

from odoo.addons.xtd_ai.tools.errors import XtdAiToolError


class XtdAiRecordRegistry(models.AbstractModel):
    _inherit = "xtd.ai.record.registry"

    @api.model
    def _xtd_ai_record_specs(self):
        specs = super()._xtd_ai_record_specs()
        specs["stock.picking"] = {
            "label": self.env._("albarán"),
            "skill": "inventario",
            # transfers are created by the documents (sale, purchase) and
            # validated with validate_picking (N3): only the plan data is edited
            "create": False,
            "update": True,
            "domain": [("state", "not in", ("done", "cancel"))],
            "effects": "_xtd_ai_effects_stock_picking",
            "fields": {
                "scheduled_date": {
                    "label": self.env._("Fecha prevista"),
                    "risk": "low",
                },
                "origin": {"label": self.env._("Documento origen"), "risk": "low"},
                "note": {"label": self.env._("Nota"), "risk": "low"},
                "carrier_tracking_ref": {
                    "label": self.env._("Referencia de seguimiento"),
                    "risk": "low",
                },
                "partner_id": {"risk": "forbidden"},
                "location_id": {"risk": "forbidden"},
                "location_dest_id": {"risk": "forbidden"},
                "picking_type_id": {"risk": "forbidden"},
                "move_ids": {"risk": "forbidden"},
                "move_line_ids": {"risk": "forbidden"},
                "carrier_id": {"risk": "forbidden"},
                "owner_id": {"risk": "forbidden"},
            },
        }
        specs["stock.warehouse.orderpoint"] = {
            "label": self.env._("regla de reabastecimiento"),
            "skill": "inventario",
            "create": True,
            "update": True,
            "create_class": "create_master",
            "undo_create": True,
            "domain": [("active", "=", True)],
            "check": "_xtd_ai_check_orderpoint",
            "defaults": "_xtd_ai_defaults_orderpoint",
            "effects": "_xtd_ai_effects_orderpoint",
            "fields": {
                "product_id": {
                    "label": self.env._("Producto"),
                    "risk": "low",
                    "required": True,
                    "update": False,
                    "domain": [("is_storable", "=", True)],
                },
                "warehouse_id": {
                    "label": self.env._("Almacén"),
                    "risk": "low",
                    "update": False,
                    "domain": "_xtd_ai_domain_warehouses",
                },
                # «automático» generates purchases and productions by itself
                "trigger": {"label": self.env._("Disparador"), "risk": "money"},
                "route_id": {
                    "label": self.env._("Ruta"),
                    "risk": "low",
                    "domain": [
                        "|",
                        ("product_selectable", "=", True),
                        ("rule_ids.action", "in", ["buy", "manufacture"]),
                    ],
                },
                # these quantities drive what the planner buys or produces
                "product_min_qty": {
                    "label": self.env._("Cantidad mínima"),
                    "risk": "money",
                },
                "product_max_qty": {
                    "label": self.env._("Cantidad máxima"),
                    "risk": "money",
                },
                # Odoo 19: the multiple is a unit or packaging, not a number
                "replenishment_uom_id": {
                    "label": self.env._("Múltiplo"),
                    "risk": "money",
                },
                "location_id": {"risk": "forbidden"},
                "active": {"risk": "forbidden"},
                "product_category_name": {"risk": "forbidden"},
                "supplier_id": {"risk": "forbidden"},
            },
        }
        specs["stock.quant"] = {
            "label": self.env._("recuento de inventario"),
            "skill": "inventario",
            # quants are made by stock moves: the agent only writes the counted
            # quantity; applying the adjustment is the user's button (N3)
            "create": False,
            "update": True,
            "domain": [("location_id.usage", "in", ["internal", "transit"])],
            "effects": "_xtd_ai_effects_stock_quant",
            "fields": {
                "inventory_quantity": {
                    "label": self.env._("Cantidad contada"),
                    "risk": "money",
                },
                "quantity": {"risk": "forbidden"},
                "inventory_quantity_auto_apply": {"risk": "forbidden"},
                "inventory_quantity_set": {"risk": "forbidden"},
                "product_id": {"risk": "forbidden"},
                "location_id": {"risk": "forbidden"},
                "lot_id": {"risk": "forbidden"},
                "package_id": {"risk": "forbidden"},
                "owner_id": {"risk": "forbidden"},
                "user_id": {"risk": "forbidden"},
                "inventory_date": {"risk": "forbidden"},
                "accounting_date": {"risk": "forbidden"},
            },
        }
        return specs

    @api.model
    def _xtd_ai_effects_stock_quant(self, quant, vals):
        counted = vals.get("inventory_quantity")
        if counted is None:
            return []
        return [
            self.env._(
                "Stock registrado: %(on_hand)g; contado: %(counted)g; diferencia: "
                "%(diff)+g %(uom)s.",
                on_hand=quant.quantity,
                counted=counted,
                diff=counted - quant.quantity,
                uom=quant.product_uom_id.name,
            ),
            self.env._(
                "Solo se anota el recuento: el stock no cambia hasta que pulses "
                "«Aplicar» en XTD."
            ),
        ]

    @api.model
    def _xtd_ai_domain_warehouses(self, model):
        return [("company_id", "in", self.env.companies.ids)]

    @api.model
    def _xtd_ai_defaults_orderpoint(self, vals):
        # Odoo's default is «automático» (buys without review): a rule created
        # by the agent is manual unless the user asked (and confirmed) otherwise
        return {} if "trigger" in vals else {"trigger": "manual"}

    @api.model
    def _xtd_ai_effects_stock_picking(self, picking, vals):
        effects = []
        if "scheduled_date" in vals:
            effects.append(
                self.env._(
                    "Cambia la fecha prevista del albarán y de sus movimientos; "
                    "las previsiones de stock se recalculan."
                )
            )
        return effects

    @api.model
    def _xtd_ai_check_orderpoint(self, orderpoint, vals):
        if None in vals.values():
            return  # only the field names: nothing to compare yet
        minimum = vals.get("product_min_qty", orderpoint.product_min_qty)
        maximum = vals.get("product_max_qty", orderpoint.product_max_qty)
        if ("product_min_qty" in vals or "product_max_qty" in vals) and (
            minimum > maximum
        ):
            raise XtdAiToolError(
                "validation",
                self.env._("La cantidad mínima no puede superar la máxima."),
            )
        if not orderpoint and vals.get("product_id"):
            warehouse = vals.get("warehouse_id") or (
                self.env["stock.warehouse"]
                .search([("company_id", "=", self.env.company.id)], limit=1)
                .id
            )
            twin = self.env["stock.warehouse.orderpoint"].search(
                [
                    ("product_id", "=", vals["product_id"]),
                    ("warehouse_id", "=", warehouse),
                    ("company_id", "=", self.env.company.id),
                ],
                limit=1,
            )
            if twin:
                raise XtdAiToolError(
                    "validation",
                    self.env._(
                        "Ya existe una regla de reabastecimiento para ese producto "
                        "y almacén (id %s): edítala en lugar de crear otra.",
                        twin.id,
                    ),
                )

    @api.model
    def _xtd_ai_effects_orderpoint(self, orderpoint, vals):
        effects = []
        if {
            "product_min_qty",
            "product_max_qty",
            "replenishment_uom_id",
            "trigger",
        } & set(vals):
            effects.append(
                self.env._(
                    "El planificador usará estos valores para proponer o generar "
                    "compras y producciones."
                )
            )
        if vals.get("trigger") == "auto":
            effects.append(
                self.env._("En modo automático se crean las compras sin revisión.")
            )
        return effects
