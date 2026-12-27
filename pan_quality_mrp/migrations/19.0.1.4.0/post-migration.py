# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).


def migrate(cr, version):
    """A part of an order that was split after a check failed had its goods on the way to the failure location, although
    nothing failed there. They go where the order says."""
    cr.execute(
        """UPDATE stock_move_line line SET location_dest_id = move.location_dest_id
             FROM stock_move move JOIN mrp_production part ON part.id = move.production_id
            WHERE line.move_id = move.id AND line.pan_failed_check_id IS NULL
              AND line.state NOT IN ('done', 'cancel') AND part.state NOT IN ('done', 'cancel')
              AND line.location_dest_id != move.location_dest_id
              AND EXISTS (
                  SELECT FROM pan_quality_check c JOIN mrp_production other ON other.id = c.production_id
                   WHERE other.production_group_id = part.production_group_id AND other.id != part.id
                     AND c.failure_location_id = line.location_dest_id)"""
    )
