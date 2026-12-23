{
    "name": "Servidor de correo entrante con IA: pedidos de compra",
    "summary": (
        "Crea un pedido de compra en borrador desde el correo entrante y, si se "
        "marca, el agente xtd_ai lee el documento adjunto y lo rellena"
    ),
    "version": "19.0.1.0.0",
    "category": "Purchases",
    "author": "Xtendoo",
    "website": "https://xtendoo.es",
    "license": "LGPL-3",
    "depends": ["purchase", "xtd_ai_incoming_server_mail", "xtd_ai_tools_purchase"],
    "data": ["views/fetchmail_server_views.xml"],
    "auto_install": True,
    "installable": True,
    "application": False,
}
