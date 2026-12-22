from odoo import models


class XtdAiToolboxCalendar(models.AbstractModel):
    _name = "xtd.ai.toolbox.calendar"
    _inherit = "xtd.ai.toolbox"
    _description = "AI tools: calendar (skill only; uses create_record/update_record)"

    _xtd_ai_skills = {"calendario": "data/skills/calendario.md"}
    # area of the request (§6.5): models of the screen and words of the message
    _xtd_ai_skill_hints = {
        "calendario": {
            "models": ("calendar.event",),
            "words": (
                "calendario",
                "evento",
                "reunion",
                "cita",
                "agenda",
                "convoca",
                "invita",
            ),
        }
    }
