# Copyright 2026 Xtendoo Software SLU
# License OPL-1 or later (https://www.odoo.com/documentation/19.0/legal/licenses.html#odoo-apps).

{
    "name": "Xtendoo - Registro en chatter de las consultas a GoCardless",
    "version": "19.0.1.0.0",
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
- Consulta de movimientos: periodo solicitado y número de movimientos devueltos
  (contabilizados y pendientes).
- Importación: número de movimientos recibidos por periodo.
- Programación: próxima consulta automática y desde qué fecha cubrirá.
- Cuentas sin vincular: aviso cuando no hay cuenta de GoCardless asociada.

Las notas son internas (no envían correo a los seguidores) y no incluyen
credenciales ni tokens.
""",
    "depends": ["account_statement_import_online_gocardless"],
    "installable": True,
    "application": False,
    "auto_install": False,
}
