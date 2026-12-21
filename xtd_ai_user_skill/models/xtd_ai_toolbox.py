from odoo import api, models


class XtdAiToolbox(models.AbstractModel):
    _inherit = "xtd.ai.toolbox"

    @api.model
    def _xtd_ai_request_areas(self, run):
        """The areas a skill asks to preload count as asked by the user."""
        areas = super()._xtd_ai_request_areas(run)
        # sudo: gateway-owned messages of the run's conversation
        message = (
            self.env["xtd.ai.message"]
            .sudo()
            .search(
                [
                    ("conversation_id", "=", run.conversation_id.id),
                    ("role", "=", "user"),
                    ("auto", "=", False),
                ],
                order="id desc",
                limit=1,
            )
        )
        known = self._xtd_ai_skill_files()
        areas |= {a for a in (message.skill_areas or []) if a in known}
        return areas
