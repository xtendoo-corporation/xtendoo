# Copyright 2026 Xtendoo Software SLU
# License OPL-1 or later (https://www.odoo.com/documentation/19.0/legal/licenses.html#odoo-apps).

from datetime import datetime
from unittest import mock

from odoo import fields
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

PROVIDER_CLASS = (
    "odoo.addons.account_statement_import_online_gocardless"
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


def _http_response(status_code=200):
    return mock.Mock(status_code=status_code)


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
                "statement_creation_mode": "monthly",
                "gocardless_account_id": "SANDBOXFINANCE_SFIN0000",
                "gocardless_requisition_expiration": fields.Datetime.add(
                    cls.now, days=30
                ),
            }
        )

    def _patch_http(self, transactions=None, token=None):
        """Mock the HTTP layer; transactions is the 'transactions' payload."""

        def fake_request(endpoint, request_type="get", **kwargs):
            if endpoint.startswith("token/"):
                return _http_response(), dict(token or {})
            if transactions is None:
                return _http_response(), {}
            return _http_response(), {"transactions": transactions}

        return mock.patch(
            PROVIDER_CLASS + "._gocardless_request",
            side_effect=fake_request,
        )

    def _bodies(self):
        return " ".join(self.provider.message_ids.mapped("body"))

    def test_transactions_request_logs_period_and_counts(self):
        with self._patch_http(transactions=SAMPLE_TRANSACTIONS):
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
        with self._patch_http(transactions=None):
            data = self.provider._gocardless_request_transactions(
                datetime(2020, 10, 30), datetime(2020, 11, 11)
            )
        self.assertEqual(data, {})
        self.assertIn("respuesta vacía", self._bodies())

    def test_token_renewal_is_logged_once(self):
        token = {"access": "new-token", "access_expires": 3600}
        with self._patch_http(token=token):
            self.assertEqual(self.provider._gocardless_get_token(), "new-token")
            # Token still valid: no new request and no new note.
            self.assertEqual(self.provider._gocardless_get_token(), "new-token")
        self.assertEqual(self._bodies().count("token de acceso renovado"), 1)

    def test_failed_token_request_is_not_logged_as_renewed(self):
        with self._patch_http(token={}):
            token = self.provider._gocardless_get_token()
        self.assertFalse(token)
        self.assertNotIn("token de acceso renovado", self._bodies())

    def test_missing_account_is_logged(self):
        self.provider.gocardless_account_id = False
        with self._patch_http(transactions=SAMPLE_TRANSACTIONS):
            result = self.provider._gocardless_obtain_statement_data(
                datetime(2020, 10, 30), datetime(2020, 11, 11)
            )
        self.assertIsNone(result)
        self.assertIn("no se consulta el banco", self._bodies())

    def test_pull_logs_each_period_and_statement(self):
        with self._patch_http(transactions=SAMPLE_TRANSACTIONS):
            self.provider._pull(datetime(2020, 10, 30), datetime(2020, 11, 11))
        bodies = self._bodies()
        self.assertIn("del 01/10/2020 00:00 al 01/11/2020 00:00", bodies)
        self.assertIn("Periodo del 01/10/2020 00:00", bodies)
        self.assertIn("2 movimientos recibidos del banco", bodies)
        self.assertIn("Extracto actualizado", bodies)

    def test_period_without_new_lines_is_logged(self):
        statement = self.provider._create_or_update_statement(
            ([], {}), datetime(2020, 10, 1), datetime(2020, 11, 1)
        )
        self.assertFalse(statement)
        bodies = self._bodies()
        self.assertIn("0 movimientos recibidos del banco", bodies)
        self.assertIn("Sin movimientos nuevos que importar", bodies)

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
        self.assertNotIn("movimientos recibidos del banco", bodies)
