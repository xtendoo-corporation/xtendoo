from odoo.addons.xtd_ai.tests.common import XtdAiCase


class UserSkillCase(XtdAiCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Skill = cls.env["xtd.ai.user.skill"]

    def make_skill(self, user=None, **vals):
        user = user or self.user
        data = {
            "name": "Buscar contactos",
            "command": "busca-contactos",
            "instructions": "Busca el contacto que te diga y dime su NIF.",
            "tool_names": ["search_partners"],
            "max_tool_calls": 10,
        }
        data.update(vals)
        return self.Skill.with_user(user).create(data)

    def share(self, skill, approve=True, approver=None):
        skill.with_user(skill.user_id).action_request_share()
        if approve:
            skill.with_user(approver or self.manager).action_approve()
        return skill

    def start_skill_run(self, command, text="", user=None):
        user = user or self.user
        run, token = (
            self.env["xtd.ai.conversation"]
            .with_user(user)
            ._xtd_ai_start_run(text, skill={"command": command})
        )
        return run.sudo(), token
