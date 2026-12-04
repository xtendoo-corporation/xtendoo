# Copyright 2026 Xtendoo Software SLU
# License OPL-1 or later (https://www.odoo.com/documentation/19.0/legal/licenses.html#odoo-apps).

from odoo import models

DATE_FORMAT = "%d/%m/%Y %H:%M"


class OnlineBankStatementProvider(models.Model):
    _inherit = "online.bank.statement.provider"

    def _gocardless_log(self, message):
        """Post an internal note in the chatter, without notifying followers."""
        self.ensure_one()
        self.sudo().message_post(
            body=message,
            message_type="comment",
            subtype_xmlid="mail.mt_note",
        )

    def _gocardless_format_date(self, date):
        """Format a naive UTC datetime in the timezone of the provider."""
        return self._utc_to_provider_tz(date).strftime(DATE_FORMAT)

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

    def _gocardless_request_transactions(self, date_since, date_until):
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

    def _create_or_update_statement(
        self, data, statement_date_since, statement_date_until
    ):
        statement = super()._create_or_update_statement(
            data, statement_date_since, statement_date_until
        )
        if self.service != "gocardless":
            return statement
        lines = (data or ([], {}))[0] or []
        if statement:
            result = self.env._(
                "Extracto actualizado: %(statement)s.",
                statement=statement.display_name,
            )
        else:
            result = self.env._("Sin movimientos nuevos que importar.")
        self._gocardless_log(
            self.env._(
                "Periodo del %(since)s al %(until)s procesado: %(count)s "
                "movimientos recibidos del banco. %(result)s",
                since=self._gocardless_format_date(statement_date_since),
                until=self._gocardless_format_date(statement_date_until),
                count=len(lines),
                result=result,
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
