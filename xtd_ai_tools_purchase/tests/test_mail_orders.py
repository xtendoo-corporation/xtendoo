from email.message import EmailMessage
from email.utils import make_msgid
from unittest.mock import patch

from odoo import SUPERUSER_ID
from odoo.tests import new_test_user, tagged

from odoo.addons.queue_job.tests.common import trap_jobs
from odoo.addons.xtd_ai.providers.fake import FakeProvider, text_response, tool_response
from odoo.addons.xtd_ai.tests.common import XtdAiCase, make_pdf
from odoo.addons.xtd_ai.tools.errors import XtdAiToolError

CONFIG = "xtd.ai.agent.config"


@tagged("post_install", "-at_install")
class TestMailOrders(XtdAiCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.responsible = new_test_user(
            cls.env,
            "ai_po_responsible",
            groups="purchase.group_purchase_user",
        )
        domain = cls.env["mail.alias.domain"].search([], limit=1) or cls.env[
            "mail.alias.domain"
        ].create({"name": "example.com"})
        cls.company.alias_domain_id = domain
        cls.company.write(
            {
                "xtd_ai_mail_po": True,
                "xtd_ai_mail_po_user_id": cls.responsible.id,
                "xtd_ai_mail_po_alias_name": "presupuestos-ai-test",
            }
        )
        cls.xempia = cls.env.ref("xtd_ai.user_xempia")
        cls.vendor = cls.env["res.partner"].create({"name": "Proveedor Correo SL"})
        cls.product = cls.env["product.product"].create(
            {"name": "Tornillo AI", "type": "consu", "standard_price": 99}
        )
        # a pricelist price that must never win over the price of the document
        cls.env["product.supplierinfo"].create(
            {
                "partner_id": cls.vendor.id,
                "product_tmpl_id": cls.product.product_tmpl_id.id,
                "price": 7,
                "discount": 50,
            }
        )

    def setUp(self):
        super().setUp()
        self.pdfs = 0
        config = self.registry[CONFIG]
        self.patch(config, "_xtd_ai_config_error", lambda *a: False)

    # -- helpers ---------------------------------------------------------
    def pdf(self):
        self.pdfs += 1
        return make_pdf(self.pdfs)

    def receive(self, files=None, sender="comercial@example.org"):
        """A real mail to the alias of the company, through the gateway."""
        msg = EmailMessage()
        alias = self.company.xtd_ai_mail_po_alias_id
        msg["From"] = sender
        msg["To"] = alias.alias_full_name
        msg["Subject"] = "Presupuesto"
        msg["Message-Id"] = make_msgid(domain="example.org")
        msg.set_content("Adjunto.")
        for i, raw in enumerate([self.pdf()] if files is None else files):
            msg.add_attachment(
                raw, maintype="application", subtype="pdf", filename=f"p{i}.pdf"
            )
        Order = self.env["purchase.order"]
        before = Order.search([])
        with trap_jobs() as trap:
            self.env["mail.thread"].message_process(None, msg.as_bytes())
        return Order.search([]) - before, trap

    def fill_args(self, order, partner_id=None, **extra):
        return {
            "order_id": order.id,
            "partner_id": self.vendor.id if partner_id is None else partner_id,
            "vendor_reference": f"PRE/{order.id}",
            "lines": [
                {
                    "product_id": self.product.id,
                    "description": "Tornillo del proveedor",
                    "quantity": 3,
                    "price_unit": 10,
                }
            ],
            **extra,
        }

    def run_job(self, order, args=None, script=None):
        if script is None:
            script = [
                tool_response(
                    (
                        "get_record_attachments",
                        {"model": "purchase.order", "res_id": order.id},
                    )
                ),
                tool_response(("fill_purchase_rfq", args or self.fill_args(order))),
                text_response("Preparada."),
            ]
        provider = FakeProvider(script)
        with patch.object(
            self.registry[CONFIG], "_xtd_ai_build_provider", lambda *a, **k: provider
        ):
            order.with_user(SUPERUSER_ID)._xtd_ai_mail_po_run()
        order.invalidate_recordset()
        return provider

    def notes(self, order):
        return " ".join(
            str(m.body)
            for m in order.message_ids
            if m.author_id == self.xempia.partner_id
        )

    # -- enqueue -----------------------------------------------------------
    def test_alias_creates_one_draft_and_one_job(self):
        order, trap = self.receive(files=[self.pdf(), self.pdf()])
        self.assertEqual(len(order), 1)
        trap.assert_jobs_count(1)
        self.assertEqual(order.state, "draft")
        self.assertEqual(order.xtd_ai_mail_po_state, "queued")
        self.assertNotEqual(order.name, "Presupuesto")
        self.assertEqual(order.company_id, self.company)
        self.assertEqual(order.partner_id, self.xempia.partner_id)
        self.assertTrue(self.xempia.has_group("purchase.group_purchase_user"))

    def test_disabled_does_nothing(self):
        self.company.xtd_ai_mail_po = False
        order, trap = self.receive()
        trap.assert_jobs_count(0)
        self.assertFalse(order.xtd_ai_mail_po_state)

    def test_without_attachment_no_job(self):
        order, trap = self.receive(files=[])
        trap.assert_jobs_count(0)
        self.assertFalse(order.xtd_ai_mail_po_state)

    def test_job_function_allows_commit(self):
        function = self.env.ref("xtd_ai_tools_purchase.job_function_xtd_ai_mail_po")
        self.assertTrue(function.allow_commit)

    # -- job ---------------------------------------------------------------
    def test_fills_draft_with_document_prices(self):
        order, _trap = self.receive()
        provider = self.run_job(order)
        self.assertEqual(order.xtd_ai_mail_po_state, "done", self.notes(order))
        self.assertEqual(order.state, "draft")
        self.assertEqual(order.partner_id, self.vendor)
        self.assertEqual(order.partner_ref, f"PRE/{order.id}")
        line = order.order_line
        self.assertEqual(line.product_id, self.product)
        self.assertEqual(line.product_qty, 3)
        self.assertEqual(line.price_unit, 10)
        self.assertEqual(line.discount, 0)
        self.assertEqual(line.name, "Tornillo del proveedor")
        self.assertIn("borrador", self.notes(order))
        self.assertFalse(order.activity_ids)
        offered = {tool.name for tool in provider.requests[0].tools}
        self.assertNotIn("create_purchase_rfq", offered)

    def test_unknown_product_is_a_note_and_an_activity(self):
        order, _trap = self.receive()
        args = self.fill_args(order)
        args["lines"].append(
            {
                "product_id": 0,
                "description": "Pieza rara",
                "quantity": 1,
                "price_unit": 5,
            }
        )
        products = self.env["product.product"].search_count([])
        self.run_job(order, args)
        self.assertEqual(order.xtd_ai_mail_po_state, "done", self.notes(order))
        note = order.order_line.filtered("display_type")
        self.assertIn("Pieza rara", note.name)
        self.assertEqual(order.amount_untaxed, 30)
        self.assertEqual(self.env["product.product"].search_count([]), products)
        self.assertIn("Pieza rara", self.notes(order))
        self.assertEqual(order.activity_ids.user_id, self.responsible)

    def test_unknown_vendor_is_left_to_a_person(self):
        order, _trap = self.receive()
        args = self.fill_args(
            order, partner_id=0, new_partner={"name": "Nuevo Proveedor SL"}
        )
        self.run_job(order, args)
        self.assertEqual(order.xtd_ai_mail_po_state, "skipped")
        self.assertFalse(order.order_line)
        self.assertFalse(
            self.env["res.partner"].search([("name", "=", "Nuevo Proveedor SL")])
        )
        self.assertIn("Nuevo Proveedor SL", self.notes(order))
        self.assertEqual(order.activity_ids.user_id, self.responsible)

    def test_card_about_another_order_is_not_applied(self):
        first, _trap = self.receive()
        second, _trap = self.receive()
        script = [
            tool_response(("fill_purchase_rfq", self.fill_args(second))),
            text_response("Preparada."),
        ]
        self.run_job(first, script=script)
        self.assertFalse(second.order_line)
        self.assertEqual(first.xtd_ai_mail_po_state, "error")

    def test_same_pdf_twice(self):
        raw = self.pdf()
        first, _trap = self.receive(files=[raw])
        second, _trap = self.receive(files=[raw], sender="otro@example.org")
        self.run_job(first)
        provider = self.run_job(second, script=[])
        self.assertFalse(provider.requests)
        self.assertEqual(second.xtd_ai_mail_po_state, "skipped")

    def test_daily_limit_and_pause(self):
        self.company.xtd_ai_mail_po_daily_limit = 1
        first, _trap = self.receive()
        second, _trap = self.receive()
        self.run_job(first)
        self.run_job(second, script=[])
        self.assertEqual(second.xtd_ai_mail_po_state, "skipped")
        self.company.write({"xtd_ai_mail_po_daily_limit": 0, "xtd_ai_paused": True})
        third, _trap = self.receive()
        provider = self.run_job(third, script=[])
        self.assertFalse(provider.requests)
        self.assertEqual(third.xtd_ai_mail_po_state, "skipped")

    def test_provider_failure(self):
        order, _trap = self.receive()
        self.run_job(order, script=[])
        self.assertEqual(order.xtd_ai_mail_po_state, "error")
        self.assertEqual(order.state, "draft")
        self.assertTrue(order.activity_ids)

    def test_order_with_lines_is_not_filled_again(self):
        order, _trap = self.receive()
        self.run_job(order)
        toolbox = self.env["xtd.ai.toolbox.purchase"].with_user(self.responsible)
        with self.assertRaisesRegex(XtdAiToolError, "sin líneas"):
            toolbox.tool_fill_purchase_rfq(self.fill_args(order))
