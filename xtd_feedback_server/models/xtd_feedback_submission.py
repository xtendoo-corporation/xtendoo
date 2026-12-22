import hashlib
import json
import logging
import re
import shutil
from datetime import timedelta

import psycopg2
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.tools import config

from odoo.addons.xtd_ai.tools import feedback_protocol as protocol

_logger = logging.getLogger(__name__)

FILES_WAIT = timedelta(minutes=15)
PURGE_CLOSED_DAYS = 180
PURGE_MAX_DAYS = 365
MB = 1024 * 1024
MIN_FREE_GB = 5
TITLE = 80
_UUID_RE = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_SHA_RE = re.compile(r"[0-9a-f]{64}")
ROLES = ("user", "assistant", "notice")


class FeedbackRefused(Exception):
    """The request is refused with an HTTP status and a short public code."""

    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


def _need(condition):
    if not condition:
        raise FeedbackRefused(422, "invalid")


def _is_text(value, limit, required=False):
    return (
        isinstance(value, str)
        and len(value) <= limit
        and (bool(value.strip()) or not required)
    )


def _storable(value, depth=0):
    """Whether PostgreSQL can store ``value`` as jsonb: no NUL characters nor lone
    surrogates, and a sane nesting."""
    if isinstance(value, str):
        return "\x00" not in value and not any("\ud800" <= c <= "\udfff" for c in value)
    if isinstance(value, dict):
        value = [*value.keys(), *value.values()]
    if isinstance(value, list):
        return depth < 12 and all(_storable(item, depth + 1) for item in value)
    return True


def check_payload(payload):
    """Validate the JSON of the contract v1. Unknown keys are accepted (a newer
    sender) and stored, but nothing reads them."""
    _need(isinstance(payload, dict) and _storable(payload))
    _need(payload.get("schema") == protocol.SCHEMA)
    key = payload.get("idempotency_key")
    _need(isinstance(key, str) and _UUID_RE.fullmatch(key))
    client = payload.get("client")
    _need(isinstance(client, dict))
    _need(_is_text(client.get("db_uuid"), 64) and _is_text(client.get("company"), 256))
    environment = payload.get("environment")
    _need(isinstance(environment, dict))
    _need(_is_text(environment.get("xtd_ai"), 32))
    suggestion = payload.get("suggestion")
    _need(isinstance(suggestion, dict))
    _need(_is_text(suggestion.get("text"), protocol.MAX_SUGGESTION, required=True))
    _need(suggestion.get("category") in dict(protocol.CATEGORIES))
    conversation = payload.get("conversation")
    _need(isinstance(conversation, dict))
    messages = conversation.get("messages")
    _need(isinstance(messages, list) and len(messages) <= protocol.MAX_MESSAGES)
    for message in messages:
        _need(isinstance(message, dict) and message.get("role") in ROLES)
        _need(_is_text(message.get("body"), protocol.MAX_JSON_BYTES))
    files = payload.get("attachments")
    _need(isinstance(files, list) and len(files) <= protocol.MAX_FILES)
    total, seen = 0, set()
    for item in files:
        _need(isinstance(item, dict))
        _need(_is_text(item.get("name"), 200, required=True))
        _need(item.get("mimetype") in protocol.MIMETYPES)
        size, digest = item.get("size"), item.get("sha256")
        _need(isinstance(size, int) and not isinstance(size, bool))
        _need(0 < size <= protocol.MAX_FILE_BYTES)
        _need(isinstance(digest, str) and _SHA_RE.fullmatch(digest))
        _need(digest not in seen)
        seen.add(digest)
        total += size
    _need(total <= protocol.MAX_TOTAL_BYTES)


class XtdFeedbackSubmission(models.Model):
    _name = "xtd.feedback.submission"
    _description = "Suggestion received from a customer (raw data)"
    _order = "id desc"

    name = fields.Char(string="Referencia", required=True, readonly=True, index=True)
    client_id = fields.Many2one(
        "xtd.feedback.client",
        string="Cliente",
        required=True,
        readonly=True,
        ondelete="restrict",
        index=True,
    )
    idempotency_key = fields.Char(required=True, readonly=True)
    body_hash = fields.Char(readonly=True)
    payload = fields.Json(readonly=True)
    payload_text = fields.Text(string="JSON recibido", compute="_compute_payload_text")
    conversation = fields.Text(string="Conversación", compute="_compute_payload_text")
    files_expected = fields.Json(readonly=True)
    attachment_ids = fields.One2many(
        "ir.attachment",
        "res_id",
        string="Documentos",
        domain=[("res_model", "=", "xtd.feedback.submission")],
        readonly=True,
    )
    task_id = fields.Many2one(
        "project.task", string="Tarea", readonly=True, ondelete="set null", index=True
    )
    analysis = fields.Json(readonly=True)
    purged = fields.Boolean(string="Datos borrados", readonly=True)

    size = fields.Integer(
        string="Tamaño (bytes)",
        compute="_compute_size",
        store=True,
        help="JSON y documentos anunciados; 0 una vez borrados.",
    )

    _idempotency_unique = models.Constraint(
        "UNIQUE(client_id, idempotency_key)", "Sugerencia repetida."
    )

    @api.depends("payload")
    def _compute_payload_text(self):
        for submission in self:
            payload = submission.payload or {}
            submission.payload_text = (
                json.dumps(payload, ensure_ascii=False, indent=1) if payload else ""
            )
            messages = (payload.get("conversation") or {}).get("messages") or []
            submission.conversation = "\n\n".join(
                f"[{m['role']}]{' ← sobre esta respuesta' if m.get('anchor') else ''}\n"
                f"{m['body']}"
                for m in messages
            )

    @api.depends("payload", "files_expected")
    def _compute_size(self):
        for submission in self:
            text = json.dumps(submission.payload) if submission.payload else ""
            submission.size = len(text) + sum(
                f["size"] for f in submission.files_expected or []
            )

    # ------------------------------------------------------------------
    # Reception (superuser, called by the controller)
    # ------------------------------------------------------------------
    @api.model
    def _xtd_feedback_receive(self, client, payload, body):
        """``(submission, created)``."""
        check_payload(payload)
        key = payload["idempotency_key"]
        body_hash = hashlib.sha256(body).hexdigest()
        existing = self.search(
            [("client_id", "=", client.id), ("idempotency_key", "=", key)], limit=1
        )
        if existing:
            if existing.body_hash != body_hash:
                raise FeedbackRefused(422, "invalid")
            return existing, False
        since = fields.Datetime.now() - timedelta(days=1)
        if (
            self.search_count(
                [("client_id", "=", client.id), ("create_date", ">=", since)]
            )
            >= client.daily_limit
        ):
            raise FeedbackRefused(429, "daily_limit")
        # the documents are counted when announced, so the upload cannot exceed it
        [(used,)] = self._read_group(
            [("client_id", "=", client.id)], aggregates=["size:sum"]
        )
        new = len(body) + sum(f["size"] for f in payload["attachments"])
        if (used or 0) + new > client.max_storage_mb * MB:
            _logger.warning("feedback client %s reached its storage limit", client.id)
            raise FeedbackRefused(429, "storage_limit")
        try:
            with self.env.cr.savepoint():
                submission = self.create(
                    {
                        "name": self.env["ir.sequence"].next_by_code(self._name),
                        "client_id": client.id,
                        "idempotency_key": key,
                        "body_hash": body_hash,
                        "payload": payload,
                        "files_expected": payload["attachments"],
                    }
                )
                submission.flush_recordset()
        except psycopg2.errors.UniqueViolation:
            # the same request twice at once: the sender tries again and gets 200
            raise FeedbackRefused(409, "retry") from None
        client.last_version = payload["environment"]["xtd_ai"]
        submission._xtd_feedback_create_task()
        if not submission.files_expected:
            submission._xtd_feedback_schedule_analysis()
        return submission, True

    @api.model
    def _xtd_feedback_receive_file(self, client, ref, sha256, body):
        """Store a document announced in the JSON; ``False`` if it was there."""
        submission = self.search(
            [("client_id", "=", client.id), ("name", "=", ref)], limit=1
        )
        expected = next(
            (f for f in submission.files_expected or [] if f["sha256"] == sha256), None
        )
        if not expected or submission.purged:
            raise FeedbackRefused(422, "invalid")
        if (
            len(body) != expected["size"]
            or hashlib.sha256(body).hexdigest() != sha256
            or protocol.sniff_mimetype(body) != expected["mimetype"]
        ):
            raise FeedbackRefused(422, "invalid")
        if sha256 in submission._xtd_feedback_received_files():
            return False
        self.env["ir.attachment"].create(
            {
                "name": expected["name"],
                "raw": body,
                "mimetype": expected["mimetype"],
                "description": sha256,
                "res_model": self._name,
                "res_id": submission.id,
            }
        )
        submission.invalidate_recordset(["attachment_ids"])
        if len(submission._xtd_feedback_received_files()) == len(
            submission.files_expected
        ):
            submission._xtd_feedback_schedule_analysis()
        return True

    def _xtd_feedback_received_files(self):
        self.ensure_one()
        return set(self.attachment_ids.mapped("description"))

    # ------------------------------------------------------------------
    # Task
    # ------------------------------------------------------------------
    def _xtd_feedback_create_task(self):
        """The task with the suggestion. The conversation and the documents stay
        in the submission (all employees read it), so that they can be purged.

        The customer goes in a field of its own, NOT in ``partner_id``: that one
        would put them among the recipients of the messages of the task.
        """
        self.ensure_one()
        suggestion = self.payload["suggestion"]
        title = " ".join(suggestion["text"].split())
        if len(title) > TITLE:
            title = title[: TITLE - 1] + "…"
        self.task_id = (
            self.env["project.task"]
            .with_context(
                mail_create_nosubscribe=True,
                mail_create_nolog=True,
                mail_auto_subscribe_no_notify=True,
                tracking_disable=True,
            )
            .create(
                {
                    "name": f"[{self.name}] {title}",
                    "project_id": self.env.ref(
                        "xtd_feedback_server.project_suggestions"
                    ).id,
                    "stage_id": self.env.ref("xtd_feedback_server.stage_new").id,
                    "user_ids": [],
                    "xtd_fb_client_id": self.client_id.id,
                    "xtd_fb_category": suggestion["category"],
                    "xtd_fb_version": self.payload["environment"]["xtd_ai"],
                    "xtd_fb_analysis_state": "pending",
                    "description": Markup("<p>{}</p>").format(
                        Markup("<br/>").join(suggestion["text"].splitlines())
                    ),
                }
            )
        )

    def action_open_task(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "project.task",
            "res_id": self.task_id.id,
            "view_mode": "form",
        }

    # ------------------------------------------------------------------
    # Retention (GDPR)
    # ------------------------------------------------------------------
    def _xtd_feedback_purge(self):
        """Forget the conversation and the documents. The task keeps the
        suggestion and its analysis."""
        self.attachment_ids.unlink()
        self.write(
            {
                "payload": False,
                "files_expected": False,
                "analysis": False,
                "purged": True,
            }
        )

    def action_purge(self):
        """Deletion requested by the customer: also the text in the task."""
        if not self.env.user.has_group(
            "xtd_feedback_server.group_xtd_feedback_manager"
        ):
            raise AccessError(self.env._("No puedes borrar datos de clientes."))
        # sudo: the submissions are read-only for everybody; checked above
        for submission in self.sudo():
            submission._xtd_feedback_purge()
            task = submission.task_id.with_context(tracking_disable=True)
            task.write(
                {
                    "name": f"[{submission.name}]",
                    "description": False,
                    "xtd_fb_summary": False,
                    "xtd_fb_proposal": False,
                    "xtd_fb_questions": False,
                }
            )
            # the versions of the description keep the deleted text
            # (``write`` ignores that field, hence the direct update)
            task.flush_recordset()
            self.env.cr.execute(
                "UPDATE project_task SET html_field_history = NULL WHERE id = ANY(%s)",
                [task.ids],
            )
            task.invalidate_recordset()

    @api.model
    def _xtd_feedback_check_disk(self):
        """Warn the managers when the filestore disk is getting full."""
        minimum = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("xtd_feedback_server.min_free_gb", MIN_FREE_GB)
        )
        free = shutil.disk_usage(config["data_dir"]).free / (1024 * MB)
        if free >= float(minimum):
            return
        _logger.warning("low disk space for suggestions: %.1f GB free", free)
        project = self.env.ref(
            "xtd_feedback_server.project_suggestions", raise_if_not_found=False
        )
        summary = self.env._("Queda poco disco para las sugerencias IA")
        if not project or summary in project.activity_ids.mapped("summary"):
            return
        group = self.env.ref("xtd_feedback_server.group_xtd_feedback_manager")
        root = self.env.ref("base.user_root")
        for user in group.all_user_ids - root:
            project.activity_schedule(
                "mail.mail_activity_data_todo",
                user_id=user.id,
                summary=summary,
                note=self.env._("Libres: %.1f GB.", free),
            )

    @api.model
    def _xtd_feedback_cron_housekeeping(self):
        self._xtd_feedback_check_disk()
        now = fields.Datetime.now()
        # documents that never came: analyse with what there is
        waiting = self.search(
            [
                ("task_id.xtd_fb_analysis_state", "=", "pending"),
                ("create_date", "<", now - FILES_WAIT),
                ("purged", "=", False),
            ]
        )
        for submission in waiting:
            submission._xtd_feedback_schedule_analysis()
        closed = now - timedelta(days=PURGE_CLOSED_DAYS)
        self.search(
            [
                ("purged", "=", False),
                "|",
                ("create_date", "<", now - timedelta(days=PURGE_MAX_DAYS)),
                "&",
                ("create_date", "<", closed),
                "|",
                ("task_id", "=", False),
                "&",
                ("task_id.stage_id.fold", "=", True),
                ("task_id.date_last_stage_update", "<", closed),
            ],
            limit=1000,
        )._xtd_feedback_purge()
