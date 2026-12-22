"""«Sugerencia de mejora»: local record and delivery to Xtendoo.

The exact text that leaves the database is stored here (transparency, GDPR).
Delivery is a cron with its own back-off, not a queue job: it works without the
job runner, survives restarts and picks up the suggestions written before the
administrator set the token.
"""

import hashlib
import json
import logging
import time
from datetime import timedelta
from urllib.parse import urlsplit

import requests

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from ..tools import feedback_protocol as protocol
from .xtd_ai_audit import (
    DEFAULT_CONVERSATION_RETENTION_DAYS,
    MIN_CONVERSATION_RETENTION_DAYS,
    retention_days,
)

_logger = logging.getLogger(__name__)

ENABLED_PARAM = "xtd_ai.feedback_enabled"
URL_PARAM = "xtd_ai.feedback_url"
TOKEN_PARAM = "xtd_ai.feedback_token"
DEFAULT_URL = "https://www.xtendoo.es"
LOOPBACK = ("localhost", "127.0.0.1", "::1")
TIMEOUT = 15
FILE_TIMEOUT = 60
BACKOFF_MINUTES = (1, 5, 30, 120)
RETRY_STATUSES = (408, 409)
# 429: the receiver counts over a day (or is full): insisting sooner is useless
LIMIT_WAIT = timedelta(days=1)
SEND_BATCH = 20


class FeedbackDeliveryError(Exception):
    """Delivery failed. ``retryable``: worth trying again later by itself.
    ``wait``: nothing else should be sent for that long."""

    def __init__(self, message, retryable=False, wait=None):
        super().__init__(message)
        self.retryable = retryable
        self.wait = wait


class XtdAiFeedback(models.Model):
    _name = "xtd.ai.feedback"
    _description = "AI agent: improvement suggestion"
    _order = "id desc"
    _rec_name = "remote_ref"

    user_id = fields.Many2one(
        "res.users",
        string="Usuario",
        required=True,
        readonly=True,
        ondelete="cascade",
        index=True,
    )
    company_id = fields.Many2one("res.company", string="Compañía", readonly=True)
    suggestion = fields.Text(string="Sugerencia", readonly=True)
    category = fields.Selection(
        protocol.CATEGORIES, string="Tipo", required=True, readonly=True
    )
    state = fields.Selection(
        [
            ("queued", "Pendiente de envío"),
            ("sent", "Enviada"),
            ("error", "Error"),
        ],
        string="Estado",
        default="queued",
        required=True,
        readonly=True,
        index=True,
    )
    payload = fields.Text(
        string="Contenido enviado",
        readonly=True,
        help="El texto exacto que sale de esta base de datos.",
    )
    payload_hash = fields.Char(string="SHA-256", readonly=True)
    suggestion_hash = fields.Char(readonly=True, index=True)
    pseudonymized = fields.Boolean(string="Nombres ocultos", readonly=True)
    edited = fields.Boolean(string="Editada por el usuario", readonly=True)
    mapping = fields.Json(
        readonly=True,
        groups="xtd_ai.group_xtd_ai_manager",
        help="Token -> original. Never sent.",
    )
    mapping_text = fields.Text(
        string="Correspondencias (no se envían)",
        compute="_compute_mapping_text",
        groups="xtd_ai.group_xtd_ai_manager",
    )
    attachment_ids = fields.One2many(
        "ir.attachment",
        "res_id",
        string="Documentos enviados",
        domain=[("res_model", "=", "xtd.ai.feedback")],
        readonly=True,
    )
    consent_date = fields.Datetime(string="Consentimiento", readonly=True)
    remote_ref = fields.Char(string="Referencia", readonly=True)
    sent_date = fields.Datetime(string="Enviada el", readonly=True)
    attempts = fields.Integer(string="Intentos", readonly=True)
    next_attempt = fields.Datetime(string="Próximo intento", readonly=True)
    error = fields.Char(string="Último error", readonly=True)

    def _compute_mapping_text(self):
        for feedback in self:
            feedback.mapping_text = "\n".join(
                f"{token} = {name}" for token, name in (feedback.mapping or {}).items()
            )

    @api.depends("remote_ref", "suggestion")
    def _compute_display_name(self):
        for feedback in self:
            feedback.display_name = (
                feedback.remote_ref
                or " ".join((feedback.suggestion or "").split())[:60]
            )

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    @api.model
    def _xtd_ai_feedback_param(self, key):
        # sudo: system parameters, read only by this model
        return (self.env["ir.config_parameter"].sudo().get_param(key) or "").strip()

    @api.model
    def _xtd_ai_feedback_enabled(self):
        # A missing parameter means off: it is installed as True (noupdate).
        return self._xtd_ai_feedback_param(ENABLED_PARAM) == "True"

    @api.model
    def _xtd_ai_feedback_check_url(self, url):
        """Base URL without a trailing slash. HTTPS only, except on this machine."""
        url = (url or "").strip().rstrip("/")
        try:
            parts = urlsplit(url)
            host = parts.hostname
        except ValueError:
            parts = host = None
        if (
            not host
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
            or not (
                parts.scheme == "https" or (parts.scheme == "http" and host in LOOPBACK)
            )
        ):
            raise UserError(
                self.env._("La dirección de envío no es válida: debe ser https://…")
            )
        return url

    # ------------------------------------------------------------------
    # HTTP
    # ------------------------------------------------------------------
    @api.model
    def _xtd_ai_feedback_request(
        self, method, path, body=b"", content_type=None, timeout=TIMEOUT
    ):
        """Signed request to Xtendoo; returns the JSON answer.

        Errors never carry the body, the token nor the text of the answer.
        """
        token = self._xtd_ai_feedback_param(TOKEN_PARAM)
        if not token:
            raise FeedbackDeliveryError(
                self.env._("Falta el token de Xtendoo en Ajustes → Agente IA."), True
            )
        base = self._xtd_ai_feedback_check_url(
            self._xtd_ai_feedback_param(URL_PARAM) or DEFAULT_URL
        )
        timestamp = str(int(time.time()))
        headers = {
            "Authorization": f"Bearer {token}",
            protocol.HEADER_TIMESTAMP: timestamp,
            protocol.HEADER_SIGNATURE: protocol.sign(
                token, timestamp, method, path, body
            ),
        }
        if content_type:
            headers["Content-Type"] = content_type
        try:
            response = requests.request(
                method,
                base + path,
                data=body or None,
                headers=headers,
                timeout=timeout,
                allow_redirects=False,  # never hand the token to another host
            )
        except requests.RequestException as exc:
            raise FeedbackDeliveryError(
                self.env._("Sin conexión con Xtendoo (%s).", type(exc).__name__), True
            ) from None
        status = response.status_code
        if status in (200, 201):
            try:
                answer = response.json()
            except ValueError:
                answer = None
            if isinstance(answer, dict):
                return answer
            raise FeedbackDeliveryError(
                self.env._("Respuesta inesperada del servidor."), True
            )
        messages = {
            401: self.env._("Xtendoo no reconoce el token."),
            413: self.env._("El envío es demasiado grande."),
            422: self.env._("Xtendoo ha rechazado el formato del envío."),
            429: self.env._(
                "Xtendoo no admite más envíos por ahora; se reintentará mañana."
            ),
        }
        raise FeedbackDeliveryError(
            messages.get(status) or self.env._("Error del servidor (%s).", status),
            status in RETRY_STATUSES or status >= 500,
            LIMIT_WAIT if status == 429 else None,
        )

    @api.model
    def _xtd_ai_feedback_test(self):
        """``(ok, message)`` for the settings button."""
        try:
            self._xtd_ai_feedback_request("GET", protocol.PATH_PING)
        except (FeedbackDeliveryError, UserError) as exc:
            return False, str(exc)
        return True, self.env._("Conexión correcta con Xtendoo.")

    # ------------------------------------------------------------------
    # Delivery
    # ------------------------------------------------------------------
    @api.model
    def _xtd_ai_feedback_wake_up(self, at=None):
        # sudo: users cannot read crons
        cron = self.env.ref(
            "xtd_ai.cron_xtd_ai_feedback_send", raise_if_not_found=False
        )
        if cron:
            cron.sudo()._trigger(at=at)

    def _xtd_ai_feedback_deliver(self):
        """Send the suggestion and its documents. Safe to repeat: the receiver
        answers with the same reference for the same idempotency key."""
        self.ensure_one()
        answer = self._xtd_ai_feedback_request(
            "POST",
            protocol.PATH_SUGGESTIONS,
            self.payload.encode(),
            "application/json",
        )
        ref = answer.get("ref")
        if not isinstance(ref, str) or not ref.replace("-", "").isalnum():
            raise FeedbackDeliveryError(
                self.env._("Respuesta inesperada del servidor."), True
            )
        for attachment in self.attachment_ids:
            raw = attachment.raw or b""
            self._xtd_ai_feedback_request(
                "POST",
                protocol.attachment_path(ref, hashlib.sha256(raw).hexdigest()),
                raw,
                attachment.mimetype,
                timeout=FILE_TIMEOUT,
            )
        return ref

    def _xtd_ai_feedback_try(self):
        """One delivery attempt; the outcome is written on the record."""
        self.ensure_one()
        now = fields.Datetime.now()
        try:
            ref = self._xtd_ai_feedback_deliver()
        except (FeedbackDeliveryError, UserError) as exc:
            wait = getattr(exc, "wait", None)
            if wait:
                # not a failed attempt: everything pending waits
                at = now + wait
                self.search([("state", "=", "queued")]).write(
                    {"next_attempt": at, "error": str(exc)[:200]}
                )
                self._xtd_ai_feedback_wake_up(at)
                return False
            attempts = self.attempts + 1
            retry = getattr(exc, "retryable", False) and attempts <= len(
                BACKOFF_MINUTES
            )
            vals = {
                "attempts": attempts,
                "error": str(exc)[:200],
                "state": "queued" if retry else "error",
                "next_attempt": False,
            }
            if retry:
                at = now + timedelta(minutes=BACKOFF_MINUTES[attempts - 1])
                vals["next_attempt"] = at
                self._xtd_ai_feedback_wake_up(at)
            self.write(vals)
            _logger.warning(
                "AI suggestion %s not delivered (attempt %s)", self.id, attempts
            )
            return False
        self.write(
            {
                "state": "sent",
                "remote_ref": ref,
                "sent_date": now,
                "attempts": self.attempts + 1,
                "next_attempt": False,
                "error": False,
            }
        )
        return True

    @api.model
    def _xtd_ai_feedback_due_domain(self):
        return [
            ("state", "=", "queued"),
            "|",
            ("next_attempt", "=", False),
            ("next_attempt", "<=", fields.Datetime.now()),
        ]

    @api.model
    def _xtd_ai_cron_feedback_send(self):
        """Deliver what is due. Without a token (or switched off) all waits."""
        if not self._xtd_ai_feedback_enabled() or not self._xtd_ai_feedback_param(
            TOKEN_PARAM
        ):
            return
        due = self.search(
            self._xtd_ai_feedback_due_domain(), order="id", limit=SEND_BATCH
        )
        for feedback in due:
            # a 429 on an earlier one postpones the rest
            if not feedback.filtered_domain(self._xtd_ai_feedback_due_domain()):
                continue
            feedback._xtd_ai_feedback_try()
            self.env["ir.cron"]._commit_progress(1)
        if len(due) == SEND_BATCH:
            self._xtd_ai_feedback_wake_up()

    @api.model
    def _xtd_ai_cron_feedback_retention(self):
        """Same term as the conversations the suggestions were taken from."""
        days = retention_days(
            self.env,
            "xtd_ai.conversation_retention_days",
            DEFAULT_CONVERSATION_RETENTION_DAYS,
            MIN_CONVERSATION_RETENTION_DAYS,
        )
        limit = fields.Datetime.now() - timedelta(days=days)
        self.search([("create_date", "<", limit)], limit=1000).unlink()

    # ------------------------------------------------------------------
    # Buttons
    # ------------------------------------------------------------------
    def action_xtd_ai_retry(self):
        self.ensure_one()
        self.check_access("read")
        if self.user_id != self.env.user and not self.env.user.has_group(
            "xtd_ai.group_xtd_ai_manager"
        ):
            raise AccessError(self.env._("Esta sugerencia no es tuya."))
        if self.state == "sent":
            return
        # sudo: read-only model for users; ownership checked above
        self.sudo().write(
            {"state": "queued", "attempts": 0, "next_attempt": False, "error": False}
        )
        self._xtd_ai_feedback_wake_up()

    @api.model
    def _xtd_ai_feedback_dumps(self, payload):
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
