from odoo import api, models


class HelpdeskTicket(models.Model):
    _inherit = "helpdesk.ticket"

    def _xtd_ai_quiet(self):
        # no mail may leave in an agent run (assignment and follower notices)
        if self.env.context.get("xtd_ai_run"):
            return self.with_context(
                mail_activity_quick_update=True,
                mail_auto_subscribe_no_notify=True,
                mail_create_nolog=True,
                mail_notrack=True,
            )
        return self

    @api.model_create_multi
    def create(self, vals_list):
        return super(HelpdeskTicket, self._xtd_ai_quiet()).create(vals_list)

    def write(self, vals):
        return super(HelpdeskTicket, self._xtd_ai_quiet()).write(vals)
