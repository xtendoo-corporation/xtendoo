"""The public endpoint: authentication, limits, validation and idempotency."""

import hashlib
import json
import time
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, tagged

from odoo.addons.xtd_ai.tests.common import make_pdf, make_png
from odoo.addons.xtd_ai.tools import feedback_protocol as protocol

from .common import FeedbackMixin, make_payload


@tagged("post_install", "-at_install")
class TestEndpoint(FeedbackMixin, HttpCase):
    def setUp(self):
        super().setUp()
        self.client, self.token = self.new_client()

    def request(self, path, body=b"", method="POST", token=None, **changes):
        token = token or self.token
        timestamp = changes.pop("timestamp", str(int(time.time())))
        headers = {
            "X-Odoo-Database": self.env.cr.dbname,
            "Authorization": f"Bearer {token}",
            protocol.HEADER_TIMESTAMP: timestamp,
            protocol.HEADER_SIGNATURE: protocol.sign(
                token, timestamp, method, changes.pop("signed_path", path), body
            ),
            **changes.pop("headers", {}),
        }
        return self.url_open(path, data=body or None, headers=headers, method=method)

    def post(self, payload, **kwargs):
        return self.request(
            protocol.PATH_SUGGESTIONS, json.dumps(payload).encode(), **kwargs
        )

    def submissions(self):
        return self.env["xtd.feedback.submission"].search(
            [("client_id", "=", self.client.id)]
        )

    def test_ping(self):
        response = self.request(protocol.PATH_PING, method="GET")
        self.assertEqual((response.status_code, response.json()), (200, {"ok": True}))
        self.assertNotIn("session_id", response.cookies)

    def test_creates_the_task(self):
        response = self.post(make_payload(text="<script>alert(1)</script>\nlínea 2"))
        self.assertEqual(response.status_code, 201, response.text)
        submission = self.submissions()
        self.assertEqual(response.json(), {"ref": submission.name})
        task = submission.task_id
        self.assertEqual(
            task.project_id, self.env.ref("xtd_feedback_server.project_suggestions")
        )
        self.assertEqual(task.project_id.privacy_visibility, "employees")
        self.assertEqual(task.stage_id, self.env.ref("xtd_feedback_server.stage_new"))
        self.assertNotIn("<script", task.description)
        self.assertIn("&lt;script", task.description)
        # nobody outside may receive messages of the task
        self.assertFalse(task.partner_id)
        self.assertFalse(task.message_partner_ids - self.env.user.partner_id)
        # the conversation is not in the task
        self.assertNotIn("Une [Contacto-1]", str(task.read()))
        self.assertEqual(task.xtd_fb_analysis_state, "queued")
        self.assertEqual(self.client.last_version, "19.0.2.16.0")

    def test_idempotent(self):
        payload = make_payload()
        first, second = self.post(payload), self.post(payload)
        self.assertEqual((first.status_code, second.status_code), (201, 200))
        self.assertEqual(first.json(), second.json())
        self.assertEqual(len(self.submissions()), 1)
        payload["suggestion"]["text"] = "otra cosa"
        self.assertEqual(self.post(payload).status_code, 422)

    def test_same_key_of_two_clients(self):
        payload = make_payload()
        self.assertEqual(self.post(payload).status_code, 201)
        _other, token = self.new_client("Otro")
        self.assertEqual(self.post(payload, token=token).status_code, 201)

    def test_unauthorized(self):
        payload = make_payload()
        good = self.token
        other = good[:-1] + ("a" if good[-1] != "a" else "b")
        cases = {
            "unknown secret": {"token": other},
            "unknown prefix": {"token": "xtdfb_zzzzzzzz_" + "z" * 43},
            "old": {"timestamp": str(int(time.time()) - 301)},
            "future": {"timestamp": str(int(time.time()) + 400)},
            "not a number": {"timestamp": "abc"},
            "other path signed": {"signed_path": "/otra"},
            "no signature": {"headers": {protocol.HEADER_SIGNATURE: ""}},
            "no token": {"headers": {"Authorization": ""}},
            "basic": {"headers": {"Authorization": f"Basic {good}"}},
        }
        for name, changes in cases.items():
            with self.subTest(name):
                response = self.post(payload, **changes)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json(), {"error": "unauthorized"})
        self.client.active = False
        self.assertEqual(self.post(payload).status_code, 401)
        self.assertFalse(self.submissions())

    def test_tampered_body(self):
        body = json.dumps(make_payload()).encode()
        timestamp = str(int(time.time()))
        signature = protocol.sign(
            self.token, timestamp, "POST", protocol.PATH_SUGGESTIONS, body
        )
        response = self.request(
            protocol.PATH_SUGGESTIONS,
            body.replace(b"fusionar", b"eliminar"),
            timestamp=timestamp,
            headers={protocol.HEADER_SIGNATURE: signature},
        )
        self.assertEqual(response.status_code, 401)

    def test_rotation_and_revocation(self):
        old = self.token
        new = self.client._xtd_feedback_new_token()
        self.assertEqual(self.post(make_payload(), token=old).status_code, 201)
        self.assertEqual(self.post(make_payload(), token=new).status_code, 201)
        self.client.previous_valid_until = fields.Datetime.now() - timedelta(minutes=1)
        self.assertEqual(self.post(make_payload(), token=old).status_code, 401)
        self.client.action_revoke_tokens()
        self.assertEqual(self.post(make_payload(), token=new).status_code, 401)

    def test_token_is_not_stored(self):
        self.env.flush_all()
        self.env.cr.execute(
            "SELECT row_to_json(c)::text FROM xtd_feedback_client c WHERE id = %s",
            [self.client.id],
        )
        self.assertNotIn(self.token.split("_", 2)[2], self.env.cr.fetchone()[0])

    def test_allowed_ips(self):
        self.client.allowed_ips = "203.0.113.0/24"
        self.assertEqual(self.post(make_payload()).status_code, 401)
        self.client.allowed_ips = "203.0.113.0/24, 127.0.0.1"
        self.assertEqual(self.post(make_payload()).status_code, 201)

    def test_daily_limit(self):
        self.client.daily_limit = 1
        payload = make_payload()
        self.assertEqual(self.post(payload).status_code, 201)
        self.assertEqual(self.post(make_payload()).status_code, 429)
        self.assertEqual(self.post(payload).status_code, 200, "a repeat is free")

    def test_too_large(self):
        body = b" " * (protocol.MAX_JSON_BYTES + 1)
        self.assertEqual(self.request(protocol.PATH_SUGGESTIONS, body).status_code, 413)

    def test_invalid_payloads(self):
        def change(path, value):
            payload = make_payload()
            node = payload
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = value
            return payload

        file = {
            "name": "a",
            "mimetype": "application/pdf",
            "size": 5,
            "sha256": "a" * 64,
        }
        deep = "x"
        for _i in range(40):
            deep = [deep]
        cases = [
            change(["schema"], "xtd.feedback/2"),
            change(["idempotency_key"], "1"),
            change(["client"], []),
            change(["environment", "xtd_ai"], 3),
            change(["suggestion", "text"], " "),
            change(["suggestion", "text"], "x" * 4001),
            change(["suggestion", "text"], "a\x00b"),
            change(["suggestion", "text"], "a\ud800b"),
            change(["suggestion", "category"], "hack"),
            change(["conversation", "messages"], {}),
            change(["conversation", "messages"], [{"role": "system", "body": "x"}]),
            change(["conversation", "messages"], [{"role": "user"}]),
            change(["attachments"], [file, file]),
            change(["attachments"], [file | {"mimetype": "text/html"}]),
            change(["attachments"], [file | {"size": protocol.MAX_FILE_BYTES + 1}]),
            change(["attachments"], [file | {"size": True}]),
            change(["attachments"], [file | {"sha256": "../../etc"}]),
            change(["extra"], deep),
            change(["extra"], float("nan")),
            ["not", "an", "object"],
        ]
        for index, payload in enumerate(cases):
            with self.subTest(index):
                response = self.post(payload)
                self.assertEqual(response.status_code, 422, response.text)
        for body in (b"", b"{", b"\xff\xfe", b"[" * 100000):
            with self.subTest(body[:3]):
                response = self.request(protocol.PATH_SUGGESTIONS, body)
                self.assertIn(response.status_code, (411, 422))
        self.assertFalse(self.submissions())

    def test_documents(self):
        pdf, png = make_pdf(), make_png()
        payload = make_payload()
        payload["attachments"] = [
            {
                "name": name,
                "mimetype": mimetype,
                "size": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
            for name, mimetype, raw in (
                ("a.pdf", "application/pdf", pdf),
                ("b.png", "image/png", png),
            )
        ]
        ref = self.post(payload).json()["ref"]
        submission = self.submissions()
        self.assertEqual(submission.task_id.xtd_fb_analysis_state, "pending")

        def upload(raw, digest=None, **kwargs):
            digest = digest or hashlib.sha256(raw).hexdigest()
            return self.request(
                protocol.attachment_path(kwargs.pop("ref", ref), digest), raw, **kwargs
            ).status_code

        self.assertEqual(upload(b"%PDF-otro"), 422, "not announced")
        announced = payload["attachments"][0]["sha256"]
        self.assertEqual(upload(png, announced), 422, "other content")
        self.assertEqual(upload(pdf, ref="SUG-999999"), 422)
        _other, token = self.new_client("Otro")
        self.assertEqual(upload(pdf, token=token), 422, "reference of another client")
        self.assertEqual(upload(pdf), 201)
        self.assertEqual(upload(pdf), 200)
        self.assertEqual(submission.task_id.xtd_fb_analysis_state, "pending")
        self.assertEqual(upload(png), 201)
        submission.invalidate_recordset()
        self.assertEqual(submission.task_id.xtd_fb_analysis_state, "queued")
        self.assertEqual(set(submission.attachment_ids.mapped("raw")), {pdf, png})
        self.assertFalse(any(submission.attachment_ids.mapped("public")))
