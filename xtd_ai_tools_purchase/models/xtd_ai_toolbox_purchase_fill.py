"""Draft tool: fill an existing draft RFQ from a document (e.g. a PDF received
by mail), the purchase counterpart of ``fill_vendor_bill``."""

from datetime import datetime, time

from odoo import Command, fields, models

from odoo.addons.xtd_ai.models.xtd_ai_policy import max_level
from odoo.addons.xtd_ai.tools import xtd_ai_tool
from odoo.addons.xtd_ai.tools.errors import XtdAiDraftOnlyError, XtdAiToolError

from .xtd_ai_toolbox_purchase import PURCHASE_GROUPS, _obj

_FILL_LINE_SCHEMA = _obj(
    {
        "product_id": {
            "type": "integer",
            "minimum": 1,
            "description": (
                "Id del producto (search_products). Si el producto del documento no "
                "existe en XTD, omítelo y pon la description: la línea queda como "
                "nota para que una persona elija el producto."
            ),
        },
        "description": {
            "type": "string",
            "maxLength": 300,
            "description": (
                "Texto de la línea en el documento; obligatorio sin producto."
            ),
        },
        "quantity": {"type": "number", "minimum": 0.0001, "maximum": 1000000},
        "price_unit": {
            "type": "number",
            "minimum": 0,
            "maximum": 100000000,
            "description": (
                "Precio unitario sin impuestos ni descuento, si el documento lo trae. "
                "Si se omite, XTD usa la tarifa del proveedor."
            ),
        },
        "discount": {
            "type": "number",
            "minimum": 0,
            "maximum": 100,
            "description": (
                "Descuento de la línea en %, tal cual viene en el documento."
            ),
        },
    },
    required=["quantity"],
)

_NEW_VENDOR_SCHEMA = _obj(
    {
        "name": {"type": "string", "minLength": 2, "maxLength": 200},
        "vat": {"type": "string", "maxLength": 40},
        "email": {"type": "string", "maxLength": 200},
        "street": {"type": "string", "maxLength": 200},
        "zip": {"type": "string", "maxLength": 20},
        "city": {"type": "string", "maxLength": 100},
        "country_code": {"type": "string", "minLength": 2, "maxLength": 2},
    },
    required=["name"],
) | {
    "description": (
        "Proveedor que aún no existe en XTD (datos del documento). Úsalo solo con "
        "partner_id 0, tras comprobar con search_partners que no existe: se crea "
        "junto con el pedido al confirmar."
    )
}

_FILL_SCHEMA = _obj(
    {
        "order_id": {
            "type": "integer",
            "minimum": 1,
            "description": "Id del pedido de compra en BORRADOR que se rellena.",
        },
        "partner_id": {
            "type": "integer",
            "minimum": 0,
            "description": (
                "Id del proveedor del documento (search_partners). 0 si no existe en "
                "XTD: entonces pasa sus datos en new_partner."
            ),
        },
        "new_partner": _NEW_VENDOR_SCHEMA,
        "vendor_reference": {
            "type": "string",
            "maxLength": 100,
            "description": (
                "Referencia del proveedor (número de su presupuesto, proforma o "
                "confirmación de pedido), si el documento la trae."
            ),
        },
        "date_planned": {
            "type": "string",
            "format": "date",
            "description": (
                "Fecha prevista de entrega, AAAA-MM-DD, si el documento la trae."
            ),
        },
        "lines": {
            "type": "array",
            "minItems": 1,
            "maxItems": 100,
            "items": _FILL_LINE_SCHEMA,
        },
        "on_existing_lines": {
            "type": "string",
            "enum": ["append", "replace"],
            "description": (
                "Solo si el pedido YA tiene líneas: append las conserva y añade las "
                "nuevas; replace las elimina y deja solo las nuevas. Si no se indica "
                "y hay líneas, la herramienta se rechaza: pregunta al usuario."
            ),
        },
    },
    required=["order_id", "partner_id", "lines"],
)


class XtdAiToolboxPurchase(models.AbstractModel):
    _inherit = "xtd.ai.toolbox.purchase"

    # ------------------------------------------------------------------
    # Fill an existing draft RFQ from a document
    # ------------------------------------------------------------------
    def _ps_fill_target(self, args):
        """The draft RFQ to fill, with the user's own rights (no sudo)."""
        self._ps_require_purchase()
        order = self._xtd_ai_resolve("purchase.order", args["order_id"])
        if order.state != "draft":
            raise XtdAiToolError(
                "forbidden",
                self.env._(
                    "El pedido %s no está en borrador: solo se rellenan borradores. "
                    "Díselo al usuario en una frase.",
                    order.display_name,
                ),
            )
        order.check_access("write")
        return order

    def _xtd_ai_company_fill_purchase_order(self, args):
        """Company of the order (its policy rules the call)."""
        return self._ps_fill_target(args).company_id

    def _xtd_ai_policy_fill_purchase_order(self, args):
        """Always a card (N2 at least): the content comes from an outside document."""
        order = self._ps_fill_target(args)
        self._ps_fill_mode(order, args)
        policy = self.env["xtd.ai.policy"]
        return max_level(policy._xtd_ai_level("create_draft"), "N2")

    def _ps_fill_mode(self, order, args):
        """``None`` if the order has no lines, else ``append`` or ``replace``
        (explicit: with lines and no choice the call is refused)."""
        if not order.order_line:
            return None
        mode = args.get("on_existing_lines")
        if mode not in ("append", "replace"):
            raise XtdAiToolError(
                "validation",
                self.env._(
                    "El pedido %(name)s ya tiene %(count)s líneas. No las toco sin "
                    "permiso: pregunta al usuario si las CONSERVAS y añades las del "
                    "documento (on_existing_lines=append) o las REEMPLAZAS "
                    "(on_existing_lines=replace).",
                    name=order.display_name,
                    count=len(order.order_line),
                ),
            )
        return mode

    def _ps_fill_partner(self, order, args):
        """The vendor of the document: an existing partner or a new one. An order
        that already has lines keeps its vendor (another vendor means another
        order); an empty one, such as the draft an incoming mail creates with a
        provisional vendor, takes the vendor of the document."""
        new = args.get("new_partner")
        if args["partner_id"]:
            if new:
                raise XtdAiToolError(
                    "validation",
                    self.env._(
                        "Pasa partner_id o new_partner (con partner_id 0), no ambos."
                    ),
                )
            partner = self._xtd_ai_resolve("res.partner", args["partner_id"])
        elif new:
            partner = None
        else:
            raise XtdAiToolError(
                "validation",
                self.env._(
                    "Falta el proveedor: pasa su id en partner_id o, si no existe, "
                    "partner_id 0 y sus datos en new_partner."
                ),
            )
        if order.order_line and partner != order.partner_id:
            raise XtdAiToolError(
                "validation",
                self.env._(
                    "El pedido %(name)s ya tiene líneas y es de %(partner)s: no cambio "
                    "de proveedor. Pregunta al usuario si el documento es de otro "
                    "proveedor y, en ese caso, que cree un pedido nuevo.",
                    name=order.display_name,
                    partner=order.partner_id.display_name,
                ),
            )
        if partner is None:
            common = self.env["xtd.ai.toolbox.common"]
            vals = common._xtd_ai_contact_vals(new | {"is_company": True})
            duplicates = common._xtd_ai_find_duplicates(vals)
            if duplicates:
                raise XtdAiToolError(
                    "validation",
                    self.env._(
                        "Ya existe un contacto con ese nombre, NIF o correo: %s. Usa "
                        "su id en partner_id (o pregunta al usuario cuál es).",
                        ", ".join(f"{p.display_name} (id {p.id})" for p in duplicates),
                    ),
                )
            partner = self.env["res.partner"].create(vals | {"supplier_rank": 1})
        return partner

    def _ps_fill_lines(self, args, planned):
        commands = []
        notes = 0
        for index, item in enumerate(args["lines"], start=1):
            description = (item.get("description") or "").strip()
            if item.get("product_id"):
                product = self._xtd_ai_resolve(
                    "product.product",
                    item["product_id"],
                    domain=[("purchase_ok", "=", True)],
                )
                line = {"product_id": product.id, "product_qty": item["quantity"]}
                if item.get("price_unit") is not None:
                    line["price_unit"] = item["price_unit"]
                if item.get("discount"):
                    line["discount"] = item["discount"]
                if planned:
                    line["date_planned"] = planned
            else:
                if not description:
                    raise XtdAiToolError(
                        "validation",
                        self.env._(
                            "Línea %s: sin producto hace falta la description.", index
                        ),
                    )
                # no product in XTD: a note keeps the line for a person to resolve
                text = self.env._(
                    "Sin producto en XTD: %(text)s · cantidad %(qty)s",
                    text=description,
                    qty=item["quantity"],
                )
                if item.get("price_unit") is not None:
                    text += self.env._(" · precio %s", item["price_unit"])
                if item.get("discount"):
                    text += self.env._(" · dto. %s %%", item["discount"])
                line = {"display_type": "line_note", "name": text, "product_qty": 0}
                notes += 1
            commands.append(Command.create(line))
        return commands, notes

    def _ps_fill_apply(self, args):
        """Write the document data on the RFQ. Returns ``(toolbox, order, info)``
        with the toolbox scoped to the order's company. Shared by the tool and its
        preview (which the gateway rolls back)."""
        order = self._ps_fill_target(args)
        scoped = self._xtd_ai_scoped(record=order)
        order = order.with_env(scoped.env)
        mode = scoped._ps_fill_mode(order, args)
        partner = scoped._ps_fill_partner(order, args)
        planned = None
        if args.get("date_planned"):
            planned = datetime.combine(
                fields.Date.from_string(args["date_planned"]), time(12, 0)
            )
        old_lines = order.order_line
        info = {
            "mode": mode,
            "new_partner": not args["partner_id"],
            "previous_partner": order.partner_id,
            "previous": [
                {"name": line.name, "subtotal": line.price_subtotal}
                for line in old_lines
            ],
        }
        if partner != order.partner_id:
            company_order = order.with_company(order.company_id)
            order.write(
                {
                    "partner_id": partner.id,
                    "fiscal_position_id": company_order.env["account.fiscal.position"]
                    ._get_fiscal_position(partner)
                    .id,
                    "payment_term_id": partner.with_company(
                        order.company_id
                    ).property_supplier_payment_term_id.id,
                }
            )
        commands, notes = scoped._ps_fill_lines(args, planned)
        info["notes"] = notes
        if mode == "replace":
            commands = [Command.delete(line.id) for line in old_lines] + commands
        vals = {"order_line": commands}
        if args.get("vendor_reference"):
            vals["partner_ref"] = args["vendor_reference"].strip()
        order.write(vals)
        if order.state != "draft":
            raise XtdAiDraftOnlyError(
                self.env._("El pedido no ha quedado en borrador.")
            )
        return scoped, order, info

    @xtd_ai_tool(
        name="fill_purchase_order",
        title="Rellenar pedido de compra en borrador",
        description=(
            "Rellena un pedido de compra que YA existe y está en BORRADOR "
            "(normalmente vacío y con el documento adjunto, p. ej. el que crea un "
            "correo entrante) con los datos de un documento del proveedor: "
            "proveedor (partner_id de search_partners, o 0 y new_partner si no "
            "existe), vendor_reference, date_planned y líneas (product_id de "
            "search_products, cantidad, price_unit y discount %). Una línea cuyo "
            "producto no existe en XTD va sin product_id y con description: queda "
            "como nota para que una persona elija el producto (no inventes "
            "productos). order_id es el pedido. SIEMPRE pide tarjeta. Si el pedido "
            "ya tiene líneas se rechaza hasta que el usuario decida "
            "on_existing_lines=append o replace, y no cambia su proveedor. No "
            "confirma ni envía nada; para un pedido nuevo usa create_purchase_rfq."
        ),
        input_schema=_FILL_SCHEMA,
        kind="draft",
        skill="compras",
        groups=PURCHASE_GROUPS,
        preview="_preview_fill_purchase_order",
        policy="_xtd_ai_policy_fill_purchase_order",
        company="_xtd_ai_company_fill_purchase_order",
    )
    def tool_fill_purchase_order(self, args):
        scoped, order, info = self._ps_fill_apply(args)
        data = {
            "id": order.id,
            "name": order.name,
            "state": order.state,
            "vendor": scoped._ps_partner_ref(order.partner_id),
            "vendor_reference": scoped._xtd_ai_text(order.partner_ref),
            "lines": len(order.order_line.filtered(lambda line: not line.display_type)),
            "lines_without_product": info["notes"],
            "previous_lines": len(info["previous"]),
            "on_existing_lines": info["mode"],
            "amount_untaxed": scoped._xtd_ai_money(
                order.amount_untaxed, order.currency_id
            ),
        }
        if scoped._xtd_ai_multi():
            data["company"] = order.company_id.name
        records = [order]
        if info["new_partner"]:
            data["new_partner"] = scoped._ps_partner_ref(order.partner_id)
            records.append(order.partner_id)
        return {"data": data, "records": records}

    def _preview_fill_purchase_order(self, args):
        show_company = self._xtd_ai_multi()
        scoped, order, info = self._ps_fill_apply(args)
        currency = order.currency_id
        env = scoped.env
        summary = env._(
            "Rellenar el pedido de compra %(name)s (borrador) de %(vendor)s: "
            "%(count)s líneas, %(amount)s sin impuestos",
            name=order.display_name,
            vendor=order.partner_id.display_name,
            count=len(args["lines"]),
            amount=currency.format(order.amount_untaxed)
            if currency
            else order.amount_untaxed,
        )
        if show_company:
            summary = env._("[%(company)s] ", company=order.company_id.name) + summary
        if order.partner_ref:
            ref = scoped._xtd_ai_text(order.partner_ref)["untrusted_text"]
            summary += env._(". Ref. proveedor «%s»", ref)
        summary += "."
        if info["new_partner"]:
            summary += env._(
                " Crea también el proveedor «%(name)s»%(vat)s.",
                name=order.partner_id.name,
                vat=f" (NIF {order.partner_id.vat})" if order.partner_id.vat else "",
            )
        elif info["previous_partner"] != order.partner_id:
            summary += env._(
                " Cambia el proveedor provisional %s por el del documento.",
                info["previous_partner"].display_name or "-",
            )
        if info["notes"]:
            summary += env._(
                " Atención: %s líneas sin producto en XTD quedan como nota.",
                info["notes"],
            )
        if info["previous"]:
            if info["mode"] == "replace":
                summary += env._(
                    " ATENCIÓN: el pedido ya tenía %s líneas y se REEMPLAZAN.",
                    len(info["previous"]),
                )
            else:
                summary += env._(
                    " El pedido ya tenía %s líneas, que se conservan.",
                    len(info["previous"]),
                )
        lines = [
            {
                "product": scoped._xtd_ai_text(line.product_id.display_name)
                if line.product_id
                else None,
                "description": scoped._xtd_ai_text(line.name),
                "quantity": line.product_qty,
                "price_unit": scoped._xtd_ai_money(line.price_unit, currency),
                "discount": line.discount,
                "subtotal": scoped._xtd_ai_money(line.price_subtotal, currency),
            }
            for line in order.order_line
        ]
        return {
            "summary": summary,
            "lines": lines,
            "on_existing_lines": info["mode"],
            "amount_untaxed": scoped._xtd_ai_money(order.amount_untaxed, currency),
        }
