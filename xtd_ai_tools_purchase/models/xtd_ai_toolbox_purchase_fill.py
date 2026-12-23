"""Fill an empty draft request for quotation with the data of a vendor document."""

from odoo import Command, models

from odoo.addons.xtd_ai.models.xtd_ai_policy import max_level
from odoo.addons.xtd_ai.tools import xtd_ai_tool
from odoo.addons.xtd_ai.tools.errors import XtdAiDraftOnlyError, XtdAiToolError

from .xtd_ai_toolbox_purchase import PURCHASE_GROUPS, _obj

_TEXT = {"type": "string", "maxLength": 500}


class XtdAiToolboxPurchase(models.AbstractModel):
    _inherit = "xtd.ai.toolbox.purchase"

    def _xtd_ai_rfq_target(self, args):
        """The empty draft order to fill, with the user's own rights (no sudo)."""
        self._ps_require_purchase()
        order = self._xtd_ai_resolve("purchase.order", args["order_id"])
        if order.state != "draft" or order.order_line:
            raise XtdAiToolError(
                "forbidden",
                self.env._(
                    "Solo se rellenan solicitudes en borrador y sin líneas: %s no lo "
                    "es.",
                    order.name,
                ),
            )
        order.check_access("write")
        return order

    def _xtd_ai_company_fill_purchase_rfq(self, args):
        return self._xtd_ai_rfq_target(args).company_id

    def _xtd_ai_policy_fill_purchase_rfq(self, args):
        """Always a card (N2 at least): the data comes from an outside document."""
        self._xtd_ai_rfq_target(args)
        policy = self.env["xtd.ai.policy"]
        return max_level(policy._xtd_ai_level("create_draft"), "N2")

    def _xtd_ai_rfq_fill_apply(self, args):
        """Write the document data on the order. Returns ``(toolbox, order)``;
        shared by the tool and its preview (which the gateway rolls back)."""
        order = self._xtd_ai_rfq_target(args)
        scoped = self._xtd_ai_scoped(args, record=order)
        order = order.with_env(scoped.env)
        if not args["partner_id"]:
            raise XtdAiToolError(
                "validation",
                self.env._(
                    "El proveedor no existe y esta herramienta no lo crea: lo hará "
                    "una persona. No rellenes la solicitud."
                ),
            )
        partner = scoped._xtd_ai_resolve("res.partner", args["partner_id"])
        if partner != order.partner_id:
            # only the provisional vendor of a mail can be replaced
            if not order.xtd_ai_mail_po_state:
                raise XtdAiToolError(
                    "validation",
                    self.env._(
                        "La solicitud %(name)s es de %(partner)s: no cambio de "
                        "proveedor.",
                        name=order.name,
                        partner=order.partner_id.display_name,
                    ),
                )
            order.partner_id = partner
            order.onchange_partner_id()
        if args.get("currency"):
            currency = scoped.env["res.currency"].search(
                [("name", "=ilike", args["currency"].strip())], limit=1
            )
            if not currency:
                raise XtdAiToolError(
                    "validation",
                    self.env._("La moneda %s no está activa.", args["currency"]),
                )
            order.currency_id = currency
        if args.get("vendor_reference"):
            order.partner_ref = args["vendor_reference"].strip()
        commands, prices = [], []
        for index, line in enumerate(args["lines"], 1):
            if not line.get("product_id"):
                commands.append(
                    Command.create(
                        {
                            "display_type": "line_note",
                            "product_qty": 0,
                            "name": self._xtd_ai_rfq_unknown_line(line),
                        }
                    )
                )
                continue
            product = scoped._xtd_ai_resolve(
                "product.product",
                line["product_id"],
                domain=[("purchase_ok", "=", True)],
            )
            vals = {
                "product_id": product.id,
                "product_qty": line["quantity"],
                "name": line["description"].strip(),
            }
            if str(line.get("tax") or "").strip():
                tax = scoped.env["xtd.ai.toolbox.account"]._xtd_ai_line_tax(
                    line["tax"], "in_invoice", index
                )
                vals["tax_ids"] = [
                    Command.set(order.fiscal_position_id.map_tax(tax).ids)
                ]
            if args.get("date_planned"):
                vals["date_planned"] = f"{args['date_planned']} 12:00:00"
            commands.append(Command.create(vals))
            prices.append(
                {"price_unit": line["price_unit"], "discount": line.get("discount", 0)}
            )
        order.write({"order_line": commands})
        # after the create: the price of the document, never the vendor pricelist
        lines = order.order_line.filtered(lambda ln: not ln.display_type)
        for order_line, price in zip(lines.sorted("id"), prices, strict=True):
            order_line.write(price)
        if order.state != "draft":
            raise XtdAiDraftOnlyError(
                self.env._("La solicitud no ha quedado en borrador.")
            )
        return scoped, order

    def _xtd_ai_rfq_unknown_line(self, line):
        text = self.env._(
            "Producto no reconocido: %(description)s. Cantidad %(quantity)s, precio "
            "%(price)s",
            description=line["description"].strip(),
            quantity=f"{line['quantity']:g}",
            price=f"{line['price_unit']:g}",
        )
        if line.get("discount"):
            text += self.env._(", descuento %s %%", f"{line['discount']:g}")
        if line.get("tax"):
            text += self.env._(", impuesto %s", line["tax"])
        return text

    @xtd_ai_tool(
        name="fill_purchase_rfq",
        title="Rellenar solicitud de presupuesto en borrador",
        description=(
            "Rellena una solicitud de presupuesto que YA existe, en BORRADOR y sin "
            "líneas (normalmente con el presupuesto, proforma o confirmación del "
            "proveedor adjunto) con los datos del documento. order_id es la "
            "solicitud; partner_id el proveedor (de search_partners, o 0 y "
            "new_partner si no existe: no se crea). Cada línea: product_id (de "
            "search_products, 0 si no existe: queda como nota, no se crea), "
            "description, quantity, price_unit, discount % y tax (IVA %) solo si el "
            "documento los trae. vendor_reference: número del documento; currency: "
            "código ISO; date_planned: entrega prevista. No inventes nada. SIEMPRE "
            "pide tarjeta. No confirma ni envía."
        ),
        input_schema=_obj(
            {
                "order_id": {"type": "integer", "minimum": 1},
                "partner_id": {"type": "integer", "minimum": 0},
                "new_partner": _obj({"name": _TEXT, "vat": _TEXT}, required=["name"]),
                "vendor_reference": {"type": "string", "maxLength": 100},
                "currency": {"type": "string", "maxLength": 3},
                "date_planned": {"type": "string", "format": "date"},
                "lines": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 50,
                    "items": _obj(
                        {
                            "product_id": {"type": "integer", "minimum": 0},
                            "description": {**_TEXT, "minLength": 1},
                            "quantity": {"type": "number", "minimum": 0.0001},
                            "price_unit": {"type": "number", "minimum": 0},
                            "discount": {
                                "type": "number",
                                "minimum": 0,
                                "maximum": 100,
                            },
                            "tax": {"type": "string", "maxLength": 100},
                        },
                        required=[
                            "product_id",
                            "description",
                            "quantity",
                            "price_unit",
                        ],
                    ),
                },
            },
            required=["order_id", "partner_id", "lines"],
        ),
        kind="draft",
        skill="compras",
        groups=PURCHASE_GROUPS,
        preview="_xtd_ai_preview_fill_purchase_rfq",
        policy="_xtd_ai_policy_fill_purchase_rfq",
        company="_xtd_ai_company_fill_purchase_rfq",
    )
    def tool_fill_purchase_rfq(self, args):
        _scoped, order = self._xtd_ai_rfq_fill_apply(args)
        data = self._ps_order_row(order)
        data["lines_count"] = len(order.order_line)
        return {"data": data, "records": order}

    def _xtd_ai_preview_fill_purchase_rfq(self, args):
        scoped, order = self._xtd_ai_rfq_fill_apply(args)
        summary = scoped.env._(
            "Rellenar %(name)s para %(vendor)s: %(count)s líneas, %(amount)s sin "
            "impuestos (borrador)",
            name=order.name,
            vendor=order.partner_id.display_name,
            count=len(order.order_line),
            amount=f"{order.amount_untaxed:,.2f} {order.currency_id.name}",
        )
        unknown = len(order.order_line.filtered("display_type"))
        if unknown:
            summary += scoped.env._(
                " Atención: %s productos no reconocidos quedan como nota.", unknown
            )
        lines = [
            {
                "description": scoped._xtd_ai_text(line.name),
                "quantity": line.product_qty,
                "price_unit": scoped._xtd_ai_money(line.price_unit, order.currency_id),
            }
            for line in order.order_line
        ]
        return {"summary": summary, "lines": lines}
