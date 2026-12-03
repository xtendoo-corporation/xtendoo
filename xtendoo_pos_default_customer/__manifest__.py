{
    'name': 'Xtendoo POS Default Customer',
    'version': '19.0.1.0.0',
    'category': 'Sales/Point of Sale',
    'summary': 'Cliente por defecto configurable en cada TPV.',
    'description': """
        Añade en los ajustes de cada TPV un "Cliente por defecto". Los pedidos nuevos
        del TPV se crean con ese cliente ya asignado (se puede cambiar igualmente).
    """,
    'author': 'Xtendoo',
    'website': 'https://xtendoo.es',
    'depends': ['point_of_sale'],
    'data': [
        'views/res_config_settings_views.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            'xtendoo_pos_default_customer/static/src/app/**/*',
        ],
    },
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
