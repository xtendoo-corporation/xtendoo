from odoo import fields, models


class XtdAiUserSkillRejectWizard(models.TransientModel):
    _name = "xtd.ai.user.skill.reject.wizard"
    _description = "Reject a user skill"

    skill_id = fields.Many2one("xtd.ai.user.skill", required=True, ondelete="cascade")
    reason = fields.Char(string="Motivo", required=True, size=250)

    def action_reject(self):
        self.ensure_one()
        self.skill_id.action_reject(self.reason)
        return {"type": "ir.actions.act_window_close"}
