"""Findings of the security review of 2026-12-22 (external text, limits, disk)."""

import shutil
from collections import namedtuple
from unittest import SkipTest
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged
from odoo.tests.common import new_test_user
from odoo.tools import mute_logger

from odoo.addons.xtd_ai.tests.common import AI_GROUPS, XtdAiCase

from ..models.xtd_feedback_submission import FeedbackRefused
from .common import FeedbackMixin, make_payload

Usage = namedtuple("Usage", "total used free")
LOGGER = "odoo.addons.xtd_feedback_server.models.xtd_feedback_submission"


@tagged("post_install", "-at_install")
class TestExternalText(FeedbackMixin, XtdAiCase):
    def setUp(self):
        super().setUp()
        self.feedback_client, _token = self.new_client()
        self.task = self.receive(self.feedback_client).task_id

    def is_external(self, task):
        return self.env["xtd.ai.record.registry"]._xtd_ai_is_external(
            "project.task", task
        )

    def test_suggestion_task_is_external(self):
        self.assertTrue(self.is_external(self.task))
        other = self.env["project.task"].create(
            {"name": "Interna", "project_id": self.task.project_id.id}
        )
        self.assertFalse(self.is_external(other))
        self.assertTrue(self.is_external(other | self.task))

    def test_reading_it_brakes_the_run(self):
        if "xtd.ai.toolbox.project" not in self.env:
            raise SkipTest("xtd_ai_tools_project is not installed")
        worker = new_test_user(
            self.env,
            "xtd_fb_worker",
            groups=AI_GROUPS
            + ",project.group_project_user,hr_timesheet.group_hr_timesheet_user",
        )
        run, _token = self.start_run(worker)
        got = self.call(worker, run, "get_task", {"task": str(self.task.id)})
        content = got["structuredContent"]
        self.assertIn("data", content, content)
        self.assertTrue(content["data"]["external_text"])
        self.assertTrue(run.external_text)


@tagged("post_install", "-at_install")
class TestStorage(FeedbackMixin, TransactionCase):
    def setUp(self):
        super().setUp()
        self.client, _token = self.new_client()
        self.Submission = self.env["xtd.feedback.submission"].sudo()

    def payload(self, mb, sha):
        payload = make_payload()
        payload["attachments"] = [
            {
                "name": "a.pdf",
                "mimetype": "application/pdf",
                "size": mb * 1024 * 1024,
                "sha256": sha * 64,
            }
        ]
        return payload

    def test_storage_limit_per_client(self):
        self.client.max_storage_mb = 15
        first = self.payload(10, "a")
        submission = self.receive(self.client, first)
        with self.assertRaises(FeedbackRefused) as refused:
            self.receive(self.client, self.payload(10, "b"))
        self.assertEqual(
            (refused.exception.status, refused.exception.code), (429, "storage_limit")
        )
        self.assertEqual(self.receive(self.client, first), submission, "a repeat")
        other, _token = self.new_client("Otro")
        self.receive(other, self.payload(10, "c"))
        submission._xtd_feedback_purge()
        self.receive(self.client, self.payload(10, "d"))

    @mute_logger(LOGGER)
    def test_low_disk_warns_the_managers_once(self):
        project = self.env.ref("xtd_feedback_server.project_suggestions")
        gb = 1024**3
        with patch.object(shutil, "disk_usage", lambda _p: Usage(50 * gb, 48 * gb, gb)):
            self.Submission._xtd_feedback_cron_housekeeping()
            warnings = project.activity_ids
            self.assertTrue(warnings)
            self.assertIn(self.env.ref("base.user_admin"), warnings.user_id)
            self.Submission._xtd_feedback_cron_housekeeping()
            self.assertEqual(project.activity_ids, warnings)

    def test_enough_disk_is_silent(self):
        project = self.env.ref("xtd_feedback_server.project_suggestions")
        gb = 1024**3
        with patch.object(shutil, "disk_usage", lambda _p: Usage(50 * gb, gb, 49 * gb)):
            self.Submission._xtd_feedback_cron_housekeeping()
        self.assertFalse(project.activity_ids)
