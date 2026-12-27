# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import SUPERUSER_ID, api
from odoo.tools import parse_version


def migrate(cr, version):
    """Until 19.0.1.2.0 nobody wrote down whether a time was over when it was typed, and a breakdown never counted longer
    than its planned end. So an end that is over now is the end, and what was booked stays as it was. After that Odoo's own
    hour counted as typed, and does no more."""
    if parse_version(version) < parse_version("19.0.1.2.0"):
        cr.execute(
            """
            UPDATE maintenance_request request
            SET pan_time_over = CASE
                WHEN stage.done THEN COALESCE(request.pan_done_date >= request.schedule_end, FALSE)
                ELSE request.schedule_end <= NOW() AT TIME ZONE 'UTC'
                    AND request.schedule_end != request.schedule_date + INTERVAL '1 hour'
            END
            FROM maintenance_stage stage
            WHERE stage.id = request.stage_id
                AND request.schedule_date IS NOT NULL
                AND request.schedule_end IS NOT NULL
            """
        )
    else:
        cr.execute(
            """
            UPDATE maintenance_request SET pan_time_over = FALSE
            WHERE pan_time_over AND schedule_end = schedule_date + INTERVAL '1 hour'
            """
        )
    # Anybody could point a request at the time off of somebody else: that is not of the request.
    cr.execute(
        """
        UPDATE maintenance_request request SET pan_leave_id = NULL
        FROM resource_calendar_leaves leave
        WHERE leave.id = request.pan_leave_id
            AND (leave.time_type != 'leave' OR leave.resource_id IS DISTINCT FROM (
                SELECT resource_id FROM mrp_workcenter WHERE id = request.pan_workcenter_id
            ))
        """
    )
    requests = api.Environment(cr, SUPERUSER_ID, {})["maintenance.request"]
    requests.invalidate_model()
    requests._pan_book_downtime(
        requests.search([("pan_block_workcenter", "=", True)]).pan_workcenter_id
    )
