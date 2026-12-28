# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Quality",
    "summary": "Control points, checks and alerts on receipts, deliveries and transfers",
    "version": "19.0.1.5.0",
    "category": "Supply Chain/Quality",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-manufacturing",
    "license": "LGPL-3",
    "depends": ["stock"],
    "data": [
        "security/quality_groups.xml",
        "security/ir.model.access.csv",
        "security/quality_rules.xml",
        "data/quality_data.xml",
        "wizard/quality_check_wizard_views.xml",
        "wizard/quality_failed_wizard_views.xml",
        "wizard/quality_new_wizard_views.xml",
        "views/quality_check_views.xml",
        "views/quality_alert_views.xml",
        "views/quality_point_views.xml",
        "views/quality_config_views.xml",
        "views/quality_template_views.xml",
        "views/stock_picking_views.xml",
        "views/quality_menus.xml",
    ],
    "assets": {
        "web.assets_backend": ["pan_quality/static/src/**/*"],
        "web.assets_unit_tests": ["pan_quality/static/tests/**/*"],
    },
    "application": True,
    "installable": True,
}
