from odoo import Command, api, fields, models
from odoo.exceptions import AccessDenied

AUTOMATION_USER = "xtd_ai.user_xempia"


class ResUsers(models.Model):
    _inherit = "res.users"

    xtd_ai_confirm_writes = fields.Boolean(
        string="Confirmar acciones del agente IA",
        # Balanced profile (ANALISIS_PERMISOS 6.1): drafts and low-risk edits are
        # done with "Deshacer"; a user may harden it to always get a card.
        default=False,
        help=(
            "Si está activo, el agente IA pide confirmación con una tarjeta para "
            "todo lo que escribe, también borradores y cambios de bajo riesgo."
        ),
    )

    @property
    def SELF_WRITEABLE_FIELDS(self):
        return super().SELF_WRITEABLE_FIELDS + ["xtd_ai_confirm_writes"]

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + ["xtd_ai_confirm_writes"]

    @api.model
    def _xtd_ai_force_confirmation(self):
        # sudo: system parameter
        value = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("xtd_ai.force_confirmation", "False")
        )
        return str(value).strip().lower() in ("1", "true", "yes")

    def _xtd_ai_needs_confirmation(self, kind):
        """Whether a write tool of ``kind`` needs confirmation for this user."""
        self.ensure_one()
        return (
            kind == "create"
            or self._xtd_ai_force_confirmation()
            or bool(
                self.sudo().xtd_ai_confirm_writes
            )  # sudo: own preference, always readable
        )

    # -- AI user of the automations (XempIA) ---------------------------------
    @api.model
    def _xtd_ai_automation_user(self):
        """The single AI user every automation acts as (empty if it was deleted).

        What a task may do (tools, caps) belongs to the task, not to the user."""
        user = self.env.ref(AUTOMATION_USER, raise_if_not_found=False)
        return user.sudo() if user else self.sudo().browse()

    @api.model
    def _xtd_ai_automation_grant(self, company, groups=()):
        """Give XempIA what an automation needs, when an administrator enables it.

        :param groups: xmlids of the groups of the task, only the needed ones.
        """
        user = self._xtd_ai_automation_user()
        if user:
            user.write(
                {
                    "company_ids": [Command.link(company.id)],
                    "group_ids": [
                        Command.link(self.env.ref(xmlid).id) for xmlid in groups
                    ],
                }
            )

    def _check_credentials(self, credential, env):
        """XempIA only acts from server code: no password, key or web login."""
        if self.env.user == self._xtd_ai_automation_user():
            raise AccessDenied()
        return super()._check_credentials(credential, env)
