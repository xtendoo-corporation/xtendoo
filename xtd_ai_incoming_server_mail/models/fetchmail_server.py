import logging

from odoo import api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

AI_GROUP = "xtd_ai.group_xtd_ai_user"


class FetchmailServer(models.Model):
    _inherit = "fetchmail.server"

    xtd_ai_enabled = fields.Boolean(
        string="Crear con xtd_ai",
        help="Si se marca, tras crear el registro del correo el agente xtd_ai lee "
        "el adjunto y rellena el registro con sus datos. Si no, solo se crea el "
        "borrador con el adjunto.",
    )
    xtd_ai_user_id = fields.Many2one(
        "res.users",
        string="Usuario del agente IA",
        domain="[('share', '=', False)]",
        help="Usuario con el que actúa el agente: sus permisos y su compañía "
        "limitan lo que la IA puede hacer.",
    )
    xtd_move_type = fields.Selection(
        [("in_invoice", "Factura de proveedor"), ("out_invoice", "Factura de cliente")],
        string="Tipo de factura",
        default="in_invoice",
        help="Tipo del documento cuando el registro a crear es una factura.",
    )
    xtd_journal_id = fields.Many2one(
        "account.journal",
        string="Diario de la factura",
        domain="[('type', 'in', ('purchase', 'sale'))]",
    )
    xtd_is_move = fields.Boolean(compute="_compute_xtd_is_move")

    @api.depends("object_id")
    def _compute_xtd_is_move(self):
        for server in self:
            server.xtd_is_move = server.object_id.model == "account.move"

    @api.constrains("xtd_ai_enabled", "xtd_ai_user_id")
    def _check_xtd_ai_user(self):
        for server in self.filtered("xtd_ai_enabled"):
            user = server.xtd_ai_user_id
            if not user or not user.has_group(AI_GROUP):
                raise ValidationError(
                    self.env._(
                        "«Crear con xtd_ai» necesita un usuario del agente IA "
                        "(con acceso al agente) en el servidor «%s».",
                        server.name,
                    )
                )

    # ------------------------------------------------------------------
    def _xtd_ai_incoming_server(self):
        """Server that is delivering the mail being processed (from the context)."""
        context = self.env.context
        # see mail.thread.message_process: the default_* key is lost in sudo
        server_id = context.get("xtd_fetchmail_server_id") or context.get(
            "default_fetchmail_server_id"
        )
        return self.browse(server_id).exists() if server_id else self.browse()

    def _xtd_ai_incoming_enqueue(self, record):
        """Hand the new record to the agent in a job (runs after the commit, when
        the attachments of the mail are already on the record)."""
        self.ensure_one()
        self.sudo().with_delay(
            channel="root.xtd_ai",
            max_retries=1,
            description=self.env._(
                "Correo entrante con IA: %s", record.display_name or record._name
            ),
        )._xtd_ai_incoming_run(record._name, record.id)

    def _xtd_ai_incoming_run(self, model, res_id):
        """Job: run the agent on the record created by an incoming mail and apply
        the draft cards it prepares, as the server's AI user."""
        self.ensure_one()
        record = self.env[model].browse(res_id).exists()
        if not record or not self.xtd_ai_enabled:
            return False
        user = self.xtd_ai_user_id
        company = (
            record.company_id
            if "company_id" in record._fields and record.company_id
            else user.company_id
        )
        env = self.env(user=user.id, context={"allowed_company_ids": [company.id]})
        record_env = record.with_env(env)
        note = None
        try:
            if company not in user.company_ids:
                raise ValidationError(
                    self.env._("El usuario IA no tiene acceso a la compañía %s.")
                    % company.name
                )
            conversation = env["xtd.ai.conversation"].create(
                {"user_id": user.id, "company_id": company.id}
            )
            run, _token = conversation._xtd_ai_start_run(
                record_env._xtd_ai_incoming_prompt(),
                screen={"model": model, "view_type": "form", "res_id": res_id},
            )
            run._xtd_ai_job_run()
            applied, kept = self._xtd_ai_incoming_apply(run, record, user, company)
            run.invalidate_recordset()
            if run.sudo().state != "done":
                note = self.env._(
                    "La IA no ha podido completar el registro (%s).",
                    run.sudo().error or run.sudo().state,
                )
            elif applied:
                note = self.env._("Registro rellenado por la IA a partir del adjunto.")
            elif kept:
                note = self.env._(
                    "La IA ha preparado cambios que esperan confirmación en el chat "
                    "de %s.",
                    user.name,
                )
            else:
                note = self.env._("La IA no ha encontrado datos que aplicar.")
        except Exception as exc:
            _logger.exception("Incoming mail AI run failed for %s,%s", model, res_id)
            note = self.env._("Error al procesar el adjunto con la IA: %s", exc)
        if note and hasattr(record, "message_post"):
            record.message_post(
                body=note, message_type="comment", subtype_xmlid="mail.mt_note"
            )
        return True

    def _xtd_ai_incoming_apply(self, run, record, user, company):
        """Confirm, as the AI user, the pending cards of the run that the record
        allows (draft-only tools about this very record). Goes through
        ``action_confirm``: policy, audit and undo stay as in the chat.

        :returns: ``(applied, kept)`` counts of confirmed and left-pending cards.
        """
        actions = (
            self.env["xtd.ai.pending_action"]
            .sudo()
            .search([("run_id", "=", run.id), ("state", "=", "pending")])
        )
        allowed = record._xtd_ai_incoming_autoapply_tools()
        applied = kept = 0
        for action in actions:
            if action.tool_name not in allowed or not record._xtd_ai_incoming_matches(
                action
            ):
                kept += 1
                continue
            confirm_env = action.with_user(user).with_context(
                allowed_company_ids=[company.id]
            )
            result = confirm_env.action_confirm()
            if result.get("error"):
                kept += 1
                _logger.info("Auto-apply refused: %s", result["error"])
            else:
                applied += 1
        return applied, kept
