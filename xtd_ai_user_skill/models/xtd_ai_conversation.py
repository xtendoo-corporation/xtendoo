from odoo import models
from odoo.exceptions import UserError


class XtdAiConversation(models.Model):
    _inherit = "xtd.ai.conversation"

    def _xtd_ai_apply_skill(self, skill, text):
        """``/command`` of the chat: the text of the skill becomes the user's own
        message; the run is reduced to the tools it lists (never widened)."""
        self.ensure_one()
        Skill = self.env["xtd.ai.user.skill"]
        if not Skill._xtd_ai_enabled():
            raise UserError(self.env._("Las skills de usuario están desactivadas."))
        command = skill.get("command") if isinstance(skill, dict) else skill
        if not isinstance(command, str):
            raise UserError(self.env._("Skill no válida."))
        # rights apply: the user reads their own skills and the approved ones
        record = Skill._xtd_ai_resolve(command)
        record._xtd_ai_check_daily_limit(self.env.user)
        text = (text or "").strip()
        # sudo: the content of a shared skill (its author is not the reader)
        record_su = record.sudo()
        run_vals = {
            "user_skill_id": record_su.id,
            "user_skill_version": record_su.version,
            "tool_call_limit": record_su.max_tool_calls,
        }
        if record_su.tool_names:
            run_vals["allowed_tools"] = list(record_su.tool_names)
        message_vals = {
            "user_skill_id": record_su.id,
            "user_skill_command": record_su.command,
            "user_skill_name": record_su.name,
            "user_skill_version": record_su.version,
            "user_skill_text": text or False,
            "skill_areas": list(record_su.area_skills or []) or False,
        }
        title = ("/%s %s" % (record_su.command, text)).strip()
        return title, record._xtd_ai_expand(text), run_vals, message_vals
