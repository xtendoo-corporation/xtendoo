from odoo import fields, models


class XtdAiRun(models.Model):
    _inherit = "xtd.ai.run"

    user_skill_id = fields.Many2one(
        "xtd.ai.user.skill",
        string="Skill de usuario",
        ondelete="set null",
        index=True,
        readonly=True,
    )
    user_skill_version = fields.Integer(readonly=True)

    def _xtd_ai_inherited_vals(self):
        vals = super()._xtd_ai_inherited_vals()
        run = self.sudo()
        if run.user_skill_id:
            vals.update(
                user_skill_id=run.user_skill_id.id,
                user_skill_version=run.user_skill_version,
            )
        return vals
