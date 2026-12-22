{
    "name": "Agente IA: skills de usuario",
    "summary": (
        "Plantillas de petición del usuario (/comando) que encadenan las "
        "herramientas del agente IA, con aprobación para compartirlas"
    ),
    "version": "19.0.1.0.0",
    "category": "Productivity",
    "author": "Xtendoo",
    "website": "https://xtendoo.es",
    "license": "LGPL-3",
    "depends": ["xtd_ai"],
    "data": [
        "security/security.xml",
        "security/ir.model.access.csv",
        "data/ir_config_parameter.xml",
        "wizards/xtd_ai_user_skill_reject_views.xml",
        "views/xtd_ai_user_skill_views.xml",
        "views/xtd_ai_run_views.xml",
        "views/res_config_settings_views.xml",
        "views/menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "xtd_ai_user_skill/static/src/js/*.esm.js",
            "xtd_ai_user_skill/static/src/xml/*.xml",
            "xtd_ai_user_skill/static/src/scss/*.scss",
        ],
        "web.assets_unit_tests": [
            "xtd_ai_user_skill/static/tests/**/*",
        ],
    },
    "installable": True,
    "application": False,
}
