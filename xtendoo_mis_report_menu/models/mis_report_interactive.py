import re
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain


class MisReportInteractive(models.AbstractModel):
    _name = "mis.report.interactive"
    _description = "Interactive MIS Report Service"

    @api.model
    def get_options(self, previous_options=None):
        options = dict(previous_options or {})
        reports = self.env["mis.report"].search([], order="name, id")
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

        return {
            "report_id": report_id,
            "reports": [{"id": report.id, "name": report.name} for report in reports],
            "company_ids": company_ids,
            "journal_ids": journal_ids,
            "journals": [
                {
                    "id": journal.id,
                    "name": journal.display_name,
                    "company_id": journal.company_id.id,
                }
                for journal in journals
            ],
            "date_from": fields.Date.to_string(date_from),
            "date_to": fields.Date.to_string(date_to),
            "period_type": period_type,
            "comparison": comparison,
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
    def get_report_data(self, previous_options=None):
        options = self.get_options(previous_options)
        if not options["report_id"]:
            raise UserError(_("Select a report before generating it."))
        instance = self._get_or_create_instance(options)
        self._configure_instance(instance, options)
        report_data = instance.compute()
        self._add_row_metadata(
            report_data,
            options["report_id"],
            options["allow_account_details"],
        )
        if options["hide_zero"]:
            report_data["body"] = self._hide_zero_rows(report_data["body"])
        options["instance_id"] = instance.id
        return {"options": options, "report": report_data}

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
    def _hide_zero_rows(self, body):
        """Drop rows without amounts, but keep a heading row when one of the
        rows nested under it (deeper indentation) still has an amount."""
        keep = []
        for index, row in enumerate(body):
            if self._row_has_value(row):
                keep.append(row)
                continue
            level = self._row_level(row)
            for child in body[index + 1 :]:
                if self._row_level(child) <= level and (
                    not self._row_has_value(child) or not child["cells"]
                ):
                    # Same/higher level sibling: this heading's block ended.
                    break
                if self._row_level(child) <= level:
                    break
                if self._row_has_value(child):
                    keep.append(row)
                    break
        return keep

    def _row_coordinates(self, row):
        cell_id = next(
            (cell.get("cell_id") for cell in row["cells"] if cell.get("cell_id")),
            None,
        )
        if not cell_id:
            return None, False
        kpi_id, account_id, _period_id, _subkpi_id = cell_id.split("#")
        return int(kpi_id), bool(account_id)

    def _get_dates(self, options, period_type):
        reference_date = fields.Date.to_date(
            options.get("date_to") or fields.Date.context_today(self)
        )
        if period_type == "custom" and options.get("date_from"):
            date_from = fields.Date.to_date(options["date_from"])
            date_to = reference_date
        elif period_type == "month":
            date_from = reference_date.replace(day=1)
            date_to = date_from + relativedelta(months=1, days=-1)
        elif period_type == "quarter":
            quarter_month = ((reference_date.month - 1) // 3) * 3 + 1
            date_from = reference_date.replace(month=quarter_month, day=1)
            date_to = date_from + relativedelta(months=3, days=-1)
        elif period_type == "closing":
            date_from = reference_date
            date_to = reference_date
        else:
            fiscal_year = self.env.company.compute_fiscalyear_dates(reference_date)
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
        comparison_dates = self._get_comparison_dates(
            date_from, date_to, options["comparison"]
        )
        companies = self.env["res.company"].browse(options["company_ids"])
        analytic_domain = Domain([])
        if options["journal_ids"]:
            analytic_domain &= Domain("journal_id", "in", options["journal_ids"])
        self._clear_periods(instance)
        instance.sudo().write(
            {
                "name": _(
                    "Interactive: %s",
                    self.env["mis.report"].browse(options["report_id"]).name,
                ),
                "report_id": options["report_id"],
                "date_from": date_from,
                "date_to": date_to,
                "target_move": options["target_move"],
                "analytic_domain": repr(list(analytic_domain)),
                "landscape_pdf": options["landscape_pdf"],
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
        if comparison_dates:
            comparison_period = self._create_actual_period(
                instance,
                _("Comparación"),
                comparison_dates[0],
                comparison_dates[1],
                20,
            )
            self._create_variance_periods(instance, current_period, comparison_period)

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
                "sequence": 30,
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
                "sequence": 40,
                "source_cmpcol_to_id": current.id,
                "source_cmpcol_from_id": comparison.id,
            }
        )

    def _get_comparison_dates(self, date_from, date_to, comparison):
        if comparison == "previous_period":
            comparison_to = date_from - timedelta(days=1)
            comparison_from = comparison_to - (date_to - date_from)
            return comparison_from, comparison_to
        if comparison == "previous_year":
            return (
                date_from - relativedelta(years=1),
                date_to - relativedelta(years=1),
            )
        return None


class MisReportInstance(models.Model):
    _inherit = "mis.report.instance"

    interactive_owner_id = fields.Many2one(
        "res.users", copy=False, index=True, ondelete="cascade"
    )
    interactive_allow_account_details = fields.Boolean(default=True, copy=False)
