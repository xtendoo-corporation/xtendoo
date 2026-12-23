from email.message import EmailMessage
from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from odoo.addons.queue_job.tests.common import trap_jobs
from odoo.addons.xtd_ai.providers.fake import FakeProvider, text_response, tool_response
from odoo.addons.xtd_ai.tests.common import make_pdf
from odoo.addons.xtd_ai_tools_account.tests.common import XtdAiAccountCase

CONFIG = "xtd.ai.agent.config"


def raw_mail(sender="proveedor@example.com", with_pdf=True):
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = "facturas@example.com"
    msg["Subject"] = "Factura FRA26/900"
    msg["Message-Id"] = f"<{sender}-{id(msg)}@example.com>"
    msg.set_content("Adjunto la factura.")
    if with_pdf:
        msg.add_attachment(
            make_pdf(), maintype="application", subtype="pdf", filename="factura.pdf"
        )
    return msg.as_bytes()


@tagged("post_install", "-at_install")
class TestIncomingMailAi(XtdAiAccountCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.model = cls.env["ir.model"]._get("account.move")
        cls.journal = cls.env["account.journal"].search(
            [("type", "=", "purchase"), ("company_id", "=", cls.company.id)], limit=1
        )
        cls.server = cls.env["fetchmail.server"].create(
            {
                "name": "Facturas",
                "server_type": "imap",
                "server": "localhost",
                "object_id": cls.model.id,
                "attach": True,
                "xtd_move_type": "in_invoice",
                "xtd_journal_id": cls.journal.id,
            }
        )

    def process(self, raw=None):
        thread = self.env["mail.thread"].with_context(
            default_fetchmail_server_id=self.server.id
        )
        move_id = thread.message_process("account.move", raw or raw_mail())
        return self.env["account.move"].browse(move_id)

    # -- without AI ----------------------------------------------------
    def test_creates_draft_vendor_bill_with_attachment(self):
        with trap_jobs() as trap:
            move = self.process()
        self.assertEqual(move.move_type, "in_invoice")
        self.assertEqual(move.state, "draft")
        self.assertEqual(move.journal_id, self.journal)
        pdf = self.env["ir.attachment"].search(
            [("res_model", "=", "account.move"), ("res_id", "=", move.id)]
        )
        self.assertIn("factura.pdf", pdf.mapped("name"))
        trap.assert_jobs_count(0)

    def test_forwarded_by_an_internal_user(self):
        # the gateway runs as the sender in sudo, which drops default_* keys
        self.biller.partner_id.email = "contabilidad@cliente-prueba.example"
        with trap_jobs():
            move = self.process(raw_mail(sender="contabilidad@cliente-prueba.example"))
        self.assertEqual(move.move_type, "in_invoice")
        self.assertEqual(move.journal_id, self.journal)

    # -- with AI ---------------------------------------------------------
    def test_ai_check_needs_a_user(self):
        with self.assertRaises(ValidationError):
            self.server.xtd_ai_enabled = True
        self.server.write({"xtd_ai_enabled": True, "xtd_ai_user_id": self.biller.id})

    def test_ai_check_enqueues_job(self):
        self.server.write({"xtd_ai_enabled": True, "xtd_ai_user_id": self.biller.id})
        with trap_jobs() as trap:
            move = self.process()
        trap.assert_jobs_count(1)
        trap.assert_enqueued_job(
            self.server._xtd_ai_incoming_run, args=("account.move", move.id)
        )

    def test_ai_fills_the_bill_without_confirmation(self):
        self.server.write({"xtd_ai_enabled": True, "xtd_ai_user_id": self.biller.id})
        with trap_jobs():
            move = self.process()
        percent = f"{self.company.account_purchase_tax_id.amount:g}"
        provider = FakeProvider(
            [
                tool_response(
                    (
                        "get_record_attachments",
                        {"model": "account.move", "res_id": move.id},
                    )
                ),
                tool_response(
                    (
                        "fill_vendor_bill",
                        {
                            "move_id": move.id,
                            "partner_id": self.vendor.id,
                            "ref": "FRA26/900",
                            "invoice_date": "2026-09-29",
                            "lines": [
                                {
                                    "description": "Material",
                                    "quantity": 2,
                                    "price_unit": 50,
                                    "tax": percent,
                                }
                            ],
                        },
                    )
                ),
                text_response("Preparada."),
            ]
        )
        with patch.object(
            self.registry[CONFIG], "_xtd_ai_build_provider", lambda *a, **k: provider
        ):
            self.server._xtd_ai_incoming_run("account.move", move.id)
        move.invalidate_recordset()
        self.assertEqual(move.state, "draft")
        self.assertEqual(move.ref, "FRA26/900")
        self.assertEqual(move.partner_id, self.vendor)
        self.assertEqual(len(move.invoice_line_ids), 1)
        action = self.env["xtd.ai.pending_action"].search(
            [("result_res_id", "=", move.id)]
        )
        self.assertEqual(action.state, "confirmed")

    def test_other_record_card_is_not_applied(self):
        other = (
            self.env["account.move"]
            .with_company(self.company)
            .create({"move_type": "in_invoice"})
        )
        move = (
            self.env["account.move"]
            .with_company(self.company)
            .create({"move_type": "in_invoice"})
        )
        action = self.env["xtd.ai.pending_action"].new(
            {"tool_name": "fill_vendor_bill", "arguments": {"move_id": other.id}}
        )
        self.assertFalse(move._xtd_ai_incoming_matches(action))
