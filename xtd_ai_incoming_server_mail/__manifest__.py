{
    "name": "Servidor de correo entrante con IA (xtd_ai)",
    "summary": (
        "Crea el registro (p. ej. factura de proveedor) desde el correo entrante "
        "y, si se marca, el agente xtd_ai lee el adjunto y lo rellena"
    ),
    "version": "19.0.1.1.0",
    "category": "Productivity",
    "author": "Xtendoo",
    "website": "https://xtendoo.es",
    "license": "LGPL-3",
    "depends": ["mail", "account", "queue_job", "xtd_ai", "xtd_ai_tools_account"],
    "data": [
        "data/queue_job_data.xml",
        "views/fetchmail_server_views.xml",
    ],
    "installable": True,
    "application": False,
}
