# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Production Analysis",
    "summary": "What orders cost, how long they took and what they yielded, per product and month",
    "version": "19.0.1.0.0",
    "category": "Supply Chain/Manufacturing",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-manufacturing",
    "license": "LGPL-3",
    "depends": ["mrp_account"],
    "data": [
        "security/ir.model.access.csv",
        "security/mrp_analysis_security.xml",
        "views/mrp_analysis_views.xml",
    ],
    "installable": True,
}
