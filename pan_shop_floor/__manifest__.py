# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Shop Floor",
    "summary": "Work orders on a tablet: time, steps, components and amounts",
    "version": "19.0.1.2.0",
    "category": "Supply Chain/Manufacturing",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-manufacturing",
    "license": "LGPL-3",
    "depends": ["mrp", "hr", "barcodes"],
    "data": [
        "security/ir.model.access.csv",
        "views/shop_floor_views.xml",
        "views/mrp_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "assets": {
        "web.assets_backend": ["pan_shop_floor/static/src/**/*"],
        "web.assets_unit_tests": ["pan_shop_floor/static/tests/**/*"],
    },
    "post_init_hook": "turn_on_work_orders",
    "application": True,
    "installable": True,
}
