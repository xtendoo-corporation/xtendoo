import os
from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import XtdAiCase

ENGINE = "odoo.addons.xtd_ai.models.xtd_ai_stt.XtdAiStt._xtd_ai_stt_engine"
AVAILABLE = "odoo.addons.xtd_ai.models.xtd_ai_stt.XtdAiStt._xtd_ai_stt_available"


@tagged("post_install", "-at_install")
class TestStt(XtdAiCase):
    """Voice dictation: audio -> text with a swappable engine; nothing is stored."""

    def stt(self, user=None):
        return self.env["xtd.ai.stt"].with_user(user or self.user)

    def test_transcribe_returns_text_and_audits_without_audio(self):
        seen = {}

        def engine(this, path, language):
            seen["exists"] = os.path.exists(path)
            seen["path"] = path
            seen["language"] = language
            return "crea un presupuesto"

        with patch(AVAILABLE, return_value=True), patch(ENGINE, engine):
            text = self.stt()._xtd_ai_transcribe(b"audio-bytes", ".webm")
        self.assertEqual(text, "crea un presupuesto")
        self.assertTrue(seen["exists"])
        self.assertEqual(seen["language"], "es")
        self.assertFalse(os.path.exists(seen["path"]), "temp audio must be deleted")
        audit = self.env["xtd.ai.audit"].search(
            [("event", "=", "voice_transcribe")], order="id desc", limit=1
        )
        self.assertEqual(audit.user_id, self.user)
        self.assertEqual(audit.arguments, {"bytes": 11, "chars": 19})

    def test_temp_file_deleted_when_engine_fails(self):
        seen = {}

        def engine(this, path, language):
            seen["path"] = path
            raise RuntimeError("boom")

        with patch(AVAILABLE, return_value=True), patch(ENGINE, engine):
            with self.assertRaises(UserError):
                self.stt()._xtd_ai_transcribe(b"xx")
        self.assertFalse(os.path.exists(seen["path"]))

    def test_rejects_empty_too_big_and_unavailable(self):
        with patch(AVAILABLE, return_value=True), patch(ENGINE, return_value="x"):
            with self.assertRaises(UserError):
                self.stt()._xtd_ai_transcribe(b"")
            self.env["ir.config_parameter"].sudo().set_param("xtd_ai.stt_max_mb", "1")
            with self.assertRaises(UserError):
                self.stt()._xtd_ai_transcribe(b"x" * (1024 * 1024 + 1))
        with patch(AVAILABLE, return_value=False):
            with self.assertRaises(UserError):
                self.stt()._xtd_ai_transcribe(b"x")

    def test_requires_ai_group(self):
        with patch(AVAILABLE, return_value=True), patch(ENGINE, return_value="x"):
            with self.assertRaises(AccessError):
                self.stt(self.plain)._xtd_ai_transcribe(b"x")

    def test_concurrency_limit(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "xtd_ai.stt_max_concurrent", "1"
        )
        stt = self.stt()

        def engine(this, path, language):
            # a second transcription while this one runs is refused
            with self.assertRaises(UserError):
                stt._xtd_ai_transcribe(b"y")
            return "ok"

        with patch(AVAILABLE, return_value=True), patch(ENGINE, engine):
            self.assertEqual(stt._xtd_ai_transcribe(b"x"), "ok")

    def test_available_needs_enabled_engine_and_model(self):
        stt = self.stt()
        params = self.env["ir.config_parameter"].sudo()
        params.set_param("xtd_ai.stt_enabled", "False")
        self.assertFalse(stt._xtd_ai_stt_available())
        params.set_param("xtd_ai.stt_enabled", "True")
        params.set_param("xtd_ai.stt_model_dir", "/nonexistent/dir")
        self.assertFalse(stt._xtd_ai_stt_available())

    def test_model_name_cannot_escape_the_models_dir(self):
        params = self.env["ir.config_parameter"].sudo()
        params.set_param("xtd_ai.stt_model_dir", "/srv/models")
        params.set_param("xtd_ai.stt_model", "../../etc")
        self.assertEqual(self.stt()._xtd_ai_stt_model_path(), "/srv/models/etc")
