"""Fill the vendor bills that arrive by mail (purchase journal alias).

Odoo creates one draft per document and reads the XML formats itself; what is
left (a draft with a PDF or an image and no lines) is filled by the agent, as
XempIA, in one queue job per bill. The bill always stays in draft. The job and
its checks are in ``xtd.ai.mail.document.mixin``.
"""

from odoo import fields, models

# the task, not the user, decides what the agent may do (the core read tools,
# like search_partners, are always there)
MAIL_BILL_TOOLS = ["get_record_attachments", "search_partners", "fill_vendor_bill"]
MAIL_BILL_TOOL_CALLS = 10


class AccountMove(models.Model):
    _name = "account.move"
    _inherit = ["account.move", "xtd.ai.mail.document.mixin"]

    _xtd_ai_mail_state_field = "xtd_ai_mail_bill_state"
    _xtd_ai_mail_date_field = "xtd_ai_mail_bill_date"
    _xtd_ai_mail_job_method = "_xtd_ai_mail_bill_run"

    xtd_ai_mail_bill_state = fields.Selection(
        [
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
    xtd_ai_mail_bill_date = fields.Datetime(readonly=True, copy=False, index=True)

    def _extend_with_attachments(self, files_data, new=False):
        res = super()._extend_with_attachments(files_data, new=new)
        # called by Odoo once per bill created from the alias, with its document
        # on it and the XML formats already read
        if new and self.env.context.get("from_alias"):
            self._xtd_ai_mail_enqueue()
        return res

    # -- hooks of xtd.ai.mail.document.mixin ----------------------------------
    def _xtd_ai_mail_wanted(self):
        self.ensure_one()
        company = self.company_id.sudo()
        return bool(
            company.xtd_ai_mail_bills
            and self.move_type == "in_invoice"
            and self.state == "draft"
            and not self.invoice_line_ids
            and not company._xtd_ai_auto_digitizes_bills()
            and self._xtd_ai_mail_documents()
        )

    def _xtd_ai_mail_texts(self):
        return {
            "description": self.env._("XempIA: factura del correo %s"),
            "paused": self.env._("El agente IA está en pausa: factura sin rellenar."),
            "limit": self.env._(
                "Alcanzado el máximo diario de facturas (%s): factura sin rellenar."
            ),
            "duplicate": self.env._(
                "Este documento ya se recibió en la factura %(name)s (id %(id)s): "
                "puede estar duplicada."
            ),
            "interrupted": self.env._(
                "XempIA se interrumpió al rellenar esta factura."
            ),
            "internal_error": self.env._(
                "XempIA no ha podido rellenar la factura (error interno)."
            ),
            "activity": self.env._("Revisar factura recibida por correo"),
        }

    def _xtd_ai_mail_daily_limit(self):
        return self.company_id.xtd_ai_mail_bills_daily_limit

    def _xtd_ai_mail_responsible(self):
        return self.company_id.xtd_ai_mail_bills_user_id

    def _xtd_ai_mail_same_kind(self, other):
        return super()._xtd_ai_mail_same_kind(other) and other.move_type == "in_invoice"

    def _xtd_ai_mail_snapshot(self):
        return self.partner_id

    def _xtd_ai_mail_restore(self, snapshot):
        if not self.invoice_line_ids:
            self.partner_id = snapshot

    def _xtd_ai_mail_bill_run(self):
        """Queue job."""
        return self._xtd_ai_mail_job()

    def _xtd_ai_mail_bill_prompt(self):
        """Only ids: nothing the sender wrote goes into the prompt."""
        self.ensure_one()
        return self.env._(
            "Ha llegado por correo una factura de proveedor: es el borrador con "
            "move_id %(id)s. Léela con get_record_attachments (model account.move, "
            "res_id %(id)s), busca el proveedor con search_partners (por NIF y por "
            "nombre) y rellena esa factura con fill_vendor_bill. Si el proveedor no "
            "existe, llama a fill_vendor_bill con partner_id 0 y new_partner: lo "
            "creará una persona. No preguntes nada, nadie va a responder. Si el "
            "documento no es una factura, no rellenes nada.",
            id=self.id,
        )

    def _xtd_ai_mail_fill(self):
        """Run the agent as XempIA and apply its card about this bill."""
        self.ensure_one()
        company = self.company_id
        sender_partner = self.partner_id
        # Odoo sets the sender of the mail as vendor (an accountant, a
        # marketplace): the vendor is the one of the document
        self.partner_id = False
        run, cards = self._xtd_ai_mail_agent(
            self._xtd_ai_mail_bill_prompt(), MAIL_BILL_TOOLS, MAIL_BILL_TOOL_CALLS
        )
        # never confirm a card that creates the vendor, nor one that makes the
        # company its own vendor
        good = cards.filtered(
            lambda a: a.tool_name == "fill_vendor_bill"
            and a.arguments.get("move_id") == self.id
            and a.arguments.get("partner_id")
            not in (0, None, company.partner_id.id)
        )[:1]
        error = self._xtd_ai_mail_settle(run, cards, good)
        if good and not error:
            return self._xtd_ai_mail_bill_done()
        self.partner_id = sender_partner
        new_vendor = next(
            (
                args["new_partner"]
                for args in self._xtd_ai_mail_calls(run, "fill_vendor_bill")
                if args.get("move_id") == self.id
                and not args.get("partner_id")
                and args.get("new_partner")
            ),
            None,
        )
        if new_vendor:
            return self._xtd_ai_mail_close(
                "skipped",
                self.env._(
                    "XempIA no ha rellenado la factura porque el proveedor no "
                    "existe. Créalo (%(name)s, NIF %(vat)s) y rellena la factura.",
                    name=new_vendor.get("name") or "-",
                    vat=self._xtd_ai_mail_vat(new_vendor.get("vat")),
                ),
            )
        return self._xtd_ai_mail_close(
            "error",
            self.env._(
                "XempIA no ha podido rellenar la factura a partir del adjunto. "
                "Rellénala a mano."
            ),
        )

    def _xtd_ai_mail_bill_done(self):
        self.ensure_one()
        duplicated = self.duplicated_ref_ids
        note = self.env._(
            "XempIA ha rellenado la factura a partir del adjunto. Queda en borrador: "
            "revísala antes de publicarla."
        )
        if duplicated:
            note += " " + self.env._(
                "Atención: puede estar duplicada con %s.",
                ", ".join(duplicated.mapped("display_name")),
            )
        self._xtd_ai_mail_close("done", note, activity=bool(duplicated))
