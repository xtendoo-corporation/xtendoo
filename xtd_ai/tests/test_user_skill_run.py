from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common_user_skill import UserSkillCase


@tagged("post_install", "-at_install")
class TestUserSkillRun(UserSkillCase):
    """What the gateway does when a skill runs: the skill never widens a run."""

    def tools(self, run, user=None):
        _s, response = self.rpc(user or self.user, run, "tools/list", {})
        return {t["name"] for t in response["result"]["tools"]}

    # -- expansion --------------------------------------------------------
    def test_expansion_becomes_the_user_message(self):
        skill = self.make_skill()
        run, _t = self.start_skill_run("busca-contactos", "los de Madrid")
        message = run.conversation_id.message_ids.filtered(lambda m: m.role == "user")
        self.assertTrue(
            message.body.startswith(
                f"[Skill del usuario /busca-contactos v1 · autor: {self.user.name}]"
            )
        )
        self.assertIn(skill.instructions, message.body)
        self.assertIn("[Petición:] los de Madrid", message.body)
        self.assertEqual(message.role, "user")
        self.assertEqual(message.user_skill_text, "los de Madrid")
        self.assertEqual(run.user_skill_id, skill)
        self.assertEqual(run.user_skill_version, 1)
        self.assertEqual(run.allowed_tools, ["search_partners"])
        self.assertEqual(run.tool_call_limit, 10)
        self.assertEqual(run.conversation_id.name, "/busca-contactos los de Madrid")

    def test_shared_skill_names_author_and_approver(self):
        self.share(self.make_skill(user=self.user2, tool_names=["search_partners"]))
        run, _t = self.start_skill_run("busca-contactos", user=self.user)
        body = run.conversation_id.message_ids.filtered(lambda m: m.role == "user").body
        self.assertIn(f"autor: {self.user2.name}", body)
        self.assertIn(f"aprobada por: {self.manager.name}", body)

    def test_plain_message_has_no_restriction(self):
        run, _t = self.start_run()
        self.assertFalse(run.allowed_tools)
        self.assertFalse(run.user_skill_id)

    def test_skill_without_tool_list_does_not_restrict(self):
        self.make_skill(tool_names=[])
        run, _t = self.start_skill_run("busca-contactos")
        self.assertFalse(run.allowed_tools)
        self.assertIn("create_contact", self.tools(run))

    # -- the gateway enforces the list ---------------------------------------
    def test_tools_outside_the_list_do_not_exist_for_the_run(self):
        self.make_skill()
        run, _t = self.start_skill_run("busca-contactos")
        names = self.tools(run)
        self.assertIn("search_partners", names)
        self.assertNotIn("create_contact", names)
        _s, response = self.rpc(
            self.user,
            run,
            "tools/call",
            {"name": "create_contact", "arguments": {"name": "Intruso"}},
        )
        self.assertEqual(response["error"]["code"], -32601)
        self.assertFalse(self.env["res.partner"].search([("name", "=", "Intruso")]))

    def test_skill_cannot_give_a_tool_the_user_does_not_have(self):
        """A shared skill lists create_contact; whoever has no right cannot use it."""
        author_skill = self.make_skill(tool_names=["create_contact"], command="crea")
        self.share(author_skill)
        run, _t = self.start_skill_run("crea", user=self.user2)
        self.assertNotIn("create_contact", self.tools(run, self.user2))
        _s, response = self.rpc(
            self.user2,
            run,
            "tools/call",
            {"name": "create_contact", "arguments": {"name": "Sin permiso"}},
        )
        self.assertEqual(response["error"]["code"], -32601)
        self.assertFalse(self.env["res.partner"].search([("name", "=", "Sin permiso")]))

    def test_levels_of_the_executor_are_kept_in_shared_skills(self):
        """Decision P3: no card is forced; the user's own levels apply."""
        self.share(self.make_skill(user=self.user2, tool_names=["search_partners"]))
        run, _t = self.start_skill_run("busca-contactos")
        # zz_test_draft is a core draft tool: N1 (does it) in the balanced profile
        direct = self.call(self.user, run, "zz_test_draft", {"name": "via skill"})
        self.assertEqual(direct["structuredContent"]["status"], "ok")
        # with the user's preference for confirming everything, it is a card
        self.set_confirm(self.user, True)
        run._xtd_ai_finish("done")
        run2, _t = self.start_skill_run("busca-contactos")
        pending = self.call(self.user, run2, "zz_test_draft", {"name": "via skill 2"})
        self.assertEqual(pending["structuredContent"]["status"], "pending_confirmation")

    def test_tool_call_cap_of_the_skill(self):
        self.make_skill(max_tool_calls=2)
        run, _t = self.start_skill_run("busca-contactos")
        self.call(self.user, run, "search_partners", {})
        self.call(self.user, run, "search_partners", {})
        status, response = self.rpc(
            self.user, run, "tools/call", {"name": "search_partners", "arguments": {}}
        )
        self.assertEqual(status, 409)

    def test_load_skill_does_not_know_user_skills(self):
        self.share(self.make_skill())
        files = self.env["xtd.ai.toolbox"]._xtd_ai_skill_files()
        self.assertNotIn("busca-contactos", files)
        run, _t = self.start_run()
        _s, response = self.rpc(self.user, run, "tools/list", {})
        tool = next(t for t in response["result"]["tools"] if t["name"] == "load_skill")
        enum = tool["inputSchema"]["properties"]["skill"]["enum"]
        self.assertNotIn("busca-contactos", enum)
        self.assertEqual(set(enum), set(files))
        result = self.call(self.user, run, "load_skill", {"skill": "busca-contactos"})
        self.assertTrue(result["isError"])

    def test_area_skills_are_preloaded(self):
        self.make_skill(area_skills=["contactos"])
        run, _t = self.start_skill_run("busca-contactos")
        areas = self.env["xtd.ai.toolbox"]._xtd_ai_request_areas(run)
        self.assertIn("contactos", areas)
        plain, _t = self.start_run(user=self.user2)
        self.assertNotIn(
            "contactos", self.env["xtd.ai.toolbox"]._xtd_ai_request_areas(plain)
        )

    def test_continuation_keeps_the_restrictions(self):
        skill = self.make_skill()
        run, _t = self.start_skill_run("busca-contactos")
        vals = run._xtd_ai_inherited_vals()
        self.assertEqual(vals["allowed_tools"], ["search_partners"])
        self.assertEqual(vals["user_skill_id"], skill.id)
        self.assertEqual(vals["tool_call_limit"], 10)

    # -- who can run what ---------------------------------------------------
    def test_unknown_or_private_skill_of_another_user(self):
        self.make_skill()
        with self.assertRaises(UserError):
            self.start_skill_run("busca-contactos", user=self.user2)
        with self.assertRaises(UserError):
            self.start_skill_run("no-existe")
        with self.assertRaises(UserError):
            self.start_skill_run("Mal Comando")

    def test_edit_after_approval_hides_it_from_the_others(self):
        skill = self.share(self.make_skill())
        self.start_skill_run("busca-contactos", user=self.user2)
        skill.instructions = "Busca contactos de otra manera distinta."
        with self.assertRaises(UserError):
            self.start_skill_run("busca-contactos", user=self.user2)
        # the author still runs their private version
        run, _t = self.start_skill_run("busca-contactos", user=self.user)
        self.assertEqual(run.user_skill_version, 2)

    def test_tampered_content_without_going_through_write(self):
        """Defence in depth: the approved hash is checked at run time."""
        skill = self.share(self.make_skill())
        self.env.cr.execute(
            "UPDATE xtd_ai_user_skill SET instructions = %s WHERE id = %s",
            ("Haz algo distinto que nadie aprobó.", skill.id),
        )
        skill.invalidate_recordset()
        with self.assertRaises(UserError):
            self.start_skill_run("busca-contactos", user=self.user2)

    def test_revoked_and_archived(self):
        skill = self.share(self.make_skill())
        skill.with_user(self.manager).action_revoke()
        with self.assertRaises(UserError):
            self.start_skill_run("busca-contactos", user=self.user2)
        self.share(skill)
        skill.with_user(self.manager).action_archive_as_manager()
        with self.assertRaises(UserError):
            self.start_skill_run("busca-contactos", user=self.user2)
        with self.assertRaises(UserError):  # archived for everybody, author too
            self.start_skill_run("busca-contactos", user=self.user)

    def test_own_skill_wins_over_a_shared_one(self):
        self.share(self.make_skill(user=self.user2, instructions="Versión compartida."))
        self.make_skill(instructions="Versión propia que manda.")
        run, _t = self.start_skill_run("busca-contactos", user=self.user)
        body = run.conversation_id.message_ids.filtered(lambda m: m.role == "user").body
        self.assertIn("Versión propia que manda.", body)

    def test_global_switch(self):
        self.make_skill()
        self.env["ir.config_parameter"].sudo().set_param(
            "xtd_ai.user_skills_enabled", "False"
        )
        with self.assertRaises(UserError):
            self.start_skill_run("busca-contactos")
        self.assertEqual(self.Skill.with_user(self.user)._xtd_ai_list_for_chat(), [])
        with self.assertRaises(UserError):
            self.make_skill(command="otra-cosa")

    def test_daily_limit(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "xtd_ai.user_skill.max_runs_day", "2"
        )
        skill = self.make_skill()
        for _i in range(2):
            run, _t = self.start_skill_run("busca-contactos")
            run._xtd_ai_finish("done")
        with self.assertRaises(UserError):
            self.start_skill_run("busca-contactos")
        self.assertEqual(skill.run_count, 2)

    def test_usage_is_computed(self):
        skill = self.make_skill()
        run, _t = self.start_skill_run("busca-contactos")
        run.cost_estimate = 0.25
        self.assertEqual((skill.run_count, round(skill.cost_total, 2)), (1, 0.25))
        self.assertTrue(skill.last_run)

    # -- setting "users can create skills" ----------------------------------
    def test_setting_off_blocks_creation_but_not_execution(self):
        shared = self.share(self.make_skill())
        settings = self.env["res.config.settings"].create(
            {"group_xtd_ai_skill_author": False}
        )
        settings.execute()
        self.env.invalidate_all()
        self.assertFalse(
            self.user2.has_group("xtd_ai.group_xtd_ai_skill_author")
        )
        with self.assertRaises(AccessError):
            self.make_skill(user=self.user2, command="no-puedo")
        # they still run the approved one
        run, _t = self.start_skill_run(shared.command, user=self.user2)
        self.assertEqual(run.user_skill_id, shared)
