"""Preview and consent of a «Sugerencia de mejora».

What the user sees is what is sent: every message is an editable line that can be
left out, every document has its own box, and the technical data is shown as is.
"""

import hashlib
import json
import uuid
from datetime import timedelta

from odoo import api, fields, models, release
from odoo.exceptions import AccessError, UserError
from odoo.modules.module import get_manifest

from ..tools import feedback_protocol as protocol
from ..tools.pseudonym import Pseudonymizer, candidate_names
from .xtd_ai_policy import POLICY_TABLE

USER_DAILY_LIMIT = 10
DB_DAILY_LIMIT = protocol.DAILY_LIMIT
# models whose record names are hidden, and the token they get
KINDS = {
    "res.partner": "Contacto",
    "res.users": "Contacto",
    "hr.employee": "Empleado",
    "product.product": "Producto",
    "product.template": "Producto",
    "crm.lead": "Oportunidad",
    "project.project": "Proyecto",
    "project.task": "Tarea",
}


class XtdAiFeedbackWizard(models.TransientModel):
    _name = "xtd.ai.feedback.wizard"
    _description = "AI agent: send an improvement suggestion"

    conversation_id = fields.Many2one("xtd.ai.conversation", readonly=True)
    anchor_message_id = fields.Many2one("xtd.ai.message", readonly=True)
    suggestion = fields.Text(string="¿Qué debería mejorar?")
    category = fields.Selection(
        protocol.CATEGORIES, string="Tipo", default="cannot_do", required=True
    )
    include_conversation = fields.Boolean(
        string="Incluir la conversación", default=True
    )
    pseudonymize = fields.Boolean(default=True, readonly=True)
    line_ids = fields.One2many(
        "xtd.ai.feedback.wizard.line", "wizard_id", string="Mensajes"
    )
    file_ids = fields.One2many(
        "xtd.ai.feedback.wizard.file", "wizard_id", string="Documentos"
    )
    has_files = fields.Boolean(compute="_compute_has_files")
    truncated = fields.Boolean(readonly=True)
    mapping = fields.Json(readonly=True)
    technical = fields.Json(readonly=True)
    technical_text = fields.Text(
        string="Datos técnicos que también se envían", compute="_compute_technical_text"
    )
    token_missing = fields.Boolean(compute="_compute_token_missing")
    consent = fields.Boolean(string="Consentimiento")

    @api.depends("file_ids")
    def _compute_has_files(self):
        for wizard in self:
            wizard.has_files = bool(wizard.file_ids)

    def _compute_token_missing(self):
        missing = not self.env["xtd.ai.feedback"]._xtd_ai_feedback_param(
            "xtd_ai.feedback_token"
        )
        for wizard in self:
            wizard.token_missing = missing

    @api.depends("technical", "include_conversation", "line_ids.include")
    def _compute_technical_text(self):
        for wizard in self:
            data = {"client": wizard._xtd_ai_client(), **(wizard.technical or {})}
            if wizard.include_conversation:
                data["messages"] = [
                    line.meta for line in wizard.line_ids if line.include and line.meta
                ]
            wizard.technical_text = json.dumps(data, ensure_ascii=False, indent=1)

    # ------------------------------------------------------------------
    # Opening
    # ------------------------------------------------------------------
    @api.model
    def action_xtd_ai_open(self, conversation_id=None, message_id=None):
        """Dialog for the user's own conversation (or none). Called by the chat."""
        self._xtd_ai_check_available()
        conversation = self.env["xtd.ai.conversation"]
        if conversation_id:
            conversation = conversation.search(
                [("id", "=", int(conversation_id)), ("user_id", "=", self.env.uid)]
            )
            if not conversation:
                raise AccessError(self.env._("Esta conversación no es tuya."))
        anchor = self.env["xtd.ai.message"]
        if message_id and conversation:
            anchor = anchor.search(
                [
                    ("id", "=", int(message_id)),
                    ("conversation_id", "=", conversation.id),
                ]
            )
        wizard = self.create(
            {
                "conversation_id": conversation.id,
                "anchor_message_id": anchor.id,
                "include_conversation": bool(conversation),
            }
        )
        wizard._xtd_ai_fill()
        return wizard._xtd_ai_action()

    @api.model
    def _xtd_ai_check_available(self):
        self.env["xtd.ai.conversation"]._xtd_ai_check_user(self.env.user)
        if not self.env["xtd.ai.feedback"]._xtd_ai_feedback_enabled():
            raise UserError(self.env._("Las sugerencias de mejora están desactivadas."))

    def _xtd_ai_action(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Sugerencia de mejora"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "views": [[False, "form"]],
            "target": "new",
        }

    def action_show_names(self):
        return self._xtd_ai_set_pseudonymize(False)

    def action_hide_names(self):
        return self._xtd_ai_set_pseudonymize(True)

    def _xtd_ai_set_pseudonymize(self, value):
        """Rebuild the preview (edits of the messages are lost, the view says so)."""
        self.ensure_one()
        self.pseudonymize = value
        self.consent = False
        self._xtd_ai_fill()
        return self._xtd_ai_action()

    # ------------------------------------------------------------------
    # Preview
    # ------------------------------------------------------------------
    def _xtd_ai_messages(self):
        self.ensure_one()
        if not self.conversation_id:
            return self.env["xtd.ai.message"]
        messages = self.env["xtd.ai.message"].search(
            [("conversation_id", "=", self.conversation_id.id)],
            order="id desc",
            limit=protocol.MAX_MESSAGES,
        )
        return messages.sorted("id")

    def _xtd_ai_names(self, messages, metas):
        """``[(kind, name)]`` to hide: records of the conversation and contacts
        whose name was typed in it (only those the user can see)."""
        names = []
        for meta in metas:
            refs = [r for t in meta.get("tools", []) for r in t.get("records", [])]
            if meta.get("screen"):
                refs.append(meta["screen"])
            names += [(KINDS.get(r.get("model")), r.get("name")) for r in refs]
        for message in messages:
            names += [
                (KINDS.get(ref.get("model")), ref.get("name"))
                for ref in message.record_refs or []
                if isinstance(ref, dict)
            ]
        names = [(kind, str(name)) for kind, name in names if kind and name]
        text = "\n".join(
            [m.body or "" for m in messages]
            + [json.dumps(meta, ensure_ascii=False) for meta in metas]
            + [a.name or "" for a in self._xtd_ai_documents(messages)]
            + [
                (a.name or "").replace("_", " ").replace("-", " ").rpartition(".")[0]
                for a in self._xtd_ai_documents(messages)
            ]
            + [self.suggestion or ""]
        )
        return names + self._xtd_ai_partner_names(text)

    def _xtd_ai_partner_names(self, text):
        candidates = list(candidate_names(text))
        if not candidates:
            return []
        Partner = self.env["res.partner"].with_context(active_test=False)
        self.env["res.partner"].flush_model(["name"])
        self.env.cr.execute(
            "SELECT id FROM res_partner WHERE lower(name) = ANY(%s)", [candidates]
        )
        ids = [row[0] for row in self.env.cr.fetchall()]
        # the search applies the record rules of the user
        partners = Partner.search([("id", "in", ids)])
        return [("Contacto", name) for name in partners.mapped("name") if name]

    def _xtd_ai_pseudonymizer(self, messages, metas):
        return Pseudonymizer(self._xtd_ai_names(messages, metas))

    def _xtd_ai_documents(self, messages):
        """Documents of the conversation the user can read, without repeats."""
        # sudo: only to follow the relation; the access is checked right below
        attachments = messages.sudo().mapped("attachment_ids") | messages.sudo().mapped(
            "record_attachment_ids"
        )
        return attachments.with_env(self.env)._filtered_access("read").sudo()

    def _xtd_ai_message_meta(self, message):
        """Facts about a message, never arguments or results of the tools."""
        meta = {}
        if message.screen:
            meta["screen"] = {
                k: message.screen[k] for k in ("model", "name") if message.screen.get(k)
            }
        if message.role == "assistant":
            tools = [
                {
                    "tool": used["tool"],
                    "outcome": used["outcome"],
                    "records": [
                        {"model": r["model"], "name": r["name"]}
                        for r in used.get("records", [])
                    ],
                }
                for used in message._xtd_ai_tools_used()
            ]
            if tools:
                meta["tools"] = tools
            run = message.run_id
            if run:
                meta["run"] = {
                    "state": run.state,
                    "error": run.error or "",
                    "model": run.model or "",
                    "tool_calls": run.tool_calls,
                    "cost_usd": round(run.cost_estimate, 4),
                }
        return meta

    @api.model
    def _xtd_ai_client(self):
        company = self.env.company
        # sudo: system parameter, identifies this database to Xtendoo
        params = self.env["ir.config_parameter"].sudo()
        return {
            "db_uuid": params.get_param("database.uuid", ""),
            "company": company.name,
            "country": company.country_id.code or "",
        }

    def _xtd_ai_environment(self):
        config = self.env["xtd.ai.agent.config"]
        policy = self.env["xtd.ai.policy"]
        # sudo: module versions and policy table, no business data
        modules = (
            self.env["ir.module.module"]
            .sudo()
            .search([("name", "=like", "xtd_ai%"), ("state", "=", "installed")])
        )
        rules = (
            self.env["xtd.ai.policy.rule"]
            .sudo()
            .search([("company_id", "=", self.env.company.id)])
        )
        return {
            "odoo": release.series,
            "xtd_ai": get_manifest("xtd_ai").get("version") or "",
            "modules": {m.name: m.installed_version or "" for m in modules},
            "profile": policy._xtd_ai_profile(),
            "policy": {
                r.op_class: r.level for r in rules if r.op_class in POLICY_TABLE
            },
            "model": config._xtd_ai_provider_settings().model,
            "effort": config._xtd_ai_provider_settings().effort,
            "lang": self.env.user.lang or "",
            "agent_manager": self.env.user.has_group("xtd_ai.group_xtd_ai_manager"),
        }

    def _xtd_ai_fill(self):
        """(Re)build the preview from the conversation."""
        self.ensure_one()
        messages = self._xtd_ai_messages()
        metas = [self._xtd_ai_message_meta(m) for m in messages]
        documents = self._xtd_ai_documents(messages)
        pseudo = None
        if self.pseudonymize:
            pseudo = self._xtd_ai_pseudonymizer(messages, metas)
        lines, size = [], 0
        for message, meta in reversed(list(zip(messages, metas, strict=True))):
            body = (message.body or "")[: protocol.MAX_BODY]
            if pseudo:
                body, meta = pseudo.text(body), pseudo.data(meta)
            size += len(json.dumps([body, meta], ensure_ascii=False).encode()) + 100
            if size > protocol.TARGET_JSON_BYTES:
                break  # the oldest messages are left out
            lines.append(
                {
                    "message_id": message.id,
                    "role": message.role,
                    "body": body,
                    "original_hash": self._xtd_ai_hash(body),
                    "meta": meta,
                }
            )
        files, total = [], 0
        for document in documents:
            total += document.file_size or 0
            sendable = (
                document.mimetype in protocol.MIMETYPES
                and 0 < (document.file_size or 0) <= protocol.MAX_FILE_BYTES
                and total <= protocol.MAX_TOTAL_BYTES
                and len(files) < protocol.MAX_FILES
            )
            files.append(
                {
                    "attachment_id": document.id,
                    "name": pseudo.filename(document.name) if pseudo else document.name,
                    "sendable": sendable,
                    "include": sendable,
                }
            )
        self.line_ids.unlink()
        self.file_ids.unlink()
        self.write(
            {
                "line_ids": [(0, 0, vals) for vals in reversed(lines)],
                "file_ids": [(0, 0, vals) for vals in files],
                "truncated": len(lines)
                < self.env["xtd.ai.message"].search_count(
                    [("conversation_id", "=", self.conversation_id.id)]
                ),
                "mapping": pseudo.mapping if pseudo else {},
                "technical": self._xtd_ai_environment(),
            }
        )

    @api.model
    def _xtd_ai_hash(self, text):
        return hashlib.sha256((text or "").encode()).hexdigest()

    # ------------------------------------------------------------------
    # Sending
    # ------------------------------------------------------------------
    def _xtd_ai_check_limits(self, suggestion_hash):
        # sudo: counts over every user, nothing is returned
        Feedback = self.env["xtd.ai.feedback"].sudo()
        since = [("create_date", ">=", fields.Datetime.now() - timedelta(days=1))]
        mine = [("user_id", "=", self.env.uid)]
        if Feedback.search_count(
            since + mine + [("suggestion_hash", "=", suggestion_hash)]
        ):
            raise UserError(self.env._("Ya has enviado esta misma sugerencia hoy."))
        if (
            Feedback.search_count(since + mine) >= USER_DAILY_LIMIT
            or Feedback.search_count(since) >= DB_DAILY_LIMIT
        ):
            raise UserError(
                self.env._("Se ha alcanzado el máximo de sugerencias por día.")
            )

    def _xtd_ai_selected_files(self):
        """Ticked documents, checked again against the user's conversation."""
        if not self.include_conversation:
            return self.env["xtd.ai.feedback.wizard.file"]
        allowed = self._xtd_ai_documents(self._xtd_ai_messages())
        files = self.file_ids.filtered("include")
        if files.sudo().attachment_id - allowed:
            raise AccessError(self.env._("Documento no permitido."))
        return files

    def _xtd_ai_payload(self, suggestion, files):
        """The JSON of the contract and the bytes of its documents."""
        documents, blobs = [], {}
        total = 0
        for line in files:
            # sudo: access checked in ``_xtd_ai_selected_files``
            raw = line.sudo().attachment_id.raw or b""
            mimetype = protocol.sniff_mimetype(raw)
            total += len(raw)
            if (
                not mimetype
                or len(raw) > protocol.MAX_FILE_BYTES
                or total > protocol.MAX_TOTAL_BYTES
                or len(blobs) >= protocol.MAX_FILES
            ):
                raise UserError(
                    self.env._("El documento «%s» no se puede enviar.", line.name)
                )
            digest = hashlib.sha256(raw).hexdigest()
            if digest in blobs:
                continue
            blobs[digest] = (line.name or "documento", mimetype, raw)
            documents.append(
                {
                    "name": (line.name or "documento")[:200],
                    "mimetype": mimetype,
                    "size": len(raw),
                    "sha256": digest,
                }
            )
        lines = self.line_ids.filtered("include") if self.include_conversation else []
        payload = {
            "schema": protocol.SCHEMA,
            "idempotency_key": str(uuid.uuid4()),
            "created_at": fields.Datetime.now().isoformat() + "Z",
            "client": self._xtd_ai_client(),
            "environment": self.technical or {},
            "suggestion": {"text": suggestion, "category": self.category},
            "conversation": {
                "included": bool(lines),
                "pseudonymized": self.pseudonymize,
                "truncated": self.truncated,
                "messages": [
                    {
                        "role": line.role,
                        "body": line.body or "",
                        "anchor": line.message_id == self.anchor_message_id,
                        **(line.meta or {}),
                    }
                    for line in lines
                ],
            },
            "attachments": documents,
        }
        return payload, blobs

    def action_send(self):
        self.ensure_one()
        self._xtd_ai_check_available()
        if self.conversation_id and self.conversation_id.user_id != self.env.user:
            raise AccessError(self.env._("Esta conversación no es tuya."))
        suggestion = (self.suggestion or "").strip()
        if not suggestion:
            raise UserError(self.env._("Escribe la sugerencia."))
        if len(suggestion) > protocol.MAX_SUGGESTION:
            raise UserError(
                self.env._(
                    "La sugerencia es demasiado larga (máximo %s caracteres).",
                    protocol.MAX_SUGGESTION,
                )
            )
        if not self.consent:
            raise UserError(self.env._("Marca la casilla de consentimiento."))
        suggestion_hash = self._xtd_ai_hash(suggestion)
        self._xtd_ai_check_limits(suggestion_hash)
        mapping = self.mapping or {}
        if self.pseudonymize:
            messages = self._xtd_ai_messages()
            pseudo = self._xtd_ai_pseudonymizer(
                messages, [self._xtd_ai_message_meta(m) for m in messages]
            )
            # same tokens as the preview for the names already shown there
            pseudo = Pseudonymizer.resume(mapping, pseudo.mapping)
            suggestion = pseudo.text(suggestion)[: protocol.MAX_SUGGESTION]
            mapping = pseudo.mapping
        payload, blobs = self._xtd_ai_payload(suggestion, self._xtd_ai_selected_files())
        Feedback = self.env["xtd.ai.feedback"]
        text = Feedback._xtd_ai_feedback_dumps(payload)
        if len(text.encode()) > protocol.MAX_JSON_BYTES:
            raise UserError(
                self.env._("El envío es demasiado grande: desmarca algún mensaje.")
            )
        lines = self.line_ids
        # sudo: users only read this model; it is written here after the checks
        feedback = Feedback.sudo().create(
            {
                "user_id": self.env.uid,
                "company_id": self.env.company.id,
                "suggestion": suggestion,
                "category": self.category,
                "payload": text,
                "payload_hash": self._xtd_ai_hash(text),
                "suggestion_hash": suggestion_hash,
                "pseudonymized": self.pseudonymize,
                "edited": any(
                    not line.include
                    or self._xtd_ai_hash(line.body) != line.original_hash
                    for line in lines
                ),
                "mapping": mapping,
                "consent_date": fields.Datetime.now(),
            }
        )
        self.env["ir.attachment"].sudo().create(
            [
                {
                    "name": name,
                    "mimetype": mimetype,
                    "raw": raw,
                    "res_model": Feedback._name,
                    "res_id": feedback.id,
                }
                for name, mimetype, raw in blobs.values()
            ]
        )
        feedback._xtd_ai_feedback_wake_up()
        waiting = self.token_missing
        self.unlink()  # the preview holds personal data: do not wait for the vacuum
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("Sugerencia de mejora"),
                "message": self.env._(
                    "Guardada. Se enviará cuando un administrador indique el token "
                    "de Xtendoo en Ajustes → Agente IA."
                )
                if waiting
                else self.env._("Gracias. Tu sugerencia se está enviando a Xtendoo."),
                "type": "warning" if waiting else "success",
                "sticky": waiting,
                "next": {"type": "ir.actions.act_window_close"},
            },
        }


class XtdAiFeedbackWizardLine(models.TransientModel):
    _name = "xtd.ai.feedback.wizard.line"
    _description = "AI agent: message of an improvement suggestion"
    _order = "id"

    wizard_id = fields.Many2one(
        "xtd.ai.feedback.wizard", required=True, ondelete="cascade"
    )
    message_id = fields.Many2one("xtd.ai.message", readonly=True, ondelete="cascade")
    include = fields.Boolean(string="Enviar", default=True)
    role = fields.Selection(
        [("user", "Usuario"), ("assistant", "Asistente"), ("notice", "Aviso")],
        string="Quién",
        required=True,
        readonly=True,
    )
    body = fields.Text(string="Texto (editable)")
    original_hash = fields.Char(readonly=True)
    meta = fields.Json(readonly=True)


class XtdAiFeedbackWizardFile(models.TransientModel):
    _name = "xtd.ai.feedback.wizard.file"
    _description = "AI agent: document of an improvement suggestion"
    _order = "id"

    wizard_id = fields.Many2one(
        "xtd.ai.feedback.wizard", required=True, ondelete="cascade"
    )
    attachment_id = fields.Many2one("ir.attachment", readonly=True, ondelete="cascade")
    include = fields.Boolean(string="Enviar", default=True)
    name = fields.Char(string="Nombre (editable)")
    sendable = fields.Boolean(readonly=True)
