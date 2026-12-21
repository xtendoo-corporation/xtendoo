from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    group_xtd_ai_skill_author = fields.Boolean(
        string="Los usuarios pueden crear skills",
        implied_group="xtd_ai_user_skill.group_xtd_ai_skill_author",
        group="xtd_ai.group_xtd_ai_user",
        help="Cualquier usuario del agente IA puede crear sus propias skills. "
        "Compartirlas con los demás siempre necesita la aprobación de un "
        "administrador de Agente IA.",
    )
    xtd_ai_user_skills_enabled = fields.Boolean(
        string="Skills de usuario activadas",
        config_parameter="xtd_ai.user_skills_enabled",
        help="Si se apaga, nadie puede ejecutar ni crear skills de usuario.",
    )
    xtd_ai_user_skill_max_chars = fields.Integer(
        string="Máx. caracteres de una skill",
        config_parameter="xtd_ai.user_skill.max_chars",
        help="Por defecto 4.000; el tope es 8.000.",
    )
    xtd_ai_user_skill_max_runs_day = fields.Integer(
        string="Máx. ejecuciones por skill, usuario y día",
        config_parameter="xtd_ai.user_skill.max_runs_day",
        help="0: sin límite. Por defecto 50.",
    )
