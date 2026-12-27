# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import SUPERUSER_ID, api
from odoo.tools import SQL, sql


def migrate(cr, version):
    """The overview has a card per team: a check to do without a team that is there was on none of them."""
    cr.execute(
        """SELECT c.id FROM pan_quality_check c LEFT JOIN pan_quality_team t ON t.id = c.team_id
            WHERE c.state = 'none' AND (t.id IS NULL OR t.active IS NOT TRUE OR t.company_id != c.company_id)"""
    )
    env = api.Environment(cr, SUPERUSER_ID, {})
    checks = env["pan.quality.check"].browse([row[0] for row in cr.fetchall()])
    checks._fill_team()
    env.flush_all()
    _points(cr, env)


def _points(cr, env):
    """Not those of the bills of materials of a product with an engineering change that is not applied yet: there it would be a
    difference that nobody made, and who approved would be asked again. Their checks get a team by themselves."""
    in_change = SQL("SELECT NULL::integer WHERE false")
    if sql.table_exists(cr, "pan_plm_change") and sql.column_exists(
        cr, "pan_quality_point", "operation_id"
    ):
        in_change = SQL(
            """SELECT p.id FROM pan_quality_point p
                 JOIN mrp_routing_workcenter o ON o.id = p.operation_id
                 JOIN mrp_bom b ON b.id = o.bom_id
                 JOIN mrp_bom old ON old.product_tmpl_id = b.product_tmpl_id
                 JOIN pan_plm_change c ON c.bom_id = old.id
                WHERE c.state NOT IN ('done', 'cancel')"""
        )
    cr.execute(
        SQL(
            """SELECT company_id, array_agg(id) FROM pan_quality_point
                WHERE team_id IS NULL AND id NOT IN (%s) GROUP BY company_id""",
            in_change,
        )
    )
    for company, points in cr.fetchall():
        team = env["pan.quality.team"]._usual(env["res.company"].browse(company))
        if team:
            cr.execute(
                "UPDATE pan_quality_point SET team_id = %s WHERE id = ANY(%s)",
                [team.id, points],
            )
    env.invalidate_all()
