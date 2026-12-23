from odoo import fields, models


class XtdAiMessage(models.Model):
    _inherit = "xtd.ai.message"

    user_skill_id = fields.Many2one(
        "xtd.ai.user.skill", ondelete="set null", index=True, readonly=True
    )
    user_skill_command = fields.Char(readonly=True)
    user_skill_name = fields.Char(readonly=True)
    user_skill_version = fields.Integer(readonly=True)
    user_skill_text = fields.Text(
        readonly=True, help="What the user typed after the /command."
    )
    skill_areas = fields.Json(
        readonly=True, help="Areas of the skill, loaded as if the user had asked."
    )
