from odoo import http

from odoo.addons.xtd_ai.controllers.chat import XtdAiChatController


class XtdAiUserSkillChat(XtdAiChatController):
    def _message_payload(self, env, message):
        payload = super()._message_payload(env, message)
        # sudo: the snapshot of the command stays readable if the skill is gone
        snapshot = message.sudo()
        if snapshot.user_skill_command:
            payload["body"] = (
                f"/{snapshot.user_skill_command} {snapshot.user_skill_text or ''}"
            ).strip()
            payload["skill"] = {
                "command": snapshot.user_skill_command,
                "name": snapshot.user_skill_name or "",
                "version": snapshot.user_skill_version or 0,
            }
        return payload

    @http.route("/xtd_ai/chat/skills", type="jsonrpc", auth="user")
    def skills(self, company_ids=None):
        """Skills the ``/`` autocomplete offers: own and approved ones that run."""
        env = self._env()
        # the web client does not send its company switcher to jsonrpc routes
        if company_ids:
            allowed = set(env.user.company_ids.ids)
            cids = [c for c in company_ids if isinstance(c, int) and c in allowed]
            if cids:
                env = env(context=env.context | {"allowed_company_ids": cids})
        return env["xtd.ai.user.skill"]._xtd_ai_list_for_chat()
