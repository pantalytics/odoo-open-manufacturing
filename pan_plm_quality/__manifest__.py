# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Engineering Changes: Quality",
    "summary": "The quality steps of an operation in an engineering change",
    "version": "19.0.1.4.0",
    "category": "Supply Chain/Manufacturing",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-manufacturing",
    "license": "LGPL-3",
    "depends": ["pan_plm", "pan_quality_mrp"],
    "data": ["security/ir.model.access.csv", "security/plm_quality_rules.xml"],
    "auto_install": True,
    "installable": True,
}
