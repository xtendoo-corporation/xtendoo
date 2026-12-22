"""«Sugerencia de mejora»: preview, consent, pseudonymisation and delivery."""

import json
from datetime import timedelta
from unittest.mock import patch

import requests

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from ..models.xtd_ai_feedback import BACKOFF_MINUTES
from ..tools import feedback_protocol as protocol
from ..tools.pseudonym import Pseudonymizer
from .common import XtdAiCase, make_pdf, make_png

TOKEN = "xtdfb_abcd1234_" + "x" * 43
LOGGER = "odoo.addons.xtd_ai.models.xtd_ai_feedback"


class FakeResponse:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self._data = data

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


@tagged("post_install", "-at_install")
class TestFeedback(XtdAiCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.params = cls.env["ir.config_parameter"].sudo()
        cls.params.set_param("xtd_ai.feedback_enabled", "True")
        cls.params.set_param("xtd_ai.feedback_url", "https://example.com")
        cls.params.set_param("xtd_ai.feedback_token", TOKEN)
        cls.partner = cls.env["res.partner"].create({"name": "Talleres Zúñiga, S.L."})

    def setUp(self):
        super().setUp()
        self.calls = []
        self.responses = []

        def fake_request(method, url, **kwargs):
            self.calls.append((method, url, kwargs))
            answer = self.responses.pop(0) if self.responses else None
            if isinstance(answer, Exception):
                raise answer
            return answer or FakeResponse(201, {"ref": "SUG-0042"})

        patcher = patch.object(requests, "request", side_effect=fake_request)
        patcher.start()
        self.addCleanup(patcher.stop)
        commit = patch.object(
            type(self.env["ir.cron"]), "_commit_progress", lambda *a, **k: 1
        )
        commit.start()
        self.addCleanup(commit.stop)

    def conversation(self, user=None, body=None, files=()):
        user = user or self.user
        ids = [self.upload(user, raw, name).id for name, raw in files]
        run, _token = self.start_run(
            user,
            body
            or "Factura de TALLERES ZÚÑIGA, S.L. (NIF B12345674), "
            "correo ana@zuniga.example, tel. 612 345 678",
            attachment_ids=ids,
        )
        self.env["xtd.ai.message"].sudo().create(
            {
                "conversation_id": run.conversation_id.id,
                "role": "assistant",
                "body": "No puedo",
                "run_id": run.id,
                "record_refs": [
                    {
                        "model": "res.partner",
                        "id": self.partner.id,
                        "name": self.partner.name,
                    }
                ],
            }
        )
        run._xtd_ai_finish("done")
        return run.conversation_id

    def wizard(self, conversation=None, user=None, message=None):
        Wizard = self.env["xtd.ai.feedback.wizard"].with_user(user or self.user)
        action = Wizard.action_xtd_ai_open(
            conversation.id if conversation else False,
            message.id if message else False,
        )
        return Wizard.browse(action["res_id"])

    def send(self, wizard, text="Debería poder hacerlo", **vals):
        wizard.write({"suggestion": text, "consent": True, **vals})
        wizard.action_send()
        return self.env["xtd.ai.feedback"].search([], order="id desc", limit=1)

    # -- preview ---------------------------------------------------------
    def test_preview_hides_personal_data(self):
        wizard = self.wizard(self.conversation())
        shown = "\n".join(wizard.line_ids.mapped("body")) + wizard.technical_text
        for secret in ("zuniga", "zúñiga", "ZÚÑIGA", "B12345674", "612 345 678"):
            self.assertNotIn(secret.lower(), shown.lower())
        self.assertIn("[Contacto-1]", shown)
        feedback = self.send(wizard, "Fallo con Talleres Zúñiga, S.L.")
        self.assertNotIn("zúñiga", feedback.payload.lower())
        self.assertIn("Talleres Zúñiga, S.L.", feedback.mapping.values())
        self.assertNotIn("mapping", feedback.payload)

    def test_what_is_shown_is_what_is_sent(self):
        wizard = self.wizard(self.conversation())
        first, second = wizard.line_ids[0], wizard.line_ids[-1]
        first.include = False
        second.body = "Editado a mano"
        payload = json.loads(self.send(wizard).payload)
        self.assertEqual(
            [m["body"] for m in payload["conversation"]["messages"]], ["Editado a mano"]
        )
        self.assertTrue(self.env["xtd.ai.feedback"].search([], limit=1).edited)

    def test_real_names_only_on_request(self):
        wizard = self.wizard(self.conversation())
        wizard.action_show_names()
        self.assertIn("ZÚÑIGA", wizard.line_ids[0].body)
        self.assertFalse(wizard.consent)
        payload = json.loads(self.send(wizard).payload)
        self.assertFalse(payload["conversation"]["pseudonymized"])

    def test_without_conversation(self):
        wizard = self.wizard(self.conversation(files=[("a.pdf", make_pdf())]))
        feedback = self.send(wizard, include_conversation=False)
        payload = json.loads(feedback.payload)
        self.assertEqual(payload["conversation"]["messages"], [])
        self.assertEqual(payload["attachments"], [])
        self.assertFalse(feedback.attachment_ids)

    def test_long_conversation_keeps_the_newest(self):
        conversation = self.conversation()
        self.env["xtd.ai.message"].sudo().create(
            [
                {
                    "conversation_id": conversation.id,
                    "role": "user",
                    "body": f"{i} " * 6000,
                }
                for i in range(100, 130)
            ]
        )
        wizard = self.wizard(conversation)
        self.assertTrue(wizard.truncated)
        self.assertIn("129", wizard.line_ids[-1].body)
        size = len(self.send(wizard).payload.encode())
        self.assertLess(size, protocol.MAX_JSON_BYTES)

    # -- consent, ownership, limits --------------------------------------
    def test_consent_and_text_are_mandatory(self):
        wizard = self.wizard()
        wizard.suggestion = "algo"
        with self.assertRaises(UserError):
            wizard.action_send()
        wizard.write({"consent": True, "suggestion": "  "})
        with self.assertRaises(UserError):
            wizard.action_send()
        self.assertFalse(
            self.env["xtd.ai.feedback"].search([("create_uid", "=", self.user.id)])
        )

    def test_only_own_conversations(self):
        conversation = self.conversation()
        for user in (self.user2, self.manager):
            with self.assertRaises(AccessError):
                self.wizard(conversation, user)
            forged = (
                self.env["xtd.ai.feedback.wizard"]
                .with_user(user)
                .create(
                    {
                        "conversation_id": conversation.id,
                        "suggestion": "x",
                        "consent": True,
                    }
                )
            )
            with self.assertRaises(AccessError):
                forged.action_send()
        with self.assertRaises(AccessError):
            self.wizard(user=self.plain)

    def test_foreign_document_is_refused(self):
        wizard = self.wizard(self.conversation())
        foreign = self.env["ir.attachment"].create({"name": "x.pdf", "raw": make_pdf()})
        wizard.write(
            {"file_ids": [(0, 0, {"attachment_id": foreign.id, "name": "x.pdf"})]}
        )
        wizard.write({"suggestion": "x", "consent": True})
        with self.assertRaises(AccessError):
            wizard.action_send()

    def test_records_are_private_and_read_only(self):
        feedback = self.send(self.wizard(self.conversation()))
        self.assertTrue(feedback.with_user(self.user).payload)
        with self.assertRaises(AccessError):
            feedback.with_user(self.user).mapping  # noqa: B018
        self.assertTrue(feedback.with_user(self.manager).mapping)
        with self.assertRaises(AccessError):
            feedback.with_user(self.user2).read(["payload"])
        for user in (self.user, self.manager):
            with self.assertRaises(AccessError):
                feedback.with_user(user).write({"payload": "{}"})
        with self.assertRaises(AccessError):
            feedback.with_user(self.user2).action_xtd_ai_retry()

    def test_daily_limits(self):
        self.send(self.wizard(), "igual")
        with self.assertRaises(UserError):
            self.send(self.wizard(), "igual")
        for i in range(9):
            self.send(self.wizard(), f"distinta {i}")
        with self.assertRaises(UserError):
            self.send(self.wizard(), "la undécima")
        self.send(self.wizard(user=self.user2), "otra persona")

    def test_database_limit_matches_the_receiver(self):
        Feedback = self.env["xtd.ai.feedback"].sudo()
        for i in range(protocol.DAILY_LIMIT):
            Feedback.create(
                {
                    "user_id": self.manager.id,
                    "category": "idea",
                    "suggestion_hash": str(i),
                }
            )
        with self.assertRaises(UserError):
            self.send(self.wizard(), "una más de las que acepta Xtendoo")

    @mute_logger(LOGGER)
    def test_waits_a_day_after_429(self):
        first = self.send(self.wizard(), "primera")
        second = self.send(self.wizard(), "segunda")
        Feedback = self.env["xtd.ai.feedback"]
        # more rejections than the attempts of an ordinary failure
        for _day in range(len(BACKOFF_MINUTES) + 2):
            self.responses = [FakeResponse(429)]
            calls = len(self.calls)
            Feedback._xtd_ai_cron_feedback_send()
            self.assertEqual(len(self.calls), calls + 1, "do not insist today")
            for feedback in first | second:
                self.assertEqual((feedback.state, feedback.attempts), ("queued", 0))
                self.assertGreater(
                    feedback.next_attempt, fields.Datetime.now() + timedelta(hours=23)
                )
            (first | second).sudo().next_attempt = fields.Datetime.now()
        Feedback._xtd_ai_cron_feedback_send()
        self.assertEqual((first.state, second.state), ("sent", "sent"))

    def test_switched_off(self):
        self.params.set_param("xtd_ai.feedback_enabled", "False")
        with self.assertRaises(UserError):
            self.wizard()

    # -- delivery --------------------------------------------------------
    def test_delivery_is_signed_and_carries_the_documents(self):
        pdf, png = make_pdf(), make_png()
        conversation = self.conversation(
            files=[("factura_Talleres Zúñiga, S.L..pdf", pdf), ("foto.png", png)]
        )
        feedback = self.send(self.wizard(conversation))
        self.assertEqual(feedback.state, "queued")
        self.assertFalse(self.calls, "nothing is sent inside the user's request")
        self.env["xtd.ai.feedback"]._xtd_ai_cron_feedback_send()
        self.assertEqual((feedback.state, feedback.remote_ref), ("sent", "SUG-0042"))
        self.assertEqual(len(self.calls), 3)
        for method, url, kwargs in self.calls:
            headers = kwargs["headers"]
            self.assertEqual(
                headers[protocol.HEADER_SIGNATURE],
                protocol.sign(
                    TOKEN,
                    headers[protocol.HEADER_TIMESTAMP],
                    method,
                    url.removeprefix("https://example.com"),
                    kwargs["data"],
                ),
            )
            self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual(self.calls[0][2]["data"].decode(), feedback.payload)
        self.assertEqual(
            {self.calls[1][2]["data"], self.calls[2][2]["data"]}, {pdf, png}
        )
        self.assertNotIn("zúñiga", feedback.payload.lower())

    @mute_logger(LOGGER)
    def test_retries_then_gives_up(self):
        feedback = self.send(self.wizard())
        self.responses = [
            requests.ConnectionError("secret"),
            *[FakeResponse(503)] * len(BACKOFF_MINUTES),
        ]
        Feedback = self.env["xtd.ai.feedback"]
        for attempt in range(1, len(BACKOFF_MINUTES) + 1):
            Feedback._xtd_ai_cron_feedback_send()
            self.assertEqual((feedback.state, feedback.attempts), ("queued", attempt))
            self.assertNotIn("secret", feedback.error)
            Feedback._xtd_ai_cron_feedback_send()  # not due yet
            self.assertEqual(feedback.attempts, attempt)
            feedback.next_attempt = fields.Datetime.now() - timedelta(minutes=1)
        Feedback._xtd_ai_cron_feedback_send()
        self.assertEqual(feedback.state, "error")
        feedback.with_user(self.user).action_xtd_ai_retry()
        Feedback._xtd_ai_cron_feedback_send()
        self.assertEqual(feedback.state, "sent")

    @mute_logger(LOGGER)
    def test_definitive_errors_are_not_repeated(self):
        for status in (401, 413, 422, 302):
            feedback = self.send(self.wizard(), f"caso {status}")
            self.responses = [FakeResponse(status)]
            self.env["xtd.ai.feedback"]._xtd_ai_cron_feedback_send()
            self.assertEqual(feedback.state, "error", status)

    def test_waits_for_the_token(self):
        self.params.set_param("xtd_ai.feedback_token", False)
        wizard = self.wizard()
        self.assertTrue(wizard.token_missing)
        feedback = self.send(wizard)
        self.env["xtd.ai.feedback"]._xtd_ai_cron_feedback_send()
        self.assertEqual((feedback.state, feedback.attempts), ("queued", 0))
        self.params.set_param("xtd_ai.feedback_token", TOKEN)
        self.env["xtd.ai.feedback"]._xtd_ai_cron_feedback_send()
        self.assertEqual(feedback.state, "sent")

    def test_retention(self):
        feedback = self.send(
            self.wizard(self.conversation(files=[("a.pdf", make_pdf())]))
        )
        attachment = feedback.attachment_ids
        self.assertTrue(attachment)
        self.env.cr.execute(
            "UPDATE xtd_ai_feedback SET create_date = now() - interval '91 days' "
            "WHERE id = %s",
            [feedback.id],
        )
        feedback.invalidate_recordset()
        self.env["xtd.ai.feedback"]._xtd_ai_cron_feedback_retention()
        self.assertFalse(feedback.exists())
        self.assertFalse(attachment.exists())

    # -- settings --------------------------------------------------------
    def test_settings(self):
        admin = self.env.ref("base.user_admin")
        Settings = self.env["res.config.settings"].with_user(admin)
        settings = Settings.create({})
        self.assertTrue(settings.xtd_ai_feedback_enabled)
        settings.xtd_ai_feedback_enabled = False
        settings.set_values()
        # stored as "False", not deleted: an update must not switch it on again
        param = self.params.search([("key", "=", "xtd_ai.feedback_enabled")])
        self.assertEqual(param.value, "False")
        self.assertFalse(Settings.create({}).xtd_ai_feedback_enabled)
        settings = Settings.create({"xtd_ai_feedback_token_input": TOKEN[:-1] + "y"})
        self.assertFalse(settings.xtd_ai_feedback_token_input)
        self.assertEqual(
            self.params.get_param("xtd_ai.feedback_token"), TOKEN[:-1] + "y"
        )
        with self.assertRaises(UserError):
            Settings.create({"xtd_ai_feedback_token_input": "abc"})
        for url in (
            "http://example.com",
            "ftp://example.com",
            "https://a:b@example.com",
            "https://",
        ):
            settings = Settings.create({"xtd_ai_feedback_url": url})
            with self.assertRaises(UserError):
                settings.set_values()

    def test_fixture_and_payload_have_the_same_shape(self):
        from odoo.tools import file_open  # noqa: PLC0415

        with file_open("xtd_ai/tests/fixtures/feedback_v1.json") as handle:
            fixture = json.load(handle)
        payload = json.loads(self.send(self.wizard(self.conversation())).payload)
        self.assertEqual(set(payload), set(fixture))
        for key in ("client", "environment", "suggestion", "conversation"):
            self.assertEqual(set(payload[key]), set(fixture[key]), key)


@tagged("post_install", "-at_install")
class TestPseudonym(XtdAiCase):
    def test_tokens_are_stable_and_longest_first(self):
        pseudo = Pseudonymizer(
            [("Contacto", "Ana García"), ("Contacto", "Ana García SL")]
        )
        text = pseudo.text("ana garcía SL y Ana García; Mariana García")
        self.assertEqual(text, "[Contacto-2] y [Contacto-1]; Mariana García")
        again = Pseudonymizer.resume(pseudo.mapping, {"[Contacto-1]": "Luis Pérez"})
        self.assertEqual(
            again.text("Ana García, Luis Pérez"), "[Contacto-1], [Contacto-3]"
        )

    def test_amounts_survive(self):
        text = "Total 1.234,56 € de la factura FAC/2026/00012 del 22/12/2026"
        self.assertEqual(Pseudonymizer().text(text), text)
