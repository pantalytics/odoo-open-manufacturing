# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Shop Floor: Quality",
    "summary": "Quality checks and instructions as steps on the shop floor",
    "version": "19.0.1.3.0",
    "category": "Supply Chain/Manufacturing",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-manufacturing",
    "license": "LGPL-3",
    "depends": ["pan_shop_floor", "pan_quality_mrp"],
    "data": ["views/quality_check_views.xml"],
    "assets": {
        "web.assets_backend": ["pan_shop_floor_quality/static/src/**/*"],
        "web.assets_unit_tests": ["pan_shop_floor_quality/static/tests/**/*"],
    },
    "auto_install": True,
    "installable": True,
}
