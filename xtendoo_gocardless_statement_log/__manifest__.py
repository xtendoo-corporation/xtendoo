# Copyright 2026 Xtendoo Software SLU
# License OPL-1 or later (https://www.odoo.com/documentation/19.0/legal/licenses.html#odoo-apps).

{
    "name": "Xtendoo - Registro en chatter de las consultas a GoCardless",
    "version": "19.0.1.1.0",
    "category": "Accounting",
    "author": "Xtendoo Software SLU",
    "website": "https://xtendoo.es",
    "license": "OPL-1",
    "summary": (
        "Deja en el chatter del proveedor de extractos cada consulta a GoCardless"
    ),
    "description": """
Extiende el proveedor de extractos bancarios en línea de GoCardless para dejar
en el chatter una nota legible por cada paso que realiza contra el banco:

- Autenticación: renovación del token de acceso.
- Respuestas: código HTTP y detalle de cada respuesta de GoCardless, incluidos
  el límite de peticiones (con el próximo intento posible) y los errores de
  conexión.
- Consulta de movimientos: periodo solicitado y número de movimientos devueltos
  (contabilizados y pendientes).
- Importación: movimientos nuevos de cada periodo y extracto actualizado.
- Programación: próxima consulta automática y desde qué fecha cubrirá.
- Cuentas sin vincular: aviso cuando no hay cuenta de GoCardless asociada.
- Formulario: muestra la última tirada con éxito (inicio de la próxima
  descarga) junto a la próxima tirada programada.

Además, pide a GoCardless el rango pendiente completo en una sola petición por
ejecución y cuenta (el módulo base hacía una por cada día pendiente y agotaba
el límite diario de peticiones), manteniendo los extractos diarios.

Las notas se escriben en una transacción propia para que se conserven aunque
la operación falle, son internas (no envían correo a los seguidores) y no
incluyen credenciales ni tokens.
""",
    "depends": ["account_statement_import_online_gocardless"],
    "data": ["views/online_bank_statement_provider_views.xml"],
    "installable": True,
    "application": False,
    "auto_install": False,
}
