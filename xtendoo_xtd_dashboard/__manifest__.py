# -*- coding: utf-8 -*-
{
    "name": "Xtendoo Xtd Dashboard",
    "summary": "Dashboard de inicio configurable por bloques",
    "version": "19.0.1.0.0",
    "author": "Xtendoo SLU",
    "website": "https://xtendoo.es",
    "license": "LGPL-3",
    "category": "Productivity",
    # Ventas, compras y facturación son opcionales: cada bloque se muestra solo
    # si su modelo está instalado y el usuario puede leerlo.
    "depends": ["web", "mail"],
    "data": [
        "security/ir.model.access.csv",
        "security/xtd_dashboard_security.xml",
        "views/dashboard_views.xml",
        "views/res_users_views.xml",
        "data/dashboard_data.xml",
        "data/xtd_dashboard_blocks.xml",
        "data/xtd_dashboard_available_blocks.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "xtendoo_xtd_dashboard/static/src/components/blocks/*",
            "xtendoo_xtd_dashboard/static/src/components/dashboard/dashboard.js",
            "xtendoo_xtd_dashboard/static/src/components/dashboard/dashboard.xml",
            "xtendoo_xtd_dashboard/static/src/components/dashboard/dashboard.scss",
        ],
        "web.assets_web_dark": [
            "xtendoo_xtd_dashboard/static/src/components/dashboard/dashboard.dark.scss",
        ],
        "web.assets_tests": [
            "xtendoo_xtd_dashboard/static/tests/tours/xtd_dashboard_tour.js",
        ],
    },
    "pre_init_hook": "pre_init_hook",
    "post_init_hook": "post_init_hook",
    "installable": True,
    "auto_install": False,
    "application": False,
}
