import importlib.util
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading

from odoo import _, api, models
from odoo.exceptions import UserError
from odoo.tools import config

_logger = logging.getLogger(__name__)

DEFAULT_STT_MODEL = "small"
DEFAULT_STT_LANGUAGE = "es"
DEFAULT_STT_MAX_MB = 5
DEFAULT_STT_MAX_CONCURRENT = 2

# Transcription runs in a child process: the model (~1 GB of address space) never
# lives in the Odoo worker, whose address-space limit (limit_memory_hard) it would
# hit, and a crash or a long audio cannot take the worker down.
_SLOTS = {}
_SLOTS_LOCK = threading.Lock()
SUBPROCESS_TIMEOUT = 180

_SCRIPT = """
import json, sys
from faster_whisper import WhisperModel
model_path, audio, language, threads = sys.argv[1:5]
model = WhisperModel(
    model_path, device="cpu", compute_type="int8", cpu_threads=int(threads)
)
segments, _info = model.transcribe(
    audio,
    language=language or None,
    beam_size=1,
    vad_filter=True,
    condition_on_previous_text=False,
)
print(json.dumps({"text": " ".join(s.text.strip() for s in segments).strip()}))
"""


def _unlimited_address_space():
    import resource

    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    resource.setrlimit(resource.RLIMIT_AS, (hard, hard))


def _slots(limit):
    with _SLOTS_LOCK:
        return _SLOTS.setdefault(limit, threading.BoundedSemaphore(limit))


class XtdAiStt(models.AbstractModel):
    """Voice dictation: audio -> text, locally (faster-whisper).

    The audio never reaches the Anthropic API (it has no audio input) nor the
    database: it is transcribed in a temporary file that is deleted at once, and
    only the text goes back to the composer, where the user reviews it before
    sending. Everything after that is the normal chat flow (policies and
    confirmation cards unchanged).
    """

    _name = "xtd.ai.stt"
    _description = "AI voice dictation (speech to text)"

    # ------------------------------------------------------------------
    # configuration
    # ------------------------------------------------------------------
    @api.model
    def _xtd_ai_stt_param(self, key, default):
        # sudo: system parameters
        return (
            self.env["ir.config_parameter"].sudo().get_param(f"xtd_ai.stt_{key}", default)
        )

    @api.model
    def _xtd_ai_stt_int(self, key, default):
        try:
            value = int(self._xtd_ai_stt_param(key, default))
        except (TypeError, ValueError):
            return default
        return value if value > 0 else default

    @api.model
    def _xtd_ai_stt_enabled(self):
        return str(self._xtd_ai_stt_param("enabled", "True")).lower() not in (
            "false",
            "0",
            "",
        )

    @api.model
    def _xtd_ai_stt_model_path(self):
        """Directory of the CTranslate2 model, or a model size name to resolve."""
        name = (self._xtd_ai_stt_param("model", DEFAULT_STT_MODEL) or "").strip()
        base = (self._xtd_ai_stt_param("model_dir", "") or "").strip()
        if not base:
            base = os.path.join(config["data_dir"], "xtd_ai_models")
        if os.path.isabs(name):
            return name
        # Plain name only: no path traversal out of the models directory
        return os.path.join(base, os.path.basename(name))

    @api.model
    def _xtd_ai_stt_available(self):
        """True when dictation is enabled and the engine and model are installed."""
        if not self._xtd_ai_stt_enabled():
            return False
        if importlib.util.find_spec("faster_whisper") is None:
            return False
        return os.path.isfile(os.path.join(self._xtd_ai_stt_model_path(), "model.bin"))

    @api.model
    def _xtd_ai_stt_max_bytes(self):
        return self._xtd_ai_stt_int("max_mb", DEFAULT_STT_MAX_MB) * 1024 * 1024

    # ------------------------------------------------------------------
    # engine (overridable: tests replace it, another provider can be plugged)
    # ------------------------------------------------------------------
    @api.model
    def _xtd_ai_stt_engine(self, path, language):
        """Transcribe the audio file at ``path``; return the text."""
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                _SCRIPT,
                self._xtd_ai_stt_model_path(),
                path,
                language or "",
                str(self._xtd_ai_stt_int("threads", 4)),
            ],
            capture_output=True,
            text=True,
            timeout=SUBPROCESS_TIMEOUT,
            preexec_fn=_unlimited_address_space,
            check=False,
        )
        if proc.returncode:
            raise RuntimeError(proc.stderr.strip()[-500:] or "exit %s" % proc.returncode)
        return json.loads(proc.stdout.strip().splitlines()[-1])["text"]

    # ------------------------------------------------------------------
    # public entry point
    # ------------------------------------------------------------------
    @api.model
    def _xtd_ai_transcribe(self, data, suffix=".webm"):
        """Transcribe ``data`` (audio bytes) and return the text.

        Checks the size, limits concurrent transcriptions and always deletes the
        temporary file. Raises ``UserError`` with a message for the user.
        """
        self.env["xtd.ai.conversation"]._xtd_ai_check_user(self.env.user)
        if not self._xtd_ai_stt_available():
            raise UserError(_("El dictado por voz no está disponible en este servidor."))
        if not data:
            raise UserError(_("No se ha recibido audio."))
        if len(data) > self._xtd_ai_stt_max_bytes():
            raise UserError(
                _(
                    "La grabación es demasiado larga. Máximo %s MB.",
                    self._xtd_ai_stt_max_bytes() // (1024 * 1024),
                )
            )
        slots = _slots(self._xtd_ai_stt_int("max_concurrent", DEFAULT_STT_MAX_CONCURRENT))
        if not slots.acquire(blocking=False):
            raise UserError(
                _("Hay demasiadas transcripciones en curso. Inténtalo de nuevo en unos segundos.")
            )
        language = (self._xtd_ai_stt_param("language", DEFAULT_STT_LANGUAGE) or "").strip()
        path = None
        try:
            fd, path = tempfile.mkstemp(prefix="xtd_ai_voice_", suffix=suffix)
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            try:
                text = self._xtd_ai_stt_engine(path, language)
            except UserError:
                raise
            except Exception as exc:  # noqa: BLE001 - corrupt audio, engine failure
                _logger.warning("xtd_ai: transcription failed: %s", exc)
                raise UserError(
                    _("No se ha podido transcribir el audio. Prueba a grabarlo de nuevo.")
                ) from exc
        finally:
            slots.release()
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    pass
        self.env["xtd.ai.audit"]._xtd_ai_log(
            "voice_transcribe",
            "ok",
            user_id=self.env.uid,
            company_id=self.env.company.id,
            tool_name="voice_transcribe",
            arguments={"bytes": len(data), "chars": len(text)},
        )
        return text
