"""Helpers to test the registry-driven tools ``create_record`` / ``update_record``
of a bridge: whitelist, forbidden fields, levels per profile and refusals."""

from .common import XtdAiCase


class XtdAiRecordsCase(XtdAiCase):
    def run_of(self, user):
        """One run per user and test (the gateway allows a single active run)."""
        runs = self.__dict__.setdefault("_rec_runs", {})
        if user.id not in runs:
            runs[user.id] = self.start_run(user)[0]
        return runs[user.id]

    def tool_call(self, user, name, args):
        return self.call(user, self.run_of(user), name, args)["structuredContent"]

    @staticmethod
    def pairs(values):
        return [{"field": f, "value": str(v)} for f, v in values]

    def create_rec(self, user, model, values):
        return self.tool_call(
            user,
            "create_record",
            {"model": model, "values": self.pairs(values)},
        )

    def update_rec(self, user, model, record, values):
        return self.tool_call(
            user,
            "update_record",
            {"model": model, "record": str(record.id), "changes": self.pairs(values)},
        )

    def confirm(self, user, result):
        """Confirm the card of ``result`` as ``user``."""
        self.assertEqual(result["status"], "pending_confirmation", result)
        return (
            self.env["xtd.ai.pending_action"]
            .browse(result["pending_action_id"])
            .with_user(user)
            .action_confirm()
        )

    def preview(self, result):
        """The preview (summary, lines, duplicates) stored in the card."""
        self.assertEqual(result["status"], "pending_confirmation", result)
        action = (
            self.env["xtd.ai.pending_action"].sudo().browse(result["pending_action_id"])
        )
        return action.preview

    def assert_error(self, result, code=None):
        self.assertEqual(result["status"], "error", result)
        if code:
            self.assertEqual(result["error"]["code"], code, result)

    def set_profile(self, profile, company=None):
        (company or self.company).xtd_ai_profile = profile
