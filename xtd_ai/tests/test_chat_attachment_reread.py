import base64

from odoo.tests import tagged

from .common import XtdAiCase, make_pdf, make_png

TOOL = "read_chat_attachment"


@tagged("post_install", "-at_install")
class TestChatAttachmentReread(XtdAiCase):
    """read_chat_attachment: an attachment of an earlier message can be read again
    (the history only keeps a note of it), within the conversation and the user's
    rights."""

    def first_turn(self, user=None, name="factura.pdf", raw=None):
        """A finished run whose message carried an attachment."""
        user = user or self.user
        att = self.upload(user, raw=raw, name=name)
        run, _token = self.start_run(user, text="mira esto", attachment_ids=[att.id])
        run._xtd_ai_finish("done")
        return att

    def second_turn(self, user=None, text="y en la segunda página?"):
        run, _token = self.start_run(user or self.user, text=text)
        return run

    def read(self, run, att_id, user=None):
        return self.call(user or self.user, run, TOOL, {"attachment_id": att_id})

    def read_ids(self, run):
        message = run.conversation_id._xtd_ai_last_user_message()
        return set(message.record_attachment_ids.ids)

    # ------------------------------------------------------------------
    def test_rereads_an_attachment_of_an_earlier_message(self):
        att = self.first_turn()
        run = self.second_turn()
        result = self.read(run, att.id)
        self.assertFalse(result["isError"], result)
        data = result["structuredContent"]["data"]
        self.assertEqual(data["attachment"]["id"], att.id)
        self.assertEqual(data["attachment"]["name"]["untrusted_text"], "factura.pdf")
        # the agent loop downloads it with the id of the result
        self.assertEqual(result["_meta"]["xtd_ai/attachments"], [att.id])
        # kept on the request: its writes are cards and xtd_ai/attachment serves it
        self.assertEqual(self.read_ids(run), {att.id})
        self.assertTrue(run.conversation_id._xtd_ai_run_has_attachments())
        status, response = self.rpc(self.user, run, "xtd_ai/attachment", {"id": att.id})
        self.assertEqual(status, 200, response)
        self.assertEqual(
            base64.b64decode(response["result"]["data_base64"]), att.raw
        )

    def test_an_attachment_of_the_current_message_is_not_sent_twice(self):
        att = self.upload(self.user)
        run, _token = self.start_run(self.user, text="mira", attachment_ids=[att.id])
        result = self.read(run, att.id)
        self.assertFalse(result["isError"], result)
        self.assertIn("ya lo tienes", result["structuredContent"]["data"]["note"])
        self.assertNotIn("_meta", result)
        self.assertEqual(self.read_ids(run), set())

    def test_only_attachments_of_this_conversation(self):
        other = self.first_turn(self.user2)  # another user's conversation
        run = self.second_turn()
        result = self.read(run, other.id)
        self.assertTrue(result["isError"], result)
        self.assertEqual(result["structuredContent"]["error"]["code"], "not_found")
        # nor a document that belongs to a record
        partner = self.env["res.partner"].create({"name": "Adjunto Ajeno SL"})
        doc = self.env["ir.attachment"].create(
            {
                "name": "x.pdf",
                "raw": make_pdf(),
                "res_model": "res.partner",
                "res_id": partner.id,
            }
        )
        result = self.read(run, doc.id)
        self.assertEqual(result["structuredContent"]["error"]["code"], "not_found")
        self.assertEqual(self.read_ids(run), set())

    def test_an_unreadable_attachment_is_refused(self):
        att = self.first_turn()
        run = self.second_turn()
        att.sudo().unlink()  # gone (purged or deleted) since that message
        result = self.read(run, att.id)
        self.assertEqual(result["structuredContent"]["error"]["code"], "not_found")

    def test_limit_of_documents_per_request(self):
        limit = self.env["xtd.ai.conversation"]._xtd_ai_attachment_limits()[1]
        atts = [self.first_turn(raw=make_png(), name=f"f{i}.png") for i in range(limit + 1)]
        run = self.second_turn()
        for att in atts[:limit]:
            self.assertFalse(self.read(run, att.id)["isError"])
        result = self.read(run, atts[limit].id)
        self.assertEqual(result["structuredContent"]["error"]["code"], "validation")

    def test_schema_and_kind(self):
        toolbox = self.env["xtd.ai.toolbox"]
        tool = toolbox._xtd_ai_tools()[TOOL]
        schema = toolbox._xtd_ai_schema(tool)
        self.assertEqual(schema["required"], ["attachment_id"])
        self.assertEqual(tool["kind"], "read")
        self.assertTrue(tool["core"] or not tool["skill"])  # always loaded
        run = self.second_turn()
        result = self.call(self.user, run, TOOL, {})
        self.assertEqual(result["structuredContent"]["error"]["code"], "validation")
