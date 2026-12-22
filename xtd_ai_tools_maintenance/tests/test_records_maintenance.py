from odoo.tests import tagged
from odoo.tests.common import new_test_user

from odoo.addons.xtd_ai.tests.common import AI_GROUPS
from odoo.addons.xtd_ai.tests.common_records import XtdAiRecordsCase


@tagged("post_install", "-at_install")
class TestRecordsMaintenance(XtdAiRecordsCase):
    """Write whitelist: maintenance requests, create only and without mail."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        # with hr_maintenance (auto-installed with hr) Odoo itself only lets a
        # plain user create requests for equipment assigned to their employee
        cls.worker = new_test_user(
            env,
            "xtd_mn_worker",
            groups=AI_GROUPS + ",maintenance.group_equipment_manager",
        )
        cls.technician = new_test_user(env, "xtd_mn_tech", groups=AI_GROUPS)
        cls.equipment = env["maintenance.equipment"].create(
            {"name": "Prensa Agente", "technician_user_id": cls.technician.id}
        )

    def setUp(self):
        super().setUp()
        self.set_confirm(self.worker, False)
        self.set_profile("agile")

    def requests(self):
        return self.env["maintenance.request"].search(
            [("name", "=", "Pierde aceite")]
        )

    def report(self, *extra):
        return self.create_rec(
            self.worker,
            "maintenance.request",
            [("name", "Pierde aceite"), *extra],
        )

    def test_create_with_technician_and_date_sends_nothing(self):
        mails = self.env["mail.mail"].search_count([])
        res = self.report(
            ("equipment_id", self.equipment.id),
            ("schedule_date", "2027-02-01 09:00"),
        )
        if res["status"] == "pending_confirmation":
            self.confirm(self.worker, res)
        request = self.requests()
        self.assertEqual(request.equipment_id, self.equipment)
        self.assertEqual(request.user_id, self.technician)
        self.assertEqual(self.env["mail.mail"].search_count([]), mails)

    def test_forbidden_fields(self):
        for field in ("user_id", "stage_id"):
            self.assert_error(self.report((field, "1")), "forbidden")
        self.assertFalse(self.requests())
