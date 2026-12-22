from odoo.tests import tagged
from odoo.tests.common import new_test_user

from odoo.addons.xtd_ai.tests.common import AI_GROUPS
from odoo.addons.xtd_ai.tests.common_records import XtdAiRecordsCase


@tagged("post_install", "-at_install")
class TestRecordsHrLeave(XtdAiRecordsCase):
    """Write whitelist: the user's own time off request, always a card."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.worker = new_test_user(env, "xtd_lv_worker", groups=AI_GROUPS)
        cls.stranger = new_test_user(env, "xtd_lv_stranger", groups=AI_GROUPS)
        cls.boss = new_test_user(env, "xtd_lv_boss", groups=AI_GROUPS)
        cls.employee = env["hr.employee"].create(
            {
                "name": "Trabajadora",
                "user_id": cls.worker.id,
                "leave_manager_id": cls.boss.id,
            }
        )
        cls.kind = env["hr.leave.type"].create(
            {
                "name": "Permiso Agente",
                "requires_allocation": False,
                "leave_validation_type": "manager",
            }
        )
        cls.free = env["hr.leave.type"].create(
            {
                "name": "Sin Aprobar Agente",
                "requires_allocation": False,
                "leave_validation_type": "no_validation",
            }
        )

    def setUp(self):
        super().setUp()
        self.set_confirm(self.worker, False)
        self.set_profile("agile")

    def leaves(self):
        return self.env["hr.leave"].search(
            [("employee_id", "=", self.employee.id)]
        )

    def ask(self, kind=None, start="2027-03-01", end="2027-03-02", user=None):
        return self.create_rec(
            user or self.worker,
            "hr.leave",
            [
                ("holiday_status_id", (kind or self.kind).id),
                ("request_date_from", start),
                ("request_date_to", end),
            ],
        )

    def test_request_is_a_card_and_stays_pending_without_mail(self):
        mails = self.env["mail.mail"].search_count([])
        res = self.ask()
        self.assertEqual(res["status"], "pending_confirmation", res)
        self.assertFalse(self.leaves())
        self.confirm(self.worker, res)
        self.assertEqual(self.leaves().state, "confirm")
        self.assertEqual(self.env["mail.mail"].search_count([]), mails)

    def test_refusals(self):
        self.assertEqual(self.ask(kind=self.free)["status"], "error")
        self.assert_error(self.ask(start="2027-03-05", end="2027-03-01"), "validation")
        self.assert_error(self.ask(user=self.stranger), "validation")
        self.assertFalse(self.leaves())

    def test_employee_cannot_be_chosen(self):
        res = self.create_rec(
            self.worker,
            "hr.leave",
            [
                ("employee_id", "Otra"),
                ("holiday_status_id", self.kind.id),
                ("request_date_from", "2027-03-01"),
                ("request_date_to", "2027-03-01"),
            ],
        )
        self.assert_error(res, "forbidden")
