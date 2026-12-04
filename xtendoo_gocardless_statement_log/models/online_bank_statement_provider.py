# Copyright 2026 Xtendoo Software SLU
# License OPL-1 or later (https://www.odoo.com/documentation/19.0/legal/licenses.html#odoo-apps).

import json
import re
from datetime import timedelta

import requests
from werkzeug.urls import url_join

from odoo import fields, models
from odoo.exceptions import UserError

from odoo.addons.account_statement_import_online_gocardless.models.online_bank_statement_provider import (  # noqa: E501
    GOCARDLESS_API,
    REQUESTS_TIMEOUT,
)

DATE_FORMAT = "%d/%m/%Y %H:%M"
RETRY_SECONDS_PATTERN = re.compile(r"try again in (\d+) seconds")
MAX_BODY_CHARS = 300
SUCCESS_STATUS_CODES = (200, 201)
RATE_LIMIT_STATUS_CODE = 429


class OnlineBankStatementProvider(models.Model):
    _inherit = "online.bank.statement.provider"

    def _gocardless_log(self, message):
        """Log an internal note in the chatter in an independent transaction.

        A UserError raised later in the same request (for instance the GoCardless
        rate limit during a manual pull) rolls back the whole transaction. Writing
        the note through its own cursor keeps the trace of what the connector did.
        _message_log only inserts the message (no followers, no notifications), so
        it does not conflict with the locks held by the main transaction.
        """
        self.ensure_one()
        with self.env.registry.cursor() as log_cr:
            provider = self.with_env(self.env(cr=log_cr, su=True))
            provider._message_log(body=message)

    def _gocardless_format_date(self, date):
        """Format a naive UTC datetime in the timezone of the provider."""
        return self._utc_to_provider_tz(date).strftime(DATE_FORMAT)

    @staticmethod
    def _gocardless_endpoint_label(endpoint):
        """Human readable name of a GoCardless endpoint, without ids or secrets."""
        if endpoint == "requisitions":
            return "creación de autorización bancaria"
        if endpoint.startswith("requisitions/"):
            return "consulta de autorización bancaria"
        if endpoint.startswith("token/"):
            return "token de acceso"
        if endpoint == "institutions":
            return "listado de bancos"
        if endpoint.startswith("agreements/"):
            return "acuerdo de acceso"
        if endpoint.endswith("/transactions"):
            return "movimientos bancarios"
        if endpoint.startswith("accounts/"):
            return "datos de la cuenta"
        return endpoint

    @staticmethod
    def _gocardless_response_detail(response):
        """Error text returned by GoCardless, or the start of the raw body."""
        try:
            body = json.loads(response.text)
        except ValueError:
            body = None
        if isinstance(body, dict):
            detail = body.get("detail") or body.get("summary")
            if detail:
                return str(detail)
        return (response.text or "").strip()[:MAX_BODY_CHARS] or "sin detalle"

    def _gocardless_next_attempt_message(self, detail):
        """Return when the rate limit expires, if GoCardless states it."""
        match = RETRY_SECONDS_PATTERN.search(detail)
        if not match:
            return ""
        next_attempt = fields.Datetime.now() + timedelta(seconds=int(match.group(1)))
        return self.env._(
            " Próximo intento posible: %(next_attempt)s.",
            next_attempt=self._gocardless_format_date(next_attempt),
        )

    def _gocardless_log_response(self, endpoint, response, detail):
        """Log every answer of GoCardless, including the error text when it fails."""
        label = self._gocardless_endpoint_label(endpoint)
        status_code = response.status_code
        if status_code in SUCCESS_STATUS_CODES:
            message = self.env._(
                "GoCardless respondió HTTP %(status)s a la consulta de %(label)s.",
                status=status_code,
                label=label,
            )
        elif status_code == RATE_LIMIT_STATUS_CODE:
            message = self.env._(
                "GoCardless rechazó la consulta de %(label)s por límite de "
                "peticiones (HTTP %(status)s). Detalle: %(detail)s.%(next_attempt)s",
                label=label,
                status=status_code,
                detail=detail,
                next_attempt=self._gocardless_next_attempt_message(detail),
            )
        else:
            message = self.env._(
                "GoCardless respondió HTTP %(status)s a la consulta de %(label)s. "
                "Detalle: %(detail)s.",
                status=status_code,
                label=label,
                detail=detail,
            )
        self._gocardless_log(message)

    def _gocardless_request(
        self, endpoint, request_type="get", params=None, data=None, basic_auth=False
    ):
        """Call GoCardless and log the outcome of every call in the chatter.

        Same behaviour as the base method (it still raises UserError on rate limit),
        but the answer is logged before the error is raised, so manual pulls are
        traced too. Request data and credentials are never logged.
        """
        content = {}
        url = url_join(GOCARDLESS_API, endpoint) + "/"
        label = self._gocardless_endpoint_label(endpoint)
        try:
            response = getattr(requests, request_type)(
                url,
                data=data,
                params=params,
                headers=self._gocardless_get_headers(basic=basic_auth),
                timeout=REQUESTS_TIMEOUT,
            )
        except requests.RequestException as error:
            self._gocardless_log(
                self.env._(
                    "No se pudo conectar con GoCardless para la consulta de "
                    "%(label)s: %(error)s.",
                    label=label,
                    error=type(error).__name__,
                )
            )
            raise
        detail = self._gocardless_response_detail(response)
        self._gocardless_log_response(endpoint, response, detail)
        if response.status_code == RATE_LIMIT_STATUS_CODE:
            raise UserError(detail)
        if response.status_code in SUCCESS_STATUS_CODES:
            content = json.loads(response.text)
        return response, content

    def _gocardless_get_token(self):
        previous_token = self.gocardless_token
        token = super()._gocardless_get_token()
        if token and token != previous_token:
            self._gocardless_log(
                self.env._(
                    "Autenticación con GoCardless: token de acceso renovado, "
                    "válido hasta el %(expiration)s.",
                    expiration=self._gocardless_format_date(
                        self.gocardless_token_expiration
                    ),
                )
            )
        return token

    def _gocardless_obtain_statement_data(self, date_since, date_until):
        if not self.gocardless_account_id:
            self._gocardless_log(
                self.env._(
                    "No hay ninguna cuenta de GoCardless vinculada: "
                    "no se consulta el banco."
                )
            )
        return super()._gocardless_obtain_statement_data(date_since, date_until)

    def _pull(self, date_since, date_until):
        """Pull with a per-run cache of the GoCardless transactions.

        The base module asks for transactions once per statement period, that is
        once per day in daily mode, while GoCardless allows only a few calls per
        day and account. The whole pending range is requested once per run and
        every period reuses that answer; the base module still splits the lines
        into one statement per period and skips the already imported ones.
        """
        return super(
            OnlineBankStatementProvider,
            self.with_context(
                gocardless_pull_until=date_until,
                gocardless_transactions_cache={},
            ),
        )._pull(date_since, date_until)

    def _gocardless_request_transactions(self, date_since, date_until):
        cache = self.env.context.get("gocardless_transactions_cache")
        if cache is None:
            return self._gocardless_fetch_transactions(date_since, date_until)
        if self.id not in cache:
            pull_until = self.env.context.get("gocardless_pull_until") or date_until
            cache[self.id] = self._gocardless_fetch_transactions(
                date_since, max(date_until, pull_until)
            )
        return cache[self.id]

    def _gocardless_fetch_transactions(self, date_since, date_until):
        """Single call to GoCardless for the given range, traced in the chatter."""
        self._gocardless_log(
            self.env._(
                "Consultando a GoCardless los movimientos del periodo del "
                "%(since)s al %(until)s.",
                since=self._gocardless_format_date(date_since),
                until=self._gocardless_format_date(date_until),
            )
        )
        data = super()._gocardless_request_transactions(date_since, date_until)
        self._gocardless_log_transactions_summary(data)
        return data

    def _gocardless_log_transactions_summary(self, data):
        transactions = (data or {}).get("transactions")
        if not transactions:
            self._gocardless_log(
                self.env._(
                    "GoCardless no devolvió movimientos para este periodo "
                    "(respuesta vacía)."
                )
            )
            return
        self._gocardless_log(
            self.env._(
                "GoCardless devuelve %(booked)s movimientos contabilizados y "
                "%(pending)s pendientes. Solo se importan los contabilizados.",
                booked=len(transactions.get("booked", [])),
                pending=len(transactions.get("pending", [])),
            )
        )

    def _get_statement_filtered_lines(
        self,
        unfiltered_lines,
        statement_values,
        statement_date_since,
        statement_date_until,
    ):
        filtered_lines = super()._get_statement_filtered_lines(
            unfiltered_lines,
            statement_values,
            statement_date_since,
            statement_date_until,
        )
        if self.service != "gocardless":
            return filtered_lines
        period = {
            "since": self._gocardless_format_date(statement_date_since),
            "until": self._gocardless_format_date(statement_date_until),
        }
        if filtered_lines:
            message = self.env._(
                "Periodo del %(since)s al %(until)s: %(count)s movimientos nuevos "
                "para importar.",
                count=len(filtered_lines),
                **period,
            )
        else:
            message = self.env._(
                "Periodo del %(since)s al %(until)s: sin movimientos nuevos que "
                "importar.",
                **period,
            )
        self._gocardless_log(message)
        return filtered_lines

    def _create_or_update_statement(
        self, data, statement_date_since, statement_date_until
    ):
        statement = super()._create_or_update_statement(
            data, statement_date_since, statement_date_until
        )
        if self.service == "gocardless" and statement:
            self._gocardless_log(
                self.env._(
                    "Extracto actualizado: %(statement)s.",
                    statement=statement.display_name,
                )
            )
        return statement

    def _schedule_next_run(self, failed_since=None):
        super()._schedule_next_run(failed_since=failed_since)
        if self.service != "gocardless":
            return
        self._gocardless_log(
            self.env._(
                "Próxima consulta automática: %(next_run)s. Cubrirá los "
                "movimientos desde el %(since)s.",
                next_run=self._gocardless_format_date(self.next_run),
                since=self._gocardless_format_date(self.last_successful_run),
            )
        )
