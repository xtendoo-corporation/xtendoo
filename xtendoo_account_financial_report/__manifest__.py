# Copyright 2026 Xtendoo Corporation
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

{
    "name": "Xtendoo Account Financial Reports HTML Style",
    "version": "19.0.1.0.0",
    "category": "Accounting/Reporting",
    "summary": "Readable on-screen layout for the OCA financial reports "
    "(general ledger, trial balance, open items, ...)",
    "author": "Xtendoo Corporation",
    "website": "https://xtendoo.es",
    "depends": ["account_financial_report"],
    "data": ["views/report_templates.xml", "views/menu.xml"],
    "assets": {
        "web.assets_backend": [
            "xtendoo_account_financial_report/static/src/components/**/*",
        ],
        "web.assets_unit_tests": [
            "xtendoo_account_financial_report/static/tests/**/*.test.js",
        ],
    },
    "installable": True,
    "application": False,
    "license": "AGPL-3",
}
