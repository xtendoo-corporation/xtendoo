from odoo import Command, fields


def prepare_company(env):
    """Make a fresh database (no layout, no entries) usable by the report tests."""
    company = env.company
    if not company.external_report_layout_id:
        company.external_report_layout_id = env.ref("web.external_layout_standard")


def grant_accounting(env, user):
    """Accounting rights as an accountant has them (the demo admin has none)."""
    user.group_ids = [Command.link(env.ref("account.group_account_user").id)]


def create_posted_move(env, date, amount=10.0):
    """A posted entry between two new accounts, so reports always have data."""
    account_model = env["account.account"]
    expense = account_model.search([("code", "=", "998802")], limit=1) or account_model.create(
        {"code": "998802", "name": "XTD Test expense", "account_type": "expense"}
    )
    bank = account_model.search([("code", "=", "998801")], limit=1) or account_model.create(
        {"code": "998801", "name": "XTD Test asset", "account_type": "asset_current"}
    )
    journal = env["account.journal"].search(
        [("company_id", "=", env.company.id), ("type", "=", "general")], limit=1
    )
    move = env["account.move"].create(
        {
            "date": fields.Date.to_date(date),
            "journal_id": journal.id,
            "line_ids": [
                Command.create({"account_id": expense.id, "debit": amount}),
                Command.create({"account_id": bank.id, "credit": amount}),
            ],
        }
    )
    move.action_post()
    return move
