# Copyright 2026 Xtendoo Software SLU
# License OPL-1 or later (https://www.odoo.com/documentation/19.0/legal/licenses.html#odoo-apps).

from datetime import datetime
from unittest import mock

import requests
from lxml import etree

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

PROVIDER_CLASS = (
    "odoo.addons.xtendoo_gocardless_statement_log"
    ".models.online_bank_statement_provider.OnlineBankStatementProvider"
)

SAMPLE_TRANSACTIONS = {
    "booked": [
        {
            "transactionId": "2020103000624289-1",
            "debtorName": "MON MOTHMA",
            "debtorAccount": {"iban": "GL53SAFI055151515"},
            "transactionAmount": {"currency": "EUR", "amount": "45.00"},
            "bookingDate": "2020-10-30",
            "valueDate": "2020-10-30",
            "remittanceInformationUnstructured": "Donation",
        },
        {
            "transactionId": "2020111101899195-1",
            "transactionAmount": {"currency": "EUR", "amount": "-15.00"},
            "bankTransactionCode": "PMNT",
            "bookingDate": "2020-11-11",
            "valueDate": "2020-11-11",
            "remittanceInformationUnstructured": "Coffee",
        },
    ],
    "pending": [
        {
            "transactionAmount": {"currency": "EUR", "amount": "-10.00"},
            "valueDate": "2020-11-03",
            "remittanceInformationUnstructured": "Pending burgers",
        }
    ],
}

RATE_LIMIT_TEXT = (
    '{"summary": "Rate limit exceeded", "detail": "The rate limit for this '
    'resource is 4/day. Please try again in 81584 seconds"}'
)


def _http_response(status_code=200, text="{}"):
    return mock.Mock(status_code=status_code, text=text)


@tagged("post_install", "-at_install")
class TestOnlineBankStatementProviderGocardlessLog(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.now = fields.Datetime.now()
        cls.currency_eur = cls.env.ref("base.EUR")
        cls.currency_eur.write({"active": True})
        bank_account = cls.env["res.partner.bank"].create(
            {
                "acc_number": "NL77ABNA0574908765",
                "partner_id": cls.env.ref("base.main_partner").id,
                "company_id": cls.env.ref("base.main_company").id,
                "bank_id": cls.env.ref("base.res_bank_1").id,
            }
        )
        cls.journal = cls.env["account.journal"].create(
            {
                "name": "GoCardless Log Test",
                "type": "bank",
                "code": "GCL",
                "currency_id": cls.currency_eur.id,
                "bank_statements_source": "online",
                "online_bank_statement_provider": "gocardless",
                "bank_account_id": bank_account.id,
            }
        )
        cls.provider = cls.journal.online_bank_statement_provider_id
        cls.provider.write(
            {
                # Explicit timezone: the default depends on the database/user.
                "tz": "UTC",
                "statement_creation_mode": "monthly",
                "gocardless_account_id": "SANDBOXFINANCE_SFIN0000",
                "gocardless_requisition_expiration": fields.Datetime.add(
                    cls.now, days=30
                ),
            }
        )

    def setUp(self):
        super().setUp()
        # The chatter notes are written through registry.cursor(); in test mode
        # that cursor reuses the test transaction instead of committing for real.
        self.registry_enter_test_mode()
        self._set_valid_token()

    def _set_valid_token(self):
        self.provider.write(
            {
                "gocardless_token": "valid-token",
                "gocardless_token_expiration": fields.Datetime.add(self.now, days=1),
            }
        )

    def _clear_token(self):
        self.provider.write(
            {"gocardless_token": False, "gocardless_token_expiration": False}
        )

    def _bodies(self):
        messages = (
            self.env["mail.message"]
            .sudo()
            .search(
                [
                    ("model", "=", self.provider._name),
                    ("res_id", "=", self.provider.id),
                ]
            )
        )
        return " ".join(messages.mapped("body"))

    def _raised_by(self, exception_class, method, *args):
        """Return the exception raised by method.

        Odoo's assertRaises rolls back the work done inside the block, which would
        also roll back the chatter notes this module posts before raising.
        """
        try:
            method(*args)
        except exception_class as error:
            return error
        self.fail(f"{exception_class.__name__} was not raised")

    def _patch_provider_http(self, transactions=None, token=None):
        """Mock the provider-level HTTP method with fake GoCardless answers."""

        def fake_request(endpoint, request_type="get", **kwargs):
            if endpoint.startswith("token/"):
                return _http_response(), dict(token or {})
            if transactions is None:
                return _http_response(), {}
            return _http_response(), {"transactions": transactions}

        return mock.patch(
            PROVIDER_CLASS + "._gocardless_request", side_effect=fake_request
        )

    def _patch_http(self, status_code, text, method="get", side_effect=None):
        """Mock the real HTTP call made by the module."""
        return mock.patch(
            f"requests.{method}",
            return_value=_http_response(status_code, text),
            side_effect=side_effect,
        )

    def test_transactions_request_logs_period_and_counts(self):
        with self._patch_provider_http(transactions=SAMPLE_TRANSACTIONS):
            self.provider._gocardless_request_transactions(
                datetime(2020, 10, 30), datetime(2020, 11, 11)
            )
        bodies = self._bodies()
        self.assertIn(
            "Consultando a GoCardless los movimientos del periodo del "
            "30/10/2020 00:00 al 11/11/2020 00:00",
            bodies,
        )
        self.assertIn(
            "GoCardless devuelve 2 movimientos contabilizados y 1 pendientes",
            bodies,
        )

    def test_empty_transactions_response_is_logged(self):
        with self._patch_provider_http(transactions=None):
            data = self.provider._gocardless_request_transactions(
                datetime(2020, 10, 30), datetime(2020, 11, 11)
            )
        self.assertEqual(data, {})
        self.assertIn("respuesta vacía", self._bodies())

    def test_token_renewal_is_logged_once(self):
        self._clear_token()
        token = {"access": "new-token", "access_expires": 3600}
        with self._patch_provider_http(token=token):
            self.assertEqual(self.provider._gocardless_get_token(), "new-token")
            # Token still valid: no new request and no new note.
            self.assertEqual(self.provider._gocardless_get_token(), "new-token")
        self.assertEqual(self._bodies().count("token de acceso renovado"), 1)

    def test_failed_token_request_is_not_logged_as_renewed(self):
        self._clear_token()
        with self._patch_provider_http(token={}):
            token = self.provider._gocardless_get_token()
        self.assertFalse(token)
        self.assertNotIn("token de acceso renovado", self._bodies())

    def test_missing_account_is_logged(self):
        self.provider.gocardless_account_id = False
        with self._patch_provider_http(transactions=SAMPLE_TRANSACTIONS):
            result = self.provider._gocardless_obtain_statement_data(
                datetime(2020, 10, 30), datetime(2020, 11, 11)
            )
        self.assertIsNone(result)
        self.assertIn("no se consulta el banco", self._bodies())

    def _transaction_calls(self, request_mock):
        return [
            call
            for call in request_mock.call_args_list
            if call.args[0].endswith("/transactions")
        ]

    def test_pull_logs_each_period_and_statement(self):
        with self._patch_provider_http(
            transactions=SAMPLE_TRANSACTIONS
        ) as request_mock:
            self.provider._pull(datetime(2020, 10, 30), datetime(2020, 11, 11))
        # Monthly mode: two periods (October and November), one bank call.
        self.assertEqual(len(self._transaction_calls(request_mock)), 1)
        bodies = self._bodies()
        self.assertEqual(bodies.count("Consultando a GoCardless"), 1)
        self.assertIn("del 01/10/2020 00:00 al 11/11/2020 00:00", bodies)
        self.assertIn(
            "Periodo del 01/10/2020 00:00 al 01/11/2020 00:00: 1 movimientos "
            "nuevos para importar",
            bodies,
        )
        self.assertIn(
            "Periodo del 01/11/2020 00:00 al 01/12/2020 00:00: 1 movimientos "
            "nuevos para importar",
            bodies,
        )
        self.assertIn("Extracto actualizado", bodies)

    def test_daily_mode_requests_bank_once_per_run(self):
        self.provider.statement_creation_mode = "daily"
        with self._patch_provider_http(
            transactions=SAMPLE_TRANSACTIONS
        ) as request_mock:
            self.provider._pull(datetime(2020, 10, 30), datetime(2020, 11, 12))
        # 13 daily periods would be 13 calls in the base module.
        self.assertEqual(len(self._transaction_calls(request_mock)), 1)
        statements = self.env["account.bank.statement"].search(
            [("journal_id", "=", self.journal.id)]
        )
        self.assertEqual(len(statements), 2)
        self.assertEqual(sorted(statements.line_ids.mapped("amount")), [-15.0, 45.0])
        bodies = self._bodies()
        self.assertIn(
            "Periodo del 30/10/2020 00:00 al 31/10/2020 00:00: 1 movimientos "
            "nuevos para importar",
            bodies,
        )
        self.assertIn(
            "Periodo del 31/10/2020 00:00 al 01/11/2020 00:00: sin movimientos "
            "nuevos que importar",
            bodies,
        )

    def test_second_pull_does_not_reimport(self):
        self.provider.statement_creation_mode = "daily"
        with self._patch_provider_http(transactions=SAMPLE_TRANSACTIONS):
            self.provider._pull(datetime(2020, 10, 30), datetime(2020, 10, 31))
            self.provider._pull(datetime(2020, 10, 30), datetime(2020, 10, 31))
        statements = self.env["account.bank.statement"].search(
            [("journal_id", "=", self.journal.id)]
        )
        self.assertEqual(len(statements.line_ids), 1)
        self.assertEqual(
            self._bodies().count(
                "Periodo del 30/10/2020 00:00 al 31/10/2020 00:00: sin movimientos"
            ),
            1,
        )

    def test_direct_requests_outside_a_pull_are_not_cached(self):
        with self._patch_provider_http(
            transactions=SAMPLE_TRANSACTIONS
        ) as request_mock:
            for _attempt in range(2):
                self.provider._gocardless_request_transactions(
                    datetime(2020, 10, 30), datetime(2020, 11, 11)
                )
        self.assertEqual(len(self._transaction_calls(request_mock)), 2)

    def test_period_without_new_lines_is_logged(self):
        statement = self.provider._create_or_update_statement(
            ([], {}), datetime(2020, 10, 1), datetime(2020, 11, 1)
        )
        self.assertFalse(statement)
        bodies = self._bodies()
        self.assertIn(
            "Periodo del 01/10/2020 00:00 al 01/11/2020 00:00: sin movimientos "
            "nuevos que importar",
            bodies,
        )
        self.assertNotIn("Extracto actualizado", bodies)

    def test_scheduled_run_logs_next_pull(self):
        self.provider._schedule_next_run()
        self.assertIn("Próxima consulta automática", self._bodies())

    def test_other_services_are_not_logged(self):
        self.provider.write({"service": "dummy"})
        self.provider._schedule_next_run()
        statement = self.provider._create_or_update_statement(
            ([], {}), datetime(2020, 10, 1), datetime(2020, 11, 1)
        )
        self.assertFalse(statement)
        bodies = self._bodies()
        self.assertNotIn("Próxima consulta automática", bodies)
        self.assertNotIn("Periodo del", bodies)

    def test_success_response_is_logged(self):
        with self._patch_http(200, '{"accounts": []}'):
            response, content = self.provider._gocardless_request("accounts/ACC1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(content, {"accounts": []})
        self.assertIn(
            "GoCardless respondió HTTP 200 a la consulta de datos de la cuenta",
            self._bodies(),
        )

    def test_rate_limit_response_is_logged_and_raised(self):
        with self._patch_http(429, RATE_LIMIT_TEXT):
            error = self._raised_by(
                UserError,
                self.provider._gocardless_request,
                "accounts/ACC1/transactions",
            )
        self.assertIn("4/day", str(error))
        bodies = self._bodies()
        self.assertIn("límite de peticiones (HTTP 429)", bodies)
        self.assertIn("Detalle: The rate limit for this resource", bodies)
        self.assertIn("Próximo intento posible", bodies)

    def test_rate_limit_without_retry_time_is_logged(self):
        with self._patch_http(429, '{"detail": "Too many requests"}'):
            self._raised_by(
                UserError,
                self.provider._gocardless_request,
                "institutions",
            )
        bodies = self._bodies()
        self.assertIn("límite de peticiones (HTTP 429). Detalle: Too many", bodies)
        self.assertNotIn("Próximo intento posible", bodies)

    def test_error_response_with_plain_body_is_logged(self):
        with self._patch_http(400, "not json"):
            response, content = self.provider._gocardless_request("institutions")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(content, {})
        self.assertIn(
            "GoCardless respondió HTTP 400 a la consulta de listado de bancos. "
            "Detalle: not json.",
            self._bodies(),
        )

    def test_long_error_body_is_truncated_in_chatter(self):
        with self._patch_http(500, "x" * 1000):
            self.provider._gocardless_request("institutions")
        bodies = self._bodies()
        self.assertIn("HTTP 500", bodies)
        self.assertNotIn("x" * 301, bodies)

    def test_connection_error_is_logged_and_raised(self):
        error = requests.ConnectionError("network down")
        with self._patch_http(0, "", side_effect=error):
            raised = self._raised_by(
                requests.ConnectionError,
                self.provider._gocardless_request,
                "institutions",
            )
        self.assertIs(raised, error)
        self.assertIn(
            "No se pudo conectar con GoCardless para la consulta de listado "
            "de bancos: ConnectionError.",
            self._bodies(),
        )

    def test_rate_limit_during_manual_pull_is_logged(self):
        with self._patch_http(429, '{"detail": "The rate limit is 4/day."}'):
            self._raised_by(
                UserError,
                self.provider._pull,
                datetime(2020, 10, 30),
                datetime(2020, 11, 11),
            )
        self.assertIn("límite de peticiones (HTTP 429)", self._bodies())

    def test_token_request_is_logged_without_credentials(self):
        self._clear_token()
        self.provider.write({"username": "SECRET-ID-123", "password": "SECRET-KEY"})
        token_body = '{"access": "new-token", "access_expires": 3600}'
        with self._patch_http(200, token_body, method="post"):
            token = self.provider._gocardless_get_token()
        self.assertEqual(token, "new-token")
        bodies = self._bodies()
        self.assertIn(
            "GoCardless respondió HTTP 200 a la consulta de token de acceso",
            bodies,
        )
        self.assertNotIn("SECRET-ID-123", bodies)
        self.assertNotIn("SECRET-KEY", bodies)

    def test_dates_are_shown_in_provider_timezone(self):
        self.provider.tz = "Europe/Madrid"
        with self._patch_provider_http(transactions=SAMPLE_TRANSACTIONS):
            self.provider._gocardless_request_transactions(
                datetime(2026, 11, 19, 23, 0), datetime(2026, 12, 5, 8, 55)
            )
        self.assertIn(
            "Consultando a GoCardless los movimientos del periodo del "
            "20/11/2026 00:00 al 05/12/2026 09:55",
            self._bodies(),
        )

    def test_form_shows_last_successful_run_read_only(self):
        arch = self.env["online.bank.statement.provider"].get_view(view_type="form")[
            "arch"
        ]
        field = etree.fromstring(arch).xpath("//field[@name='last_successful_run']")
        self.assertEqual(len(field), 1)
        self.assertEqual(field[0].get("readonly"), "1")
