import hashlib
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged

from odoo.addons.xtd_ai.tests.common import make_pdf

from .common import FeedbackMixin, make_payload


@tagged("post_install", "-at_install")
class TestRetention(FeedbackMixin, TransactionCase):
    def setUp(self):
        super().setUp()
        self.client, _token = self.new_client()
        self.Submission = self.env["xtd.feedback.submission"].sudo()

    def make(self, days, stage=None, closed_days=0):
        pdf = make_pdf()
        payload = make_payload()
        digest = hashlib.sha256(pdf).hexdigest()
        payload["attachments"] = [
            {
                "name": "a.pdf",
                "mimetype": "application/pdf",
                "size": len(pdf),
                "sha256": digest,
            }
        ]
        submission = self.receive(self.client, payload)
        self.Submission._xtd_feedback_receive_file(
            self.client, submission.name, digest, pdf
        )
        if stage:
            submission.task_id.stage_id = self.env.ref(f"xtd_feedback_server.{stage}")
        submission.task_id.date_last_stage_update = fields.Datetime.now() - timedelta(
            days=closed_days
        )
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE xtd_feedback_submission SET create_date = %s WHERE id = %s",
            [fields.Datetime.now() - timedelta(days=days), submission.id],
        )
        submission.invalidate_recordset()
        return submission

    def test_purge(self):
        keep = [
            self.make(200),  # still open
            self.make(200, "stage_rejected", 100),  # closed recently
        ]
        forget = [
            self.make(200, "stage_rejected", 181),
            self.make(366),  # open, but a year old
        ]
        attachments = [s.attachment_ids for s in forget]
        self.Submission._xtd_feedback_cron_housekeeping()
        for submission in keep:
            self.assertTrue(submission.payload and submission.attachment_ids)
        for submission, attachment in zip(forget, attachments, strict=True):
            self.assertTrue(submission.purged)
            self.assertFalse(submission.payload)
            self.assertFalse(attachment.exists())
            self.assertIn("fusionar", submission.task_id.name)
        self.Submission._xtd_feedback_cron_housekeeping()

    def test_deletion_on_request(self):
        submission = self.make(1)
        self.analyse(submission)
        submission.with_user(self.env.ref("base.user_admin")).action_purge()
        self.assertTrue(submission.purged)
        self.assertNotIn("fusionar", str(submission.task_id.read()))
        self.assertFalse(submission.analysis)

    def test_documents_that_never_come(self):
        payload = make_payload()
        payload["attachments"] = [
            {
                "name": "a.pdf",
                "mimetype": "application/pdf",
                "size": 9,
                "sha256": "a" * 64,
            }
        ]
        submission = self.receive(self.client, payload)
        self.Submission._xtd_feedback_cron_housekeeping()
        self.assertEqual(submission.task_id.xtd_fb_analysis_state, "pending")
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE xtd_feedback_submission SET create_date = %s WHERE id = %s",
            [fields.Datetime.now() - timedelta(minutes=16), submission.id],
        )
        submission.invalidate_recordset()
        self.Submission._xtd_feedback_cron_housekeeping()
        self.assertEqual(submission.task_id.xtd_fb_analysis_state, "queued")
