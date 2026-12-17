"""Read-only tools: replenishment rules, warehouses and locations.

They only read, with the user's own ORM rights (record rules and companies),
and require the inventory group like the rest of the stock tools. The date
fields of the rules (``date_start``, ``date_end``, ``is_active_today``) come
from ``xtendoo_stock_orderpoint_period``; they are reported only when that
module is installed, so this bridge does not depend on it.
"""

from odoo import fields, models

from odoo.addons.xtd_ai.tools import xtd_ai_tool
from odoo.addons.xtd_ai.tools.errors import XtdAiToolError

from .xtd_ai_toolbox_stock import _COMPANY, _LIMIT, STOCK_GROUPS, _obj

_LOCATION_USAGES = [
    "supplier",
    "view",
    "internal",
    "customer",
    "inventory",
    "production",
    "transit",
]


class XtdAiToolboxStock(models.AbstractModel):
    _inherit = "xtd.ai.toolbox.stock"

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _ps_resolve_warehouse(self, value, company_domain):
        """The single warehouse named by code, name or id; ``XtdAiToolError``
        ``ambiguous`` / ``not_found`` otherwise."""
        warehouse_model = self.env["stock.warehouse"]
        by_code = warehouse_model.search(
            [("code", "=ilike", value.strip())] + company_domain
        )
        if len(by_code) > 1:
            raise XtdAiToolError(
                "ambiguous",
                self.env._(
                    "Hay varios almacenes con ese código en distintas compañías: "
                    "indica `company`."
                ),
                data={
                    "candidates": [
                        {"id": w.id, "name": w.name, "company": w.company_id.name}
                        for w in by_code
                    ]
                },
            )
        if by_code:
            return by_code
        return self._xtd_ai_resolve("stock.warehouse", value, domain=company_domain)

    def _ps_location_ref(self, location):
        return (
            {
                "id": location.id,
                "name": self._xtd_ai_text(location.complete_name),
            }
            if location
            else None
        )

    # ==================================================================
    # REPLENISHMENT RULES: read
    # ==================================================================
    @xtd_ai_tool(
        name="search_orderpoints",
        title="Reglas de reposición",
        description=(
            "Lista las reglas de reabastecimiento (mínimos y máximos de stock). "
            "Filtra por producto, proveedor (`vendor`: reglas de los productos que ese "
            "proveedor suministra), almacén, ubicación y disparador (`auto` = el "
            "planificador la ejecuta sola, `manual`). Por regla devuelve producto, "
            "almacén, ubicación, mínimo, máximo, unidad, stock físico "
            "(`qty_on_hand`), previsto (`qty_forecast`), `below_min` (el previsto está por "
            "debajo del mínimo: el planificador pediría) y `qty_to_max` (lo que falta "
            "para llegar al máximo). Si la base tiene fechas de vigencia en las reglas "
            "(reposición por intervalos), también `date_start`, `date_end` e "
            "`is_active_today`; con `active_today=true` solo las que valen hoy. "
            "Con `below_min=true` solo las que están por debajo del mínimo. Para el stock de un "
            "producto concreto usa get_stock_levels. Cubre las compañías activas del "
            "usuario; con `company` filtra por una. No modifica datos."
        ),
        input_schema=_obj(
            {
                "product": {
                    "type": "string",
                    "maxLength": 100,
                    "description": "Nombre, referencia o id del producto.",
                },
                "vendor": {
                    "type": "string",
                    "maxLength": 100,
                    "description": (
                        "Parte del nombre del proveedor: solo reglas de productos que "
                        "tiene en su tarifa."
                    ),
                },
                "warehouse": {
                    "type": "string",
                    "maxLength": 100,
                    "description": "Nombre, código o id del almacén.",
                },
                "location": {
                    "type": "string",
                    "maxLength": 100,
                    "description": "Parte del nombre completo de la ubicación.",
                },
                "trigger": {
                    "type": "string",
                    "enum": ["auto", "manual"],
                    "description": "auto=automática, manual=manual.",
                },
                "active_today": {
                    "type": "boolean",
                    "description": (
                        "Solo las reglas dentro de fechas hoy (si la base tiene "
                        "fechas en las reglas)."
                    ),
                },
                "below_min": {
                    "type": "boolean",
                    "description": "Solo las que tienen el previsto por debajo del mínimo.",
                },
                "company": _COMPANY,
                "limit": _LIMIT,
            }
        ),
        kind="read",
        skill="inventario",
        groups=STOCK_GROUPS,
    )
    def tool_search_orderpoints(self, args):
        self._ps_require_stock()
        company_domain = self._xtd_ai_company_domain(args)
        domain = list(company_domain)
        if args.get("product"):
            product = self._xtd_ai_resolve("product.product", args["product"])
            domain.append(("product_id", "=", product.id))
        if args.get("vendor"):
            vendors = self.env["res.partner"].search(
                [("name", "ilike", args["vendor"].strip())], limit=20
            )
            if not vendors:
                raise XtdAiToolError(
                    "not_found",
                    self.env._("No hay ningún proveedor que coincida con «%s».")
                    % args["vendor"],
                )
            domain.append(("product_tmpl_id.seller_ids.partner_id", "in", vendors.ids))
        if args.get("warehouse"):
            warehouse = self._ps_resolve_warehouse(args["warehouse"], company_domain)
            domain.append(("warehouse_id", "=", warehouse.id))
        if args.get("location"):
            domain.append(("location_id.complete_name", "ilike", args["location"]))
        if args.get("trigger"):
            domain.append(("trigger", "=", args["trigger"]))
        orderpoint_model = self.env["stock.warehouse.orderpoint"]
        has_dates = "date_start" in orderpoint_model._fields
        if args.get("active_today") and has_dates:
            today = fields.Date.context_today(self)
            domain += [
                "|",
                ("date_start", "=", False),
                ("date_start", "<=", today),
                "|",
                ("date_end", "=", False),
                ("date_end", ">=", today),
            ]
        limit = self._xtd_ai_limit(args.get("limit"))
        if args.get("below_min"):
            # The forecast is computed (not stored): filter in memory over a
            # bounded scan so an agent cannot force a recompute of the whole
            # table. ``qty_to_order`` is not used: it is stored and stale until
            # Odoo refreshes it.
            scan = orderpoint_model.search(domain, limit=1000, order="id")
            matching = scan.filtered(self._ps_orderpoint_below_min)
            total = len(matching)
            orderpoints = matching[:limit]
        else:
            orderpoints = orderpoint_model.search(domain, limit=limit, order="id desc")
            total = (
                orderpoint_model.search_count(domain)
                if len(orderpoints) >= limit
                else len(orderpoints)
            )
        rows = [self._ps_orderpoint_row(o, has_dates) for o in orderpoints]
        return {"data": self._xtd_ai_list(rows, total, limit), "records": orderpoints}

    def _ps_orderpoint_below_min(self, orderpoint):
        return orderpoint.qty_forecast < orderpoint.product_min_qty

    def _ps_orderpoint_row(self, orderpoint, has_dates):
        below = self._ps_orderpoint_below_min(orderpoint)
        row = {
            "id": orderpoint.id,
            "name": orderpoint.name,
            "product": {
                "id": orderpoint.product_id.id,
                "name": self._xtd_ai_text(orderpoint.product_id.display_name),
            },
            "warehouse": orderpoint.warehouse_id.name or None,
            "location": self._ps_location_ref(orderpoint.location_id),
            "trigger": orderpoint.trigger,
            "min_qty": orderpoint.product_min_qty,
            "max_qty": orderpoint.product_max_qty,
            "uom": orderpoint.product_uom.name or None,
            "qty_on_hand": orderpoint.qty_on_hand,
            "qty_forecast": orderpoint.qty_forecast,
            "below_min": below,
            "qty_to_max": (
                max(orderpoint.product_max_qty - orderpoint.qty_forecast, 0.0)
                if below
                else 0.0
            ),
        }
        if has_dates:
            row["date_start"] = self._ps_iso(orderpoint.date_start)
            row["date_end"] = self._ps_iso(orderpoint.date_end)
            row["is_active_today"] = orderpoint.is_active_today
        return {**row, **self._xtd_ai_label({}, orderpoint)}

    # ==================================================================
    # WAREHOUSES AND LOCATIONS: read
    # ==================================================================
    @xtd_ai_tool(
        name="list_warehouses",
        title="Almacenes",
        description=(
            "Lista los almacenes con su código, compañía, ubicación de stock y tipos "
            "de operación (recepción, entrega, interno). Úsala para conocer los "
            "almacenes disponibles y sus códigos antes de filtrar por `warehouse` en "
            "otras herramientas. Para las ubicaciones usa search_locations. Con "
            "`company` filtra por una compañía. No modifica datos."
        ),
        input_schema=_obj({"company": _COMPANY, "limit": _LIMIT}),
        kind="read",
        skill="inventario",
        groups=STOCK_GROUPS,
    )
    def tool_list_warehouses(self, args):
        self._ps_require_stock()
        domain = self._xtd_ai_company_domain(args)
        warehouse_model = self.env["stock.warehouse"]
        limit = self._xtd_ai_limit(args.get("limit"))
        warehouses = warehouse_model.search(domain, limit=limit, order="company_id, id")
        total = (
            warehouse_model.search_count(domain)
            if len(warehouses) >= limit
            else len(warehouses)
        )
        rows = []
        for warehouse in warehouses:
            rows.append(
                {
                    "id": warehouse.id,
                    "name": self._xtd_ai_text(warehouse.name),
                    "code": warehouse.code,
                    "active": warehouse.active,
                    "stock_location": self._ps_location_ref(warehouse.lot_stock_id),
                    "receipt_type": warehouse.in_type_id.name or None,
                    "delivery_type": warehouse.out_type_id.name or None,
                    "internal_type": warehouse.int_type_id.name or None,
                    **self._xtd_ai_label({}, warehouse),
                }
            )
        return {
            "data": self._xtd_ai_list(rows, total, limit),
            "records": warehouses,
        }

    @xtd_ai_tool(
        name="search_locations",
        title="Ubicaciones de stock",
        description=(
            "Busca ubicaciones de stock por nombre, almacén y tipo (`usage`: "
            "`internal` = ubicación propia, `supplier`, `customer`, `inventory`, "
            "`transit`...). Por defecto solo ubicaciones internas y activas. "
            "Devuelve id, nombre completo, tipo, almacén y compañía. Si quieres el "
            "stock de un producto por ubicación usa get_stock_levels. No modifica "
            "datos."
        ),
        input_schema=_obj(
            {
                "query": {
                    "type": "string",
                    "maxLength": 100,
                    "description": "Parte del nombre completo de la ubicación.",
                },
                "warehouse": {
                    "type": "string",
                    "maxLength": 100,
                    "description": "Nombre, código o id del almacén.",
                },
                "usage": {
                    "type": "string",
                    "enum": _LOCATION_USAGES,
                    "description": "Tipo de ubicación; `internal` por defecto.",
                },
                "company": _COMPANY,
                "limit": _LIMIT,
            }
        ),
        kind="read",
        skill="inventario",
        groups=STOCK_GROUPS,
    )
    def tool_search_locations(self, args):
        self._ps_require_stock()
        company_domain = self._xtd_ai_company_domain(args)
        domain = list(company_domain)
        domain.append(("usage", "=", args.get("usage") or "internal"))
        if args.get("query"):
            domain.append(("complete_name", "ilike", args["query"]))
        if args.get("warehouse"):
            warehouse = self._ps_resolve_warehouse(args["warehouse"], company_domain)
            domain.append(("warehouse_id", "=", warehouse.id))
        location_model = self.env["stock.location"]
        limit = self._xtd_ai_limit(args.get("limit"))
        locations = location_model.search(domain, limit=limit, order="complete_name")
        total = (
            location_model.search_count(domain)
            if len(locations) >= limit
            else len(locations)
        )
        rows = [
            {
                "id": location.id,
                "name": self._xtd_ai_text(location.complete_name),
                "usage": location.usage,
                "warehouse": location.warehouse_id.name or None,
                **self._xtd_ai_label({}, location),
            }
            for location in locations
        ]
        return {"data": self._xtd_ai_list(rows, total, limit), "records": locations}
