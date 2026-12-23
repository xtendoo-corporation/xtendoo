"""Fill the purchase orders created from vendor documents received by mail.

Odoo has no mail alias for purchases: the company setting creates one. Each mail
makes one request for quotation in draft; the agent fills it, as XempIA, in one
queue job. It is never confirmed nor sent. The job and its checks are in
``xtd.ai.mail.document.mixin``.

The UBL import of ``purchase_edi_ubl_bis3`` is not used here on purpose: it
creates the vendor when it does not know it.
"""

from odoo import api, fields, models

# the task, not the user, decides what the agent may do (the core read tools,
# like search_partners, are always there)
MAIL_PO_TOOLS = [
    "get_record_attachments",
    "search_partners",
    "search_products",
    "fill_purchase_rfq",
]
MAIL_PO_TOOL_CALLS = 30


class PurchaseOrder(models.Model):
    _name = "purchase.order"
    _inherit = ["purchase.order", "xtd.ai.mail.document.mixin"]

    _xtd_ai_mail_state_field = "xtd_ai_mail_po_state"
    _xtd_ai_mail_date_field = "xtd_ai_mail_po_date"
    _xtd_ai_mail_job_method = "_xtd_ai_mail_po_run"

    xtd_ai_mail_po_state = fields.Selection(
        [
            # created from the alias, its documents not posted yet
            ("pending", "Recibida"),
            ("queued", "En cola"),
            ("running", "En curso"),
            ("done", "Rellenada"),
            ("skipped", "No rellenada"),
            ("error", "Error"),
        ],
        string="XempIA (correo)",
        readonly=True,
        copy=False,
    )
    xtd_ai_mail_po_date = fields.Datetime(readonly=True, copy=False, index=True)

    # -- mail gateway ----------------------------------------------------------
    @api.model
    def message_new(self, msg_dict, custom_values=None):
        if not (custom_values or {}).get("xtd_ai_mail_po_state"):
            return super().message_new(msg_dict, custom_values=custom_values)
        company = (
            self.env["res.company"].browse(custom_values.get("company_id"))
            or self.env.company
        )
        # not super(): mail.thread would name the order after the subject
        return self.with_company(company).create(
            dict(
                custom_values,
                company_id=company.id,
                partner_id=self._xtd_ai_mail_po_sender(msg_dict, company).id,
                user_id=False,
            )
        )

    @api.model
    def _xtd_ai_mail_po_sender(self, msg_dict, company):
        """Vendor of the draft until the document is read: the sender if it is a
        known external contact, else XempIA (a vendor is mandatory and none is
        created)."""
        author = self.env["res.partner"].sudo().browse(msg_dict.get("author_id"))
        if (
            author
            and author.company_id.id in (False, company.id)
            and author.commercial_partner_id != company.partner_id
            and all(user.share for user in author.user_ids)
        ):
            return author
        return self.env["res.users"]._xtd_ai_automation_user().partner_id

    def _message_post_after_hook(self, message, msg_values):
        res = super()._message_post_after_hook(message, msg_values)
        # the mail that created the order: its documents are on it now
        if (
            message.message_type == "email"
            and len(self) == 1
            and self.sudo().xtd_ai_mail_po_state == "pending"
        ):
            self.sudo().xtd_ai_mail_po_state = False
            self._xtd_ai_mail_enqueue()
        return res

    # -- hooks of xtd.ai.mail.document.mixin ----------------------------------
    def _xtd_ai_mail_wanted(self):
        self.ensure_one()
        return bool(
            self.company_id.sudo().xtd_ai_mail_po
            and self.state == "draft"
            and not self.order_line
            and self._xtd_ai_mail_documents()
        )

    def _xtd_ai_mail_texts(self):
        return {
            "description": self.env._("XempIA: presupuesto del correo %s"),
            "paused": self.env._(
                "El agente IA está en pausa: solicitud sin rellenar."
            ),
            "limit": self.env._(
                "Alcanzado el máximo diario de presupuestos (%s): solicitud sin "
                "rellenar."
            ),
            "duplicate": self.env._(
                "Este documento ya se recibió en el pedido %(name)s (id %(id)s): "
                "puede estar duplicado."
            ),
            "interrupted": self.env._(
                "XempIA se interrumpió al rellenar esta solicitud."
            ),
            "internal_error": self.env._(
                "XempIA no ha podido rellenar la solicitud (error interno)."
            ),
            "activity": self.env._("Revisar presupuesto recibido por correo"),
        }

    def _xtd_ai_mail_daily_limit(self):
        return self.company_id.xtd_ai_mail_po_daily_limit

    def _xtd_ai_mail_responsible(self):
        return self.company_id.xtd_ai_mail_po_user_id

    def _xtd_ai_mail_po_run(self):
        """Queue job."""
        return self._xtd_ai_mail_job()

    def _xtd_ai_mail_po_prompt(self):
        """Only ids: nothing the sender wrote goes into the prompt."""
        self.ensure_one()
        return self.env._(
            "Ha llegado por correo un documento de un proveedor: la solicitud de "
            "presupuesto en borrador con order_id %(id)s. Léelo con "
            "get_record_attachments (model purchase.order, res_id %(id)s), busca el "
            "proveedor con search_partners (por NIF y por nombre) y cada producto "
            "con search_products (por referencia y por nombre), y rellena la "
            "solicitud con fill_purchase_rfq. Si un producto no existe o dudas, pon "
            "product_id 0: no uses otro parecido. Si el proveedor no existe, llama "
            "a fill_purchase_rfq con partner_id 0 y new_partner: lo creará una "
            "persona. No inventes datos que no estén en el documento. Si hay varios "
            "presupuestos distintos, rellena solo el primero. No preguntes nada, "
            "nadie va a responder. Si no es un presupuesto, proforma o "
            "confirmación de pedido, no rellenes nada.",
            id=self.id,
        )

    def _xtd_ai_mail_fill(self):
        """Run the agent as XempIA and apply its card about this order."""
        self.ensure_one()
        user = self.env["res.users"]._xtd_ai_automation_user()
        not_a_vendor = (0, None, self.company_id.partner_id.id, user.partner_id.id)
        run, cards = self._xtd_ai_mail_agent(
            self._xtd_ai_mail_po_prompt(), MAIL_PO_TOOLS, MAIL_PO_TOOL_CALLS
        )
        good = cards.filtered(
            lambda a: a.tool_name == "fill_purchase_rfq"
            and a.arguments.get("order_id") == self.id
            and a.arguments.get("partner_id") not in not_a_vendor
        )[:1]
        error = self._xtd_ai_mail_settle(run, cards, good)
        if good and not error:
            return self._xtd_ai_mail_po_done(good.arguments)
        new_vendor = next(
            (
                args["new_partner"]
                for args in self._xtd_ai_mail_calls(run, "fill_purchase_rfq")
                if args.get("order_id") == self.id
                and not args.get("partner_id")
                and args.get("new_partner")
            ),
            None,
        )
        if new_vendor:
            return self._xtd_ai_mail_close(
                "skipped",
                self.env._(
                    "XempIA no ha rellenado la solicitud porque el proveedor no "
                    "existe. Créalo (%(name)s, NIF %(vat)s), ponlo en la solicitud "
                    "y rellénala: el proveedor que figura ahora es provisional.",
                    name=new_vendor.get("name") or "-",
                    vat=self._xtd_ai_mail_vat(new_vendor.get("vat")),
                ),
            )
        return self._xtd_ai_mail_close(
            "error",
            self.env._(
                "XempIA no ha podido rellenar la solicitud a partir del adjunto. "
                "Revisa el proveedor y rellénala a mano."
            ),
        )

    def _xtd_ai_mail_po_done(self, arguments):
        self.ensure_one()
        warnings = []
        unknown = [
            line["description"]
            for line in arguments.get("lines", [])
            if not line.get("product_id")
        ]
        if unknown:
            warnings.append(
                self.env._(
                    "Productos no reconocidos (no se han creado, quedan como nota "
                    "en las líneas y no suman en el total): %s.",
                    "; ".join(unknown),
                )
            )
        if self.duplicated_order_ids:
            warnings.append(
                self.env._(
                    "Atención: puede estar duplicada con %s.",
                    ", ".join(self.duplicated_order_ids.mapped("name")),
                )
            )
        documents = len(self._xtd_ai_mail_documents())
        if documents > 1:
            warnings.append(
                self.env._(
                    "El correo traía %s documentos: comprueba que no haya otro "
                    "presupuesto sin registrar.",
                    documents,
                )
            )
        note = self.env._(
            "XempIA ha rellenado la solicitud de presupuesto a partir del adjunto. "
            "Queda en borrador: revísala; no se ha confirmado ni enviado."
        )
        self._xtd_ai_mail_close(
            "done", " ".join([note, *warnings]), activity=bool(warnings)
        )
