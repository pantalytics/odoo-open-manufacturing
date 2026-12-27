# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Shop Floor: Maintenance",
    "summary": "Operators request maintenance for the work center they stand at",
    "version": "19.0.1.0.0",
    "category": "Supply Chain/Manufacturing",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-manufacturing",
    "license": "LGPL-3",
    "depends": ["pan_shop_floor", "pan_mrp_maintenance"],
    "assets": {
        "web.assets_backend": ["pan_shop_floor_maintenance/static/src/**/*"],
    },
    "auto_install": True,
    "installable": True,
}
