from odoo import models

from odoo.addons.xtd_ai.tools import XtdAiToolError, xtd_ai_tool

MRP_GROUPS = ["mrp.group_mrp_user"]


class XtdAiToolboxMrp(models.AbstractModel):
    _name = "xtd.ai.toolbox.mrp"
    _inherit = "xtd.ai.toolbox"
    _description = "AI tools: manufacturing"

    _xtd_ai_skills = {"fabricacion": "data/skills/fabricacion.md"}
    # area of the request (§6.5): models of the screen and words of the message
    _xtd_ai_skill_hints = {
        "fabricacion": {
            "models": ("mrp.production", "mrp.bom"),
            "words": (
                "fabrica",
                "produccion",
                "producir",
                "orden de fabricacion",
                "lista de materiales",
                "escandallo",
            ),
        }
    }

    # -- confirm / produce: always the user's button (N3) -------------------
    def _xtd_ai_open_production(self, production_id):
        production = self.env["mrp.production"].search(
            [("id", "=", production_id)], limit=1
        )
        if not production:
            raise XtdAiToolError(
                "not_found", self.env._("No encuentro esa orden de fabricación.")
            )
        production.check_access("write")
        if production.state in ("done", "cancel"):
            raise XtdAiToolError(
                "validation", self.env._("Esa orden ya está terminada o cancelada.")
            )
        return production

    @xtd_ai_tool(
        name="confirm_manufacturing_order",
        title="Confirmar o producir una orden de fabricación",
        description=(
            "Abre una orden de fabricación para que el usuario pulse «Confirmar» "
            "(borrador) o «Producir todo» (confirmada). El agente nunca la confirma "
            "ni produce (reserva y mueve stock). Las órdenes se crean con "
            "create_record (mrp.production)."
        ),
        input_schema={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "order": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Id de la orden (mrp.production).",
                }
            },
            "required": ["order"],
        },
        kind="draft",
        skill="fabricacion",
        groups=MRP_GROUPS,
        op_class="post",
        preview="_xtd_ai_preview_confirm_manufacturing_order",
        handoff="_xtd_ai_handoff_confirm_manufacturing_order",
    )
    def tool_confirm_manufacturing_order(self, args):
        # unreachable while «post» is fixed at N3: the handoff answers instead
        raise XtdAiToolError(
            "needs_user",
            self.env._("La orden la confirma el usuario en XTD."),
        )

    def _xtd_ai_preview_confirm_manufacturing_order(self, args):
        production = self._xtd_ai_open_production(args["order"])
        return {
            "summary": self.env._("Confirmar la orden %s", production.name),
            "lines": [],
        }

    def _xtd_ai_handoff_confirm_manufacturing_order(self, args):
        production = self._xtd_ai_open_production(args["order"])
        if production.state == "draft":
            return production, self.env._("Confirmar")
        return production, self.env._("Producir todo")
