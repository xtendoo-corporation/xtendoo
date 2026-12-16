# Copyright 2025 Xtendoo Corporation
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

{
    "name": "Interactive MIS Reports",
    "version": "19.0.1.0.0",
    "category": "Accounting/Reporting",
    "summary": "Interactive financial reports powered by MIS Builder",
    "description": (
        "A responsive financial reporting interface powered by MIS Builder. "
        "Reports support comparisons, drilldown, PDF, XLSX, and persistence."
    ),
    "author": "Xtendoo Corporation",
    "website": "https://xtendoo.es",
    "depends": [
        "mis_builder",
        "l10n_es_mis_report",
    ],
    "data": [
        "data/mis_report_styles.xml",
        "views/menu_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "xtendoo_mis_report_menu/static/src/**/*",
        ],
        "web.assets_unit_tests": [
            "xtendoo_mis_report_menu/static/tests/**/*.test.js",
        ],
    },
    "installable": True,
    "application": False,
    "license": "AGPL-3",
}
