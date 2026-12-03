{
    'name': 'Xtendoo Hotel Kiosk',
    'summary': 'Kiosco de recepción: captura de datos de clientes con sorteos',
    'description': """
Página pública /sorteo pensada para una pantalla táctil en recepción.
Capta la ficha del cliente (nombre, email, teléfono, dirección) con
consentimientos RGPD separados, crea/actualiza el contacto, lo apunta a una
lista de Email Marketing y permite realizar sorteos entre los participantes.
    """,
    'version': '19.0.1.0.0',
    'author': 'Abraham - Xtendoo',
    'category': 'Website/Website',
    'depends': ['website', 'contacts', 'mass_mailing', 'crm'],
    'data': [
        'security/ir.model.access.csv',
        'data/kiosk_data.xml',
        'views/campaign_views.xml',
        'views/registration_views.xml',
        'views/res_partner_views.xml',
        'views/menus.xml',
        'views/kiosk_templates.xml',
    ],
    'license': 'AGPL-3',
    'installable': True,
    'application': True,
    'auto_install': False,
}
