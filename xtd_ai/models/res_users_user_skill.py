from odoo import models


class ResUsers(models.Model):
    _inherit = "res.users"

    def write(self, vals):
        result = super().write(vals)
        if vals.get("active") is False:
            self._xtd_ai_warn_orphan_skills()
        return result

    def _xtd_ai_warn_orphan_skills(self):
        """The author left: their shared skills stay approved, but a manager is
        asked to reassign or revoke them."""
        # sudo: the departing user cannot read the managers' activities
        skills = (
            self.env["xtd.ai.user.skill"]
            .sudo()
            .search([("user_id", "in", self.ids), ("state", "=", "approved")])
        )
        for skill in skills:
            skill._xtd_ai_notify_managers(
                self.env._(
                    "El autor de la skill /%s se ha dado de baja: revócala o "
                    "reasígnala",
                    skill.command,
                )
            )
