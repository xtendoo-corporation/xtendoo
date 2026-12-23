"""Fill the vendor bills that arrive by mail (purchase journal alias).

Odoo creates one draft per document and reads the XML formats itself; what is
left (a draft with a PDF or an image and no lines) is filled by the agent, as
XempIA, in one queue job per bill. The bill always stays in draft.
"""

import logging
from datetime import timedelta

from odoo import SUPERUSER_ID, api, fields, models, tools

from odoo.addons.xtd_ai.models.xtd_ai_conversation import ATTACHMENT_MIMETYPES

_logger = logging.getLogger(__name__)

# the task, not the user, decides what the agent may do (the core read tools,
# like search_partners, are always there)
MAIL_BILL_TOOLS = ["get_record_attachments", "search_partners", "fill_vendor_bill"]
MAIL_BILL_TOOL_CALLS = 10


class AccountMove(models.Model):
    _inherit = "account.move"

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
            self._xtd_ai_mail_bill_enqueue()
        return res

    # ------------------------------------------------------------------
    def _xtd_ai_mail_bill_wanted(self):
        self.ensure_one()
        company = self.company_id.sudo()
        return bool(
            company.xtd_ai_mail_bills
            and self.move_type == "in_invoice"
            and self.state == "draft"
            and not self.invoice_line_ids
            and not company._xtd_ai_auto_digitizes_bills()
            and self._xtd_ai_mail_bill_documents()
        )

    def _xtd_ai_mail_bill_documents(self):
        self.ensure_one()
        return (
            self.env["ir.attachment"]
            .sudo()
            .search(
                [
                    ("res_model", "=", self._name),
                    ("res_id", "=", self.id),
                    ("type", "=", "binary"),
                    ("mimetype", "in", ATTACHMENT_MIMETYPES),
                ]
            )
        )

    def _xtd_ai_mail_bill_enqueue(self):
        for move in self:
            if not move._xtd_ai_mail_bill_wanted():
                continue
            # clean context: the defaults of the mail gateway must not reach the job
            job_move = move.with_env(
                self.env(user=SUPERUSER_ID, context={}, su=True)
            )
            job_move.xtd_ai_mail_bill_state = "queued"
            job_move.with_delay(
                channel="root.xtd_ai",
                max_retries=1,
                identity_key=f"xtd_ai_mail_bill-{move.id}",
                description=self.env._("XempIA: factura del correo %s", move.id),
            )._xtd_ai_mail_bill_run()

    # ------------------------------------------------------------------
    # Job
    # ------------------------------------------------------------------
    def _xtd_ai_mail_bill_run(self):
        move = self.exists()
        if not move:
            return False
        company = move.company_id.sudo()
        move = (
            move.sudo()
            .with_company(company)
            .with_context(lang=company.partner_id.lang or self.env.lang)
        )
        if move.xtd_ai_mail_bill_state == "running":
            # the process died in the middle: never pay the AI twice
            move._xtd_ai_mail_bill_close(
                "error",
                move.env._("XempIA se interrumpió al rellenar esta factura."),
            )
            return False
        if move.xtd_ai_mail_bill_state != "queued":
            return False
        if not move._xtd_ai_mail_bill_wanted():
            move.xtd_ai_mail_bill_state = "skipped"
            return False
        blocker = move._xtd_ai_mail_bill_blocker()
        if blocker:
            move._xtd_ai_mail_bill_close("skipped", blocker)
            return False
        sender_partner = move.partner_id
        move.write(
            {
                "xtd_ai_mail_bill_state": "running",
                "xtd_ai_mail_bill_date": fields.Datetime.now(),
            }
        )
        self._xtd_ai_mail_bill_commit()
        try:
            move._xtd_ai_mail_bill_fill()
        except Exception:  # noqa: BLE001 - leave a trace, never a silent bill
            _logger.exception("Mail bill %s: the AI run failed", move.id)
            if not tools.config["test_enable"]:
                self.env.cr.rollback()
                self.env.invalidate_all()
            if not move.invoice_line_ids:
                move.partner_id = sender_partner
            move._xtd_ai_mail_bill_close(
                "error",
                move.env._("XempIA no ha podido rellenar la factura (error interno)."),
            )
        return True

    def _xtd_ai_mail_bill_commit(self):
        if not tools.config["test_enable"]:
            self.env.cr.commit()  # pylint: disable=invalid-commit

    def _xtd_ai_mail_bill_blocker(self):
        """Why the agent must not run on this bill, or ``False``."""
        self.ensure_one()
        company = self.company_id
        user = self.env["res.users"]._xtd_ai_automation_user()
        if not user or not user.active:
            return self.env._("El usuario XempIA no existe o está archivado.")
        if company.xtd_ai_paused:
            return self.env._("El agente IA está en pausa: factura sin rellenar.")
        error = self.env["xtd.ai.agent.config"]._xtd_ai_config_error()
        if error:
            return error
        limit = company.xtd_ai_mail_bills_daily_limit
        since = fields.Datetime.now() - timedelta(days=1)
        if limit and limit <= self.search_count(
            [
                ("company_id", "=", company.id),
                ("xtd_ai_mail_bill_date", ">=", since),
            ]
        ):
            return self.env._(
                "Alcanzado el máximo diario de facturas (%s): factura sin rellenar.",
                limit,
            )
        # the same file in an earlier bill of the company (never a later one, or
        # both copies would be skipped)
        checksums = self._xtd_ai_mail_bill_documents().mapped("checksum")
        others = (
            self.env["ir.attachment"]
            .sudo()
            .search(
                [
                    ("res_model", "=", self._name),
                    ("res_id", "<", self.id),
                    ("checksum", "in", checksums),
                ]
            )
        )
        previous = self.browse(others.mapped("res_id")).exists()
        previous = previous.filtered(
            lambda m: m.company_id == company
            and m.move_type == "in_invoice"
            and m.state != "cancel"
        )
        if previous:
            return self.env._(
                "Este documento ya se recibió en la factura %(name)s (id %(id)s): "
                "puede estar duplicada.",
                name=previous[0].display_name,
                id=previous[0].id,
            )
        return False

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

    def _xtd_ai_mail_bill_fill(self):
        """Run the agent as XempIA and apply its card about this bill."""
        self.ensure_one()
        user = self.env["res.users"]._xtd_ai_automation_user()
        company = self.company_id
        ai_env = self.env(
            user=user.id,
            su=False,
            context={"allowed_company_ids": [company.id], "lang": self.env.lang},
        )
        sender_partner = self.partner_id
        # Odoo sets the sender of the mail as vendor (an accountant, a
        # marketplace): the vendor is the one of the document
        self.partner_id = False
        conversation = ai_env["xtd.ai.conversation"].create(
            {"user_id": user.id, "company_id": company.id}
        )
        run, _token = conversation._xtd_ai_start_run(
            self._xtd_ai_mail_bill_prompt(),
            screen={"model": self._name, "view_type": "form", "res_id": self.id},
            run_vals={
                "allowed_tools": MAIL_BILL_TOOLS,
                "tool_call_limit": MAIL_BILL_TOOL_CALLS,
                "external_text": True,
            },
        )
        run = run.sudo()
        run._xtd_ai_job_run()
        self.env.invalidate_all()
        cards = (
            self.env["xtd.ai.pending_action"]
            .sudo()
            .search(
                [("run_id", "=", run.id), ("state", "=", "pending")], order="id desc"
            )
        )
        fills = cards.filtered(
            lambda a: a.tool_name == "fill_vendor_bill"
            and a.arguments.get("move_id") == self.id
        )
        # never confirm a card that creates the vendor, nor one that makes the
        # company its own vendor
        good = fills.filtered(
            lambda a: a.arguments.get("partner_id")
            not in (0, None, company.partner_id.id)
        )[:1]
        error = False
        if good:
            confirm = good.with_env(self.env(user=user.id, su=False)).with_context(
                allowed_company_ids=[company.id], lang=self.env.lang
            )
            error = confirm.action_confirm().get("error")
            self.env.invalidate_all()
        for card in (cards - good).filtered(lambda a: a.state == "pending"):
            card.with_env(self.env(user=user.id, su=False)).action_cancel()
        conversation.sudo().state = "closed"
        if good and not error:
            return self._xtd_ai_mail_bill_done()
        self.partner_id = sender_partner
        # XempIA cannot create contacts, so that call leaves no card: what it
        # proposed is in the audit log
        calls = (
            self.env["xtd.ai.audit"]
            .sudo()
            .search([("run_id", "=", run.id), ("tool_name", "=", "fill_vendor_bill")])
        )
        new_vendor = next(
            (
                args["new_partner"]
                for args in (call.arguments or {} for call in calls)
                if args.get("move_id") == self.id
                and not args.get("partner_id")
                and args.get("new_partner")
            ),
            None,
        )
        if new_vendor:
            return self._xtd_ai_mail_bill_close(
                "skipped",
                self.env._(
                    "XempIA no ha rellenado la factura porque el proveedor no "
                    "existe. Créalo (%(name)s, NIF %(vat)s) y rellena la factura.",
                    name=new_vendor.get("name") or "-",
                    vat=new_vendor.get("vat") or "-",
                ),
            )
        if error:
            _logger.info("Mail bill %s: card refused: %s", self.id, error)
        elif run.state != "done":
            _logger.info("Mail bill %s: run %s: %s", self.id, run.state, run.error)
        return self._xtd_ai_mail_bill_close(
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
        self._xtd_ai_mail_bill_close("done", note, activity=bool(duplicated))

    def _xtd_ai_mail_bill_close(self, state, note, activity=True):
        """Final state, note signed by XempIA and, if a person has to act, an
        activity."""
        self.ensure_one()
        self.xtd_ai_mail_bill_state = state
        user = self.env["res.users"]._xtd_ai_automation_user()
        self.message_post(
            body=note,
            author_id=user.partner_id.id or None,
            message_type="comment",
            subtype_xmlid="mail.mt_note",
        )
        responsible = self.company_id.xtd_ai_mail_bills_user_id
        if activity and responsible.active:
            self.activity_schedule(
                "mail.mail_activity_data_todo",
                user_id=responsible.id,
                summary=self.env._("Revisar factura recibida por correo"),
                note=note,
            )
