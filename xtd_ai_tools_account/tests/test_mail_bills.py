from email.message import EmailMessage
from unittest.mock import patch

from odoo import SUPERUSER_ID
from odoo.exceptions import AccessDenied
from odoo.tests import tagged

from odoo.addons.queue_job.tests.common import trap_jobs
from odoo.addons.xtd_ai.providers.fake import FakeProvider, text_response, tool_response
from odoo.addons.xtd_ai.tests.common import make_pdf

from .common import XtdAiAccountCase

CONFIG = "xtd.ai.agent.config"


@tagged("post_install", "-at_install")
class TestMailBills(XtdAiAccountCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.journal = cls.env["account.journal"].search(
            [("type", "=", "purchase"), ("company_id", "=", cls.company.id)], limit=1
        )
        cls.company.write(
            {"xtd_ai_mail_bills": True, "xtd_ai_mail_bills_user_id": cls.biller.id}
        )
        cls.xempia = cls.env.ref("xtd_ai.user_xempia")
        cls.tax = f"{cls.company.account_purchase_tax_id.amount:g}"

    def setUp(self):
        super().setUp()
        self.pdfs = 0
        config = self.registry[CONFIG]
        self.patch(config, "_xtd_ai_config_error", lambda *a: False)

    # -- helpers ---------------------------------------------------------
    def pdf(self):
        self.pdfs += 1
        return make_pdf(self.pdfs)

    def mail(self, files=None, sender="gestoria@example.com"):
        msg = EmailMessage()
        msg["From"] = sender
        msg["To"] = "facturas@example.com"
        msg["Subject"] = "Factura"
        msg["Message-Id"] = f"<{id(msg)}-{self.pdfs}@example.com>"
        msg.set_content("Adjunto.")
        for i, raw in enumerate([self.pdf()] if files is None else files):
            msg.add_attachment(
                raw, maintype="application", subtype="pdf", filename=f"f{i}.pdf"
            )
        return msg.as_bytes()

    def receive(self, **kwargs):
        """Mail through the gateway, as the purchase journal alias delivers it."""
        raw = self.mail(**kwargs)
        Move = self.env["account.move"]
        before = Move.search([])
        with trap_jobs() as trap:
            self.env["mail.thread"].message_process(
                "account.move",
                raw,
                custom_values={
                    "move_type": "in_invoice",
                    "journal_id": self.journal.id,
                    "company_id": self.company.id,
                },
            )
        return (Move.search([]) - before).sorted("id"), trap

    def fill_args(self, move, partner_id=None, **extra):
        return {
            "move_id": move.id,
            "partner_id": self.vendor.id if partner_id is None else partner_id,
            "ref": f"FRA/{move.id}",
            "invoice_date": "2026-09-29",
            "lines": [
                {
                    "description": "Material",
                    "quantity": 2,
                    "price_unit": 50,
                    "tax": self.tax,
                }
            ],
            **extra,
        }

    def run_job(self, move, args=None, script=None):
        if script is None:
            script = [
                tool_response(
                    (
                        "get_record_attachments",
                        {"model": "account.move", "res_id": move.id},
                    )
                ),
                tool_response(("fill_vendor_bill", args or self.fill_args(move))),
                text_response("Preparada."),
            ]
        provider = FakeProvider(script)
        with patch.object(
            self.registry[CONFIG], "_xtd_ai_build_provider", lambda *a, **k: provider
        ):
            move.with_user(SUPERUSER_ID)._xtd_ai_mail_bill_run()
        move.invalidate_recordset()
        return provider

    def notes(self, move):
        return " ".join(
            str(m.body)
            for m in move.message_ids
            if m.author_id == self.xempia.partner_id
        )

    # -- identity ----------------------------------------------------------
    def test_xempia_is_one_user_that_cannot_log_in(self):
        self.assertTrue(self.xempia.has_group("account.group_account_invoice"))
        self.assertFalse(self.xempia.has_group("base.group_system"))
        self.assertIn(self.company, self.xempia.company_ids)
        with self.assertRaises(AccessDenied):
            self.xempia.with_user(self.xempia)._check_credentials(
                {"type": "password", "password": "x"}, {"interactive": True}
            )

    # -- enqueue -----------------------------------------------------------
    def test_disabled_does_nothing(self):
        self.company.xtd_ai_mail_bills = False
        move, trap = self.receive()
        trap.assert_jobs_count(0)
        self.assertFalse(move.xtd_ai_mail_bill_state)

    def test_one_pdf_one_job(self):
        move, trap = self.receive()
        trap.assert_jobs_count(1)
        self.assertEqual(move.xtd_ai_mail_bill_state, "queued")

    def test_three_pdfs_three_jobs(self):
        moves, trap = self.receive(files=[self.pdf(), self.pdf(), self.pdf()])
        self.assertEqual(len(moves), 3)
        trap.assert_jobs_count(3)
        for move in moves:
            self.run_job(move)
        self.assertEqual(moves.mapped("xtd_ai_mail_bill_state"), ["done"] * 3)

    def test_without_attachment_no_job(self):
        _move, trap = self.receive(files=[])
        trap.assert_jobs_count(0)

    def test_manual_upload_is_not_enqueued(self):
        attachment = self.env["ir.attachment"].create(
            {"name": "f.pdf", "raw": make_pdf()}
        )
        with trap_jobs() as trap:
            self.journal.with_company(self.company)._create_document_from_attachment(
                attachment.ids
            )
        trap.assert_jobs_count(0)

    def test_bill_with_lines_is_left_alone(self):
        """What Odoo already read from an XML is not read again."""
        move = self.make_move(
            "in_invoice", self.vendor, 10, "2026-02-01", post=False
        )
        with trap_jobs() as trap:
            move.with_context(from_alias=True)._xtd_ai_mail_bill_enqueue()
        trap.assert_jobs_count(0)

    def test_job_function_allows_commit(self):
        function = self.env.ref("xtd_ai_tools_account.job_function_xtd_ai_mail_bill")
        self.assertTrue(function.allow_commit)

    # -- job ---------------------------------------------------------------
    def test_fills_draft_with_document_vendor_not_sender(self):
        sender = self.env["res.partner"].create(
            {"name": "Gestoria", "email": "gestoria@example.com"}
        )
        move, _trap = self.receive()
        self.assertEqual(move.partner_id, sender)
        provider = self.run_job(move)
        self.assertEqual(move.state, "draft")
        self.assertEqual(move.partner_id, self.vendor)
        self.assertEqual(len(move.invoice_line_ids), 1)
        self.assertEqual(move.xtd_ai_mail_bill_state, "done")
        self.assertIn("borrador", self.notes(move))
        self.assertFalse(move.activity_ids)
        offered = {tool.name for tool in provider.requests[0].tools}
        self.assertNotIn("create_vendor_bill", offered)
        conversation = self.env["xtd.ai.conversation"].search(
            [("user_id", "=", self.xempia.id)]
        )
        self.assertEqual(conversation.state, "closed")

    def test_unknown_vendor_is_left_to_a_person(self):
        sender = self.env["res.partner"].create(
            {"name": "Gestoria", "email": "gestoria@example.com"}
        )
        move, _trap = self.receive()
        args = self.fill_args(
            move, partner_id=0, new_partner={"name": "Nuevo Proveedor SL"}
        )
        self.run_job(move, args)
        self.assertEqual(move.xtd_ai_mail_bill_state, "skipped")
        self.assertFalse(move.invoice_line_ids)
        self.assertEqual(move.partner_id, sender)
        self.assertFalse(
            self.env["res.partner"].search([("name", "=", "Nuevo Proveedor SL")])
        )
        self.assertIn("Nuevo Proveedor SL", self.notes(move))
        self.assertEqual(move.activity_ids.user_id, self.biller)
        pending = self.env["xtd.ai.pending_action"].search(
            [("state", "=", "pending")]
        )
        self.assertFalse(pending)

    def test_card_about_another_bill_is_not_applied(self):
        (first, second), _trap = self.receive(files=[self.pdf(), self.pdf()])
        script = [
            tool_response(("fill_vendor_bill", self.fill_args(second))),
            text_response("Preparada."),
        ]
        self.run_job(first, script=script)
        self.assertFalse(second.invoice_line_ids)
        self.assertEqual(first.xtd_ai_mail_bill_state, "error")

    def test_same_pdf_twice(self):
        raw = self.pdf()
        first, _trap = self.receive(files=[raw])
        second, _trap = self.receive(files=[raw], sender="otro@example.com")
        self.run_job(first)
        self.assertEqual(first.xtd_ai_mail_bill_state, "done")
        self.run_job(second, script=[])
        self.assertEqual(second.xtd_ai_mail_bill_state, "skipped")
        self.assertTrue(second.activity_ids)

    def test_daily_limit(self):
        self.company.xtd_ai_mail_bills_daily_limit = 1
        moves, _trap = self.receive(files=[self.pdf(), self.pdf()])
        self.run_job(moves[0])
        provider = self.run_job(moves[1], script=[])
        self.assertFalse(provider.requests)
        self.assertEqual(moves[1].xtd_ai_mail_bill_state, "skipped")

    def test_paused(self):
        move, _trap = self.receive()
        self.company.xtd_ai_paused = True
        provider = self.run_job(move, script=[])
        self.assertFalse(provider.requests)
        self.assertEqual(move.xtd_ai_mail_bill_state, "skipped")

    def test_provider_failure(self):
        sender = self.env["res.partner"].create(
            {"name": "Gestoria", "email": "gestoria@example.com"}
        )
        move, _trap = self.receive()
        self.run_job(move, script=[])
        self.assertEqual(move.xtd_ai_mail_bill_state, "error")
        self.assertEqual(move.partner_id, sender)
        self.assertTrue(move.activity_ids)

    def test_interrupted_job_is_not_run_again(self):
        move, _trap = self.receive()
        move.xtd_ai_mail_bill_state = "running"
        provider = self.run_job(move, script=[])
        self.assertFalse(provider.requests)
        self.assertEqual(move.xtd_ai_mail_bill_state, "error")

    def test_multicompany(self):
        other = self._new_company("AI accounting company 3")
        other.xtd_ai_mail_bills = True
        self.assertIn(other, self.xempia.company_ids)
        move, _trap = self.receive()
        self.run_job(move)
        self.assertEqual(move.company_id, self.company)
        self.assertEqual(move.xtd_ai_mail_bill_state, "done")
