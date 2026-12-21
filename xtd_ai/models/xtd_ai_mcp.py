import base64
import json
import logging
import time

from odoo import api, fields, models
from odoo.exceptions import AccessError, MissingError, UserError

from ..tools.errors import XtdAiDraftOnlyError, XtdAiRpcError, XtdAiToolError
from ..tools.schema import validate
from .xtd_ai_policy import LEVELS, max_level

_logger = logging.getLogger(__name__)

PROTOCOL_VERSION = "2025-06-18"
MAX_RESULT_BYTES = 200_000
MAX_REPLY_TEXT = 50_000
DEFAULT_MAX_TOOL_CALLS = 30


class XtdAiMcp(models.AbstractModel):
    """JSON-RPC 2.0 / MCP message handler (CONTRACT §4).

    ``_xtd_ai_handle`` expects an environment built by the ``xtd_ai`` auth
    method: session user, ``su=False``, ``allowed_company_ids`` and
    ``xtd_ai_run`` in the context.
    """

    _name = "xtd.ai.mcp"
    _description = "AI agent MCP handler"

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------
    @api.model
    def _xtd_ai_handle(self, message):
        """Handle one JSON-RPC message. Returns ``(http_status, response_dict)``."""
        request_id = message.get("id") if isinstance(message, dict) else None
        try:
            if (
                not isinstance(message, dict)
                or message.get("jsonrpc") != "2.0"
                or not isinstance(message.get("method"), str)
                or "id" not in message
                or isinstance(request_id, bool)
                or (request_id is not None and not isinstance(request_id, (str, int)))
            ):
                raise XtdAiRpcError(200, -32600, "Invalid Request")
            params = message.get("params")
            if params is None:
                params = {}
            if not isinstance(params, dict):
                raise XtdAiRpcError(200, -32602, "Invalid params")
            run = self._xtd_ai_current_run()
            run._xtd_ai_touch_running()
            method = message["method"]
            handler = {
                "initialize": self._xtd_ai_m_initialize,
                "tools/list": self._xtd_ai_m_tools_list,
                "tools/call": self._xtd_ai_m_tools_call,
                "xtd_ai/history": self._xtd_ai_m_history,
                "xtd_ai/post_reply": self._xtd_ai_m_post_reply,
                "xtd_ai/attachment": self._xtd_ai_m_attachment,
            }.get(method)
            if handler is None:
                raise XtdAiRpcError(200, -32601, "Method not found")
            result = handler(run, params)
            return 200, {"jsonrpc": "2.0", "id": request_id, "result": result}
        except XtdAiRpcError as exc:
            return exc.http_status, {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": exc.rpc_code, "message": exc.message},
            }

    @api.model
    def _xtd_ai_dispatch(self, method, params=None):
        """In-process call of one MCP method (CONTRACT section 15).

        Runs exactly what ``POST /xtd_ai/mcp`` runs, with the same audit and
        guards, using an environment built by
        ``xtd.ai.run._xtd_ai_runner_env``.

        :returns: the JSON-RPC ``result``.
        :raises: ``XtdAiRpcError`` for protocol-level errors.
        """
        status, response = self._xtd_ai_handle(
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        )
        error = response.get("error")
        if error:
            raise XtdAiRpcError(status, error["code"], error["message"])
        return response["result"]

    @api.model
    def _xtd_ai_current_run(self):
        run_id = self.env.context.get("xtd_ai_run")
        if not run_id:
            raise XtdAiRpcError(401, -32001, "Invalid credentials")
        # sudo: control record of the gateway; the auth method already verified it.
        return self.env["xtd.ai.run"].sudo().browse(run_id)

    # ------------------------------------------------------------------
    # Methods
    # ------------------------------------------------------------------
    def _xtd_ai_m_initialize(self, run, params):
        if "protocolVersion" in params and not isinstance(
            params["protocolVersion"], str
        ):
            raise XtdAiRpcError(200, -32602, "Invalid params")
        version = (
            self.env["ir.module.module"]
            .sudo()
            .search([("name", "=", "xtd_ai")], limit=1)
            .installed_version
            or "19.0.1.0.0"
        )
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "serverInfo": {"name": "xtd_ai", "version": version},
            "capabilities": {"tools": {}},
        }

    def _xtd_ai_m_tools_list(self, run, params):
        """Visible tools; those outside the areas of the request are marked
        ``xtdDeferred`` (§6.5): the agent sends them unloaded and ``load_skill``
        loads an area in the middle of a task."""
        toolbox = self.env["xtd.ai.toolbox"]
        visible = toolbox._xtd_ai_visible_tools()
        areas = None
        if toolbox._xtd_ai_exposure() == "areas":
            areas = toolbox._xtd_ai_request_areas(run)
        return {
            "tools": [
                toolbox._xtd_ai_tool_descriptor(
                    tool,
                    deferred=areas is not None
                    and not tool.get("core")
                    and tool["skill"] not in areas,
                )
                for tool in visible.values()
            ]
        }

    def _xtd_ai_m_history(self, run, params):
        user = self.env.user
        company = self.env.company
        conversation = run.conversation_id
        return {
            "user": {
                "name": user.name,
                "lang": self.env.context.get("lang") or user.lang,
                "tz": self.env.context.get("tz") or user.tz,
            },
            "company": {
                "id": company.id,
                "name": company.name,
                "currency": company.currency_id.name,
            },
            "allowed_companies": [
                {"id": c.id, "name": c.name}
                for c in self.env["res.company"].browse(
                    self.env.context.get("allowed_company_ids") or []
                )
            ],
            "today": str(fields.Date.context_today(self)),
            "confirm_writes": user._xtd_ai_needs_confirmation("draft")
            or conversation._xtd_ai_run_has_attachments(),
            "messages": conversation._xtd_ai_history_messages(20),
        }

    def _xtd_ai_m_post_reply(self, run, params):
        text = params.get("text", "")
        status = params.get("status")
        error = params.get("error")
        usage = params.get("usage", {})
        if (
            not isinstance(text, str)
            or status not in ("done", "failed")
            or (error is not None and not isinstance(error, str))
            or not isinstance(usage, dict)
        ):
            raise XtdAiRpcError(200, -32602, "Invalid params")
        text = text[:MAX_REPLY_TEXT]
        messages = self.env[
            "xtd.ai.message"
        ].sudo()  # sudo: the gateway writes the reply
        body = text or (error or "")
        message = messages.create(
            {
                "conversation_id": run.conversation_id.id,
                "role": "assistant" if (status == "done" or text) else "notice",
                "body": body,
                "run_id": run.id,
                "record_refs": run.record_refs or False,
            }
        )
        self.env["xtd.ai.pending_action"].sudo().search(
            [("run_id", "=", run.id), ("message_id", "=", False)]
        ).write({"message_id": message.id})
        run._xtd_ai_finish(
            status, error=error if status == "failed" else None, usage=usage
        )
        run._xtd_ai_notify(message)
        return {"message_id": message.id}

    def _xtd_ai_m_attachment(self, run, params):
        """``xtd_ai/attachment``: content of a chat attachment, or of a record
        document read in this request with ``get_record_attachments`` (CONTRACT
        §14)."""
        att_id = params.get("id")
        if isinstance(att_id, bool) or not isinstance(att_id, int):
            raise XtdAiRpcError(200, -32602, "Invalid params")
        started = time.monotonic()
        audit_args = {"id": att_id}

        def finish_audit(outcome, code=None):
            self.env["xtd.ai.audit"]._xtd_ai_log(
                "attachment_read",
                outcome,
                run_id=run.id,
                user_id=self.env.uid,
                company_id=self.env.company.id,
                error_code=code,
                arguments=audit_args,
                duration_ms=int((time.monotonic() - started) * 1000),
            )

        # sudo: gateway-owned link table; it only tells whether the attachment
        # belongs to a message of the token's conversation. The content is then
        # read with the user's environment below.
        linked = (
            self.env["xtd.ai.message"]
            .sudo()
            .search_count(
                [
                    ("conversation_id", "=", run.conversation_id.id),
                    ("attachment_ids", "in", [att_id]),
                ]
            )
        )
        # A record document is served only if get_record_attachments recorded it
        # as read for the request being answered; access, company and content
        # are checked again here with the user's rights.
        record_doc = (
            not linked
            and att_id
            in run.conversation_id._xtd_ai_last_user_message().record_attachment_ids.ids
        )
        attachment = self.env["ir.attachment"].browse(att_id)
        try:
            if not (linked or record_doc) or not attachment.exists():
                raise AccessError(self.env._("not linked"))
            attachment.check_access("read")
            if record_doc:
                audit_args.update(
                    res_model=attachment.res_model, res_id=attachment.res_id
                )
                company = attachment.company_id
                if company and company not in self.env.companies:
                    raise AccessError(self.env._("company not active"))
            name, mimetype, raw = attachment.name, attachment.mimetype, attachment.raw
        except (AccessError, MissingError):
            finish_audit("denied", "attachment_denied")
            raise XtdAiRpcError(403, -32003, "Attachment not accessible") from None
        if record_doc:
            try:
                self.env["xtd.ai.conversation"]._xtd_ai_check_attachment_content(
                    attachment
                )
            except UserError:
                finish_audit("error", "attachment_invalid")
                raise XtdAiRpcError(200, -32602, "Attachment not allowed") from None
        max_bytes = self.env["xtd.ai.conversation"]._xtd_ai_attachment_limits()[0]
        if len(raw or b"") > max_bytes:
            finish_audit("error", "attachment_too_large")
            raise XtdAiRpcError(200, -32602, "Attachment too large")
        finish_audit("ok")
        return {
            "id": att_id,
            "name": name,
            "mimetype": mimetype,
            "data_base64": base64.b64encode(raw or b"").decode(),
        }

    # ------------------------------------------------------------------
    # tools/call
    # ------------------------------------------------------------------
    def _xtd_ai_m_tools_call(self, run, params):
        name = params.get("name")
        arguments = params.get("arguments", {})
        if arguments is None:
            arguments = {}
        if not isinstance(name, str) or not isinstance(arguments, dict):
            raise XtdAiRpcError(200, -32602, "Invalid params")
        started = time.monotonic()
        audit = {
            "run_id": run.id,
            "user_id": self.env.uid,
            "company_id": self.env.company.id,
            "tool_name": name[:100],
            "arguments": arguments,
        }

        def finish_audit(event, outcome, code=None, refs=None):
            audit.update(
                duration_ms=int((time.monotonic() - started) * 1000),
                error_code=code,
                record_refs=refs,
            )
            self.env["xtd.ai.audit"]._xtd_ai_log(event, outcome, **audit)

        limit = int(
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("xtd_ai.max_tool_calls_per_run", DEFAULT_MAX_TOOL_CALLS)
            or DEFAULT_MAX_TOOL_CALLS
        )
        if run.tool_call_limit:
            limit = min(limit, run.tool_call_limit)
        if run._xtd_ai_count_tool_call() > limit:
            finish_audit("tool_call", "denied", "tool_call_limit")
            raise XtdAiRpcError(409, -32004, "Tool call limit exceeded")

        toolbox = self.env["xtd.ai.toolbox"]
        tool = toolbox._xtd_ai_visible_tools().get(name)
        if tool is None:
            finish_audit("tool_call", "denied", "unknown_tool")
            raise XtdAiRpcError(200, -32601, "Tool not found")

        event, outcome, code, refs = "tool_call", "ok", None, None
        load_tools, attachments = [], []
        policy = self.env["xtd.ai.policy"]
        try:
            # pause of the context company first (nothing runs in it, not even
            # resolving names); then that of the document's company
            policy._xtd_ai_check_paused()
            errors = validate(toolbox._xtd_ai_schema(tool), arguments)
            if errors:
                raise XtdAiToolError(
                    "validation",
                    self.env._("Argumentos no válidos: %s", "; ".join(errors[:5])),
                )
            # CONTRACT §14: a document is untrusted input, so when the message
            # that started the run carries attachments every write is confirmed.
            # The level comes from the policy (§6.1); text from outside (an
            # attachment) always raises it to a card.
            # Text written outside the company read earlier in this run (a web
            # lead, an incoming email) brakes the same way (§6.1).
            level = self._xtd_ai_tool_level(tool, arguments, audit)
            if level != "N0" and (
                run.external_text or run.conversation_id._xtd_ai_run_has_attachments()
            ):
                level = max_level(level, "N2")
            if level != "N0":
                policy._xtd_ai_check_rate(
                    run,
                    [
                        n
                        for n, t in toolbox._xtd_ai_tools().items()
                        if t["kind"] != "read"
                    ],
                )
            if level == "N3" and tool.get("handoff"):
                # N3: prepare and take the user there (§6.1): open the record
                structured = toolbox._xtd_ai_handoff(tool, arguments)
                refs = structured["records"]
                run._xtd_ai_add_record_refs(refs)
                outcome = "handoff"
            elif level in ("N3", "N4"):
                raise XtdAiToolError(
                    "forbidden",
                    self.env._(
                        "Esta acción no la hace el agente: déjala preparada y "
                        "que el usuario la termine en XTD."
                    ),
                )
            elif level == "N2":
                structured = self._xtd_ai_propose(run, tool, arguments)
                outcome = "pending"
            else:
                result = toolbox._xtd_ai_execute(tool, arguments)
                refs = result["records"]
                visible = toolbox._xtd_ai_visible_tools()
                load_tools = [n for n in result.get("load_tools", []) if n in visible]
                attachments = result.get("attachments") or []
                if refs:
                    # an edited record is not "created": its undo restores values
                    run._xtd_ai_add_record_refs(
                        [
                            ref
                            | {
                                "created": tool["kind"] != "read"
                                and "undo_edit" not in ref
                            }
                            for ref in refs
                        ]
                    )
                structured = {"status": "ok", "data": result["data"], "records": refs}
            payload = json.dumps(structured, ensure_ascii=False, default=str)
            if len(payload.encode()) > MAX_RESULT_BYTES:
                raise XtdAiToolError(
                    "validation",
                    self.env._(
                        "El resultado es demasiado grande; usa filtros más concretos."
                    ),
                )
        except Exception as exc:
            structured, event, outcome, code = self._xtd_ai_error_result(exc)
            payload = json.dumps(structured, ensure_ascii=False, default=str)
            attachments = []
        finish_audit(event, outcome, code, refs)
        response = {
            "content": [{"type": "text", "text": payload}],
            "structuredContent": structured,
            "isError": structured.get("status") == "error",
        }
        meta = {}
        if load_tools:
            meta["xtd_ai/load_tools"] = load_tools
        if attachments:
            # documents the agent fetches with xtd_ai/attachment and sends to the
            # model with this result (get_record_attachments)
            meta["xtd_ai/attachments"] = attachments
        if meta:
            response["_meta"] = meta
        return response

    def _xtd_ai_tool_level(self, tool, arguments, audit):
        """Level of a call, ruled by the company of its document (risk 3: not
        the first active one; unknown: the strictest active one), whose pause
        is checked too. Anything that is not a level fails closed (risk 1):
        only ``N0`` and ``N1`` ever run directly."""
        toolbox = self.env["xtd.ai.toolbox"]
        policy = self.env["xtd.ai.policy"]
        company = None
        if tool["kind"] != "read":
            company = toolbox._xtd_ai_call_company(tool, arguments)
        if company:
            audit["company_id"] = company.id
            policy.with_company(company)._xtd_ai_check_paused()
        level = toolbox._xtd_ai_call_level(tool, arguments, company)
        if level not in LEVELS:
            _logger.error("AI tool %s: invalid level %r", tool["name"], level)
            raise policy._xtd_ai_policy_error(self.env._("nivel no válido"))
        return level

    def _xtd_ai_propose(self, run, tool, arguments):
        """Store a pending action and return the ``pending_confirmation`` result."""
        toolbox = self.env["xtd.ai.toolbox"]
        preview = toolbox._xtd_ai_preview(tool, arguments)
        # sudo: users cannot create pending actions through the ORM (read-only ACL).
        action = (
            self.env["xtd.ai.pending_action"]
            .sudo()
            .create(
                {
                    "run_id": run.id,
                    "conversation_id": run.conversation_id.id,
                    "user_id": self.env.uid,
                    "tool_name": tool["name"],
                    "arguments": arguments,
                    "preview": preview,
                    "cids": list(
                        self.env.context.get("allowed_company_ids")
                        or [self.env.company.id]
                    ),
                }
            )
        )
        return {
            "status": "pending_confirmation",
            "pending_action_id": action.id,
            "summary": preview["summary"][:500],
        }

    @api.model
    def _xtd_ai_error_result(self, exc):
        """Map an exception to ``(structuredContent, audit_event, outcome, code)``."""
        data = None
        event, outcome = "tool_call", "error"
        if isinstance(exc, XtdAiDraftOnlyError):
            # A guard may trip inside Odoo or another module's code (e.g. a module
            # that deletes a temporary record): keep the stack to find out which.
            _logger.warning("AI guard blocked an operation in a tool", exc_info=exc)
            code, message = "draft_only", str(exc)
            event, outcome = "guard_blocked", "denied"
        elif isinstance(exc, XtdAiToolError):
            code, message, data = exc.code, exc.message, exc.data
            if code == "ambiguous":
                outcome = "error"
            elif code == "policy_error":
                # the policy could not decide: refused like N4 (risk 1)
                outcome = "denied"
        elif isinstance(exc, AccessError):
            code, message, outcome = "access_denied", str(exc), "denied"
        elif isinstance(exc, MissingError):
            code, message = "not_found", str(exc)
        elif isinstance(exc, UserError):
            code, message = "validation", str(exc)
        else:
            _logger.exception("Unexpected error in an AI tool")
            code, message = (
                "internal",
                self.env._("Error interno al ejecutar la herramienta."),
            )
        structured = {
            "status": "error",
            "error": {"code": code, "message": message[:500]},
        }
        if data:
            structured["data"] = data
        return structured, event, outcome, code
