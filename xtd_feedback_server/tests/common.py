import copy
import json
import uuid
from dataclasses import replace
from unittest.mock import patch

from odoo.tools import file_open

from odoo.addons.xtd_ai.agent.types import Usage
from odoo.addons.xtd_ai.providers.fake import FakeProvider, tool_response

ANALYSIS = {
    "area": "crm",
    "limit": "missing_tool",
    "exists": "no",
    "recommendation": "implement",
    "effort": "m",
    "risk": "medium",
    "summary": "Quiere fusionar contactos.",
    "proposal": "Añadir una herramienta con tarjeta.",
    "questions": "",
    "confidence": 80,
    "duplicate_of": "",
}


def make_payload(**suggestion):
    with file_open("xtd_ai/tests/fixtures/feedback_v1.json") as handle:
        payload = json.load(handle)
    payload["idempotency_key"] = str(uuid.uuid4())
    payload["suggestion"].update(suggestion)
    return payload


class FeedbackMixin:
    """Helpers shared by the transaction and HTTP tests of the receiver."""

    def new_client(self, name="Cliente de prueba", **vals):
        client = self.env["xtd.feedback.client"].create({"name": name, **vals})
        return client, client._xtd_feedback_new_token()

    def receive(self, client, payload=None):
        payload = payload or make_payload()
        submission, _created = (
            self.env["xtd.feedback.submission"]
            .sudo()
            ._xtd_feedback_receive(client, payload, json.dumps(payload).encode())
        )
        return submission

    def analyse(self, submission, *steps, **changes):
        """Run the job with a scripted model; returns the provider."""
        if not steps:
            values = copy.deepcopy(ANALYSIS) | changes
            steps = [
                replace(
                    tool_response(
                        ("report_analysis", values),
                        usage=Usage(input_tokens=10000, output_tokens=1000),
                    ),
                    model="claude-sonnet-5-6",
                )
            ]
        provider = FakeProvider(steps, model="claude-sonnet-5-6")
        config = type(self.env["xtd.ai.agent.config"])
        with patch.object(
            config, "_xtd_ai_build_provider", lambda _self, settings=None: provider
        ):
            submission.sudo()._xtd_feedback_job_analyse()
        return provider
