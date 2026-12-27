# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """A part of an order that was split after a check failed had its goods on the way to the failure location, although
    nobody said that they failed. They go where the order says, after a check: often there was none."""
    cr.execute(
        """SELECT line.id, part.id, array_agg(DISTINCT other.id)
             FROM stock_move_line line
             JOIN stock_move move ON move.id = line.move_id
             JOIN mrp_production part ON part.id = move.production_id
             JOIN mrp_production other ON other.production_group_id = part.production_group_id AND other.id != part.id
             LEFT JOIN pan_quality_check own ON own.id = line.pan_failed_check_id
             JOIN pan_quality_check c ON c.production_id = other.id AND c.failure_location_id = line.location_dest_id
            WHERE (own.id IS NULL OR own.production_id = other.id)
              AND line.state NOT IN ('done', 'cancel') AND part.state NOT IN ('done', 'cancel')
              AND line.location_dest_id != move.location_dest_id
            GROUP BY line.id, part.id"""
    )
    env = api.Environment(cr, SUPERUSER_ID, {})
    for line, part, others in cr.fetchall():
        line = env["stock.move.line"].browse(line)
        sent_to = line.location_dest_id
        line._pan_take_back()
        if line.location_dest_id == sent_to:
            line.location_dest_id = line.move_id.location_dest_id
        for other in env["mrp.production"].browse(others):
            env["mrp.production"].browse(part)._pan_take_checks(other)
