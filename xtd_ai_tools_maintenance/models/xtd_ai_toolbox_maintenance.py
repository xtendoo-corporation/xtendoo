from odoo import models


class XtdAiToolboxMaintenance(models.AbstractModel):
    _name = "xtd.ai.toolbox.maintenance"
    _inherit = "xtd.ai.toolbox"
    _description = "AI tools: maintenance (skill only; uses create_record/update_record)"

    _xtd_ai_skills = {"mantenimiento": "data/skills/mantenimiento.md"}
    # area of the request (§6.5): models of the screen and words of the message
    _xtd_ai_skill_hints = {
        "mantenimiento": {
            "models": ("maintenance.request","maintenance.equipment",),
            "words": (
                "mantenimiento",
                "averia",
                "maquina",
                "reparacion",
                "revision",
            ),
        }
    }
