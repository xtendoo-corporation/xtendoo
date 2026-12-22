from odoo import api, models


class HrLeave(models.Model):
    _inherit = "hr.leave"

    def _xtd_ai_quiet(self):
        # no mail may leave in an agent run: the approver gets the activity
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
        return super(HrLeave, self._xtd_ai_quiet()).create(vals_list)
