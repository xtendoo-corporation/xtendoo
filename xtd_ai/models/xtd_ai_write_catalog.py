"""«Qué puede escribir la IA»: read-only list of the write whitelist.

Generated from ``xtd.ai.record.registry`` (the fixed list the code of each
version declares), for transparency towards the customer: which records the
agent may create or edit, which fields it changes directly (with «Deshacer») or
only with a confirmation card, and which it never touches.
"""

from markupsafe import Markup, escape

from odoo import api, fields, models


class XtdAiWriteCatalog(models.TransientModel):
    _name = "xtd.ai.write.catalog"
    _description = "AI agent: what it may write (read-only)"

    content = fields.Html(compute="_compute_content", sanitize=False, readonly=True)

    @api.model
    def action_open(self):
        record = self.create({})
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Qué puede escribir la IA"),
            "res_model": self._name,
            "res_id": record.id,
            "view_mode": "form",
            "target": "current",
            "context": {"create": False, "edit": False, "delete": False},
        }

    @api.model
    def _xtd_ai_catalog_rows(self):
        """``[{model, label, create, update, direct, card, never}]`` per model."""
        registry = self.env["xtd.ai.record.registry"]
        rows = []
        for model, spec in sorted(registry._xtd_ai_specs().items()):
            direct, card, never = [], [], []
            for fname, fspec in spec["fields"].items():
                label = fspec.get("label") or fname
                create_risk = fspec["risk"]
                update_risk = fspec.get("risk_update", create_risk)
                if "forbidden" in (create_risk, update_risk) and not (
                    spec.get("create") and create_risk != "forbidden"
                ):
                    never.append(label)
                elif "money" in (create_risk, update_risk) or fspec.get("op_class"):
                    card.append(label)
                else:
                    direct.append(label)
            rows.append(
                {
                    "model": model,
                    "label": spec["label"],
                    "create": bool(spec.get("create")),
                    "update": bool(spec.get("update")),
                    "direct": direct,
                    "card": card,
                    "never": never,
                }
            )
        return rows

    @api.depends_context("lang")
    def _compute_content(self):
        for wizard in self:
            wizard.content = wizard._xtd_ai_catalog_html()

    def _xtd_ai_catalog_html(self):
        yes, no = self.env._("Sí"), self.env._("No")
        head = "".join(
            f"<th>{escape(title)}</th>"
            for title in (
                self.env._("Registro"),
                self.env._("Crear"),
                self.env._("Modificar"),
                self.env._("Se hace directo («Deshacer»)"),
                self.env._("Siempre con tarjeta"),
                self.env._("Nunca"),
            )
        )
        body = Markup("")
        for row in self._xtd_ai_catalog_rows():
            body += Markup(
                "<tr><td><strong>{}</strong><br/><code>{}</code></td>"
                "<td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>"
            ).format(
                row["label"],
                row["model"],
                yes if row["create"] else no,
                yes if row["update"] else no,
                ", ".join(row["direct"]) or "—",
                ", ".join(row["card"]) or "—",
                ", ".join(row["never"]) or "—",
            )
        return Markup(
            "<p>{}</p><table class='table table-sm'><thead><tr>{}</tr></thead>"
            "<tbody>{}</tbody></table>"
        ).format(
            self.env._(
                "Lista fija de cada versión del módulo. Lo demás (pagos, bancos, "
                "usuarios, permisos, contabilizar, enviar correos...) el agente "
                "nunca lo hace. Los cambios con tarjeta no se aplican hasta que "
                "alguien los confirma."
            ),
            Markup(head),
            body,
        )
