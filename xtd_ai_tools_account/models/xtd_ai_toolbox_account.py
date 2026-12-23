import re
from datetime import timedelta

from odoo import Command, fields, models

from odoo.addons.xtd_ai.models.xtd_ai_policy import max_level
from odoo.addons.xtd_ai.tools import xtd_ai_tool
from odoo.addons.xtd_ai.tools.errors import XtdAiDraftOnlyError, XtdAiToolError

_READ_GROUPS = ["account.group_account_invoice", "account.group_account_readonly"]
_WRITE_GROUPS = ["account.group_account_invoice"]
# Manual journal entries are for accountants, not for invoicing-only users
_ENTRY_GROUPS = ["account.group_account_user", "account.group_account_manager"]

_MOVE_TYPES = {
    "customer_invoice": "out_invoice",
    "customer_refund": "out_refund",
    "vendor_bill": "in_invoice",
    "vendor_refund": "in_refund",
}
_ALL_TYPES = list(_MOVE_TYPES.values())
_UNPAID_STATES = ("not_paid", "partial", "blocked")
_BUCKETS = ["not_due", "d1_30", "d31_60", "d61_90", "d90_plus"]


def _obj(properties, required=()):
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


_DATE = {"type": "string", "format": "date"}
_COMPANY = {
    "type": "string",
    "maxLength": 100,
    "description": (
        "Compañía (id o nombre) entre las activas del usuario. Omítela para ver todas."
    ),
}

_LINE_SCHEMA = _obj(
    {
        "product_id": {
            "type": "integer",
            "minimum": 1,
            "description": (
                "Id del producto (search_products). Opcional si hay description."
            ),
        },
        "description": {
            "type": "string",
            "maxLength": 300,
            "description": "Descripción de la línea; obligatoria si no hay producto.",
        },
        "quantity": {"type": "number", "minimum": 0.0001, "maximum": 1000000},
        "price_unit": {
            "type": "number",
            "minimum": 0,
            "maximum": 100000000,
            "description": (
                "Precio unitario sin impuestos ni descuento. Si se omite se usa el del "
                "producto."
            ),
        },
        "discount": {
            "type": "number",
            "minimum": 0,
            "maximum": 100,
            "description": (
                "Descuento de la línea en % (p. ej. 30). Pásalo tal cual viene en el "
                "documento; no lo restes del precio."
            ),
        },
        "tax": {
            "type": "string",
            "maxLength": 60,
            "description": (
                'IVA de la línea: porcentaje (p. ej. "21") o nombre exacto del '
                "impuesto. Obligatorio en líneas sin producto si el documento trae "
                "impuestos; con producto, omítelo para usar el del producto."
            ),
        },
    },
    required=["quantity"],
)

_NEW_PARTNER_SCHEMA = _obj(
    {
        "name": {"type": "string", "minLength": 2, "maxLength": 200},
        "vat": {"type": "string", "maxLength": 40},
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
        "junto con la factura al confirmar."
    )
}


def _invoice_schema(partner_label, vendor=False):
    """Schema of the draft invoice tools.

    Vendor bills require the supplier's invoice number and date: every supplier
    invoice has them, and with strict tool use a required field always arrives
    (a small model tends to leave optional ones out, even after an error).
    """
    schema = _obj(
        {
            "partner_id": {
                "type": "integer",
                "minimum": 1,
                "description": f"Id del {partner_label} (search_partners).",
            },
            "lines": {
                "type": "array",
                "minItems": 1,
                "maxItems": 50,
                "items": _LINE_SCHEMA,
            },
            "invoice_date": _DATE
            | {
                "description": (
                    "Fecha de la factura (YYYY-MM-DD). Obligatoria si la factura de "
                    "proveedor se prepara a partir de un documento adjunto: léela "
                    "del documento."
                )
            },
            "invoice_date_due": _DATE
            | {
                "description": (
                    "Fecha de vencimiento (YYYY-MM-DD) si el documento la indica: "
                    "léela del documento. Si se da, manda sobre el plazo de pago del "
                    "contacto. Si no, XTD la calcula."
                )
            },
            "ref": {
                "type": "string",
                "maxLength": 100,
                "description": (
                    "En facturas de proveedor: número de la factura del proveedor, "
                    "obligatorio si se parte de un documento adjunto (léelo del "
                    "documento). En facturas de cliente: referencia del cliente, "
                    "opcional."
                ),
            },
            "company": _COMPANY,
            "attachment_id": {
                "type": "integer",
                "minimum": 1,
                "description": (
                    "Id del adjunto del chat (el documento original) que quedará "
                    "adjunto al borrador. Opcional."
                ),
            },
        },
        required=["partner_id", "lines"],
    )
    if vendor:
        schema["required"] = ["partner_id", "lines", "ref", "invoice_date"]
        props = schema["properties"]
        props["partner_id"] = {
            "type": "integer",
            "minimum": 0,
            "description": (
                "Id del proveedor (search_partners). 0 si no existe en XTD: entonces "
                "pasa sus datos en new_partner."
            ),
        }
        props["new_partner"] = _NEW_PARTNER_SCHEMA
        props["ref"] = props["ref"] | {
            "description": (
                "Número de la factura del proveedor, tal como aparece en ella "
                "(obligatorio). Si el usuario no lo da y no hay documento, "
                "pregúntaselo."
            )
        }
        props["invoice_date"] = props["invoice_date"] | {
            "description": (
                "Fecha de la factura del proveedor, YYYY-MM-DD (obligatoria). Léela "
                "del documento; si no hay documento, pregúntala al usuario."
            )
        }
    return schema


_MOVE_REF_SCHEMA = _obj(
    {
        "invoice_id": {
            "type": "integer",
            "minimum": 1,
            "description": "Id de la factura o del asiento.",
        },
        "number": {
            "type": "string",
            "minLength": 2,
            "maxLength": 100,
            "description": "Número de la factura o del asiento, si no se conoce el id.",
        },
        "company": _COMPANY,
    }
)

_ENTRY_LINE_SCHEMA = _obj(
    {
        "account": {
            "type": "string",
            "minLength": 1,
            "maxLength": 20,
            "description": "Código de la cuenta contable, p. ej. 629000.",
        },
        "label": {"type": "string", "maxLength": 200},
        "debit": {"type": "number", "minimum": 0, "maximum": 1000000000},
        "credit": {"type": "number", "minimum": 0, "maximum": 1000000000},
        "partner_id": {
            "type": "integer",
            "minimum": 0,
            "description": (
                "Contacto del apunte: solo un id que el usuario haya pedido y hayas "
                "obtenido con search_partners. Omítelo o pon 0 si no hay contacto."
            ),
        },
    },
    required=["account", "debit", "credit"],
)


_FILL_LINE_SCHEMA = _LINE_SCHEMA | {
    "properties": _LINE_SCHEMA["properties"]
    | {
        "description": {
            "type": "string",
            "minLength": 1,
            "maxLength": 300,
            "description": (
                "Concepto de la línea tal como aparece en el documento (obligatorio, "
                "también si hay product_id). Cópialo; no lo inventes."
            ),
        }
    },
    "required": ["description", "quantity"],
}


def _fill_schema():
    """Schema of ``fill_vendor_bill``: the data of a vendor bill read from a document
    plus the invoice to fill. The company is the invoice's, and the document already
    hangs from the invoice (no ``attachment_id``)."""
    schema = _invoice_schema("proveedor", vendor=True)
    properties = {
        key: value
        for key, value in schema["properties"].items()
        if key not in ("company", "attachment_id")
    }
    schema["properties"] = {
        "move_id": {
            "type": "integer",
            "minimum": 1,
            "description": (
                "Id de la factura de proveedor en BORRADOR que se rellena (la que "
                "el usuario tiene abierta: get_invoice o el id de la pantalla)."
            ),
        },
        **properties,
        # read from a document: every line has a concept there, and only a
        # required key is sure to arrive (the model omits optional ones)
        "lines": properties["lines"] | {"items": _FILL_LINE_SCHEMA},
        "on_existing_lines": {
            "type": "string",
            "enum": ["append", "replace"],
            "description": (
                "Solo si la factura YA tiene líneas: append las conserva y añade las "
                "nuevas; replace las elimina y deja solo las nuevas. Si no se indica "
                "y hay líneas, la herramienta se rechaza: pregunta al usuario."
            ),
        },
    }
    schema["required"] = ["move_id", *schema["required"]]
    return schema


_FILL_SCHEMA = _fill_schema()


class XtdAiToolboxAccount(models.AbstractModel):
    _name = "xtd.ai.toolbox.account"
    _inherit = "xtd.ai.toolbox"
    _description = "AI tools: accounting"

    _xtd_ai_skills = {"contabilidad": "data/skills/contabilidad.md"}
    # area of the request (§6.5): models of the screen and words of the message
    _xtd_ai_skill_hints = {
        "contabilidad": {
            "models": ("account.move", "account.move.line", "account.payment"),
            "words": (
                "factura",
                "facturar",
                "abono",
                "rectificativa",
                "asiento",
                "apunte",
                "contabil",
                "cobro",
                "cobrar",
                "pago",
                "pagar",
                "vencid",
                "deuda",
                "iva",
                "inv/",
            ),
        }
    }

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _xtd_ai_today(self):
        return fields.Date.context_today(self)

    def _xtd_ai_partner_ref(self, partner):
        if not partner:
            return None
        return {"id": partner.id, "name": self._xtd_ai_text(partner.name)}

    def _xtd_ai_invoice_row(self, move, today):
        company_currency = move.currency_id
        overdue = bool(
            move.state == "posted"
            and move.payment_state in _UNPAID_STATES
            and move.invoice_date_due
            and move.invoice_date_due < today
        )
        return {
            "id": move.id,
            "number": move.name if move.name and move.name != "/" else None,
            "move_type": move.move_type,
            "state": move.state,
            "payment_state": move.payment_state,
            "partner": self._xtd_ai_partner_ref(move.partner_id),
            "invoice_date": str(move.invoice_date) if move.invoice_date else None,
            "due_date": str(move.invoice_date_due) if move.invoice_date_due else None,
            "ref": self._xtd_ai_text(move.ref),
            "amount_untaxed": self._xtd_ai_money(move.amount_untaxed, company_currency),
            "amount_total": self._xtd_ai_money(move.amount_total, company_currency),
            "amount_residual": self._xtd_ai_money(
                move.amount_residual, company_currency
            ),
            "overdue": overdue,
            "days_overdue": (today - move.invoice_date_due).days if overdue else 0,
            **self._xtd_ai_label({}, move),
        }

    # ------------------------------------------------------------------
    # Multi-company (results span env.companies; never wider)
    # ------------------------------------------------------------------
    def _xtd_ai_multi(self):
        return len(self.env.companies) > 1

    def _xtd_ai_company(self, args):
        """Company named in ``args["company"]`` (id or name), resolved ONLY among the
        user's active companies (``env.companies``). Empty recordset if not given."""
        companies = self.env.companies
        value = args.get("company")
        if value is None or value is False or str(value).strip() == "":
            return companies.browse()
        text = str(value).strip()
        if re.fullmatch(r"\d{1,12}", text):
            found = companies.filtered(lambda c: c.id == int(text))
        else:
            low = text.lower()
            found = companies.filtered(lambda c: (c.name or "").lower() == low)
            if not found:
                found = companies.filtered(lambda c: low in (c.name or "").lower())
        if len(found) > 1:
            raise XtdAiToolError(
                "ambiguous",
                self.env._(
                    "Hay varias compañías activas que coinciden con «%s». Indica el "
                    "id.",
                    text,
                ),
                data={"candidates": [{"id": c.id, "name": c.name} for c in found]},
            )
        if not found:
            raise XtdAiToolError(
                "not_found",
                self.env._(
                    "No hay ninguna compañía activa «%(name)s». Compañías activas: "
                    "%(names)s.",
                    name=text,
                    names=", ".join(companies.mapped("name")),
                ),
            )
        return found

    def _xtd_ai_company_domain(self, args, field="company_id"):
        company = self._xtd_ai_company(args)
        return [(field, "in", company.ids)] if company else []

    def _xtd_ai_split_companies(self, args):
        """Companies to split aggregates by: empty unless several are active and no
        ``company`` filter was given."""
        if self._xtd_ai_company(args) or not self._xtd_ai_multi():
            return self.env["res.company"]
        return self.env.companies

    def _xtd_ai_label(self, row, record):
        """Add ``company`` to a row when the user has several active companies."""
        if self._xtd_ai_multi() and "company_id" in record._fields:
            row["company"] = record.company_id.name or None
        return row

    def _xtd_ai_scoped(self, args=None, record=None):
        """Toolbox whose env only sees the target company (for drafts): the requested
        one, the company of ``record`` or the first active one. Only narrows."""
        requested = self._xtd_ai_company(args or {})  # validates even with one company
        if not self._xtd_ai_multi():
            return self
        company = (
            requested
            or (record.company_id if record is not None and record.company_id else None)
            or self.env.company
        )
        return self.with_context(allowed_company_ids=[company.id])

    # ------------------------------------------------------------------
    # Read tools
    # ------------------------------------------------------------------
    @xtd_ai_tool(
        name="search_invoices",
        title="Buscar facturas",
        description=(
            "Busca facturas y rectificativas de cliente o de proveedor. Filtra por "
            "tipo "
            "(move_type), estado (borrador, publicada, cancelada), estado de pago, "
            "contacto, "
            "rango de fecha de factura o de vencimiento, solo vencidas e importe "
            "total. Devuelve "
            "por factura: id, número, tipo, estado, pago, contacto, fechas, importes "
            "sin y con "
            "impuestos, pendiente y días de vencimiento. Úsala para listar o "
            "localizar facturas; "
            "para el detalle de una usa get_invoice y para totales por contacto "
            "receivables_payables_summary. Cubre todas las compañías activas del "
            "usuario; con `company` filtra por una; cada factura indica su compañía "
            "si hay varias. Solo lectura."
        ),
        input_schema=_obj(
            {
                "move_type": {
                    "type": "string",
                    "enum": list(_MOVE_TYPES),
                    "description": "customer_invoice, customer_refund, vendor_bill o "
                    "vendor_refund. "
                    "Si se omite, todos.",
                },
                "state": {"type": "string", "enum": ["draft", "posted", "cancel"]},
                "payment_state": {
                    "type": "string",
                    "enum": [
                        "not_paid",
                        "in_payment",
                        "paid",
                        "partial",
                        "reversed",
                        "blocked",
                    ],
                },
                "partner_id": {"type": "integer", "minimum": 1},
                "partner_query": {
                    "type": "string",
                    "minLength": 2,
                    "maxLength": 100,
                    "description": (
                        "Texto del nombre del contacto, si no se conoce su id."
                    ),
                },
                "invoice_date_from": _DATE,
                "invoice_date_to": _DATE,
                "due_date_from": _DATE,
                "due_date_to": _DATE,
                "overdue_only": {
                    "type": "boolean",
                    "description": (
                        "Solo publicadas, no pagadas y con vencimiento anterior a hoy."
                    ),
                },
                "min_amount": {
                    "type": "number",
                    "description": "Importe total mínimo (con impuestos).",
                },
                "max_amount": {
                    "type": "number",
                    "description": "Importe total máximo (con impuestos).",
                },
                "has_attachment": {
                    "type": "boolean",
                    "description": (
                        "true: solo facturas con algún documento adjunto (p. ej. el "
                        "PDF del proveedor); false: solo las que no tienen ninguno."
                    ),
                },
                "company": _COMPANY,
                "limit": {"type": "integer", "minimum": 1, "maximum": 200},
            }
        ),
        kind="read",
        skill="contabilidad",
        groups=_READ_GROUPS,
    )
    def tool_search_invoices(self, args):
        move_model = self.env["account.move"]
        today = self._xtd_ai_today()
        types = (
            [_MOVE_TYPES[args["move_type"]]] if args.get("move_type") else _ALL_TYPES
        )
        domain = [("move_type", "in", types)] + self._xtd_ai_company_domain(args)
        if args.get("state"):
            domain.append(("state", "=", args["state"]))
        if args.get("payment_state"):
            domain.append(("payment_state", "=", args["payment_state"]))
        if args.get("partner_id"):
            partner = self._xtd_ai_resolve("res.partner", args["partner_id"])
            domain.append(("partner_id", "child_of", partner.commercial_partner_id.id))
        if args.get("partner_query"):
            domain.append(("partner_id", "ilike", args["partner_query"].strip()))
        for key, field, operator in (
            ("invoice_date_from", "invoice_date", ">="),
            ("invoice_date_to", "invoice_date", "<="),
            ("due_date_from", "invoice_date_due", ">="),
            ("due_date_to", "invoice_date_due", "<="),
        ):
            if args.get(key):
                domain.append((field, operator, args[key]))
        if args.get("overdue_only"):
            domain += [
                ("state", "=", "posted"),
                ("payment_state", "in", list(_UNPAID_STATES)),
                ("invoice_date_due", "<", today),
            ]
        if "min_amount" in args:
            domain.append(("amount_total", ">=", args["min_amount"]))
        if "max_amount" in args:
            domain.append(("amount_total", "<=", args["max_amount"]))
        if "has_attachment" in args:
            operator = "!=" if args["has_attachment"] else "="
            domain.append(("attachment_ids", operator, False))
        limit = self._xtd_ai_limit(args.get("limit"))
        moves = move_model.search(
            domain, limit=limit, order="invoice_date desc, id desc"
        )
        total = move_model.search_count(domain) if len(moves) >= limit else len(moves)
        rows = [self._xtd_ai_invoice_row(m, today) for m in moves]
        return {"data": self._xtd_ai_list(rows, total, limit), "records": moves}

    # ------------------------------------------------------------------
    @xtd_ai_tool(
        name="get_invoice",
        title="Detalle de una factura",
        description=(
            "Devuelve una factura o rectificativa completa: cabecera (contacto, "
            "estado, pago, "
            "fechas, referencia), líneas (producto, descripción, cantidad, precio, "
            "descuento, "
            "impuestos, subtotal y total) y totales (sin impuestos, impuestos, total, "
            "pendiente). "
            "Identifícala con invoice_id (de search_invoices) o con su número, p. ej. "
            "INV/2026/00001; "
            "`company` desambigua números repetidos entre compañías activas. No "
            "modifica datos."
        ),
        input_schema=_obj(
            {
                "invoice_id": {"type": "integer", "minimum": 1},
                "number": {
                    "type": "string",
                    "minLength": 2,
                    "maxLength": 100,
                    "description": "Número de la factura, si no se conoce el id.",
                },
                "company": _COMPANY,
            }
        ),
        kind="read",
        skill="contabilidad",
        groups=_READ_GROUPS,
    )
    def tool_get_invoice(self, args):
        if not args.get("invoice_id") and not args.get("number"):
            raise XtdAiToolError(
                "validation", self.env._("Indica invoice_id o el número de la factura.")
            )
        move = self._xtd_ai_resolve(
            "account.move",
            args.get("invoice_id") or args["number"],
            domain=[("move_type", "in", _ALL_TYPES)]
            + self._xtd_ai_company_domain(args),
        )
        today = self._xtd_ai_today()
        currency = move.currency_id
        data = self._xtd_ai_invoice_row(move, today)
        data.update(
            {
                "payment_reference": self._xtd_ai_text(move.payment_reference),
                "currency": currency.name,
                "amount_tax": self._xtd_ai_money(move.amount_tax, currency),
            }
        )
        product_lines = move.invoice_line_ids.filtered(
            lambda line: line.display_type == "product"
        )
        rows = [
            {
                "id": line.id,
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
                "total": self._xtd_ai_money(line.price_total, currency),
            }
            for line in product_lines
        ]
        data["lines"] = self._xtd_ai_list(rows, limit=100)
        return {"data": data, "records": move}

    @xtd_ai_tool(
        name="get_journal_entry",
        title="Asiento contable",
        description=(
            "Devuelve el asiento contable de una factura, rectificativa o asiento "
            "manual: sus apuntes con cuenta (código y nombre), concepto, contacto, "
            "impuesto, debe y haber en la moneda de la compañía, y los totales. En "
            "borrador el asiento es provisional: no tiene efecto contable hasta que "
            "el usuario lo publica. Identifícalo con invoice_id (id del asiento o la "
            "factura) o con su número. Para llevar al usuario a los apuntes en "
            "pantalla usa open_journal_entry. No modifica datos."
        ),
        input_schema=_MOVE_REF_SCHEMA,
        kind="read",
        skill="contabilidad",
        groups=_READ_GROUPS,
    )
    def tool_get_journal_entry(self, args):
        move = self._xtd_ai_entry_move(args)
        currency = move.company_currency_id
        lines = move.line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        )
        rows = [
            {
                "id": line.id,
                "account": {
                    "code": line.account_id.code,
                    "name": self._xtd_ai_text(line.account_id.name),
                },
                "label": self._xtd_ai_text(line.name),
                "partner": self._xtd_ai_text(line.partner_id.display_name)
                if line.partner_id
                else None,
                "tax": line.tax_line_id.name or None,
                "taxes": [t.name for t in line.tax_ids],
                "debit": self._xtd_ai_money(line.debit, currency),
                "credit": self._xtd_ai_money(line.credit, currency),
            }
            for line in lines
        ]
        data = {
            "id": move.id,
            "name": move.name or False,
            "ref": self._xtd_ai_text(move.ref),
            "state": move.state,
            "provisional": move.state == "draft",
            "journal": move.journal_id.name,
            "date": str(move.date) if move.date else False,
            "currency": currency.name,
            "lines": self._xtd_ai_list(rows, limit=200),
            "total_debit": self._xtd_ai_money(sum(lines.mapped("debit")), currency),
            "total_credit": self._xtd_ai_money(sum(lines.mapped("credit")), currency),
        }
        return {"data": data, "records": move}

    def _xtd_ai_entry_move(self, args):
        """The invoice or journal entry named by ``invoice_id`` or ``number``."""
        if not args.get("invoice_id") and not args.get("number"):
            raise XtdAiToolError(
                "validation",
                self.env._("Indica invoice_id o el número de la factura o el asiento."),
            )
        return self._xtd_ai_resolve(
            "account.move",
            args.get("invoice_id") or args["number"],
            domain=[("move_type", "in", [*_ALL_TYPES, "entry"])]
            + self._xtd_ai_company_domain(args),
        )

    @xtd_ai_tool(
        name="open_journal_entry",
        title="Abrir el asiento en pantalla",
        description=(
            "Lleva al usuario a los apuntes contables (el asiento) de una factura o "
            "asiento en Contabilidad: la pantalla se abre sola al terminar tu "
            "respuesta. Úsala cuando pida ver, abrir o ir al asiento («enséñamelo», "
            "«llévame al asiento»). Identifícalo con invoice_id o su número. No "
            "modifica datos."
        ),
        input_schema=_MOVE_REF_SCHEMA,
        kind="read",
        skill="contabilidad",
        groups=_READ_GROUPS,
    )
    def tool_open_journal_entry(self, args):
        move = self._xtd_ai_entry_move(args)
        name = move.name if move.name and move.name != "/" else move.display_name
        return {
            "data": {"id": move.id, "name": name, "opened": True},
            "records": [
                {
                    "model": "account.move",
                    "id": move.id,
                    "name": self.env._("Asiento %s", name)[:100],
                    "view": "journal_items",
                    "navigate": True,
                }
            ],
        }

    @xtd_ai_tool(
        name="create_journal_entry",
        title="Crear asiento manual (borrador)",
        description=(
            "Crea un asiento contable manual SIEMPRE en borrador (diario de "
            "operaciones varias si no se indica otro): el usuario lo revisa y lo "
            "publica en XTD; tú no puedes publicarlo. Cada apunte lleva la cuenta "
            "(código), debit o credit (el otro a 0) y, si procede, label y "
            "partner_id. El debe y el haber deben cuadrar. No sirve para facturas "
            "(usa create_vendor_bill o create_customer_invoice)."
        ),
        input_schema=_obj(
            {
                "date": _DATE | {"description": "Fecha contable (YYYY-MM-DD)."},
                "ref": {
                    "type": "string",
                    "maxLength": 100,
                    "description": "Referencia o concepto del asiento.",
                },
                "journal": {
                    "type": "string",
                    "maxLength": 100,
                    "description": (
                        "Diario de operaciones varias (código o nombre). Omítelo para "
                        "usar el de la compañía."
                    ),
                },
                "lines": {
                    "type": "array",
                    "minItems": 2,
                    "maxItems": 50,
                    "items": _ENTRY_LINE_SCHEMA,
                },
                "company": _COMPANY,
            },
            required=["date", "lines"],
        ),
        kind="draft",
        skill="contabilidad",
        groups=_ENTRY_GROUPS,
        preview="_xtd_ai_preview_create_journal_entry",
    )
    def tool_create_journal_entry(self, args):
        self = self._xtd_ai_scoped(args)  # noqa: PLW0642
        move = self.env["account.move"].create(self._xtd_ai_entry_vals(args))
        if move.state != "draft" or move.auto_post != "no" or move.move_type != "entry":
            raise XtdAiDraftOnlyError(
                self.env._("El asiento no ha quedado en borrador.")
            )
        currency = move.company_currency_id
        data = {
            "id": move.id,
            "journal": move.journal_id.name,
            "date": str(move.date),
            "state": move.state,
            "total": self._xtd_ai_money(sum(move.line_ids.mapped("debit")), currency),
        }
        ref = {
            "model": "account.move",
            "id": move.id,
            "name": self.env._("Asiento borrador %s", move.ref or move.date)[:100],
            "view": "journal_items",
        }
        return {"data": data, "records": [ref]}

    def _xtd_ai_entry_vals(self, args):
        """Validated values of a balanced, draft manual journal entry."""
        company = self.env.company
        journal_model = self.env["account.journal"]
        journal_domain = [
            *journal_model._check_company_domain(company),
            ("type", "=", "general"),
        ]
        if args.get("journal"):
            text = args["journal"].strip()
            journal = journal_model.search(
                journal_domain
                + ["|", ("code", "=ilike", text), ("name", "=ilike", text)],
                limit=2,
            )
            if len(journal) != 1:
                raise XtdAiToolError(
                    "validation" if not journal else "ambiguous",
                    self.env._(
                        "No encuentro un único diario de operaciones varias «%s».", text
                    ),
                )
        else:
            journal = journal_model.search(journal_domain, limit=1)
            if not journal:
                raise XtdAiToolError(
                    "validation",
                    self.env._("La compañía no tiene diario de operaciones varias."),
                )
        account_model = self.env["account.account"]
        commands = []
        total_debit = total_credit = 0.0
        currency = company.currency_id
        for index, line in enumerate(args["lines"], 1):
            debit = currency.round(line["debit"])
            credit = currency.round(line["credit"])
            if bool(debit) == bool(credit):
                raise XtdAiToolError(
                    "validation",
                    self.env._(
                        "Apunte %s: pon un importe en debit o en credit (el otro a 0).",
                        index,
                    ),
                )
            code = line["account"].strip()
            account = account_model.search(
                [*account_model._check_company_domain(company), ("code", "=", code)],
                limit=1,
            )
            if not account:
                raise XtdAiToolError(
                    "validation",
                    self.env._(
                        "Apunte %(index)s: no existe la cuenta %(code)s en la "
                        "compañía. Pregunta al usuario el código correcto.",
                        index=index,
                        code=code,
                    ),
                )
            vals = {
                "account_id": account.id,
                "debit": debit,
                "credit": credit,
                "name": (line.get("label") or "").strip() or args.get("ref") or "/",
            }
            if line.get("partner_id"):  # 0 = no contact
                partner = self._xtd_ai_resolve("res.partner", line["partner_id"])
                if partner in self.env.user.company_ids.partner_id:
                    raise XtdAiToolError(
                        "validation",
                        self.env._(
                            "Apunte %s: el contacto es una de tus compañías. Si el "
                            "usuario no pidió un contacto, quita partner_id.",
                            index,
                        ),
                    )
                vals["partner_id"] = partner.id
            commands.append(Command.create(vals))
            total_debit += debit
            total_credit += credit
        if currency.compare_amounts(total_debit, total_credit):
            raise XtdAiToolError(
                "validation",
                self.env._(
                    "El asiento no cuadra: debe %(debit)s, haber %(credit)s. Revisa "
                    "los importes con el usuario.",
                    debit=f"{total_debit:,.2f}",
                    credit=f"{total_credit:,.2f}",
                ),
            )
        vals = {
            "move_type": "entry",
            "journal_id": journal.id,
            "date": args["date"],
            "line_ids": commands,
        }
        if args.get("ref"):
            vals["ref"] = args["ref"].strip()
        return vals

    def _xtd_ai_preview_create_journal_entry(self, args):
        multi = self._xtd_ai_multi()
        self = self._xtd_ai_scoped(args)  # noqa: PLW0642
        vals = self._xtd_ai_entry_vals(args)
        # Rolled back by the gateway (preview savepoint)
        move = self.env["account.move"].create(vals)
        currency = move.company_currency_id
        total = sum(move.line_ids.mapped("debit"))
        summary = self.env._(
            "Asiento manual en %(journal)s del %(date)s: %(count)s apuntes, "
            "%(total)s al debe y al haber (borrador)",
            journal=move.journal_id.name,
            date=move.date,
            count=len(move.line_ids),
            total=f"{total:,.2f} {currency.name}",
        )
        if multi:
            summary = (
                self.env._("[%(company)s] ", company=move.company_id.name) + summary
            )
        if move.ref:
            summary += self.env._(". Referencia: %s", move.ref)
        lines = [
            {
                "field": f"{line.account_id.code} {line.account_id.name}"[:60],
                "value": (
                    self.env._("Debe %s", f"{line.debit:,.2f} {currency.name}")
                    if line.debit
                    else self.env._("Haber %s", f"{line.credit:,.2f} {currency.name}")
                )
                + (f" · {line.name}" if line.name and line.name != "/" else "")
                + (f" · {line.partner_id.display_name}" if line.partner_id else ""),
            }
            for line in move.line_ids
        ]
        return {"summary": summary, "lines": lines}

    # ------------------------------------------------------------------
    @xtd_ai_tool(
        name="receivables_payables_summary",
        title="Pendiente de cobro o pago por antigüedad",
        description=(
            "Resume lo pendiente de cobrar a clientes (kind=receivable) o de pagar a "
            "proveedores "
            "(kind=payable) por contacto, repartido por antigüedad del vencimiento: "
            "no vencido, "
            "1-30, 31-60, 61-90 y más de 90 días. Usa solo facturas publicadas y su "
            "pendiente; "
            "las rectificativas restan. Úsala para preguntas como «quién nos debe» o "
            "«qué debemos pagar»; para listar facturas "
            "concretas usa search_invoices. Cubre todas las compañías activas del "
            "usuario: los "
            "totales salen separados por compañía, cada una en su moneda (no se "
            "suman); con "
            "`company` filtra por una. Solo lectura."
        ),
        input_schema=_obj(
            {
                "kind": {"type": "string", "enum": ["receivable", "payable"]},
                "partner_id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Opcional: limitar a un contacto.",
                },
                "company": _COMPANY,
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 200,
                    "description": (
                        "Máximo de contactos devueltos (los de mayor importe)."
                    ),
                },
            },
            required=["kind"],
        ),
        kind="read",
        skill="contabilidad",
        groups=_READ_GROUPS,
    )
    def tool_receivables_payables_summary(self, args):
        move_model = self.env["account.move"]
        today = self._xtd_ai_today()
        receivable = args["kind"] == "receivable"
        types = (
            ["out_invoice", "out_refund"] if receivable else ["in_invoice", "in_refund"]
        )
        sign = (
            1 if receivable else -1
        )  # amount_residual_signed is negative for vendor bills
        base = [
            ("move_type", "in", types),
            ("state", "=", "posted"),
            ("amount_residual", "!=", 0),
        ] + self._xtd_ai_company_domain(args)
        multi = self._xtd_ai_multi()
        if args.get("partner_id"):
            partner = self._xtd_ai_resolve("res.partner", args["partner_id"])
            base.append(
                ("commercial_partner_id", "=", partner.commercial_partner_id.id)
            )
        bounds = {
            "d1_30": (today - timedelta(days=30), today - timedelta(days=1)),
            "d31_60": (today - timedelta(days=60), today - timedelta(days=31)),
            "d61_90": (today - timedelta(days=90), today - timedelta(days=61)),
        }
        bucket_domains = {
            "not_due": [
                "|",
                ("invoice_date_due", "=", False),
                ("invoice_date_due", ">=", today),
            ],
            "d90_plus": [("invoice_date_due", "<", today - timedelta(days=90))],
        }
        for name, (low, high) in bounds.items():
            bucket_domains[name] = [
                ("invoice_date_due", ">=", low),
                ("invoice_date_due", "<=", high),
            ]
        table = {}  # (company, partner) -> {bucket: amount}
        for bucket in _BUCKETS:
            groups = move_model._read_group(
                base + bucket_domains[bucket],
                ["company_id", "commercial_partner_id"],
                ["amount_residual_signed:sum"],
            )
            for company, partner, amount in groups:
                table.setdefault((company, partner), dict.fromkeys(_BUCKETS, 0.0))[
                    bucket
                ] += sign * amount
        rows, totals = [], {}
        for (company, partner), buckets in sorted(
            table.items(), key=lambda item: (-sum(item[1].values()), item[0][1].id)
        ):
            currency = company.currency_id
            row_total = sum(buckets.values())
            row = {
                "partner": self._xtd_ai_partner_ref(partner),
                "total": self._xtd_ai_money(row_total, currency),
                "buckets": {
                    b: self._xtd_ai_money(v, currency) for b, v in buckets.items()
                },
            }
            if multi:
                row["company"] = company.name
            rows.append(row)
            company_totals = totals.setdefault(company, dict.fromkeys(_BUCKETS, 0.0))
            for bucket, value in buckets.items():
                company_totals[bucket] += value
        limit = self._xtd_ai_limit(args.get("limit"))
        data = {
            "kind": args["kind"],
            "as_of": str(today),
            "totals": [
                {
                    "company": company.name,
                    "total": self._xtd_ai_money(
                        sum(values.values()), company.currency_id
                    ),
                    "buckets": {
                        b: self._xtd_ai_money(v, company.currency_id)
                        for b, v in values.items()
                    },
                }
                for company, values in totals.items()
            ],
            "partners": self._xtd_ai_list(rows, limit=limit),
        }
        return {"data": data, "records": []}

    # ------------------------------------------------------------------
    # Draft tools
    # ------------------------------------------------------------------
    def _xtd_ai_invoice_vals(self, args, move_type):
        """Validated ``account.move`` values from tool arguments (whitelisted fields
        only)."""
        if move_type == "in_invoice" and args.get("attachment_id") is not None:
            # A supplier invoice always shows its number and date (and a bill
            # without them is hard to reconcile or to detect as duplicate): when
            # the bill comes from a document, require both instead of trusting the
            # model to remember them.
            missing = [
                label
                for key, label in (
                    ("ref", self.env._("ref (número de la factura del proveedor)")),
                    ("invoice_date", self.env._("invoice_date (fecha de la factura)")),
                )
                if not str(args.get(key) or "").strip()
            ]
            if missing:
                raise XtdAiToolError(
                    "validation",
                    self.env._(
                        "Factura de proveedor a partir de un documento: falta %s. "
                        "Léelos del documento y vuelve a llamar a la herramienta; si "
                        "de verdad no aparecen, pregunta al usuario.",
                        " y ".join(missing),
                    ),
                )
        partner = self._xtd_ai_invoice_partner(args, move_type)
        lines = []
        for index, line in enumerate(args["lines"], 1):
            line_vals = {"quantity": line["quantity"]}
            if line.get("discount"):
                line_vals["discount"] = line["discount"]
            if str(line.get("tax") or "").strip():
                taxes = self._xtd_ai_line_tax(line["tax"], move_type, index)
                line_vals["tax_ids"] = [Command.set(taxes.ids)]
            product = None
            if line.get("product_id"):
                product = self._xtd_ai_resolve("product.product", line["product_id"])
                line_vals["product_id"] = product.id
            if line.get("description"):
                line_vals["name"] = line["description"].strip()
            if not product and not line_vals.get("name"):
                raise XtdAiToolError(
                    "validation",
                    self.env._(
                        "La línea %s necesita `description` (el concepto tal como "
                        "aparece en el documento) o `product_id`. No lo inventes: si "
                        "no hay documento, pregunta al usuario.",
                        index,
                    ),
                )
            if "price_unit" in line:
                line_vals["price_unit"] = line["price_unit"]
            elif not product:
                raise XtdAiToolError(
                    "validation",
                    self.env._(
                        "La línea %s no tiene producto: indica price_unit.", index
                    ),
                )
            lines.append(Command.create(line_vals))
        vals = {
            "move_type": move_type,
            "partner_id": partner.id,
            "invoice_line_ids": lines,
        }
        if args.get("invoice_date"):
            vals["invoice_date"] = args["invoice_date"]
        if args.get("invoice_date_due"):
            due = args["invoice_date_due"]
            if args.get("invoice_date") and due < args["invoice_date"]:
                raise XtdAiToolError(
                    "validation",
                    self.env._(
                        "La fecha de vencimiento (%(due)s) es anterior a la fecha de "
                        "la factura (%(date)s). Revisa las fechas del documento.",
                        due=due,
                        date=args["invoice_date"],
                    ),
                )
            # an explicit due date wins over the partner's payment term
            vals["invoice_payment_term_id"] = False
            vals["invoice_date_due"] = due
        if args.get("ref"):
            vals["ref"] = args["ref"].strip()
        return vals

    def _xtd_ai_invoice_partner(self, args, move_type):
        """The invoice partner: an existing one, or (vendor bills) a new supplier
        created from ``new_partner`` in the same confirmed action."""
        new = args.get("new_partner")
        if args["partner_id"]:
            if new:
                raise XtdAiToolError(
                    "validation",
                    self.env._(
                        "Pasa partner_id o new_partner (con partner_id 0), no ambos."
                    ),
                )
            return self._xtd_ai_resolve("res.partner", args["partner_id"])
        if move_type != "in_invoice" or not new:
            raise XtdAiToolError(
                "validation",
                self.env._(
                    "Falta el proveedor: pasa su id en partner_id o, si no existe, "
                    "partner_id 0 y sus datos en new_partner."
                ),
            )
        common = self.env["xtd.ai.toolbox.common"]
        vals = common._xtd_ai_contact_vals(new | {"is_company": True})
        duplicates = common._xtd_ai_find_duplicates(vals)
        if duplicates:
            raise XtdAiToolError(
                "validation",
                self.env._(
                    "Ya existe un contacto con ese nombre o NIF: %s. Usa su id en "
                    "partner_id (o pregunta al usuario cuál es).",
                    ", ".join(f"{p.display_name} (id {p.id})" for p in duplicates),
                ),
            )
        return self.env["res.partner"].create(vals)

    def _xtd_ai_line_tax(self, value, move_type, index):
        """Resolve a line's tax from a percentage ("21") or an exact tax name."""
        company = self.env.company
        purchase = move_type.startswith("in_")
        domain = [
            *self.env["account.tax"]._check_company_domain(company),
            ("type_tax_use", "=", "purchase" if purchase else "sale"),
        ]
        tax_model = self.env["account.tax"]
        text = str(value).strip()
        found = tax_model.search(domain + [("name", "=ilike", text)])
        if len(found) == 1:
            return found
        number = text.rstrip("%").strip().replace(",", ".")
        try:
            percent = float(number)
        except ValueError:
            percent = None
        if percent is not None and not found:
            found = tax_model.search(
                domain + [("amount_type", "=", "percent")]
            ).filtered(
                lambda t: abs(t.amount - percent) < 0.001 and not t.price_include
            )
            default = (
                company.account_purchase_tax_id
                if purchase
                else company.account_sale_tax_id
            )
            if default in found:
                return default
            if len(found) == 1:
                return found
        if not found:
            raise XtdAiToolError(
                "validation",
                self.env._(
                    "Línea %(index)s: no hay ningún impuesto «%(tax)s». Pregunta al "
                    "usuario qué impuesto aplica.",
                    index=index,
                    tax=text,
                ),
            )
        raise XtdAiToolError(
            "ambiguous",
            self.env._(
                "Línea %(index)s: hay varios impuestos «%(tax)s»: %(names)s. Pregunta "
                "al usuario cuál aplica y pasa su nombre exacto en tax.",
                index=index,
                tax=text,
                names=", ".join(found[:10].mapped("name")),
            ),
        )

    def _xtd_ai_map_line_taxes(self, move, args, lines=None):
        """Explicit line taxes follow the partner's fiscal position, like the UI.

        ``lines``: the lines that come from ``args["lines"]`` (by default all those
        of the invoice; when filling an invoice that already had lines, only the new
        ones)."""
        fiscal_position = move.fiscal_position_id
        if not fiscal_position:
            return
        lines = move.invoice_line_ids if lines is None else lines
        for line, line_args in zip(lines, args["lines"], strict=False):
            if str(line_args.get("tax") or "").strip():
                line.tax_ids = fiscal_position.map_tax(line.tax_ids)

    def _xtd_ai_invoice_attachment(self, args):
        """The chat attachment to keep with the draft (empty recordset if none)."""
        if args.get("attachment_id") is None:
            return self.env["ir.attachment"]
        return self._xtd_ai_conversation_attachment(args["attachment_id"])

    def _xtd_ai_move_model(self, move_type):
        return self.env["account.move"].with_context(default_move_type=move_type)

    def _xtd_ai_create_invoice(self, args, move_type):
        multi = self._xtd_ai_multi()
        self = self._xtd_ai_scoped(args)  # noqa: PLW0642
        vals = self._xtd_ai_invoice_vals(args, move_type)
        attachment = self._xtd_ai_invoice_attachment(args)
        move = self._xtd_ai_move_model(move_type).create(vals)
        self._xtd_ai_map_line_taxes(move, args)
        if (
            move.state != "draft"
            or move.auto_post != "no"
            or move.move_type != move_type
            or move.payment_state not in ("not_paid", False)
        ):
            raise XtdAiDraftOnlyError(
                self.env._("La factura no ha quedado en borrador.")
            )
        if attachment:
            # Copy (never move) the chat document to the draft, with the user's
            # rights, and make it the main attachment. The chat copy stays.
            copy = self.env["ir.attachment"].create(
                {
                    "name": attachment.name,
                    "raw": attachment.raw,
                    "mimetype": attachment.mimetype,
                    "res_model": "account.move",
                    "res_id": move.id,
                }
            )
            if "message_main_attachment_id" in move._fields:
                move.message_main_attachment_id = copy
        today = self._xtd_ai_today()
        data = self._xtd_ai_invoice_row(move, today)
        if attachment:
            data["attachment"] = self._xtd_ai_text(attachment.name)
        data["journal"] = move.journal_id.name
        if multi:
            data["company"] = move.company_id.name
        data["currency"] = move.currency_id.name
        data["amount_tax"] = self._xtd_ai_money(move.amount_tax, move.currency_id)
        records = [move]
        if not args["partner_id"]:
            data["new_partner"] = {
                "id": move.partner_id.id,
                "name": self._xtd_ai_text(move.partner_id.name),
            }
            records.append(move.partner_id)
        return {"data": data, "records": records}

    def _xtd_ai_preview_invoice(self, args, move_type, label):
        multi = self._xtd_ai_multi()
        self = self._xtd_ai_scoped(args)  # noqa: PLW0642
        vals = self._xtd_ai_invoice_vals(args, move_type)
        attachment = self._xtd_ai_invoice_attachment(args)
        # The gateway runs previews in a savepoint that is always rolled back, so the
        # draft can be really created to let Odoo compute taxes and totals.
        move = self._xtd_ai_move_model(move_type).create(vals)
        self._xtd_ai_map_line_taxes(move, args)
        return self._xtd_ai_preview_move(
            move,
            args,
            label,
            multi,
            attachment=attachment,
            new_partner=not args["partner_id"],
        )

    def _xtd_ai_preview_move(
        self, move, args, label, multi, attachment=None, new_partner=False
    ):
        """Card data of an invoice already built (inside the preview's savepoint):
        shared by the creation tools and by ``fill_vendor_bill``."""
        currency = move.currency_id or self.env.company.currency_id
        partner = move.partner_id
        summary = self.env._(
            "%(label)s para %(partner)s: %(count)s líneas, %(amount)s sin impuestos, "
            "%(tax)s de impuestos, total %(total)s calculado por XTD (borrador)",
            label=label,
            partner=partner.display_name,
            count=len(args["lines"]),
            amount=f"{move.amount_untaxed:,.2f} {currency.name}",
            tax=f"{move.amount_tax:,.2f} {currency.name}",
            total=f"{move.amount_total:,.2f} {currency.name}",
        )
        if multi:
            summary = (
                self.env._("[%(company)s] ", company=move.company_id.name) + summary
            )
        if move.invoice_date or move.invoice_date_due:
            summary += self.env._(
                " Fecha %(date)s, vence %(due)s.",
                date=move.invoice_date or "-",
                due=move.invoice_date_due or "-",
            )
        if attachment:
            summary += self.env._(
                " Adjunto: %s.", self._xtd_ai_text(attachment.name)["untrusted_text"]
            )
        if new_partner:
            summary += self.env._(
                " Crea también el proveedor «%(name)s»%(vat)s.",
                name=partner.name,
                vat=f" (NIF {partner.vat})" if partner.vat else "",
            )
        untaxed = move.invoice_line_ids.filtered(lambda line: not line.tax_ids)
        if untaxed:
            summary += self.env._(" Atención: %s líneas sin impuestos.", len(untaxed))
        lines = [
            {
                "product": self._xtd_ai_text(line.product_id.display_name)
                if line.product_id
                else None,
                "description": self._xtd_ai_text(line.name),
                "quantity": line.quantity,
                "price_unit": self._xtd_ai_money(line.price_unit, currency),
                "discount": line.discount,
                "taxes": [t.name for t in line.tax_ids],
                "subtotal": self._xtd_ai_money(line.price_subtotal, currency),
            }
            for line in move.invoice_line_ids
        ]
        extra = {}
        if attachment:
            extra["attachment"] = self._xtd_ai_text(attachment.name)
        return {
            **extra,
            "summary": summary,
            "lines": lines,
            "amount_untaxed": self._xtd_ai_money(move.amount_untaxed, currency),
            "amount_tax": self._xtd_ai_money(move.amount_tax, currency),
            "amount_total": self._xtd_ai_money(move.amount_total, currency),
            "invoice_date": str(move.invoice_date) if move.invoice_date else None,
            "invoice_date_due": str(move.invoice_date_due)
            if move.invoice_date_due
            else None,
        }

    @xtd_ai_tool(
        name="create_customer_invoice",
        title="Crear factura de cliente (borrador)",
        description=(
            "Crea una factura de cliente SIEMPRE en borrador: no la contabiliza, no "
            "la envía y no "
            "registra pagos; el usuario la revisa y publica en XTD. Necesita el "
            "contacto "
            "(partner_id de search_partners) y líneas con cantidad y producto "
            "(product_id de "
            "search_products) o descripción más price_unit; el precio, si falta, es "
            "el del "
            "producto. En cada línea, discount (%) y tax (IVA en %) son opcionales; "
            "sin tax se usan los impuestos del producto. El total y el diario los "
            "calcula XTD. Opcionales: invoice_date, ref "
            "y attachment_id (documento adjunto del chat que quedará en el borrador). "
            "Con varias compañías activas se crea en `company` (o en la primera "
            "activa si se omite). "
            "No sirve para facturas de proveedor (create_vendor_bill) ni para "
            "modificar facturas "
            "existentes. Pregunta al usuario los datos que falten antes de llamarla."
        ),
        input_schema=_invoice_schema("cliente"),
        kind="draft",
        skill="contabilidad",
        groups=_WRITE_GROUPS,
        preview="_xtd_ai_preview_create_customer_invoice",
    )
    def tool_create_customer_invoice(self, args):
        return self._xtd_ai_create_invoice(args, "out_invoice")

    def _xtd_ai_preview_create_customer_invoice(self, args):
        return self._xtd_ai_preview_invoice(
            args, "out_invoice", self.env._("Factura de cliente")
        )

    @xtd_ai_tool(
        name="create_vendor_bill",
        title="Crear factura de proveedor (borrador)",
        description=(
            "Registra una factura de proveedor SIEMPRE en borrador: no la contabiliza "
            "ni registra pagos; el usuario la revisa y publica en XTD. Necesita el "
            "proveedor (partner_id de search_partners, o 0 y new_partner si no existe: "
            "se crea con la factura), ref (número de la factura del proveedor), "
            "invoice_date y líneas con cantidad y producto o descripción más "
            'price_unit; en cada línea, discount (%) y tax (IVA en %, p. ej. "21") '
            "si el documento los trae. Opcional: attachment_id (id del documento "
            "adjunto del chat, p. ej. el PDF de la factura, que quedará adjunto al "
            "borrador). Las cuotas, el total y el diario los calcula XTD. Con varias "
            "compañías activas se crea en `company` (o en la primera activa si se "
            "omite). No sirve para facturas de cliente (create_customer_invoice) ni "
            "para modificar facturas existentes."
        ),
        input_schema=_invoice_schema("proveedor", vendor=True),
        kind="draft",
        skill="contabilidad",
        groups=_WRITE_GROUPS,
        preview="_xtd_ai_preview_create_vendor_bill",
    )
    def tool_create_vendor_bill(self, args):
        return self._xtd_ai_create_invoice(args, "in_invoice")

    def _xtd_ai_preview_create_vendor_bill(self, args):
        return self._xtd_ai_preview_invoice(
            args, "in_invoice", self.env._("Factura de proveedor")
        )

    # ------------------------------------------------------------------
    # Fill an existing draft vendor bill from a document
    # ------------------------------------------------------------------
    def _xtd_ai_fill_target(self, args):
        """The draft vendor bill to fill, with the user's own rights (no sudo).

        Only ``in_invoice`` in draft: never posted, cancelled, customer or
        refund documents. Raises ``XtdAiToolError`` otherwise."""
        move = self._xtd_ai_resolve(
            "account.move", args["move_id"], domain=[("move_type", "in", _ALL_TYPES)]
        )
        if move.move_type != "in_invoice":
            raise XtdAiToolError(
                "validation",
                self.env._(
                    "Esta herramienta solo rellena facturas de proveedor: %s no lo "
                    "es. Díselo al usuario en una frase.",
                    move.display_name,
                ),
            )
        if move.state != "draft":
            raise XtdAiToolError(
                "forbidden",
                self.env._(
                    "La factura %s no está en borrador: solo se rellenan borradores "
                    "(una publicada se rectifica en XTD). Díselo al usuario en una "
                    "frase.",
                    move.display_name,
                ),
            )
        move.check_access("write")
        return move

    def _xtd_ai_company_fill_vendor_bill(self, args):
        """Company of the invoice (its policy rules the call)."""
        return self._xtd_ai_fill_target(args).company_id

    def _xtd_ai_policy_fill_vendor_bill(self, args):
        """Always a card (N2 at least): it adds or replaces the content of an
        existing document with data that comes from an outside document."""
        move = self._xtd_ai_fill_target(args)
        self._xtd_ai_fill_mode(move, args)
        policy = self.env["xtd.ai.policy"]
        return max_level(policy._xtd_ai_level("create_draft"), "N2")

    def _xtd_ai_fill_mode(self, move, args):
        """``None`` if the invoice has no lines, else ``append`` or ``replace``
        (explicit: with lines and no choice the call is refused)."""
        existing = move.invoice_line_ids.filtered(lambda line: line.display_type)
        if not existing:
            return None
        mode = args.get("on_existing_lines")
        if mode not in ("append", "replace"):
            raise XtdAiToolError(
                "validation",
                self.env._(
                    "La factura %(name)s ya tiene %(count)s líneas. No las toco sin "
                    "permiso: pregunta al usuario si las CONSERVAS y añades las del "
                    "documento (on_existing_lines=append) o las REEMPLAZAS "
                    "(on_existing_lines=replace).",
                    name=move.display_name,
                    count=len(existing),
                ),
            )
        return mode

    def _xtd_ai_fill_apply(self, args):
        """Write the document data on the invoice. Returns ``(toolbox, move, info)``
        with the toolbox scoped to the invoice's company. Shared by the tool and its
        preview (which the gateway rolls back)."""
        move = self._xtd_ai_fill_target(args)
        scoped = self._xtd_ai_scoped(args, record=move)
        move = move.with_env(scoped.env)
        mode = scoped._xtd_ai_fill_mode(move, args)
        if move.partner_id and args["partner_id"] != move.partner_id.id:
            raise XtdAiToolError(
                "validation",
                self.env._(
                    "La factura %(name)s ya es de %(partner)s: no cambio de "
                    "proveedor. Pregunta al usuario si el documento es de otro "
                    "proveedor y, en ese caso, que cree una factura nueva.",
                    name=move.display_name,
                    partner=move.partner_id.display_name,
                ),
            )
        vals = scoped._xtd_ai_invoice_vals(args, "in_invoice")
        vals.pop("move_type")
        old_lines = move.invoice_line_ids
        info = {
            "mode": mode,
            "previous": [
                {"name": line.name, "subtotal": line.price_subtotal}
                for line in old_lines.filtered(lambda line: line.display_type)
            ],
            "before": {
                "ref": move.ref,
                "invoice_date": move.invoice_date,
                "invoice_date_due": move.invoice_date_due,
            },
        }
        if mode == "replace":
            vals["invoice_line_ids"] = [
                Command.delete(line.id) for line in old_lines
            ] + vals["invoice_line_ids"]
        move.write(vals)
        scoped._xtd_ai_map_line_taxes(
            move, args, lines=move.invoice_line_ids - old_lines
        )
        if (
            move.state != "draft"
            or move.auto_post != "no"
            or move.move_type != "in_invoice"
            or move.payment_state not in ("not_paid", False)
        ):
            raise XtdAiDraftOnlyError(
                self.env._("La factura no ha quedado en borrador.")
            )
        return scoped, move, info

    @xtd_ai_tool(
        name="fill_vendor_bill",
        title="Rellenar factura de proveedor en borrador",
        description=(
            "Rellena una factura de proveedor que YA existe y está en BORRADOR "
            "(normalmente vacía y con su PDF adjunto) con los datos de un documento: "
            "proveedor, ref (número de la factura del proveedor), invoice_date, "
            "invoice_date_due opcional y líneas (description = concepto copiado "
            "del documento, cantidad, product_id opcional, price_unit, discount %, "
            "tax IVA %). move_id es la factura abierta. "
            "SIEMPRE pide tarjeta de confirmación. Si la factura ya tiene líneas se "
            "rechaza hasta que el usuario decida: on_existing_lines=append (las "
            "conserva y añade) o replace (las sustituye). No cambia el proveedor de "
            "una factura que ya lo tiene, ni sirve para publicadas, canceladas, de "
            "cliente o rectificativas; para una factura nueva usa create_vendor_bill. "
            "El documento ya está en el registro: no hay attachment_id. Las cuotas, "
            "el total y las cuentas los calcula XTD."
        ),
        input_schema=_FILL_SCHEMA,
        kind="draft",
        skill="contabilidad",
        groups=_WRITE_GROUPS,
        preview="_xtd_ai_preview_fill_vendor_bill",
        policy="_xtd_ai_policy_fill_vendor_bill",
        company="_xtd_ai_company_fill_vendor_bill",
    )
    def tool_fill_vendor_bill(self, args):
        multi = self._xtd_ai_multi()
        scoped, move, info = self._xtd_ai_fill_apply(args)
        data = scoped._xtd_ai_invoice_row(move, scoped._xtd_ai_today())
        data["journal"] = move.journal_id.name
        if multi:
            data["company"] = move.company_id.name
        data["currency"] = move.currency_id.name
        data["amount_tax"] = scoped._xtd_ai_money(move.amount_tax, move.currency_id)
        data["lines_count"] = len(move.invoice_line_ids)
        data["previous_lines"] = len(info["previous"])
        data["on_existing_lines"] = info["mode"]
        records = [move]
        if not args["partner_id"]:
            data["new_partner"] = {
                "id": move.partner_id.id,
                "name": scoped._xtd_ai_text(move.partner_id.name),
            }
            records.append(move.partner_id)
        return {"data": data, "records": records}

    def _xtd_ai_preview_fill_vendor_bill(self, args):
        multi = self._xtd_ai_multi()
        scoped, move, info = self._xtd_ai_fill_apply(args)
        card = scoped._xtd_ai_preview_move(
            move,
            args,
            scoped.env._("Rellenar factura %s", move.display_name),
            multi,
            new_partner=not args["partner_id"],
        )
        ref = scoped._xtd_ai_text(move.ref) or {"untrusted_text": "-"}
        card["summary"] += scoped.env._(
            " Ref. proveedor «%s».", ref["untrusted_text"]
        )
        if info["previous"]:
            names = ", ".join(
                (scoped._xtd_ai_text(line["name"]) or {"untrusted_text": "-"})[
                    "untrusted_text"
                ][:40]
                for line in info["previous"][:5]
            )
            if info["mode"] == "replace":
                card["summary"] += scoped.env._(
                    " ATENCIÓN: la factura ya tenía %(count)s líneas y se "
                    "REEMPLAZAN (se eliminan: %(names)s).",
                    count=len(info["previous"]),
                    names=names,
                )
            else:
                card["summary"] += scoped.env._(
                    " Atención: la factura ya tenía %(count)s líneas, que se "
                    "conservan; las del documento se añaden.",
                    count=len(info["previous"]),
                )
        card["previous_lines"] = [
            {
                "description": scoped._xtd_ai_text(line["name"]),
                "subtotal": scoped._xtd_ai_money(line["subtotal"], move.currency_id),
            }
            for line in info["previous"]
        ]
        card["on_existing_lines"] = info["mode"]
        card["before"] = {
            "ref": scoped._xtd_ai_text(info["before"]["ref"]),
            "invoice_date": str(info["before"]["invoice_date"] or "") or None,
            "invoice_date_due": str(info["before"]["invoice_date_due"] or "") or None,
        }
        return card
