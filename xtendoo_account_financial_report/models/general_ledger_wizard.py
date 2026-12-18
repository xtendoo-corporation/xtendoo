from odoo import api, fields, models
from odoo.tools import date_utils


class GeneralLedgerReportWizard(models.TransientModel):
    _inherit = "general.ledger.report.wizard"

    # Lighter defaults. Grouping by partner repeats a header, the lines and a
    # footer for every partner of every account, and showing accounts at zero
    # adds a table per empty account: together they multiply the size of the
    # page several times. Both stay available as options in the wizard.
    grouped_by = fields.Selection(default="none")
    hide_account_at_0 = fields.Boolean(default=True)
    # The analytic column is empty in most ledgers and costs a cell per line.
    show_cost_center = fields.Boolean(default=False)

    @api.model
    def action_open_html_report(self):
        """Open the general ledger straight away, without asking first.

        The period is the current fiscal year up to today. Anything else can
        still be chosen through the wizard menu entry.
        """
        company = self.env.company
        today = fields.Date.context_today(self)
        date_from, _date_to = date_utils.get_fiscal_year(
            today,
            day=company.fiscalyear_last_day,
            month=int(company.fiscalyear_last_month),
        )
        wizard = self.create(
            {"company_id": company.id, "date_from": date_from, "date_to": today}
        )
        return wizard.button_export_html()
