import json
import os
from unittest.mock import MagicMock, patch

from odoo.tests import HttpCase, tagged
from odoo.tests.common import new_test_user
from odoo.tools.misc import Callbacks

from odoo.addons.xtd_ai.controllers import chat as chat_main

AI_GROUPS = "base.group_user,xtd_ai.group_xtd_ai_user"
SERVICE_URL = "http://ai_service:8000"
SERVICE_KEY = "test-service-key-0123456789abcdef0123456789abcdef"


@tagged("post_install", "-at_install")
class TestUserSkillChat(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        patcher = patch.dict(
            os.environ,
            {"XTD_AI_SERVICE_URL": SERVICE_URL, "XTD_AI_SERVICE_KEY": SERVICE_KEY},
        )
        patcher.start()
        cls.addClassCleanup(patcher.stop)
        cls.u1 = new_test_user(cls.env, "skill_chat_u1", groups=AI_GROUPS)
        cls.u2 = new_test_user(cls.env, "skill_chat_u2", groups=AI_GROUPS)
        cls.skill = (
            cls.env["xtd.ai.user.skill"]
            .with_user(cls.u1)
            .create(
                {
                    "name": "Buscar contactos",
                    "command": "busca-contactos",
                    "description": "Busca contactos",
                    "instructions": "Busca el contacto que te diga.",
                    "tool_names": ["search_partners"],
                }
            )
        )

    def login(self, user):
        self.authenticate(user.login, user.login + "x" * (8 - len(user.login)))

    def rpc(self, route, **params):
        return self.url_open(
            route,
            data=json.dumps({"jsonrpc": "2.0", "method": "call", "params": params}),
            headers={"Content-Type": "application/json"},
        ).json()

    def ok(self, route, **params):
        data = self.rpc(route, **params)
        self.assertNotIn("error", data, data)
        return data["result"]

    def capture_postcommit(self):
        captured = []
        original = Callbacks.add

        def add(callbacks, func):
            if "XtdAiChatController" in func.__qualname__:
                captured.append(func)
            return original(callbacks, func)

        patcher = patch.object(Callbacks, "add", add)
        patcher.start()
        self.addCleanup(patcher.stop)
        return captured

    def test_autocomplete_list(self):
        self.login(self.u1)
        result = self.ok("/xtd_ai/chat/skills")
        self.assertEqual([s["command"] for s in result], ["busca-contactos"])
        self.assertTrue(result[0]["mine"])
        self.login(self.u2)
        self.assertEqual(self.ok("/xtd_ai/chat/skills"), [])

    def test_send_with_a_skill_and_payload(self):
        captured = self.capture_postcommit()
        self.login(self.u1)
        with patch.object(chat_main.requests, "post") as post:
            post.return_value = MagicMock(status_code=202)
            res = self.ok(
                "/xtd_ai/chat/send",
                text="los de Madrid",
                skill={"command": "busca-contactos"},
            )
            captured[0]()
        run = self.env["xtd.ai.run"].sudo().browse(res["run_id"])
        self.assertEqual(run.user_skill_id, self.skill)
        self.assertEqual(run.allowed_tools, ["search_partners"])
        messages = self.ok(
            "/xtd_ai/chat/messages", conversation_id=res["conversation_id"]
        )["messages"]
        mine = [m for m in messages if m["role"] == "user"][0]
        # the chat shows what the user wrote, not the expanded template
        self.assertEqual(mine["body"], "/busca-contactos los de Madrid")
        self.assertEqual(mine["skill"]["command"], "busca-contactos")
        self.assertEqual(mine["skill"]["version"], 1)
        stored = (
            self.env["xtd.ai.message"]
            .sudo()
            .search(
                [
                    ("conversation_id", "=", res["conversation_id"]),
                    ("role", "=", "user"),
                ]
            )
        )
        self.assertIn("Busca el contacto que te diga.", stored.body)

    def test_send_unknown_skill_is_an_error(self):
        self.login(self.u2)
        data = self.rpc(
            "/xtd_ai/chat/send", text="x", skill={"command": "busca-contactos"}
        )
        self.assertIn("error", data)

    def test_plain_send_still_works(self):
        captured = self.capture_postcommit()
        self.login(self.u1)
        with patch.object(chat_main.requests, "post") as post:
            post.return_value = MagicMock(status_code=202)
            res = self.ok("/xtd_ai/chat/send", text="hola")
            captured[0]()
        run = self.env["xtd.ai.run"].sudo().browse(res["run_id"])
        self.assertFalse(run.user_skill_id)
