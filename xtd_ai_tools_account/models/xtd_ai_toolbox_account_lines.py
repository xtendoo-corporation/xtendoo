"""Read-only tool: invoice lines across invoices."""

from odoo import models

from odoo.addons.xtd_ai.tools import xtd_ai_tool

from .xtd_ai_toolbox_account import (
    _ALL_TYPES,
    _COMPANY,
    _DATE,
    _MOVE_TYPES,
    _READ_GROUPS,
    _obj,
)


class XtdAiToolboxAccount(models.AbstractModel):
    _inherit = "xtd.ai.toolbox.account"

    @xtd_ai_tool(
        name="search_invoice_lines",
        title="Buscar líneas de facturas",
        description=(
            "Lista líneas de factura de todas las facturas a la vez, filtrando por "
            "producto, contacto, tipo (cliente o proveedor, factura o rectificativa), "
            "estado de la factura y rango de fechas de factura. Por línea devuelve "
            "factura, contacto, fecha, producto, cantidad, precio unitario, "
            "descuento, impuestos y subtotal. Úsala para preguntas como «a qué "
            "precio me facturó este proveedor este producto». Para una factura "
            "completa usa get_invoice. Cubre las compañías activas del usuario; con "
            "`company` filtra por una. Solo lectura."
        ),
        input_schema=_obj(
            {
                "product": {
                    "type": "string",
                    "maxLength": 100,
                    "description": "Nombre, referencia o id del producto.",
                },
                "partner_query": {
                    "type": "string",
                    "minLength": 2,
                    "maxLength": 100,
                    "description": "Texto del nombre del contacto.",
                },
                "move_type": {
                    "type": "string",
                    "enum": list(_MOVE_TYPES),
                    "description": "customer_invoice, customer_refund, vendor_bill "
                    "o vendor_refund. Si se omite, todos.",
                },
                "state": {"type": "string", "enum": ["draft", "posted", "cancel"]},
                "invoice_date_from": _DATE,
                "invoice_date_to": _DATE,
                "company": _COMPANY,
                "limit": {"type": "integer", "minimum": 1, "maximum": 200},
            }
        ),
        kind="read",
        skill="contabilidad",
        groups=_READ_GROUPS,
    )
    def tool_search_invoice_lines(self, args):
        types = (
            [_MOVE_TYPES[args["move_type"]]] if args.get("move_type") else _ALL_TYPES
        )
        domain = [
            ("display_type", "=", "product"),
            ("move_id.move_type", "in", types),
        ] + self._xtd_ai_company_domain(args)
        if args.get("product"):
            product = self._xtd_ai_resolve("product.product", args["product"])
            domain.append(("product_id", "=", product.id))
        if args.get("partner_query"):
            domain.append(("partner_id", "ilike", args["partner_query"].strip()))
        if args.get("state"):
            domain.append(("move_id.state", "=", args["state"]))
        if args.get("invoice_date_from"):
            domain.append(("move_id.invoice_date", ">=", args["invoice_date_from"]))
        if args.get("invoice_date_to"):
            domain.append(("move_id.invoice_date", "<=", args["invoice_date_to"]))
        line_model = self.env["account.move.line"]
        limit = self._xtd_ai_limit(args.get("limit"))
        lines = line_model.search(domain, limit=limit, order="date desc, id desc")
        total = line_model.search_count(domain) if len(lines) >= limit else len(lines)
        rows = []
        for line in lines:
            move = line.move_id
            currency = line.currency_id
            rows.append(
                {
                    "id": line.id,
                    "invoice": {
                        "id": move.id,
                        "name": move.name,
                        "move_type": move.move_type,
                        "state": move.state,
                        "date": str(move.invoice_date) if move.invoice_date else None,
                    },
                    "partner": (
                        {
                            "id": line.partner_id.id,
                            "name": self._xtd_ai_text(line.partner_id.display_name),
                        }
                        if line.partner_id
                        else None
                    ),
                    "product": (
                        {
                            "id": line.product_id.id,
                            "name": self._xtd_ai_text(line.product_id.display_name),
                        }
                        if line.product_id
                        else None
                    ),
                    "description": self._xtd_ai_text(line.name),
                    "quantity": line.quantity,
                    "price_unit": self._xtd_ai_money(line.price_unit, currency),
                    "discount": line.discount,
                    "taxes": [t.name for t in line.tax_ids],
                    "subtotal": self._xtd_ai_money(line.price_subtotal, currency),
                    **self._xtd_ai_label({}, line),
                }
            )
        return {"data": self._xtd_ai_list(rows, total, limit), "records": lines}
