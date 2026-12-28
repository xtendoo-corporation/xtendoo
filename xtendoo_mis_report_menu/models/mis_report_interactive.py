import re
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain
from odoo.tools import format_date


class MisReportInteractive(models.AbstractModel):
    _name = "mis.report.interactive"
    _description = "Interactive MIS Report Service"

    @api.model
    def get_options(self, previous_options=None):
        options = dict(previous_options or {})
        reports = self._get_available_reports()
        if not reports:
            raise UserError(_("No MIS report templates are available."))

        available_report_ids = set(reports.ids)
        report_id = options.get("report_id")
        if report_id and report_id not in available_report_ids:
            raise AccessError(_("You cannot use the selected report."))

        company_ids = self._get_company_ids()
        period_type = options.get("period_type", "year")
        if period_type not in {"month", "quarter", "year", "custom", "closing"}:
            period_type = "year"
        date_from, date_to = self._get_dates(options, period_type)
        comparison = options.get("comparison", "none")
        if comparison not in {"none", "previous_period", "previous_year"}:
            comparison = "none"
        journals = self.env["account.journal"].search(
            [("company_id", "in", company_ids)], order="company_id, name, id"
        )
        journal_ids = sorted(set(options.get("journal_ids") or []))
        if not set(journal_ids) <= set(journals.ids):
            raise AccessError(_("You cannot use one of the selected journals."))

        partner_ids = self._existing_ids("res.partner", options.get("partner_ids"))
        analytic_ids = self._existing_ids(
            "account.analytic.account", options.get("analytic_ids")
        )

        rounding = options.get("rounding")
        return {
            "rounding": rounding if rounding in ("thousands", "millions") else "none",
            "partner_ids": partner_ids,
            "analytic_ids": analytic_ids,
            "report_id": report_id,
            "forecast": self._is_forecast_report(report_id),
            "reports": [{"id": report.id, "name": report.name} for report in reports],
            "company_ids": company_ids,
            "journal_ids": journal_ids,
            "journals": [
                {
                    "id": journal.id,
                    "name": journal.display_name,
                    "company_id": journal.company_id.id,
                    "company_name": journal.company_id.name,
                }
                for journal in journals
            ],
            "date_from": fields.Date.to_string(date_from),
            "date_to": fields.Date.to_string(date_to),
            "period_type": period_type,
            "comparison": comparison,
            "comparison_periods": self._get_comparison_count(options),
            "target_move": ("all" if options.get("target_move") == "all" else "posted"),
            "hide_zero": bool(options.get("hide_zero", False)),
            "landscape_pdf": bool(options.get("landscape_pdf", False)),
            "display_columns_description": bool(
                options.get("display_columns_description", False)
            ),
            "wide_display_by_default": bool(
                options.get("wide_display_by_default", False)
            ),
            "allow_account_details": bool(options.get("allow_account_details", True)),
            "instance_id": options.get("instance_id"),
        }

    @api.model
    def _existing_ids(self, model, ids):
        ids = [rec_id for rec_id in ids or [] if isinstance(rec_id, int)]
        return self.env[model].browse(ids).exists().ids

    @api.model
    def _get_unsupported_reports(self):
        """Reports whose columns need a source other than journal items (for
        instance the cash flow forecast): their columns cannot be rebuilt by this
        screen, so they run on a copy of their saved instance."""
        periods = (
            self.env["mis.report.instance.period"]
            .sudo()
            .search(
                [
                    ("source", "=", "actuals_alt"),
                    ("source_aml_model_id.model", "!=", "account.move.line"),
                ]
            )
        )
        return periods.report_instance_id.report_id

    @api.model
    def _get_available_reports(self):
        return self.env["mis.report"].search([], order="name, id")

    @api.model
    def _get_forecast_template(self, report_id):
        """Saved instance that defines the columns of a forecast report, if any."""
        return (
            self.env["mis.report.instance"]
            .sudo()
            .search(
                [
                    ("report_id", "=", report_id),
                    ("temporary", "=", False),
                    ("company_id", "in", [False, *self._get_company_ids()]),
                ],
                order="id",
                limit=1,
            )
        )

    @api.model
    def _is_forecast_report(self, report_id):
        return bool(report_id) and report_id in self._get_unsupported_reports().ids

    def _get_forecast_instance(self, options):
        """Temporary copy of the saved instance of a forecast report.

        These reports (cash flow) have their own columns (weeks, months from
        today) that do not depend on the period, comparison or journal filters,
        so the instance is used as it is configured instead of being rebuilt."""
        template = self._get_forecast_template(options["report_id"])
        if not template:
            raise UserError(
                _(
                    "This report needs a saved report instance that defines its "
                    "columns. Create one in Accounting > Reporting > MIS reports."
                )
            )
        previous = options.get("instance_id")
        if previous:
            self._get_owned_temporary_instance(previous).unlink()
        instance = template.copy(
            {
                "temporary": True,
                "interactive_owner_id": self.env.user.id,
                "no_auto_expand_accounts": True,
                "interactive_allow_account_details": False,
            }
        )
        # The name is the title of the PDF: copying adds a "(copy)" suffix.
        instance.name = template.report_id.name
        return instance

    @api.model
    def get_report_data(self, previous_options=None):
        options = self.get_options(previous_options)
        if not options["report_id"]:
            raise UserError(_("Select a report before generating it."))
        if options["forecast"]:
            instance = self._get_forecast_instance(options)
            options["allow_account_details"] = False
        else:
            instance = self._get_or_create_instance(options)
            self._configure_instance(instance, options)
        report_data = instance.compute()
        self._add_row_metadata(
            report_data,
            options["report_id"],
            options["allow_account_details"],
        )
        self._add_hierarchy_metadata(report_data["body"])
        options["instance_id"] = instance.id
        return {
            "options": options,
            "report": report_data,
            "unposted_count": (
                0 if options["forecast"] else self._count_unposted_moves(options)
            ),
        }

    @api.model
    def _unposted_domain(self, options):
        """Draft entries up to the end of the period: they are not in the report."""
        domain = [
            ("state", "=", "draft"),
            ("company_id", "in", self.env.companies.ids),
            ("date", "<=", options["date_to"]),
        ]
        if options.get("journal_ids"):
            domain.append(("journal_id", "in", options["journal_ids"]))
        return domain

    @api.model
    def _count_unposted_moves(self, options):
        if options.get("target_move") != "posted" or not options.get("date_to"):
            return 0
        return self.env["account.move"].search_count(self._unposted_domain(options))

    @api.model
    def action_open_unposted(self, options):
        options = self.get_options(options)
        return {
            "type": "ir.actions.act_window",
            "name": _("Unposted journal entries"),
            "res_model": "account.move",
            "views": [[False, "list"], [False, "form"]],
            "domain": self._unposted_domain(options),
        }

    @api.model
    def get_account_details(self, instance_id, kpi_id):
        instance = self._get_owned_temporary_instance(instance_id)
        if not instance.interactive_allow_account_details:
            raise AccessError(_("Account details are disabled for this report."))
        kpi = self.env["mis.report.kpi"].browse(kpi_id).exists()
        if not kpi or kpi.report_id != instance.report_id:
            raise UserError(_("This report line is not available."))
        try:
            instance.no_auto_expand_accounts = False
            report_data = instance.compute()
        finally:
            instance.no_auto_expand_accounts = True
        return [
            row
            for row in report_data["body"]
            if self._row_coordinates(row)[:2] == (kpi.id, True)
        ]

    @api.model
    def action_send_by_mail(self, instance_id):
        """Render the current report as PDF and open the mail composer with it
        attached, so the user only has to choose recipients."""
        instance = self._get_owned_temporary_instance(instance_id)
        if not instance.period_ids:
            raise UserError(_("Generate the report before sending it."))
        report = self.env.ref("mis_builder.qweb_pdf_export").with_context(
            landscape=instance.landscape_pdf
        )
        pdf, _format = report._render_qweb_pdf(
            report, [instance.id], data={"dummy": True}
        )
        name = instance.report_id.name
        attachment = self.env["ir.attachment"].create(
            {
                "name": f"{name}.pdf",
                "raw": pdf,
                "mimetype": "application/pdf",
                "res_model": "mis.report.instance",
                "res_id": instance.id,
            }
        )
        return {
            "type": "ir.actions.act_window",
            "name": _("Send report by email"),
            "res_model": "mail.compose.message",
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "new",
            "context": {
                "default_composition_mode": "comment",
                "default_model": "mis.report.instance",
                "default_res_ids": [instance.id],
                "default_subject": name,
                "default_attachment_ids": [Command.set(attachment.ids)],
                "default_email_layout_xmlid": "mail.mail_notification_light",
            },
        }

    def _get_company_ids(self):
        return sorted(self.env.companies.ids)

    def _add_row_metadata(self, report_data, report_id, allow_account_details):
        kpi_ids = {
            self._row_coordinates(row)[0]
            for row in report_data["body"]
            if self._row_coordinates(row)[0]
        }
        expandable_kpi_ids = set(
            self.env["mis.report.kpi"]
            .search(
                [
                    ("id", "in", list(kpi_ids)),
                    ("report_id", "=", report_id),
                    ("auto_expand_accounts", "=", True),
                ]
            )
            .ids
        )
        for row in report_data["body"]:
            kpi_id, is_account = self._row_coordinates(row)
            row.update(
                {
                    "id": f"kpi_{kpi_id}" if kpi_id else False,
                    "kpi_id": kpi_id,
                    "is_account": is_account,
                    "expandable": (
                        allow_account_details and kpi_id in expandable_kpi_ids
                    ),
                }
            )

    @api.model
    def _row_level(self, row):
        """Indentation level of a row (MIS Builder uses ``text-indent: Nem``)."""
        match = re.search(r"text-indent:\s*(\d+)em", row.get("style") or "")
        return int(match.group(1)) if match else 0

    @api.model
    def _row_has_value(self, row):
        return any(cell.get("val") not in (None, 0) for cell in row["cells"])

    @api.model
    def _add_hierarchy_metadata(self, body):
        """Describe the heading/line tree that MIS Builder encodes as indentation.

        Each row gets ``index`` (its position), ``level``, ``parent_index``
        (``None`` for top rows), ``has_children`` and ``is_zero``. The client
        uses them to fold branches, hide empty lines, search and sort without
        asking the server again.
        """
        stack = []  # (level, index) of the open ancestors
        for index, row in enumerate(body):
            level = self._row_level(row)
            while stack and stack[-1][0] >= level:
                stack.pop()
            parent_index = stack[-1][1] if stack else None
            row.update(
                {
                    "index": index,
                    "level": level,
                    "parent_index": parent_index,
                    "has_children": False,
                    "is_zero": not self._row_has_value(row),
                }
            )
            if parent_index is not None:
                body[parent_index]["has_children"] = True
            stack.append((level, index))

    def _row_coordinates(self, row):
        cell_id = next(
            (cell.get("cell_id") for cell in row["cells"] if cell.get("cell_id")),
            None,
        )
        if not cell_id:
            return None, False
        kpi_id, account_id, _period_id, _subkpi_id = cell_id.split("#")
        return int(kpi_id), bool(account_id)

    @api.model
    def _get_period_shift(self, options):
        """Number of periods to move back (negative) or forward (positive)."""
        try:
            return max(-120, min(120, int(options.get("period_shift") or 0)))
        except (TypeError, ValueError):
            return 0

    def _get_dates(self, options, period_type):
        shift = self._get_period_shift(options)
        reference_date = fields.Date.to_date(
            options.get("date_to") or fields.Date.context_today(self)
        )
        if period_type == "custom" and options.get("date_from"):
            date_from = fields.Date.to_date(options["date_from"])
            date_to = reference_date
            if shift:
                # Move the whole custom range by its own length.
                span = timedelta(days=(date_to - date_from).days + 1) * shift
                date_from += span
                date_to += span
        elif period_type == "month":
            date_from = (reference_date + relativedelta(months=shift)).replace(day=1)
            date_to = date_from + relativedelta(months=1, days=-1)
        elif period_type == "quarter":
            reference_date += relativedelta(months=3 * shift)
            quarter_month = ((reference_date.month - 1) // 3) * 3 + 1
            date_from = reference_date.replace(month=quarter_month, day=1)
            date_to = date_from + relativedelta(months=3, days=-1)
        elif period_type == "closing":
            date_from = date_to = reference_date + timedelta(days=shift)
        else:
            fiscal_year = self.env.company.compute_fiscalyear_dates(
                reference_date + relativedelta(years=shift)
            )
            date_from = fiscal_year["date_from"]
            date_to = fiscal_year["date_to"]
        if date_from > date_to:
            raise UserError(_("The start date must not be after the end date."))
        return date_from, date_to

    def _get_or_create_instance(self, options):
        instance = self.env["mis.report.instance"]
        if options.get("instance_id"):
            instance = self._get_owned_temporary_instance(options["instance_id"])
        if not instance:
            instance = (
                self.env["mis.report.instance"]
                .sudo()
                .create(
                    {
                        "name": _("Interactive MIS Report"),
                        "report_id": options["report_id"],
                        "company_id": options["company_ids"][0],
                        "temporary": True,
                        "interactive_owner_id": self.env.user.id,
                        "no_auto_expand_accounts": True,
                    }
                )
            )
        return instance

    def _get_owned_temporary_instance(self, instance_id):
        instance = self.env["mis.report.instance"].sudo().browse(instance_id).exists()
        if not instance or (
            not instance.temporary or instance.interactive_owner_id != self.env.user
        ):
            raise AccessError(_("This interactive report session is not yours."))
        return instance

    def _configure_instance(self, instance, options):
        date_from = fields.Date.to_date(options["date_from"])
        date_to = fields.Date.to_date(options["date_to"])
        comparison_ranges = self._get_comparison_dates(
            date_from, date_to, options["comparison"], options["comparison_periods"]
        )
        companies = self.env["res.company"].browse(options["company_ids"])
        analytic_domain = Domain([])
        if options["journal_ids"]:
            analytic_domain &= Domain("journal_id", "in", options["journal_ids"])
        if options["partner_ids"]:
            analytic_domain &= Domain("partner_id", "in", options["partner_ids"])
        if options["analytic_ids"]:
            analytic_domain &= Domain(
                "analytic_distribution", "in", options["analytic_ids"]
            )
        self._clear_periods(instance)
        instance.sudo().write(
            {
                # The name is the title of the PDF: report and period.
                "name": _(
                    "%(report)s (%(date_from)s - %(date_to)s)",
                    report=self.env["mis.report"].browse(options["report_id"]).name,
                    date_from=format_date(self.env, date_from),
                    date_to=format_date(self.env, date_to),
                ),
                "report_id": options["report_id"],
                "date_from": date_from,
                "date_to": date_to,
                "target_move": options["target_move"],
                "analytic_domain": repr(list(analytic_domain)),
                # Comparison columns do not fit a portrait page.
                "landscape_pdf": options["landscape_pdf"]
                or options["comparison"] != "none",
                "display_columns_description": options["display_columns_description"],
                "wide_display_by_default": options["wide_display_by_default"],
                "interactive_allow_account_details": options["allow_account_details"],
                "multi_company": len(companies) > 1,
                "company_id": companies.id if len(companies) == 1 else False,
                "company_ids": [Command.set(companies.ids)],
                "currency_id": self._get_report_currency(companies).id,
                "no_auto_expand_accounts": True,
            }
        )
        current_period = self._create_actual_period(
            instance, _("Período actual"), date_from, date_to, 10
        )
        comparison_periods = [
            self._create_actual_period(
                instance,
                (
                    _("Comparación")
                    if len(comparison_ranges) == 1
                    else _("Comparación %s", number)
                ),
                range_from,
                range_to,
                20 + number,
            )
            for number, (range_from, range_to) in enumerate(comparison_ranges, 1)
        ]
        if comparison_periods:
            # Variation columns always compare against the nearest comparison.
            self._create_variance_periods(instance, current_period, comparison_periods[0])

    def _get_report_currency(self, companies):
        """MIS Builder needs an explicit currency to mix company currencies."""
        if len(companies.currency_id) > 1:
            return self.env.company.currency_id
        return self.env["res.currency"]

    def _clear_periods(self, instance):
        periods = instance.sudo().period_ids
        derived_periods = periods.filtered(
            lambda period: period.source in {"sumcol", "cmpcol"}
        )
        periods.mapped("source_sumcol_ids").unlink()
        derived_periods.unlink()
        (periods - derived_periods).unlink()

    def _create_actual_period(self, instance, name, date_from, date_to, sequence):
        return (
            self.env["mis.report.instance.period"]
            .sudo()
            .create(
                {
                    "name": name,
                    "report_instance_id": instance.id,
                    "mode": "fix",
                    "source": "actuals",
                    "manual_date_from": date_from,
                    "manual_date_to": date_to,
                    "sequence": sequence,
                }
            )
        )

    def _create_variance_periods(self, instance, current, comparison):
        period_model = self.env["mis.report.instance.period"].sudo()
        period_model.create(
            {
                "name": _("Variación"),
                "report_instance_id": instance.id,
                "mode": "none",
                "source": "sumcol",
                "sequence": 100,
                "source_sumcol_ids": [
                    Command.create({"period_to_sum_id": current.id, "sign": "+"}),
                    Command.create({"period_to_sum_id": comparison.id, "sign": "-"}),
                ],
            }
        )
        period_model.create(
            {
                "name": _("Variación %"),
                "report_instance_id": instance.id,
                "mode": "none",
                "source": "cmpcol",
                "sequence": 110,
                "source_cmpcol_to_id": current.id,
                "source_cmpcol_from_id": comparison.id,
            }
        )

    @api.model
    def _get_comparison_count(self, options):
        try:
            return max(1, min(12, int(options.get("comparison_periods") or 1)))
        except (TypeError, ValueError):
            return 1

    def _get_comparison_dates(self, date_from, date_to, comparison, count=1):
        """Date ranges to compare with, nearest first.

        Whole calendar months (month, quarter, year...) move by calendar months,
        so the previous quarter of Apr-Jun is Jan-Mar. Any other range moves
        back by its own length in days.
        """
        ranges = []
        full_months = None
        if date_from.day == 1 and (date_to + timedelta(days=1)).day == 1:
            full_months = (
                (date_to.year - date_from.year) * 12
                + date_to.month
                - date_from.month
                + 1
            )
        length = (date_to - date_from).days + 1
        for number in range(1, count + 1):
            if comparison == "previous_year":
                range_from = date_from - relativedelta(years=number)
                range_to = date_to - relativedelta(years=number)
            elif comparison == "previous_period" and full_months:
                range_from = date_from - relativedelta(months=full_months * number)
                range_to = range_from + relativedelta(months=full_months, days=-1)
            elif comparison == "previous_period":
                range_to = date_from - timedelta(days=length * (number - 1) + 1)
                range_from = range_to - timedelta(days=length - 1)
            else:
                break
            ranges.append((range_from, range_to))
        return ranges


class MisReportInstance(models.Model):
    _inherit = "mis.report.instance"

    interactive_owner_id = fields.Many2one(
        "res.users", copy=False, index=True, ondelete="cascade"
    )
    interactive_allow_account_details = fields.Boolean(default=True, copy=False)
