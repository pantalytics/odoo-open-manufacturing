# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Engineering Changes",
    "summary": "New versions of bills of materials: what changed, approvals, applied at a date",
    "version": "19.0.1.5.0",
    "category": "Supply Chain/Manufacturing",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-manufacturing",
    "description": """
<h3>Open source and community</h3>
<p>Open Manufacturing is open source (LGPL-3). Discuss, report issues and contribute on GitHub:</p>
<ul>
<li><a href="https://github.com/pantalytics/odoo-open-manufacturing" target="_blank">Repository</a></li>
<li><a href="https://github.com/pantalytics/odoo-open-manufacturing/issues" target="_blank">Issues</a></li>
<li><a href="https://github.com/pantalytics/odoo-open-manufacturing/discussions" target="_blank">Discussions</a></li>
<li><a href="https://github.com/pantalytics/odoo-open-manufacturing/pulls" target="_blank">Pull requests</a></li>
<li><a href="https://github.com/pantalytics/odoo-open-manufacturing/blob/main/CONTRIBUTING.md" target="_blank">CONTRIBUTING.md</a></li>
</ul>
""",
    "license": "LGPL-3",
    "depends": ["mrp"],
    "data": [
        "security/plm_groups.xml",
        "security/ir.model.access.csv",
        "security/plm_rules.xml",
        "data/plm_data.xml",
        "wizard/plm_update_wizard_views.xml",
        "views/plm_config_views.xml",
        "views/plm_change_views.xml",
        "views/mrp_views.xml",
        "views/plm_menus.xml",
    ],
    "assets": {"web.assets_backend": ["pan_plm/static/src/**/*"]},
    "post_init_hook": "post_init_hook",
    "uninstall_hook": "uninstall_hook",
    "application": True,
    "installable": True,
}
