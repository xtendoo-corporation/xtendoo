import json

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from ..agent.pricing import parse_price_table
from ..providers import PROVIDERS
from ..tools.feedback_protocol import TOKEN_RE
from .xtd_ai_config import DEFAULT_MODEL, EFFORTS, KEY_PARAM
from .xtd_ai_feedback import DEFAULT_URL, ENABLED_PARAM, TOKEN_PARAM, URL_PARAM
from .xtd_ai_policy import PROFILE_LABELS


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    xtd_ai_force_confirmation = fields.Boolean(
        string="Confirmación obligatoria para todos",
        config_parameter="xtd_ai.force_confirmation",
        help="Obliga a confirmar todas las acciones del agente IA, "
        "aunque el usuario lo tenga desactivado.",
    )
    xtd_ai_audit_retention_days = fields.Integer(
        string="Retención de la auditoría (días)",
        config_parameter="xtd_ai.audit_retention_days",
        default=180,
        help="Mínimo 30 días. Por defecto 180 (RGPD: limitación del plazo).",
    )
    xtd_ai_conversation_retention_days = fields.Integer(
        string="Retención de las conversaciones (días)",
        config_parameter="xtd_ai.conversation_retention_days",
        default=90,
        help="Mínimo 30 días. Por defecto 90 (RGPD: limitación del plazo).",
    )

    # -- policy of the active company (ANALISIS_PERMISOS §6.1) ---------------
    xtd_ai_profile = fields.Selection(
        list(PROFILE_LABELS.items()),
        string="Perfil del agente",
        compute="_compute_xtd_ai_policy",
        inverse="_inverse_xtd_ai_policy",
        help="Prudente: casi todo con tarjeta. Equilibrado: borradores y datos "
        "maestros con «Deshacer», el resto con tarjeta. Ágil: además transiciones "
        "con tarjeta. Publicar o contabilizar siempre lo hace el usuario.",
    )
    xtd_ai_discount_threshold = fields.Float(
        string="Descuento máximo sin tarjeta (%)",
        compute="_compute_xtd_ai_policy",
        inverse="_inverse_xtd_ai_policy",
    )

    xtd_ai_paused = fields.Boolean(related="company_id.xtd_ai_paused", readonly=False)
    xtd_ai_max_writes_hour = fields.Integer(
        related="company_id.xtd_ai_max_writes_hour", readonly=False
    )
    xtd_ai_max_writes_message = fields.Integer(
        related="company_id.xtd_ai_max_writes_message", readonly=False
    )
    xtd_ai_fiscal_brake = fields.Boolean(related="company_id.xtd_ai_fiscal_brake")

    @api.depends("company_id")
    def _compute_xtd_ai_policy(self):
        for settings in self:
            policy = self.env["xtd.ai.policy"].with_company(settings.company_id)
            settings.xtd_ai_profile = policy._xtd_ai_profile()
            settings.xtd_ai_discount_threshold = policy._xtd_ai_discount_threshold()

    def _inverse_xtd_ai_policy(self):
        for settings in self:
            if not self.env.user.has_group("base.group_system"):
                raise AccessError(self.env._("Solo un administrador puede hacerlo."))
            if not 0 <= settings.xtd_ai_discount_threshold <= 100:
                raise UserError(
                    self.env._("El descuento máximo debe estar entre 0 y 100.")
                )
            # sudo: company settings written from the settings form (admin only)
            settings.company_id.sudo().write(
                {
                    "xtd_ai_profile": settings.xtd_ai_profile,
                    "xtd_ai_discount_threshold": settings.xtd_ai_discount_threshold,
                }
            )

    def action_xtd_ai_policy_table(self):
        return self.env["xtd.ai.policy.rule"].action_xtd_ai_open_table()

    def action_xtd_ai_rotate_secret(self):
        if not self.env.user.has_group("xtd_ai.group_xtd_ai_manager"):
            raise AccessError(
                self.env._("Solo el administrador del agente IA puede hacerlo.")
            )
        self.env["xtd.ai.token"]._xtd_ai_rotate_secret()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("Agente IA"),
                "message": self.env._(
                    "Clave rotada: las ejecuciones en curso dejan de ser válidas."
                ),
                "type": "success",
                "sticky": False,
            },
        }

    xtd_ai_provider = fields.Selection(
        [("anthropic", "Anthropic"), ("fake", "Simulado (pruebas)")],
        string="Proveedor",
        default="anthropic",
        config_parameter="xtd_ai.provider",
    )
    xtd_ai_model = fields.Char(
        string="Modelo",
        default=DEFAULT_MODEL,
        config_parameter="xtd_ai.model",
    )
    xtd_ai_effort = fields.Selection(
        [(e, e) for e in EFFORTS],
        string="Esfuerzo",
        default="low",
        config_parameter="xtd_ai.effort",
    )
    xtd_ai_timeout = fields.Float(
        string="Timeout por llamada (s)",
        default=120.0,
        config_parameter="xtd_ai.timeout",
    )
    xtd_ai_workspace_id = fields.Char(
        string="Workspace de Anthropic",
        config_parameter="xtd_ai.workspace_id",
    )
    xtd_ai_log_error_details = fields.Boolean(
        string="Registrar el detalle de los errores 400",
        config_parameter="xtd_ai.log_error_details",
    )
    xtd_ai_prices_json = fields.Char(
        string="Tabla de precios (JSON)",
        config_parameter="xtd_ai.prices_json",
        help="USD por millón de tokens: "
        '{"modelo": {"input": 1.0, "output": 5.0, "cache_read": 0.1}}',
    )
    # The key is write-only and never stored in the transient table: the field
    # is not stored, its inverse writes the system parameter. Reading returns
    # nothing, so the key never goes back to the browser.
    xtd_ai_api_key_input = fields.Char(
        string="Clave de Anthropic",
        compute="_compute_xtd_ai_api_key_input",
        inverse="_inverse_xtd_ai_api_key_input",
        store=False,
    )
    xtd_ai_api_key_set = fields.Boolean(compute="_compute_xtd_ai_status", store=False)
    xtd_ai_api_key_env = fields.Boolean(compute="_compute_xtd_ai_status", store=False)
    xtd_ai_jobrunner_active = fields.Boolean(
        compute="_compute_xtd_ai_status", store=False
    )

    def _compute_xtd_ai_api_key_input(self):
        for record in self:
            record.xtd_ai_api_key_input = False

    def _inverse_xtd_ai_api_key_input(self):
        for record in self:
            value = (record.xtd_ai_api_key_input or "").strip()
            if not value:
                continue
            self._xtd_ai_check_admin()
            # sudo: system parameter, the caller is a system administrator
            self.env["ir.config_parameter"].sudo().set_param(KEY_PARAM, value)
        # drop the typed value from the cache so reads (web_save) return nothing
        self.invalidate_recordset(["xtd_ai_api_key_input"])

    @api.depends_context("uid")
    def _compute_xtd_ai_status(self):
        config = self.env["xtd.ai.agent.config"]
        state = config._xtd_ai_api_key_state()
        for record in self:
            record.xtd_ai_api_key_set = state["set"]
            record.xtd_ai_api_key_env = state["from_env"]
            record.xtd_ai_jobrunner_active = config._xtd_ai_jobrunner_active()

    def _xtd_ai_check_admin(self):
        if not self.env.su and not self.env.user.has_group("base.group_system"):
            raise AccessError(
                self.env._("Solo los administradores del sistema pueden hacerlo.")
            )

    # -- «Sugerencia de mejora» ---------------------------------------------
    # No ``config_parameter``: unticking a Boolean deletes its parameter and the
    # next module update would create it again as True, switching it back on.
    xtd_ai_feedback_enabled = fields.Boolean(
        string="Permitir enviar sugerencias de mejora a Xtendoo"
    )
    xtd_ai_feedback_url = fields.Char(string="Dirección de envío")
    xtd_ai_feedback_token_input = fields.Char(
        string="Token de Xtendoo",
        compute="_compute_xtd_ai_feedback_token_input",
        inverse="_inverse_xtd_ai_feedback_token_input",
        store=False,
    )
    xtd_ai_feedback_token_set = fields.Boolean(
        compute="_compute_xtd_ai_feedback_token_set", store=False
    )

    def _compute_xtd_ai_feedback_token_input(self):
        for record in self:
            record.xtd_ai_feedback_token_input = False

    def _inverse_xtd_ai_feedback_token_input(self):
        for record in self:
            value = (record.xtd_ai_feedback_token_input or "").strip()
            if not value:
                continue
            self._xtd_ai_check_admin()
            if not TOKEN_RE.fullmatch(value):
                raise UserError(self.env._("El token de Xtendoo no es válido."))
            # sudo: system parameter, the caller is a system administrator
            self.env["ir.config_parameter"].sudo().set_param(TOKEN_PARAM, value)
            # deliver what was waiting for the token
            self.env["xtd.ai.feedback"]._xtd_ai_feedback_wake_up()
        self.invalidate_recordset(["xtd_ai_feedback_token_input"])

    @api.depends_context("uid")
    def _compute_xtd_ai_feedback_token_set(self):
        value = bool(self.env["xtd.ai.feedback"]._xtd_ai_feedback_param(TOKEN_PARAM))
        for record in self:
            record.xtd_ai_feedback_token_set = value

    def action_xtd_ai_feedback_test(self):
        self._xtd_ai_check_admin()
        ok, message = self.env["xtd.ai.feedback"]._xtd_ai_feedback_test()
        return self._xtd_ai_notify(message, "success" if ok else "danger")

    def action_xtd_ai_feedback_clear_token(self):
        self._xtd_ai_check_admin()
        # sudo: system parameter, the caller is a system administrator
        self.env["ir.config_parameter"].sudo().set_param(TOKEN_PARAM, False)
        return self._xtd_ai_notify(self.env._("Token borrado."), "success")

    @api.model
    def get_values(self):
        res = super().get_values()
        feedback = self.env["xtd.ai.feedback"]
        res.update(
            xtd_ai_feedback_enabled=feedback._xtd_ai_feedback_enabled(),
            xtd_ai_feedback_url=feedback._xtd_ai_feedback_param(URL_PARAM)
            or DEFAULT_URL,
        )
        return res

    def _xtd_ai_set_feedback_values(self):
        feedback = self.env["xtd.ai.feedback"]
        current = (
            feedback._xtd_ai_feedback_enabled(),
            feedback._xtd_ai_feedback_param(URL_PARAM) or DEFAULT_URL,
        )
        url = (self.xtd_ai_feedback_url or "").strip() or DEFAULT_URL
        if (self.xtd_ai_feedback_enabled, url) == current:
            return
        self._xtd_ai_check_admin()
        # sudo: system parameters, the caller is a system administrator
        params = self.env["ir.config_parameter"].sudo()
        params.set_param(URL_PARAM, feedback._xtd_ai_feedback_check_url(url))
        params.set_param(ENABLED_PARAM, str(self.xtd_ai_feedback_enabled))

    def set_values(self):
        res = super().set_values()
        self._xtd_ai_set_feedback_values()
        raw = (self.xtd_ai_prices_json or "").strip()
        if raw:
            try:
                parse_price_table(json.loads(raw))
            except (ValueError, TypeError, AttributeError):
                raise UserError(
                    self.env._("La tabla de precios no es un JSON válido.")
                ) from None
        if self.xtd_ai_provider not in PROVIDERS:
            raise UserError(self.env._("Proveedor no válido."))
        return res

    def action_xtd_ai_clear_key(self):
        self._xtd_ai_check_admin()
        # sudo: system parameter, the caller is a system administrator
        self.env["ir.config_parameter"].sudo().set_param(KEY_PARAM, False)
        return self._xtd_ai_notify(self.env._("Clave borrada."), "success")

    def action_xtd_ai_test_connection(self):
        self._xtd_ai_check_admin()
        ok, message = self.env["xtd.ai.agent.config"]._xtd_ai_test_connection()
        return self._xtd_ai_notify(message, "success" if ok else "danger")

    def _xtd_ai_notify(self, message, kind):
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("Agente IA"),
                "message": message,
                "type": kind,
                "sticky": kind != "success",
            },
        }
