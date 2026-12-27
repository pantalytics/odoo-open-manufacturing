# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """A team that got a company kept the control points of other companies, and there no check could be made."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    teams = env["pan.quality.team"].with_context(active_test=False).search([])
    teams._leave_other_companies()
