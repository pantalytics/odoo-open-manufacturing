# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Shop Floor: Engineering Changes",
    "summary": "Operators suggest a change of the work order they stand at",
    "version": "19.0.1.2.0",
    "category": "Supply Chain/Manufacturing",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-manufacturing",
    "license": "LGPL-3",
    "depends": ["pan_shop_floor", "pan_plm"],
    "data": [
        "security/ir.model.access.csv",
        "security/suggestion_rules.xml",
        "views/plm_change_views.xml",
    ],
    "assets": {
        "web.assets_backend": ["pan_shop_floor_plm/static/src/**/*"],
        "web.assets_unit_tests": ["pan_shop_floor_plm/static/tests/**/*"],
    },
    "auto_install": True,
    "installable": True,
}
