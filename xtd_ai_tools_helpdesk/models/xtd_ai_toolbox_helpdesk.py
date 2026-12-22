from odoo import models


class XtdAiToolboxHelpdesk(models.AbstractModel):
    _name = "xtd.ai.toolbox.helpdesk"
    _inherit = "xtd.ai.toolbox"
    _description = "AI tools: helpdesk (skill only; uses create_record/update_record)"

    _xtd_ai_skills = {"soporte": "data/skills/soporte.md"}
    # area of the request (§6.5): models of the screen and words of the message
    _xtd_ai_skill_hints = {
        "soporte": {
            "models": ("helpdesk.ticket",),
            "words": (
                "ticket",
                "incidencia",
                "soporte",
                "averia",
                "reclamacion",
            ),
        }
    }
