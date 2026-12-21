from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import XtdAiCase


@tagged("post_install", "-at_install")
class TestRunRestrictions(XtdAiCase):
    """Extension points of the core used by user skills: a run may only be
    reduced (tools, tool calls), never widened."""

    def names(self, run):
        _status, response = self.rpc(self.user, run, "tools/list", {})
        return {t["name"] for t in response["result"]["tools"]}

    def test_no_restriction_by_default(self):
        run, _token = self.start_run()
        names = self.names(run)
        self.assertIn("create_contact", names)
        self.assertIn("search_partners", names)

    def test_allowed_tools_reduce_the_list_but_keep_core(self):
        run, _token = self.start_run()
        run.allowed_tools = ["search_partners"]
        names = self.names(run)
        self.assertIn("search_partners", names)
        self.assertNotIn("create_contact", names)
        # core tools (no area) stay: the agent needs them to work
        self.assertIn("get_user_context", names)
        self.assertIn("load_skill", names)

    def test_gateway_refuses_a_tool_out_of_the_list(self):
        run, _token = self.start_run()
        run.allowed_tools = ["search_partners"]
        status, response = self.rpc(
            self.user,
            run,
            "tools/call",
            {"name": "create_contact", "arguments": {"name": "Skill intruder"}},
        )
        self.assertEqual(response["error"]["code"], -32601)
        self.assertFalse(
            self.env["res.partner"].search([("name", "=", "Skill intruder")])
        )
        # an allowed one still works
        result = self.call(self.user, run, "search_partners", {"query": "Skill"})
        self.assertFalse(result["isError"])

    def test_allowed_tools_never_grant(self):
        """A tool the user cannot see stays invisible even if listed."""
        run, _token = self.start_run(user=self.user2)
        run.allowed_tools = ["create_contact"]  # user2 has no partner manager group
        _status, response = self.rpc(self.user2, run, "tools/list", {})
        names = {t["name"] for t in response["result"]["tools"]}
        self.assertNotIn("create_contact", names)

    def test_tool_call_limit_lowers_the_cap(self):
        run, _token = self.start_run()
        run.tool_call_limit = 2
        self.call(self.user, run, "zz_test_echo", {"text": "a"})
        self.call(self.user, run, "zz_test_echo", {"text": "b"})
        status, response = self.rpc(
            self.user,
            run,
            "tools/call",
            {"name": "zz_test_echo", "arguments": {"text": "c"}},
        )
        self.assertEqual(status, 409)
        self.assertEqual(response["error"]["code"], -32004)

    def test_tool_call_limit_cannot_raise_the_cap(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "xtd_ai.max_tool_calls_per_run", "1"
        )
        run, _token = self.start_run()
        run.tool_call_limit = 50
        self.call(self.user, run, "zz_test_echo", {"text": "a"})
        status, _response = self.rpc(
            self.user,
            run,
            "tools/call",
            {"name": "zz_test_echo", "arguments": {"text": "b"}},
        )
        self.assertEqual(status, 409)

    def test_continuation_inherits_the_restriction(self):
        run, _token = self.start_run()
        run.write({"allowed_tools": ["search_partners"], "tool_call_limit": 5})
        self.assertEqual(
            run._xtd_ai_inherited_vals(),
            {"allowed_tools": ["search_partners"], "tool_call_limit": 5},
        )
        plain, _token = self.start_run(user=self.user2)
        self.assertEqual(plain._xtd_ai_inherited_vals(), {})

    def test_skill_requests_are_refused_without_the_extension(self):
        conversation = self.env["xtd.ai.conversation"].with_user(self.user)
        with self.assertRaises(UserError):
            conversation._xtd_ai_start_run("hola", skill={"command": "x"})
