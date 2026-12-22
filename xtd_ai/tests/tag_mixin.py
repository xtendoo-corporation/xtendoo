"""Shared checks of the label models (``crm.tag``, ``project.tags``,
``res.partner.category``): create only, no duplicates, no rename."""


class TagChecks:
    """Mixin for ``XtdAiRecordsCase``: set ``tag_model``, ``tag_user``,
    ``tag_user_denied`` and ``tag_used(tag)`` (puts the tag on a record)."""

    tag_model = None
    # Odoo only collects the tests defined in the class itself
    allow_inherited_tests_method = True

    def test_tag_create_n1_and_undo(self):
        res = self.create_rec(
            self.tag_user, self.tag_model, [("name", "Etiqueta Nueva XT"), ("color", 3)]
        )
        self.assertEqual(res["status"], "ok", res)
        tag = self.env[self.tag_model].browse(res["data"]["id"])
        self.assertEqual(tag.name, "Etiqueta Nueva XT")
        if "color" in tag._fields:
            self.assertEqual(tag.color, 3)
        undo = self.env["xtd.ai.undo"].with_user(self.tag_user)
        self.assertEqual(undo._xtd_ai_undo_state(self.tag_model, tag.id), "available")
        self.assertTrue(undo._xtd_ai_undo(self.tag_model, tag.id)["undone"])

    def test_tag_prudent_is_a_card(self):
        self.set_profile("prudent")
        res = self.create_rec(
            self.tag_user, self.tag_model, [("name", "Etiqueta Prudente XT")]
        )
        self.assertEqual(res["status"], "pending_confirmation", res)
        self.confirm(self.tag_user, res)
        self.assertTrue(
            self.env[self.tag_model].search([("name", "=", "Etiqueta Prudente XT")])
        )

    def test_tag_duplicate_is_a_card(self):
        self.env[self.tag_model].create({"name": "Etiqueta Repetida XT"})
        res = self.create_rec(
            self.tag_user, self.tag_model, [("name", "etiqueta repetida xt")]
        )
        self.assertEqual(res["status"], "pending_confirmation", res)
        self.assertTrue(self.preview(res)["duplicates"])

    def test_tag_invalid_and_forbidden(self):
        self.assert_error(
            self.create_rec(self.tag_user, self.tag_model, []), "validation"
        )
        res = self.create_rec(
            self.tag_user, self.tag_model, [("name", "x"), ("color", 40)]
        )
        self.assert_error(res, "validation")
        res = self.create_rec(self.tag_user, self.tag_model, [("name", "x" * 300)])
        self.assert_error(res, "validation")
        res = self.create_rec(
            self.tag_user, self.tag_model, [("name", "x"), ("create_uid", 1)]
        )
        self.assert_error(res, "forbidden")

    def test_tag_cannot_be_renamed(self):
        tag = self.env[self.tag_model].create({"name": "Etiqueta Fija XT"})
        res = self.update_rec(self.tag_user, self.tag_model, tag, [("name", "Otra")])
        self.assert_error(res)
        self.assertEqual(tag.name, "Etiqueta Fija XT")

    def test_tag_in_use_is_not_undoable(self):
        res = self.create_rec(
            self.tag_user, self.tag_model, [("name", "Etiqueta Usada XT")]
        )
        tag = self.env[self.tag_model].browse(res["data"]["id"])
        self.tag_used(tag)
        undo = self.env["xtd.ai.undo"].with_user(self.tag_user)
        self.assertIsNone(undo._xtd_ai_undo_state(self.tag_model, tag.id))

    def test_tag_without_permission(self):
        if (
            self.env[self.tag_model]
            .with_user(self.tag_user_denied)
            .has_access("create")
        ):
            self.skipTest("Odoo lets every user of the app create these labels")
        res = self.create_rec(
            self.tag_user_denied, self.tag_model, [("name", "Sin permiso XT")]
        )
        self.assert_error(res)
        self.assertFalse(
            self.env[self.tag_model].search([("name", "=", "Sin permiso XT")])
        )
