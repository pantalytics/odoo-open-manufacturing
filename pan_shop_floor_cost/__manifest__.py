# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Shop Floor: Employee Cost",
    "summary": "The hourly cost of who worked in the cost of a manufacturing order",
    "version": "19.0.1.0.0",
    "category": "Supply Chain/Manufacturing",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-manufacturing",
    "license": "LGPL-3",
    "depends": ["pan_shop_floor", "mrp_account", "hr_hourly_cost"],
    "data": ["views/mrp_views.xml"],
    "auto_install": ["pan_shop_floor", "mrp_account"],
    "installable": True,
}
