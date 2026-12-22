"""Public endpoint of the contract ``xtd.feedback/1`` (CONTRATO_SUGERENCIAS.md).

Machine to machine: no session, no cookies, no CORS. The token is checked before
the body is read; the answers never explain why something was refused and the body
is never logged.
"""

import json
import logging

from werkzeug.exceptions import RequestEntityTooLarge

from odoo import SUPERUSER_ID, http
from odoo.http import request

from odoo.addons.xtd_ai.tools import feedback_protocol as protocol

from ..models.xtd_feedback_submission import FeedbackRefused

_logger = logging.getLogger(__name__)

ROUTE = {
    "type": "http",
    "auth": "none",
    "csrf": False,
    "save_session": False,
    "readonly": False,  # the last connection is written, also on ping
}


def _refuse_constant(_name):
    raise ValueError("NaN and Infinity are not JSON")


class XtdFeedbackController(http.Controller):
    def _reply(self, status, **data):
        return request.make_json_response(
            data, headers=[("Cache-Control", "no-store")], status=status
        )

    def _handle(self, method, path, limit, action):
        """Authenticate, read the body and run ``action(env, client, body)``."""
        httprequest = request.httprequest
        # Superuser on purpose: the caller has no user here. It only reaches the
        # narrow methods below, always bound to the client of the token.
        env = request.env(user=SUPERUSER_ID, su=True)
        try:
            client, token = env["xtd.feedback.client"]._xtd_feedback_authenticate(
                httprequest.headers.get("Authorization"), httprequest.remote_addr
            )
            if method == "POST" and httprequest.content_length is None:
                raise FeedbackRefused(411, "length_required")
            if (httprequest.content_length or 0) > limit:
                raise FeedbackRefused(413, "too_large")
            try:
                # cached: Odoo runs the route again after a serialization error
                body = httprequest.get_data() if method == "POST" else b""
            except RequestEntityTooLarge:
                raise FeedbackRefused(413, "too_large") from None
            client._xtd_feedback_check_signature(
                token,
                httprequest.headers.get(protocol.HEADER_TIMESTAMP),
                httprequest.headers.get(protocol.HEADER_SIGNATURE),
                method,
                path,
                body,
            )
            status, data = action(client, body)
            return self._reply(status, **data)
        except FeedbackRefused as exc:
            _logger.info("feedback request refused: %s %s", exc.status, exc.code)
            return self._reply(exc.status, error=exc.code)

    @http.route(protocol.PATH_PING, methods=["GET"], **ROUTE)
    def ping(self, **_kwargs):
        return self._handle(
            "GET", protocol.PATH_PING, 0, lambda _client, _body: (200, {"ok": True})
        )

    @http.route(
        protocol.PATH_SUGGESTIONS,
        methods=["POST"],
        max_content_length=protocol.MAX_JSON_BYTES,
        **ROUTE,
    )
    def suggestion(self, **_kwargs):
        def action(client, body):
            try:
                payload = json.loads(body, parse_constant=_refuse_constant)
            except (ValueError, RecursionError):
                raise FeedbackRefused(422, "invalid") from None
            submission, created = client.env[
                "xtd.feedback.submission"
            ]._xtd_feedback_receive(client, payload, body)
            return (201 if created else 200), {"ref": submission.name}

        return self._handle(
            "POST", protocol.PATH_SUGGESTIONS, protocol.MAX_JSON_BYTES, action
        )

    @http.route(
        protocol.PATH_SUGGESTIONS + "/<string:ref>/attachments/<string:sha256>",
        methods=["POST"],
        max_content_length=protocol.MAX_FILE_BYTES,
        **ROUTE,
    )
    def attachment(self, ref, sha256, **_kwargs):
        def action(client, body):
            created = client.env["xtd.feedback.submission"]._xtd_feedback_receive_file(
                client, ref, sha256, body
            )
            return (201 if created else 200), {"ref": ref}

        return self._handle(
            "POST",
            protocol.attachment_path(ref, sha256),
            protocol.MAX_FILE_BYTES,
            action,
        )
