"""Read-only tool: purchase order lines across orders."""

from odoo import models

from odoo.addons.xtd_ai.tools import xtd_ai_tool

from .xtd_ai_toolbox_purchase import (
    _COMPANY,
    _DATE_FROM,
    _DATE_TO,
    _LIMIT,
    _PO_STATES,
    PURCHASE_GROUPS,
    _obj,
)


class XtdAiToolboxPurchase(models.AbstractModel):
    _inherit = "xtd.ai.toolbox.purchase"

    @xtd_ai_tool(
        name="search_purchase_order_lines",
        title="Buscar líneas de pedidos de compra",
        description=(
            "Lista líneas de pedidos de compra de todos los pedidos a la vez, "
            "filtrando por producto, proveedor, número de pedido, estado del pedido, "
            "rango de fechas del pedido y pendientes: `pending_receipt` (pedido "
            "confirmado con cantidad recibida menor que la pedida) y "
            "`pending_invoice` (recibido y aún sin facturar del todo). Por línea "
            "devuelve pedido, proveedor, producto, cantidad pedida, recibida y "
            "facturada, unidad, precio, descuento y subtotal. Úsala para preguntas "
            "como «qué me falta por recibir de este producto». Para ver un pedido "
            "completo usa get_purchase_order. Cubre las compañías activas del "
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
                    "description": "Parte del nombre del proveedor.",
                },
                "order": {
                    "type": "string",
                    "maxLength": 100,
                    "description": "Parte del número del pedido (p. ej. P00012).",
                },
                "state": {"type": "string", "enum": _PO_STATES},
                "pending_receipt": {
                    "type": "boolean",
                    "description": "Solo líneas confirmadas con recepción pendiente.",
                },
                "pending_invoice": {
                    "type": "boolean",
                    "description": "Solo líneas confirmadas recibidas sin facturar.",
                },
                "date_from": _DATE_FROM,
                "date_to": _DATE_TO,
                "company": _COMPANY,
                "limit": _LIMIT,
            }
        ),
        kind="read",
        skill="compras",
        groups=PURCHASE_GROUPS,
    )
    def tool_search_purchase_order_lines(self, args):
        self._ps_require_purchase()
        domain = [("display_type", "=", False)]
        domain += self._xtd_ai_company_domain(args)
        if args.get("product"):
            product = self._xtd_ai_resolve("product.product", args["product"])
            domain.append(("product_id", "=", product.id))
        if args.get("vendor"):
            domain.append(("partner_id", "ilike", args["vendor"].strip()))
        if args.get("order"):
            domain.append(("order_id.name", "ilike", args["order"].strip()))
        if args.get("state"):
            domain.append(("order_id.state", "=", args["state"]))
        if args.get("pending_receipt") or args.get("pending_invoice"):
            domain.append(("order_id.state", "=", "purchase"))
        domain += self._ps_date_domain("order_id.date_order", args)
        line_model = self.env["purchase.order.line"]
        limit = self._xtd_ai_limit(args.get("limit"))
        if args.get("pending_receipt") or args.get("pending_invoice"):
            # received/invoiced quantities are computed: filter over a bounded scan
            scan = line_model.search(domain, limit=1000, order="date_planned, id")
            lines = scan
            if args.get("pending_receipt"):
                lines = lines.filtered(lambda ln: ln.qty_received < ln.product_qty)
            if args.get("pending_invoice"):
                lines = lines.filtered(lambda ln: ln.qty_invoiced < ln.qty_received)
            total = len(lines)
            lines = lines[:limit]
        else:
            lines = line_model.search(domain, limit=limit, order="id desc")
            total = (
                line_model.search_count(domain) if len(lines) >= limit else len(lines)
            )
        rows = [self._ps_line_row(ln) for ln in lines]
        return {"data": self._xtd_ai_list(rows, total, limit), "records": lines}

    def _ps_line_row(self, line):
        currency = line.currency_id
        order = line.order_id
        return {
            "id": line.id,
            "order": {"id": order.id, "name": order.name, "state": order.state},
            "vendor": self._ps_partner_ref(order.partner_id),
            "product": (
                {
                    "id": line.product_id.id,
                    "name": self._xtd_ai_text(line.product_id.display_name),
                }
                if line.product_id
                else None
            ),
            "description": self._xtd_ai_text(line.name),
            "qty_ordered": line.product_qty,
            "qty_received": line.qty_received,
            "qty_invoiced": line.qty_invoiced,
            "uom": line.product_uom_id.name,
            "price_unit": self._xtd_ai_money(line.price_unit, currency),
            "discount": line.discount,
            "subtotal": self._xtd_ai_money(line.price_subtotal, currency),
            "date_planned": self._ps_iso(line.date_planned),
            **self._xtd_ai_label({}, line),
        }
