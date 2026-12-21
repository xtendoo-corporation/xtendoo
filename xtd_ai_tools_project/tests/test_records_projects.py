from odoo.tests import tagged
from odoo.tests.common import new_test_user

from odoo.addons.xtd_ai.tests.common import AI_GROUPS
from odoo.addons.xtd_ai.tests.common_records import XtdAiRecordsCase
from odoo.addons.xtd_ai.tests.tag_mixin import TagChecks


@tagged("post_install", "-at_install")
class TestRecordsProjectTags(TagChecks, XtdAiRecordsCase):
    """Write whitelist: project labels (project.tags)."""

    tag_model = "project.tags"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tag_user = new_test_user(
            cls.env,
            "xtd_wr_pj_tag",
            groups=AI_GROUPS + ",project.group_project_manager",
        )
        cls.tag_user_denied = new_test_user(cls.env, "xtd_wr_pj_none", groups=AI_GROUPS)

    def setUp(self):
        super().setUp()
        self.set_confirm(self.tag_user, False)
        self.set_profile("balanced")

    def tag_used(self, tag):
        project = self.env["project.project"].create({"name": "Proyecto con etiqueta"})
        self.env["project.task"].create(
            {
                "name": "Tarea etiquetada",
                "project_id": project.id,
                "tag_ids": [(6, 0, tag.ids)],
            }
        )


@tagged("post_install", "-at_install")
class TestRecordsProject(XtdAiRecordsCase):
    """Write whitelist: projects (project.project)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.manager_pj = new_test_user(
            env, "xtd_wr_pj_mgr", groups=AI_GROUPS + ",project.group_project_manager"
        )
        cls.member = new_test_user(
            env, "xtd_wr_pj_user", groups=AI_GROUPS + ",project.group_project_user"
        )
        cls.customer = env["res.partner"].create({"name": "Cliente Proyecto SL"})

    def setUp(self):
        super().setUp()
        self.set_confirm(self.manager_pj, False)
        self.set_profile("balanced")
        self.project = self.env["project.project"].create(
            {"name": "Proyecto Existente XT", "partner_id": self.customer.id}
        )

    def test_create_n1_with_defaults_and_undo(self):
        res = self.create_rec(
            self.manager_pj,
            "project.project",
            [
                ("name", "Proyecto Nuevo XT"),
                ("description", "Alcance inicial"),
                ("date_start", "2030-01-10"),
                ("date", "2030-06-30"),
            ],
        )
        self.assertEqual(res["status"], "ok", res)
        project = self.env["project.project"].browse(res["data"]["id"])
        self.assertEqual(str(project.date), "2030-06-30")
        self.assertFalse(project.partner_id)
        undo = self.env["xtd.ai.undo"].with_user(self.manager_pj)
        self.assertEqual(
            undo._xtd_ai_undo_state("project.project", project.id), "available"
        )
        self.assertTrue(undo._xtd_ai_undo("project.project", project.id)["undone"])
        self.assertFalse(project.exists())

    def test_create_prudent_is_a_card(self):
        self.set_profile("prudent")
        res = self.create_rec(
            self.manager_pj, "project.project", [("name", "Proyecto Prudente XT")]
        )
        self.assertEqual(res["status"], "pending_confirmation", res)
        self.confirm(self.manager_pj, res)
        self.assertTrue(
            self.env["project.project"].search([("name", "=", "Proyecto Prudente XT")])
        )

    def test_duplicate_name_is_a_card(self):
        res = self.create_rec(
            self.manager_pj, "project.project", [("name", "proyecto existente xt")]
        )
        self.assertEqual(res["status"], "pending_confirmation", res)
        self.assertTrue(self.preview(res)["duplicates"])

    def test_create_forbidden_fields_and_validation(self):
        for field, value in (
            ("partner_id", "Cliente Proyecto SL"),
            ("privacy_visibility", "portal"),
            ("allow_billable", "si"),
            ("user_id", self.member.id),
            ("account_id", 1),
            ("active", "no"),
        ):
            res = self.create_rec(
                self.manager_pj, "project.project", [("name", "X"), (field, value)]
            )
            self.assert_error(res, "forbidden")
        res = self.create_rec(
            self.manager_pj, "project.project", [("description", "sin nombre")]
        )
        self.assert_error(res, "validation")
        res = self.create_rec(
            self.manager_pj,
            "project.project",
            [
                ("name", "Fechas mal"),
                ("date_start", "2030-05-01"),
                ("date", "2030-01-01"),
            ],
        )
        self.assert_error(res, "validation")

    def test_update_low_fields(self):
        res = self.update_rec(
            self.manager_pj,
            "project.project",
            self.project,
            [("name", "Proyecto Renombrado XT"), ("date", "2031-02-01")],
        )
        self.assertEqual(res["status"], "ok", res)
        self.assertEqual(self.project.name, "Proyecto Renombrado XT")
        self.assertIn("undo_edit", res["records"][0])

    def test_update_forbidden_fields(self):
        for field, value in (
            ("partner_id", ""),
            ("user_id", self.member.id),
            ("privacy_visibility", "portal"),
            ("allow_billable", "si"),
            ("company_id", self.company2.id),
        ):
            res = self.update_rec(
                self.manager_pj, "project.project", self.project, [(field, value)]
            )
            self.assert_error(res, "forbidden")
        self.assertEqual(self.project.partner_id, self.customer)

    def test_archived_project_is_not_editable(self):
        self.project.active = False
        res = self.update_rec(
            self.manager_pj, "project.project", self.project, [("name", "x")]
        )
        self.assert_error(res)

    def test_without_permission(self):
        # a project member (not manager) cannot create or edit projects
        res = self.create_rec(self.member, "project.project", [("name", "No puede XT")])
        self.assert_error(res)
        res = self.update_rec(
            self.member, "project.project", self.project, [("name", "No puede")]
        )
        self.assert_error(res)
        self.assertEqual(self.project.name, "Proyecto Existente XT")

    def test_project_with_tasks_is_not_undoable(self):
        res = self.create_rec(
            self.manager_pj, "project.project", [("name", "Con tareas XT")]
        )
        project = self.env["project.project"].browse(res["data"]["id"])
        self.env["project.task"].create({"name": "t", "project_id": project.id})
        undo = self.env["xtd.ai.undo"].with_user(self.manager_pj)
        self.assertIsNone(undo._xtd_ai_undo_state("project.project", project.id))
