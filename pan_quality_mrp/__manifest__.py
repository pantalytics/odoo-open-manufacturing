# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Quality: Manufacturing",
    "summary": "Quality checks on manufacturing orders and in work orders",
    "version": "19.0.1.3.0",
    "category": "Supply Chain/Quality",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-manufacturing",
    "license": "LGPL-3",
    "depends": ["pan_quality", "mrp"],
    "data": [
        "security/ir.model.access.csv",
        "security/quality_mrp_rules.xml",
        "wizard/quality_new_wizard_views.xml",
        "views/quality_views.xml",
        "views/mrp_views.xml",
    ],
    "auto_install": True,
    "installable": True,
}
