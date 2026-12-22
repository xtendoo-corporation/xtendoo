from odoo import models


class XtdAiToolboxHrLeave(models.AbstractModel):
    _name = "xtd.ai.toolbox.hrleave"
    _inherit = "xtd.ai.toolbox"
    _description = "AI tools: hr_leave (skill only; uses create_record/update_record)"

    _xtd_ai_skills = {"ausencias": "data/skills/ausencias.md"}
    # area of the request (§6.5): models of the screen and words of the message
    _xtd_ai_skill_hints = {
        "ausencias": {
            "models": ("hr.leave",),
            "words": (
                "ausencia",
                "vacaciones",
                "permiso",
                "baja",
                "dia libre",
                "asuntos propios",
            ),
        }
    }
