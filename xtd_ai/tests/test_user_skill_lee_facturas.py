import unittest
from unittest.mock import patch

from odoo.modules.registry import Registry
from odoo.tests import tagged
from odoo.tests.common import get_db_name

from odoo.addons.xtd_ai.providers.fake import FakeProvider, text_response, tool_response
from odoo.addons.xtd_ai.tests.common import make_pdf
from odoo.addons.xtd_ai_tools_account.tests.common import XtdAiAccountCase

CONFIG = "xtd.ai.agent.config"


@tagged("post_install", "-at_install")
class TestLeeFacturas(XtdAiAccountCase):
    """The guide example: «lee los adjuntos de mis facturas en borrador y
    completa el borrador», through the real loop with a scripted model."""

    @classmethod
    def setUpClass(cls):
        if "xtd.ai.toolbox.account" not in Registry(get_db_name()):
            raise unittest.SkipTest("xtd_ai_tools_account is not installed")
        super().setUpClass()
        cls.Skill = cls.env["xtd.ai.user.skill"]

    def draft_with_pdf(self, with_pdf=True):
        move = (
            self.env["account.move"]
            .with_company(self.company)
            .create({"move_type": "in_invoice"})
        )
        if with_pdf:
            self.env["ir.attachment"].create(
                {
                    "name": f"proveedor-{move.id}.pdf",
                    "raw": make_pdf(),
                    "res_model": "account.move",
                    "res_id": move.id,
                }
            )
        return move

    def fill_args(self, move):
        return {
            "move_id": move.id,
            "partner_id": self.vendor.id,
            "ref": f"FRA26/{move.id}",
            "invoice_date": "2026-09-29",
            "invoice_date_due": "2026-10-29",
            "lines": [
                {"description": "Material", "quantity": 1, "price_unit": 50},
            ],
        }

    def test_lee_facturas_chains_existing_tools_with_cards(self):
        with_pdf = [self.draft_with_pdf() for _i in range(8)]
        self.draft_with_pdf(with_pdf=False)
        skill = self.Skill.with_user(self.biller).create(
            self.Skill._xtd_ai_example_vals()
        )
        run, _token = (
            self.env["xtd.ai.conversation"]
            .with_user(self.biller)
            ._xtd_ai_start_run("las de este mes", skill={"command": "lee-facturas"})
        )
        run = run.sudo()
        self.assertEqual(run.user_skill_id, skill)
        expected = self.env["account.move"].search(
            [
                ("move_type", "=", "in_invoice"),
                ("state", "=", "draft"),
                ("attachment_ids", "!=", False),
                ("company_id", "=", self.company.id),
            ],
            order="invoice_date desc, id desc",
        )
        self.assertEqual(set(expected.ids), set(m.id for m in with_pdf))
        first_five = expected[:5]
        script = [
            tool_response(("load_skill", {"skill": "contabilidad"})),
            tool_response(
                (
                    "search_invoices",
                    {
                        "move_type": "vendor_bill",
                        "state": "draft",
                        "has_attachment": True,
                        "limit": 50,
                    },
                )
            ),
            # something the skill does not list: the gateway must refuse it
            tool_response(("create_contact", {"name": "Intruso Skill SL"})),
        ]
        for move in first_five:
            script.append(
                tool_response(
                    (
                        "get_record_attachments",
                        {"model": "account.move", "res_id": move.id},
                    )
                )
            )
        for move in first_five:
            script.append(tool_response(("fill_vendor_bill", self.fill_args(move))))
        script.append(
            text_response("He preparado 5 borradores. ¿Sigo con los 3 siguientes?")
        )
        provider = FakeProvider(script)
        patcher = patch.object(
            self.registry[CONFIG], "_xtd_ai_build_provider", lambda *a, **k: provider
        )
        patcher.start()
        self.addCleanup(patcher.stop)

        run.with_user(self.biller)._xtd_ai_job_run()

        self.assertEqual(run.state, "done", run.error)
        # the model got the skill as the user's message and only the listed tools
        first_request = provider.requests[0]
        self.assertIn(
            "[Skill del usuario /lee-facturas v1", first_request.messages[-1].text
        )
        offered = {t.name for t in first_request.tools}
        registry_tools = self.env["xtd.ai.toolbox"]._xtd_ai_tools()
        core = {name for name, tool in registry_tools.items() if tool["core"]}
        allowed = {"search_invoices", "get_record_attachments", "fill_vendor_bill"}
        self.assertTrue(offered <= core | allowed, offered - core - allowed)
        self.assertIn("fill_vendor_bill", offered)
        self.assertNotIn("create_contact", offered)
        # create_contact was refused by the gateway
        self.assertFalse(
            self.env["res.partner"].search([("name", "=", "Intruso Skill SL")])
        )
        refused = self.audits(run, tool_name="create_contact")
        self.assertEqual(refused.mapped("error_code"), ["unknown_tool"])
        # five cards (a document is read: every write asks), nothing written yet
        cards = (
            self.env["xtd.ai.pending_action"].sudo().search([("run_id", "=", run.id)])
        )
        self.assertEqual(cards.mapped("tool_name"), ["fill_vendor_bill"] * 5)
        self.assertEqual(set(cards.mapped("state")), {"pending"})
        for move in expected:
            self.assertFalse(move.invoice_line_ids)
        self.assertEqual(
            len(
                run.conversation_id.message_ids.filtered(
                    lambda m: m.role == "assistant"
                )
            ),
            1,
        )
