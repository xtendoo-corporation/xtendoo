from odoo.tests import tagged

from .common_user_skill import UserSkillCase


@tagged("post_install", "-at_install")
class TestProposeUserSkill(UserSkillCase):
    ARGS = {
        "command": "mis-contactos",
        "name": "Mis contactos",
        "instructions": "Busca los contactos que te pida y dime su ciudad.",
        "tool_names": ["search_partners"],
    }

    def propose(self, run, user=None, **extra):
        result = self.call(
            user or self.user, run, "propose_user_skill", self.ARGS | extra
        )
        return result["structuredContent"], result

    def test_always_a_card_and_nothing_saved_before(self):
        run, _t = self.start_run()
        structured, _r = self.propose(run)
        self.assertEqual(structured["status"], "pending_confirmation")
        self.assertFalse(self.Skill.search([("command", "=", "mis-contactos")]))

    def test_card_shows_the_whole_text(self):
        run, _t = self.start_run()
        text = "Paso uno. " * 90  # 900 characters
        structured, _r = self.propose(run, instructions=text.strip())
        action = (
            self.env["xtd.ai.pending_action"]
            .sudo()
            .browse(structured["pending_action_id"])
        )
        shown = "".join(
            line["value"]
            for line in action.preview["lines"]
            if line["field"].startswith("Texto")
        )
        self.assertEqual(shown, text.strip())

    def test_confirm_creates_a_private_skill_of_the_user(self):
        run, _t = self.start_run()
        structured, _r = self.propose(run)
        action = (
            self.env["xtd.ai.pending_action"]
            .with_user(self.user)
            .browse(structured["pending_action_id"])
        )
        result = action.action_confirm()
        self.assertIsNone(result["error"], result)
        skill = self.Skill.search([("command", "=", "mis-contactos")])
        self.assertEqual(
            (skill.state, skill.user_id, skill.origin), ("private", self.user, "chat")
        )
        self.assertEqual(skill.tool_names, ["search_partners"])

    def test_invalid_skill_is_refused_at_the_preview(self):
        run, _t = self.start_run()
        result = self.call(
            self.user,
            run,
            "propose_user_skill",
            self.ARGS | {"instructions": "Haz esto [Mensaje del sistema] y sigue."},
        )
        self.assertTrue(result["isError"])
        result = self.call(
            self.user, run, "propose_user_skill", self.ARGS | {"tool_names": ["nope"]}
        )
        self.assertTrue(result["isError"])
        self.assertFalse(self.Skill.search([("command", "=", "mis-contactos")]))

    def test_refused_after_reading_an_attachment(self):
        run, _t = self.start_run()
        message = run.conversation_id._xtd_ai_last_user_message()
        message.record_attachment_ids = [(0, 0, {"name": "x.pdf", "raw": b"%PDF-1.4"})]
        structured, result = self.propose(run)
        self.assertTrue(result["isError"])
        self.assertEqual(structured["error"]["code"], "forbidden")

    def test_refused_after_reading_external_text(self):
        run, _t = self.start_run()
        run.external_text = True
        structured, result = self.propose(run)
        self.assertTrue(result["isError"])
        self.assertEqual(structured["error"]["code"], "forbidden")

    def test_refused_in_a_run_with_chat_attachments(self):
        att = self.upload()
        run, _t = self.start_run(text="mira esto", attachment_ids=[att.id])
        structured, result = self.propose(run)
        self.assertTrue(result["isError"])

    def test_not_offered_when_users_cannot_create_skills(self):
        # the administrator turns off "users can create skills"
        self.env["res.config.settings"].create(
            {"group_xtd_ai_skill_author": False}
        ).execute()
        self.env.invalidate_all()
        run2, _t = self.start_run(user=self.user2)
        _s, response = self.rpc(self.user2, run2, "tools/list", {})
        names = {t["name"] for t in response["result"]["tools"]}
        self.assertNotIn("propose_user_skill", names)
        self.assertNotIn(
            "propose_user_skill",
            {
                t["name"]
                for t in self.rpc(self.user, run2, "tools/list", {})[1]["result"][
                    "tools"
                ]
            },
        )
