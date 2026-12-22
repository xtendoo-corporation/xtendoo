{
    "name": "Agente IA: receptor de sugerencias (solo Xtendoo)",
    "summary": (
        "Recibe las «Sugerencias de mejora» de los clientes, las convierte en tareas "
        "y las analiza con IA. Se instala únicamente en el Odoo de Xtendoo"
    ),
    "version": "19.0.1.0.1",
    "category": "Productivity",
    "author": "Xtendoo",
    "website": "https://xtendoo.es",
    "license": "LGPL-3",
    "depends": ["xtd_ai", "project", "queue_job"],
    "data": [
        "security/security.xml",
        "security/ir.model.access.csv",
        "data/ir_config_parameter.xml",
        "data/project_data.xml",
        "data/queue_job_data.xml",
        "data/ir_cron.xml",
        "views/xtd_feedback_client_views.xml",
        "views/xtd_feedback_submission_views.xml",
        "views/project_task_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
