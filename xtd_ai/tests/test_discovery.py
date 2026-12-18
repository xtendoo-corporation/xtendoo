from unittest.mock import patch

from odoo import Command
from odoo.tests import tagged

from .common import XtdAiCase


@tagged("post_install", "-at_install")
class TestDiscovery(XtdAiCase):
    """Generic read access to custom models and custom fields (discovery rules)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hidden_group = cls.env.ref("base.group_system")
        cls.model = cls.env["ir.model"].create(
            {
                "name": "Aviso de obra",
                "model": "x_aviso_obra",
                "field_id": [
                    Command.create(
                        {
                            "name": "x_name",
                            "ttype": "char",
                            "field_description": "Nombre",
                            "required": True,
                        }
                    ),
                    Command.create(
                        {
                            "name": "x_state",
                            "ttype": "selection",
                            "field_description": "Estado",
                            "selection": "[('open', 'Abierto'), ('done', 'Hecho')]",
                        }
                    ),
                    Command.create(
                        {
                            "name": "x_importe",
                            "ttype": "float",
                            "field_description": "Importe",
                        }
                    ),
                    Command.create(
                        {
                            "name": "x_api_key",
                            "ttype": "char",
                            "field_description": "Clave",
                        }
                    ),
                    Command.create(
                        {
                            "name": "x_interno",
                            "ttype": "char",
                            "field_description": "Interno",
                            "groups": [Command.set(cls.hidden_group.ids)],
                        }
                    ),
                ],
            }
        )
        cls.env["ir.model.access"].create(
            {
                "name": "x_aviso_obra user",
                "model_id": cls.model.id,
                "group_id": cls.env.ref("base.group_user").id,
                "perm_read": True,
            }
        )
        cls.partner_field = cls.env["ir.model.fields"].create(
            {
                "name": "x_ruta",
                "model_id": cls.env["ir.model"]._get("res.partner").id,
                "ttype": "char",
                "field_description": "Ruta de reparto",
            }
        )
        # a manual field only gets its groups after a registry reload: set it
        # on the loaded field, as that reload would
        field = cls.env["x_aviso_obra"]._fields["x_interno"]
        patcher = patch.object(field, "groups", "base.group_system")
        patcher.start()
        cls.addClassCleanup(patcher.stop)
        avisos = cls.env["x_aviso_obra"]
        cls.avisos = avisos.create(
            [
                {
                    "x_name": "Fuga " + "z" * 400,
                    "x_state": "open",
                    "x_importe": 10.0,
                    "x_api_key": "SECRETO",
                    "x_interno": "oculto",
                },
                {"x_name": "Grieta", "x_state": "open", "x_importe": 30.0},
                {"x_name": "Pintura", "x_state": "done", "x_importe": 5.0},
            ]
        )
        cls.env["res.partner"].create({"name": "Ruta Uno SL", "x_ruta": "Norte"})
        cls.env["res.partner"].create({"name": "Ruta Dos SL", "x_ruta": "Norte"})
        cls.env["res.partner"].create({"name": "Ruta Tres SL", "x_ruta": "Sur"})

    def setUp(self):
        super().setUp()
        self.run, _token = self.start_run()

    def tool(self, name, args, user=None):
        return self.call(user or self.user, self.run, name, args)["structuredContent"]

    def data(self, name, args, user=None):
        structured = self.tool(name, args, user)
        self.assertEqual(structured["status"], "ok", structured)
        return structured["data"]

    # -- find_models ----------------------------------------------------
    def test_find_models_sees_custom_model(self):
        data = self.data("find_models", {"query": "aviso obra"})
        row = next(i for i in data["items"] if i["model"] == "x_aviso_obra")
        self.assertTrue(row["custom"])

    def test_find_models_only_custom(self):
        data = self.data("find_models", {"only_custom": True})
        models_found = {i["model"] for i in data["items"]}
        self.assertIn("x_aviso_obra", models_found)
        self.assertNotIn("res.partner", models_found)

    def test_find_models_hides_excluded_and_unreadable(self):
        for query in ("users", "xtd.ai", "ir.model", "mail.message", "config"):
            data = self.data("find_models", {"query": query})
            for item in data["items"]:
                self.assertNotRegex(
                    item["model"], r"^(ir\.|base\.|mail\.|xtd\.ai\.|res\.users)", query
                )
        # no read right on the model: it is not listed for that user
        self.env["ir.model.access"].search([("model_id", "=", self.model.id)]).unlink()
        data = self.data("find_models", {"query": "aviso obra"})
        self.assertFalse([i for i in data["items"] if i["model"] == "x_aviso_obra"])

    # -- describe_model -------------------------------------------------
    def test_describe_custom_model(self):
        data = self.data("describe_model", {"model": "x_aviso_obra"})
        fields = {f["name"]: f for f in data["items"]}
        self.assertTrue(fields["x_importe"]["custom"])
        self.assertEqual(fields["x_state"]["type"], "selection")
        self.assertEqual(fields["x_state"]["selection"][0], ["open", "Abierto"])
        self.assertTrue(fields["x_name"]["required"])

    def test_describe_hides_sensitive_and_group_restricted_fields(self):
        data = self.data("describe_model", {"model": "x_aviso_obra"})
        names = {f["name"] for f in data["items"]}
        self.assertNotIn("x_api_key", names)  # name looks like a secret
        self.assertNotIn("x_interno", names)  # field groups: user is not in them
        self.user.group_ids = [Command.link(self.hidden_group.id)]
        data = self.data("describe_model", {"model": "x_aviso_obra"})
        self.assertIn("x_interno", {f["name"] for f in data["items"]})

    def test_describe_custom_field_of_standard_model(self):
        data = self.data("describe_model", {"model": "res.partner", "custom_only": True})
        names = {f["name"] for f in data["items"]}
        self.assertIn("x_ruta", names)
        self.assertNotIn("email", names)

    def test_describe_refuses_excluded_models(self):
        for model in ("res.users", "ir.config_parameter", "xtd.ai.audit", "foo.bar"):
            structured = self.tool("describe_model", {"model": model})
            self.assertEqual(structured["error"]["code"], "validation", model)

    # -- search_records -------------------------------------------------
    def test_search_filters_orders_and_wraps_text(self):
        data = self.data(
            "search_records",
            {
                "model": "x_aviso_obra",
                "fields": ["x_name", "x_state", "x_importe"],
                "filters": [{"field": "x_state", "operator": "=", "value": "open"}],
                "order_by": "x_importe",
                "descending": True,
            },
        )
        self.assertEqual(data["total"], 2)
        self.assertEqual([r["x_importe"] for r in data["items"]], [30.0, 10.0])
        self.assertEqual(data["items"][0]["x_state"]["label"], "Abierto")
        long_name = data["items"][1]["x_name"]
        self.assertEqual(len(long_name["untrusted_text"]), 300)
        self.assertTrue(long_name["truncated"])

    def test_search_limit_and_total(self):
        data = self.data("search_records", {"model": "x_aviso_obra", "limit": 2})
        self.assertEqual(len(data["items"]), 2)
        self.assertTrue(data["truncated"])
        self.assertEqual(data["total"], 3)

    def test_search_default_fields_put_custom_first(self):
        data = self.data("search_records", {"model": "x_aviso_obra", "limit": 1})
        row = data["items"][0]
        self.assertIn("x_name", row)
        self.assertNotIn("x_api_key", row)
        self.assertNotIn("x_interno", row)

    def test_search_refuses_hidden_fields_and_models(self):
        for args in (
            {"model": "x_aviso_obra", "fields": ["x_api_key"]},
            {"model": "x_aviso_obra", "fields": ["x_interno"]},
            {
                "model": "x_aviso_obra",
                "filters": [{"field": "x_interno", "operator": "=", "value": "oculto"}],
            },
            {"model": "x_aviso_obra", "order_by": "x_api_key"},
            {"model": "res.users"},
            {"model": "ir.config_parameter"},
        ):
            structured = self.tool("search_records", args)
            self.assertEqual(structured["error"]["code"], "validation", args)

    def test_search_applies_record_rules(self):
        self.env["ir.rule"].create(
            {
                "name": "avisos: solo abiertos",
                "model_id": self.model.id,
                "domain_force": "[('x_state', '=', 'open')]",
            }
        )
        data = self.data("search_records", {"model": "x_aviso_obra"})
        self.assertEqual(data["total"], 2)

    def test_search_a_custom_field_of_a_standard_model(self):
        data = self.data(
            "search_records",
            {
                "model": "res.partner",
                "fields": ["x_ruta"],
                "filters": [{"field": "x_ruta", "operator": "=", "value": "Sur"}],
            },
        )
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["items"][0]["x_ruta"]["untrusted_text"], "Sur")

    # -- count_records / open_record ------------------------------------
    def test_count_custom_model_grouped(self):
        data = self.data(
            "count_records",
            {"model": "x_aviso_obra", "group_by": "x_state", "measure": "x_importe"},
        )
        self.assertEqual(data["total"], 3)
        groups = {g["group"]: g for g in data["groups"]}
        self.assertEqual(groups["Abierto"]["count"], 2)
        self.assertEqual(groups["Abierto"]["sum"]["amount"], 40.0)

    def test_count_standard_model_by_its_custom_field(self):
        data = self.data(
            "count_records", {"model": "res.partner", "group_by": "x_ruta"}
        )
        groups = {
            g["group"]["untrusted_text"]: g["count"]
            for g in data["groups"]
            if isinstance(g["group"], dict)  # the rest have no route
        }
        self.assertEqual(groups["Norte"], 2)
        self.assertEqual(groups["Sur"], 1)

    def test_count_standard_fields_stay_closed(self):
        for args in (
            {"model": "res.partner", "group_by": "email"},
            {"model": "res.partner", "group_by": "vat"},
            {"model": "res.users"},
            {"model": "ir.model"},
            {"model": "x_aviso_obra", "group_by": "x_api_key"},
        ):
            structured = self.tool("count_records", args)
            self.assertEqual(structured["error"]["code"], "validation", args)

    def test_open_custom_record(self):
        structured = self.tool(
            "open_record", {"model": "x_aviso_obra", "id": self.avisos[1].id}
        )
        self.assertEqual(structured["status"], "ok", structured)
        ref = structured["records"][0]
        self.assertEqual((ref["model"], ref["navigate"]), ("x_aviso_obra", True))
        for model in ("res.users", "ir.config_parameter", "xtd.ai.audit"):
            structured = self.tool("open_record", {"model": model, "id": 1})
            self.assertEqual(structured["error"]["code"], "validation", model)

    def test_user_without_access_sees_nothing(self):
        portal_run, _t = self.start_run(self.user2)
        self.env["ir.model.access"].search([("model_id", "=", self.model.id)]).unlink()
        result = self.call(
            self.user2, portal_run, "search_records", {"model": "x_aviso_obra"}
        )["structuredContent"]
        self.assertEqual(result["error"]["code"], "validation")

    def test_tools_are_read_only(self):
        tools = self.env["xtd.ai.toolbox"]._xtd_ai_tools()
        for name in ("find_models", "describe_model", "search_records"):
            self.assertEqual(tools[name]["kind"], "read", name)
