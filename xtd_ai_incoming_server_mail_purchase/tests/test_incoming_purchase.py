from email.message import EmailMessage
from unittest.mock import patch

from odoo.tests import tagged
from odoo.tests.common import new_test_user

from odoo.addons.queue_job.tests.common import trap_jobs
from odoo.addons.xtd_ai.providers.fake import FakeProvider, text_response, tool_response
from odoo.addons.xtd_ai.tests.common import AI_GROUPS, XtdAiCase, make_pdf

CONFIG = "xtd.ai.agent.config"


def raw_mail(sender="ventas@proveedor-prueba.example", subject="Pedido 4711"):
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = "pedidos@example.com"
    msg["Subject"] = subject
    msg["Message-Id"] = f"<{sender}-{subject}-{id(msg)}@example.com>"
    msg.set_content("Adjunto el pedido.")
    msg.add_attachment(
        make_pdf(), maintype="application", subtype="pdf", filename="pedido.pdf"
    )
    return msg.as_bytes()


@tagged("post_install", "-at_install")
class TestIncomingPurchase(XtdAiCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.buyer = new_test_user(
            cls.env,
            "xtd_ai_mail_buyer",
            groups=AI_GROUPS + ",purchase.group_purchase_user",
        )
        cls.vendor = cls.env["res.partner"].create(
            {"name": "Proveedor Correo SL", "supplier_rank": 1}
        )
        cls.product = cls.env["product.product"].create(
            {"name": "Palé Correo", "default_code": "PC-1", "type": "consu"}
        )
        cls.server = cls.env["fetchmail.server"].create(
            {
                "name": "Pedidos",
                "server_type": "imap",
                "server": "localhost",
                "object_id": cls.env["ir.model"]._get("purchase.order").id,
                "attach": True,
                "xtd_purchase_company_id": cls.company2.id,
            }
        )

    def process(self, raw=None):
        thread = self.env["mail.thread"].with_context(
            default_fetchmail_server_id=self.server.id
        )
        order_id = thread.message_process("purchase.order", raw or raw_mail())
        return self.env["purchase.order"].browse(order_id)

    # -- without AI ------------------------------------------------------
    def test_creates_draft_order_with_attachment(self):
        with trap_jobs() as trap:
            order = self.process()
        self.assertEqual(order.state, "draft")
        self.assertEqual(order.company_id, self.company2)
        # numbered by the sequence, never named after the subject
        self.assertNotEqual(order.name, "Pedido 4711")
        self.assertNotIn(order.name, ("New", "Nuevo", "/"))
        # unknown sender: the company itself is the provisional vendor
        self.assertEqual(order.partner_id, self.company2.partner_id)
        self.assertFalse(order.order_line)
        pdf = self.env["ir.attachment"].search(
            [("res_model", "=", "purchase.order"), ("res_id", "=", order.id)]
        )
        self.assertIn("pedido.pdf", pdf.mapped("name"))
        trap.assert_jobs_count(0)

    def test_numbered_in_spanish(self):
        # purchase compares the name with _("New") translated in ITS module
        self.env["res.lang"]._activate_lang("es_ES")
        self.env["ir.module.module"].search(
            [("name", "=", "purchase")]
        )._update_translations(["es_ES"])
        thread = self.env["mail.thread"].with_context(
            lang="es_ES", default_fetchmail_server_id=self.server.id
        )
        with trap_jobs():
            order_id = thread.message_process("purchase.order", raw_mail())
        order = self.env["purchase.order"].browse(order_id)
        self.assertNotIn(order.name, ("New", "Nuevo", "/", "Pedido 4711"))

    def test_known_sender_is_the_provisional_vendor(self):
        self.vendor.email = "ventas@proveedor-correo.example"
        with trap_jobs():
            order = self.process(raw_mail(sender="ventas@proveedor-correo.example"))
        self.assertEqual(order.partner_id, self.vendor)

    def test_internal_sender_is_not_the_vendor(self):
        self.buyer.partner_id.email = "comprador@globaltest.example"
        with trap_jobs():
            order = self.process(raw_mail(sender="comprador@globaltest.example"))
        self.assertEqual(order.partner_id, self.company2.partner_id)

    # -- with AI ---------------------------------------------------------
    def test_ai_check_enqueues_job(self):
        self.server.write({"xtd_ai_enabled": True, "xtd_ai_user_id": self.buyer.id})
        with trap_jobs() as trap:
            order = self.process()
        trap.assert_jobs_count(1)
        trap.assert_enqueued_job(
            self.server._xtd_ai_incoming_run, args=("purchase.order", order.id)
        )

    def test_job_function_allows_commit(self):
        function = self.env.ref(
            "xtd_ai_incoming_server_mail.job_function_xtd_ai_incoming_run"
        )
        self.assertTrue(function.allow_commit)
        self.assertEqual(function.name, "<fetchmail.server>._xtd_ai_incoming_run")

    def test_ai_fills_the_order_without_confirmation(self):
        self.server.write(
            {
                "xtd_ai_enabled": True,
                "xtd_ai_user_id": self.buyer.id,
                "xtd_purchase_company_id": self.company.id,
            }
        )
        with trap_jobs():
            order = self.process()
        provider = FakeProvider(
            [
                tool_response(
                    (
                        "get_record_attachments",
                        {"model": "purchase.order", "res_id": order.id},
                    )
                ),
                tool_response(
                    (
                        "fill_purchase_order",
                        {
                            "order_id": order.id,
                            "partner_id": self.vendor.id,
                            "vendor_reference": "PV-4711",
                            "lines": [
                                {
                                    "product_id": self.product.id,
                                    "quantity": 3,
                                    "price_unit": 40,
                                }
                            ],
                        },
                    )
                ),
                text_response("Preparado."),
            ]
        )
        with patch.object(
            self.registry[CONFIG], "_xtd_ai_build_provider", lambda *a, **k: provider
        ):
            self.server._xtd_ai_incoming_run("purchase.order", order.id)
        order.invalidate_recordset()
        self.assertEqual(order.state, "draft")
        self.assertEqual(order.partner_id, self.vendor)
        self.assertEqual(order.partner_ref, "PV-4711")
        self.assertEqual(order.order_line.product_id, self.product)
        self.assertAlmostEqual(order.amount_untaxed, 120)
        self.assertIn("rellenado por la IA", " ".join(order.message_ids.mapped("body")))

    def test_other_record_card_is_not_applied(self):
        with trap_jobs():
            order = self.process()
        action = self.env["xtd.ai.pending_action"].new(
            {
                "tool_name": "fill_purchase_order",
                "arguments": {"order_id": order.id + 1},
            }
        )
        self.assertFalse(order._xtd_ai_incoming_matches(action))
        action.arguments = {"order_id": order.id}
        self.assertTrue(order._xtd_ai_incoming_matches(action))
