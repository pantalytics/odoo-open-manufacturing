# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Production Analysis: Employee Cost",
    "summary": "What people cost in the production analysis",
    "version": "19.0.1.1.0",
    "category": "Supply Chain/Manufacturing",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-manufacturing",
    "license": "LGPL-3",
    "depends": ["pan_mrp_analysis", "pan_shop_floor_cost"],
    "data": ["views/mrp_analysis_views.xml"],
    "auto_install": ["pan_shop_floor_cost"],
    "installable": True,
}
