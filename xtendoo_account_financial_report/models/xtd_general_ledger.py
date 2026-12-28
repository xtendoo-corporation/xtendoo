from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain
from odoo.tools import SQL, date_utils, float_is_zero

PERIOD_TYPES = ("year", "quarter", "month", "custom")
COMPARISONS = ("none", "previous_period", "previous_year")
MAX_COMPARISONS = 3
LINES_PAGE_SIZE = 80


class XtdGeneralLedger(models.AbstractModel):
    """Service behind the interactive general ledger.

    Accounts come with their totals in two grouped queries; the journal items
    of an account are only read when the user unfolds it, page by page.
    """

    _name = "xtd.general.ledger"
    _description = "Interactive General Ledger Service"

    # ------------------------------------------------------------------
    # Options
    # ------------------------------------------------------------------
    @api.model
    def _check_access(self):
        if self.env.su:
            return
        if not self.env.user.has_group("account.group_account_readonly"):
            raise AccessError(_("You are not allowed to read the general ledger."))

    @api.model
    def _get_dates(self, period_type, shift, date_from=None, date_to=None):
        company = self.env.company
        today = fields.Date.context_today(self)
        if period_type == "custom":
            date_from = fields.Date.to_date(date_from) or today.replace(day=1)
            date_to = fields.Date.to_date(date_to) or today
            return date_from, max(date_from, date_to)
        if period_type == "month":
            start = today.replace(day=1) + relativedelta(months=shift)
            return start, start + relativedelta(months=1, days=-1)
        if period_type == "quarter":
            first = today.replace(month=3 * ((today.month - 1) // 3) + 1, day=1)
            start = first + relativedelta(months=3 * shift)
            return start, start + relativedelta(months=3, days=-1)
        year_start, year_end = date_utils.get_fiscal_year(
            today + relativedelta(years=shift),
            day=company.fiscalyear_last_day,
            month=int(company.fiscalyear_last_month),
        )
        return year_start, year_end

    @api.model
    def _existing_ids(self, model, ids):
        ids = [int(rec_id) for rec_id in ids or [] if isinstance(rec_id, int)]
        return self.env[model].browse(ids).exists().ids

    @api.model
    def _get_comparison_ranges(self, date_from, date_to, mode, count):
        """Earlier periods of the same length, calendar aware for whole months."""
        full_months = date_from.day == 1 and date_to == date_to + relativedelta(day=31)
        months = (
            (date_to.year - date_from.year) * 12 + date_to.month - date_from.month + 1
        )
        days = (date_to - date_from).days + 1
        ranges = []
        for step in range(1, count + 1):
            if mode == "previous_year":
                start = date_from - relativedelta(years=step)
                end = date_to - relativedelta(years=step)
                if full_months:
                    end = start + relativedelta(months=months, days=-1)
            elif full_months:
                start = date_from - relativedelta(months=months * step)
                end = start + relativedelta(months=months, days=-1)
            else:
                start = date_from - timedelta(days=days * step)
                end = start + timedelta(days=days - 1)
            ranges.append((start, end))
        return ranges

    @api.model
    def get_options(self, previous_options=None):
        self._check_access()
        options = dict(previous_options or {})
        period_type = options.get("period_type")
        if period_type not in PERIOD_TYPES:
            period_type = "year"
        shift = int(options.get("period_shift") or 0)
        date_from, date_to = self._get_dates(
            period_type, shift, options.get("date_from"), options.get("date_to")
        )
        company_ids = self.env.companies.ids
        journals = self.env["account.journal"].search(
            [("company_id", "in", company_ids)], order="company_id, code"
        )
        journal_ids = [
            journal_id
            for journal_id in options.get("journal_ids") or []
            if journal_id in journals.ids
        ]
        target_move = options.get("target_move")
        partner_ids = self._existing_ids("res.partner", options.get("partner_ids"))
        analytic_ids = self._existing_ids(
            "account.analytic.account", options.get("analytic_ids")
        )
        comparison = options.get("comparison")
        if comparison not in COMPARISONS:
            comparison = "none"
        try:
            count = int(options.get("comparison_periods") or 1)
        except (TypeError, ValueError):
            count = 1
        count = max(1, min(count, MAX_COMPARISONS))
        ranges = (
            self._get_comparison_ranges(date_from, date_to, comparison, count)
            if comparison != "none"
            else []
        )
        rounding = options.get("rounding")
        return {
            "rounding": rounding if rounding in ("thousands", "millions") else "none",
            "comparison": comparison,
            "comparison_periods": count,
            "comparison_ranges": [
                {
                    "date_from": fields.Date.to_string(start),
                    "date_to": fields.Date.to_string(end),
                }
                for start, end in ranges
            ],
            "period_type": period_type,
            "period_shift": 0 if period_type == "custom" else shift,
            "date_from": fields.Date.to_string(date_from),
            "date_to": fields.Date.to_string(date_to),
            "target_move": target_move if target_move in ("posted", "all") else "posted",
            "journal_ids": journal_ids,
            "partner_ids": partner_ids,
            "analytic_ids": analytic_ids,
            "hide_zero": bool(options.get("hide_zero", True)),
            "search": (options.get("search") or "").strip(),
            "company_ids": company_ids,
            "currency": self.env.company.currency_id.name,
            "currency_symbol": self.env.company.currency_id.symbol,
            "journals": [
                {
                    "id": journal.id,
                    "name": journal.display_name,
                    "company_name": journal.company_id.name,
                    "company_id": journal.company_id.id,
                }
                for journal in journals
            ],
        }

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------
    @api.model
    def _base_domain(self, options):
        states = ["posted"] if options["target_move"] == "posted" else ["posted", "draft"]
        domain = Domain("company_id", "in", self.env.companies.ids) & Domain(
            "parent_state", "in", states
        )
        if options.get("journal_ids"):
            domain &= Domain("journal_id", "in", options["journal_ids"])
        if options.get("partner_ids"):
            domain &= Domain("partner_id", "in", options["partner_ids"])
        if options.get("analytic_ids"):
            domain &= Domain("analytic_distribution", "in", options["analytic_ids"])
        return domain

    @api.model
    def _sum_by_account(self, domain):
        result = {}
        data = self.env["account.move.line"]._read_group(
            domain, ["account_id"], ["debit:sum", "credit:sum", "balance:sum"]
        )
        for account, debit, credit, balance in data:
            result[account.id] = (debit, credit, balance)
        return result

    @api.model
    def _initial_domain(self, options, date_from):
        """Balance sheet accounts carry everything before the period; income
        statement accounts only what happened since the fiscal year started."""
        base = self._base_domain(options)
        company = self.env.company
        fy_start = date_utils.get_fiscal_year(
            date_from,
            day=company.fiscalyear_last_day,
            month=int(company.fiscalyear_last_month),
        )[0]
        balance_sheet = (
            base
            & Domain("date", "<", date_from)
            & Domain("account_id.include_initial_balance", "=", True)
        )
        profit_loss = (
            base
            & Domain("date", ">=", fy_start)
            & Domain("date", "<", date_from)
            & Domain("account_id.include_initial_balance", "=", False)
        )
        return balance_sheet | profit_loss

    @api.model
    def _account_code(self, account):
        if account.code:
            return account.code
        company = account.company_ids & self.env.companies
        return account.with_company(company[:1]).code or "" if company else ""

    @api.model
    def _figures(self, options, date_from, date_to):
        """{account id: (initial balance, debit, credit)} for a period."""
        period = self._sum_by_account(
            self._base_domain(options)
            & Domain("date", ">=", date_from)
            & Domain("date", "<=", date_to)
        )
        initial = self._sum_by_account(
            self._initial_domain(options, fields.Date.to_date(date_from))
        )
        return {
            account_id: (
                initial.get(account_id, (0.0, 0.0, 0.0))[2],
                period.get(account_id, (0.0, 0.0, 0.0))[0],
                period.get(account_id, (0.0, 0.0, 0.0))[1],
            )
            for account_id in set(period) | set(initial)
        }

    @api.model
    def get_accounts(self, options):
        """Accounts with initial balance, period movements and ending balance,
        plus the ending balance of every comparison period."""
        self._check_access()
        options = self.get_options(options)
        current = self._figures(options, options["date_from"], options["date_to"])
        compared = [
            self._figures(options, period["date_from"], period["date_to"])
            for period in options["comparison_ranges"]
        ]
        accounts = self.env["account.account"].browse(
            set(current).union(*[set(figures) for figures in compared])
        )
        rounding = self.env.company.currency_id.rounding

        def is_zero(value):
            return float_is_zero(value, precision_rounding=rounding)

        def ending(figures, account_id):
            init, debit, credit = figures.get(account_id, (0.0, 0.0, 0.0))
            return init + debit - credit

        needle = options["search"].lower()
        rows = []
        for account in accounts:
            code = self._account_code(account)
            if needle and needle not in f"{code} {account.name}".lower():
                continue
            init_balance, debit, credit = current.get(account.id, (0.0, 0.0, 0.0))
            final = init_balance + debit - credit
            comparisons = [ending(figures, account.id) for figures in compared]
            no_move = is_zero(debit) and is_zero(credit)
            if (
                options["hide_zero"]
                and no_move
                and is_zero(final)
                and all(is_zero(value) for value in comparisons)
            ):
                continue
            rows.append(
                {
                    "id": account.id,
                    "code": code,
                    "name": account.name,
                    "initial": init_balance,
                    "debit": debit,
                    "credit": credit,
                    "balance": final,
                    "comparisons": comparisons,
                    "has_lines": not no_move,
                }
            )
        rows.sort(key=lambda row: row["code"])
        totals = {
            key: sum(row[key] for row in rows)
            for key in ("initial", "debit", "credit", "balance")
        }
        totals["comparisons"] = [
            sum(row["comparisons"][index] for row in rows)
            for index in range(len(compared))
        ]
        return {
            "options": options,
            "accounts": rows,
            "totals": totals,
            "unposted_count": self._count_unposted_moves(options),
        }

    @api.model
    def _unposted_domain(self, options):
        """Draft entries up to the end of the period: they are not in the ledger."""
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
        if options["target_move"] != "posted":
            return 0
        return self.env["account.move"].search_count(self._unposted_domain(options))

    @api.model
    def action_open_unposted(self, options):
        self._check_access()
        options = self.get_options(options)
        return {
            "type": "ir.actions.act_window",
            "name": _("Unposted journal entries"),
            "res_model": "account.move",
            "views": [[False, "list"], [False, "form"]],
            "domain": self._unposted_domain(options),
        }

    @api.model
    def _sum_first_lines(self, domain, count):
        """Balance of the first `count` lines, summed by the database."""
        line_model = self.env["account.move.line"]
        query = line_model._search(domain, order="date, id", limit=count)
        self.env.cr.execute(
            SQL(
                "SELECT COALESCE(SUM(sub.balance), 0) FROM (%s) AS sub",
                query.select(SQL.identifier(line_model._table, "balance")),
            )
        )
        return self.env.cr.fetchone()[0]

    @api.model
    def get_lines(self, options, account_id, offset=0, limit=LINES_PAGE_SIZE):
        """One page of journal items of an account, with the running balance."""
        self._check_access()
        options = self.get_options(options)
        limit = max(1, min(int(limit), 500))
        offset = max(0, int(offset))
        account = self.env["account.account"].browse(int(account_id)).exists()
        if not account:
            return {"lines": [], "has_more": False, "offset": offset}
        line_model = self.env["account.move.line"]
        date_from = fields.Date.to_date(options["date_from"])
        domain = (
            self._base_domain(options)
            & Domain("account_id", "=", account.id)
            & Domain("date", ">=", options["date_from"])
            & Domain("date", "<=", options["date_to"])
        )
        initial = self._sum_by_account(
            self._initial_domain(options, date_from) & Domain("account_id", "=", account.id)
        ).get(account.id, (0.0, 0.0, 0.0))[2]
        running = initial
        if offset:
            running += self._sum_first_lines(domain, offset)
        lines = line_model.search(domain, order="date, id", offset=offset, limit=limit + 1)
        has_more = len(lines) > limit
        result = []
        for line in lines[:limit]:
            running += line.balance
            result.append(
                {
                    "id": line.id,
                    "move_id": line.move_id.id,
                    "date": fields.Date.to_string(line.date),
                    "move_name": line.move_name or line.move_id.name or "",
                    "journal": line.journal_id.code or "",
                    "partner": line.partner_id.name or "",
                    "label": line.name or "",
                    "ref": line.ref or "",
                    "matching": line.matching_number or "",
                    "debit": line.debit,
                    "credit": line.credit,
                    "balance": running,
                }
            )
        return {
            "lines": result,
            "has_more": has_more,
            "offset": offset + len(result),
            "initial": initial,
        }

    @api.model
    def action_open_move_lines(self, options, account_id):
        """Journal items of an account for the period and filters on screen."""
        self._check_access()
        options = self.get_options(options)
        account = self.env["account.account"].browse(int(account_id)).exists()
        # The period plus what the initial balance is made of, so an account
        # that only carries a balance forward does not open an empty list.
        date_from = fields.Date.to_date(options["date_from"])
        in_period = Domain("date", ">=", options["date_from"]) & Domain(
            "date", "<=", options["date_to"]
        )
        domain = (
            self._base_domain(options)
            & Domain("account_id", "=", account.id)
            & (in_period | self._initial_domain(options, date_from))
        )
        domain = list(domain)
        return {
            "type": "ir.actions.act_window",
            "name": _("Journal Items: %s", account.display_name),
            "res_model": "account.move.line",
            "views": [[False, "list"], [False, "form"]],
            "domain": domain,
        }

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------
    @api.model
    def action_export(self, options, report_type):
        """Reuse the OCA PDF / XLSX output with the filters chosen on screen."""
        self._check_access()
        options = self.get_options(options)
        wizard = self.env["general.ledger.report.wizard"].create(
            {
                "company_id": self.env.company.id,
                "date_from": options["date_from"],
                "date_to": options["date_to"],
                "target_move": options["target_move"],
                "account_journal_ids": [(6, 0, options["journal_ids"])],
                "hide_account_at_0": options["hide_zero"],
                "partner_ids": [(6, 0, options["partner_ids"])],
                "cost_center_ids": [(6, 0, options["analytic_ids"])],
            }
        )
        if options["search"]:
            accounts = self.get_accounts(options)["accounts"]
            if not accounts:
                raise UserError(_("No account matches the search."))
            wizard.account_ids = [(6, 0, [row["id"] for row in accounts])]
        if report_type == "xlsx":
            return wizard.button_export_xlsx()
        return wizard.button_export_pdf()
