# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Maintenance for Manufacturing",
    "summary": "Equipment and maintenance of work centers, and planning around it",
    "version": "19.0.1.2.0",
    "category": "Supply Chain/Manufacturing",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-manufacturing",
    "license": "LGPL-3",
    "depends": ["mrp", "maintenance"],
    "data": [
        "security/ir.model.access.csv",
        "security/maintenance_rules.xml",
        "data/ir_cron.xml",
        "views/maintenance_views.xml",
        "views/mrp_views.xml",
    ],
    "post_init_hook": "post_init_hook",
    "uninstall_hook": "uninstall_hook",
    "auto_install": True,
    "installable": True,
}
