from odoo import models


class XtdAiFeedbackWizard(models.TransientModel):
    _inherit = "xtd.ai.feedback.wizard"

    def _xtd_ai_message_meta(self, message):
        """Add the user skill the message ran, with its instructions."""
        meta = super()._xtd_ai_message_meta(message)
        if message.user_skill_command:
            meta["user_skill"] = {
                "command": message.user_skill_command,
                "version": message.user_skill_version,
                # only while the user can still read the skill
                "instructions": message.user_skill_id._filtered_access(
                    "read"
                ).instructions
                or "",
            }
        return meta
