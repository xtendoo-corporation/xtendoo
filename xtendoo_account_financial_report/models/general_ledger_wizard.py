from odoo import fields, models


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
