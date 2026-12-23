"""Common part of the "documents that arrive by mail" automations.

A module (vendor bills, purchase orders...) inherits the mixin on its model, says
which fields hold the state of the job and implements the hooks; the queue job,
the checks before paying the AI, the run as XempIA and the trace are here.
"""

import logging
from datetime import timedelta

from odoo import SUPERUSER_ID, api, fields, models, tools

from odoo.addons.queue_job.exception import RetryableJobError

from .xtd_ai_conversation import ATTACHMENT_MIMETYPES

_logger = logging.getLogger(__name__)


class XtdAiMailDocumentMixin(models.AbstractModel):
    _name = "xtd.ai.mail.document.mixin"
    _description = "AI: documents received by mail"

    # set by the inheriting model
    _xtd_ai_mail_state_field = None
    _xtd_ai_mail_date_field = None
    _xtd_ai_mail_job_method = None

    # -- hooks ----------------------------------------------------------------
    def _xtd_ai_mail_wanted(self):
        """Whether the agent has to fill this record."""
        raise NotImplementedError

    def _xtd_ai_mail_texts(self):
        """``description`` (of the job, with %s), ``paused``, ``limit`` (%s),
        ``duplicate`` (%(name)s, %(id)s), ``interrupted``, ``internal_error``,
        ``activity``."""
        raise NotImplementedError

    def _xtd_ai_mail_daily_limit(self):
        raise NotImplementedError

    def _xtd_ai_mail_responsible(self):
        raise NotImplementedError

    def _xtd_ai_mail_same_kind(self, other):
        """Whether an earlier record with the same file makes this a duplicate."""
        return other.company_id == self.company_id and other.state != "cancel"

    def _xtd_ai_mail_fill(self):
        raise NotImplementedError

    def _xtd_ai_mail_snapshot(self):
        """What has to be put back if the run fails."""
        return None

    def _xtd_ai_mail_restore(self, snapshot):
        pass

    # -- enqueue --------------------------------------------------------------
    def _xtd_ai_mail_documents(self):
        self.ensure_one()
        return (
            self.env["ir.attachment"]
            .sudo()
            .search(
                [
                    ("res_model", "=", self._name),
                    ("res_id", "=", self.id),
                    ("type", "=", "binary"),
                    ("mimetype", "in", ATTACHMENT_MIMETYPES),
                ]
            )
        )

    def _xtd_ai_mail_enqueue(self):
        for record in self:
            if not record._xtd_ai_mail_wanted():
                continue
            # clean context: the defaults of the mail gateway must not reach the job
            job_record = record.with_env(
                self.env(user=SUPERUSER_ID, context={}, su=True)
            )
            job_record[self._xtd_ai_mail_state_field] = "queued"
            delayed = job_record.with_delay(
                channel="root.xtd_ai",
                max_retries=1,
                identity_key=f"{self._xtd_ai_mail_job_method}-{record.id}",
                description=record._xtd_ai_mail_texts()["description"] % record.id,
            )
            getattr(delayed, self._xtd_ai_mail_job_method)()

    # -- job ------------------------------------------------------------------
    def _xtd_ai_mail_job(self):
        """One mail document at a time per company: two runs write the same rows
        (vendor, XempIA) and PostgreSQL would abort one after the AI was paid."""
        if tools.config["test_enable"] or not self.exists():
            return self._xtd_ai_mail_process()
        cr = self.env.cr
        key = ("xtd_ai_mail_document", self.sudo().company_id.id)
        cr.execute("SELECT pg_try_advisory_lock(hashtext(%s), %s)", key)
        if not cr.fetchone()[0]:
            raise RetryableJobError(
                "another mail document is being filled",
                seconds=10,
                ignore_retry=True,
            )
        try:
            # a new transaction, to see what the previous holder committed
            cr.commit()  # pylint: disable=invalid-commit
            self.env.invalidate_all()
            res = self._xtd_ai_mail_process()
            self.env.flush_all()
            cr.commit()  # pylint: disable=invalid-commit
            return res
        except Exception:
            cr.rollback()
            raise
        finally:
            # session lock: it survives commits and rollbacks
            cr.execute("SELECT pg_advisory_unlock(hashtext(%s), %s)", key)

    def _xtd_ai_mail_process(self):
        record = self.exists()
        if not record:
            return False
        company = record.company_id.sudo()
        record = (
            record.sudo()
            .with_company(company)
            .with_context(lang=company.partner_id.lang or self.env.lang)
        )
        state_field = record._xtd_ai_mail_state_field
        if record[state_field] == "running":
            # the process died in the middle: never pay the AI twice
            record._xtd_ai_mail_close(
                "error", record._xtd_ai_mail_texts()["interrupted"]
            )
            return False
        if record[state_field] != "queued":
            return False
        if not record._xtd_ai_mail_wanted():
            record[state_field] = "skipped"
            return False
        blocker = record._xtd_ai_mail_blocker()
        if blocker:
            record._xtd_ai_mail_close("skipped", blocker)
            return False
        snapshot = record._xtd_ai_mail_snapshot()
        record.write(
            {
                state_field: "running",
                record._xtd_ai_mail_date_field: fields.Datetime.now(),
            }
        )
        record._xtd_ai_mail_commit()
        try:
            record._xtd_ai_mail_fill()
        except Exception:  # noqa: BLE001 - leave a trace, never a silent record
            _logger.exception(
                "Mail document %s %s: the AI run failed", record._name, record.id
            )
            if not tools.config["test_enable"]:
                self.env.cr.rollback()
                self.env.invalidate_all()
            record._xtd_ai_mail_restore(snapshot)
            record._xtd_ai_mail_close(
                "error", record._xtd_ai_mail_texts()["internal_error"]
            )
        return True

    def _xtd_ai_mail_commit(self):
        if not tools.config["test_enable"]:
            self.env.cr.commit()  # pylint: disable=invalid-commit

    def _xtd_ai_mail_blocker(self):
        """Why the agent must not run on this record, or ``False``."""
        self.ensure_one()
        company = self.company_id
        user = self.env["res.users"]._xtd_ai_automation_user()
        if not user or not user.active:
            return self.env._("El usuario XempIA no existe o está archivado.")
        texts = self._xtd_ai_mail_texts()
        if company.xtd_ai_paused:
            return texts["paused"]
        error = self.env["xtd.ai.agent.config"]._xtd_ai_config_error()
        if error:
            return error
        limit = self._xtd_ai_mail_daily_limit()
        since = fields.Datetime.now() - timedelta(days=1)
        if limit and limit <= self.search_count(
            [
                ("company_id", "=", company.id),
                (self._xtd_ai_mail_date_field, ">=", since),
            ]
        ):
            return texts["limit"] % limit
        # the same file in an earlier record of the company (never a later one,
        # or both copies would be skipped)
        checksums = self._xtd_ai_mail_documents().mapped("checksum")
        others = (
            self.env["ir.attachment"]
            .sudo()
            .search(
                [
                    ("res_model", "=", self._name),
                    ("res_id", "<", self.id),
                    ("checksum", "in", checksums),
                ]
            )
        )
        previous = self.browse(others.mapped("res_id")).exists()
        previous = previous.filtered(self._xtd_ai_mail_same_kind)
        if previous:
            return texts["duplicate"] % {
                "name": previous[0].display_name,
                "id": previous[0].id,
            }
        return False

    # -- agent ----------------------------------------------------------------
    def _xtd_ai_mail_agent(self, prompt, allowed_tools, tool_calls):
        """Run the agent as XempIA on this record. Returns ``(run, cards)``; the
        cards are the pending ones: the caller confirms the good one and gives all
        of them back to :meth:`_xtd_ai_mail_settle`."""
        self.ensure_one()
        user = self.env["res.users"]._xtd_ai_automation_user()
        company = self.company_id
        ai_env = self.env(
            user=user.id,
            su=False,
            context={"allowed_company_ids": [company.id], "lang": self.env.lang},
        )
        conversation = ai_env["xtd.ai.conversation"].create(
            {"user_id": user.id, "company_id": company.id}
        )
        run, _token = conversation._xtd_ai_start_run(
            prompt,
            screen={"model": self._name, "view_type": "form", "res_id": self.id},
            run_vals={
                "allowed_tools": allowed_tools,
                "tool_call_limit": tool_calls,
                "external_text": True,
            },
        )
        run = run.sudo()
        run._xtd_ai_job_run()
        self.env.invalidate_all()
        cards = (
            self.env["xtd.ai.pending_action"]
            .sudo()
            .search(
                [("run_id", "=", run.id), ("state", "=", "pending")], order="id desc"
            )
        )
        return run, cards

    def _xtd_ai_mail_settle(self, run, cards, good):
        """Confirm ``good`` (may be empty), cancel the others and close the
        conversation. Returns the error of the confirmation, or ``False``."""
        self.ensure_one()
        user = self.env["res.users"]._xtd_ai_automation_user()
        company = self.company_id
        error = False
        if good:
            confirm = good.with_env(self.env(user=user.id, su=False)).with_context(
                allowed_company_ids=[company.id], lang=self.env.lang
            )
            error = confirm.action_confirm().get("error")
            self.env.invalidate_all()
        for card in (cards - good).filtered(lambda a: a.state == "pending"):
            card.with_env(self.env(user=user.id, su=False)).action_cancel()
        run.conversation_id.sudo().state = "closed"
        if error:
            _logger.info(
                "Mail document %s %s: card refused: %s", self._name, self.id, error
            )
        elif not good and run.state != "done":
            _logger.info(
                "Mail document %s %s: run %s: %s",
                self._name,
                self.id,
                run.state,
                run.error,
            )
        return error

    def _xtd_ai_mail_calls(self, run, tool_name):
        """Arguments of every call to ``tool_name`` in the run: XempIA cannot
        create contacts, so what it proposed is only in the audit log."""
        calls = (
            self.env["xtd.ai.audit"]
            .sudo()
            .search([("run_id", "=", run.id), ("tool_name", "=", tool_name)])
        )
        return [call.arguments or {} for call in calls]

    @api.model
    def _xtd_ai_mail_vat(self, vat):
        """The audit log masks tax ids: never show the masked one."""
        if not vat or "***" in vat:
            return self.env._("el del documento")
        return vat

    # -- trace ----------------------------------------------------------------
    def _xtd_ai_mail_close(self, state, note, activity=True):
        """Final state, note signed by XempIA and, if a person has to act, an
        activity."""
        self.ensure_one()
        self[self._xtd_ai_mail_state_field] = state
        user = self.env["res.users"]._xtd_ai_automation_user()
        self.message_post(
            body=note,
            author_id=user.partner_id.id or None,
            message_type="comment",
            subtype_xmlid="mail.mt_note",
        )
        responsible = self._xtd_ai_mail_responsible()
        if activity and responsible.active:
            self.activity_schedule(
                "mail.mail_activity_data_todo",
                user_id=responsible.id,
                summary=self._xtd_ai_mail_texts()["activity"],
                note=note,
            )

    @api.model
    def _xtd_ai_mail_states(self, done_label):
        return [
            ("queued", "En cola"),
            ("running", "En curso"),
            ("done", done_label),
            ("skipped", "No rellenada"),
            ("error", "Error"),
        ]
