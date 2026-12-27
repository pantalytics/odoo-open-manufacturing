# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.tools import SQL


class PanMrpAnalysis(models.Model):
    """What people cost, for who may see that. For others it is in no amount: not in the total and not per unit."""

    _inherit = "pan.mrp.analysis"

    employee_cost = fields.Monetary(
        "Employee Cost", readonly=True, groups="hr.group_hr_user"
    )
    unit_employee_cost = fields.Monetary(
        "Employee Cost/Unit",
        readonly=True,
        aggregator="avg",
        groups="hr.group_hr_user",
    )

    _depends = {
        "mrp.workcenter.productivity": [
            "pan_employee_id",
            "pan_hourly_cost",
            "pan_is_filled_in",
        ],
        "mrp.workorder": ["pan_employee_costs_hour"],
    }

    @api.model
    def _per(self):
        return {**super()._per(), "unit_employee_cost": "quantity_produced"}

    @api.model
    def _people_sql(self):
        """`_pan_labour_cost` of a work order whose order is closed, for all of them at once. Per employee the time is cut
        where a clock starts or stops: a piece is shared with the other work orders that ran in it."""
        if not self.env["mrp.workorder"]._pan_sees_labour():
            return super()._people_sql()
        return SQL(
            """
            CASE WHEN costed.by_plan THEN work.duration_expected / 60 * COALESCE(work.pan_employee_costs_hour, 0) ELSE (
                WITH own AS (
                    SELECT id, pan_employee_id AS person, date_start AS begin, date_end AS until,
                        COALESCE(pan_hourly_cost, 0) AS rate, COALESCE(pan_is_filled_in, FALSE) AS filled
                    FROM mrp_workcenter_productivity
                    WHERE workorder_id = work.id AND pan_employee_id IS NOT NULL AND date_end IS NOT NULL
                ), elsewhere AS (
                    SELECT other.workorder_id, other.pan_employee_id AS person, other.date_start AS begin,
                        COALESCE(other.date_end, GREATEST(%(now)s, other.date_start)) AS until
                    FROM mrp_workcenter_productivity other
                    WHERE other.workorder_id != work.id
                        AND other.pan_is_filled_in IS NOT TRUE
                        AND EXISTS (
                            SELECT FROM own
                            WHERE own.person = other.pan_employee_id
                                AND own.until > other.date_start
                                AND (other.date_end IS NULL OR other.date_end > own.begin)
                        )
                ), moment AS (
                    SELECT person, begin AS at FROM own
                    UNION SELECT person, until FROM own
                    UNION SELECT person, begin FROM elsewhere
                    UNION SELECT person, until FROM elsewhere
                ), piece AS (
                    SELECT person, at AS begin, LEAD(at) OVER (PARTITION BY person ORDER BY at) AS until FROM moment
                )
                SELECT SUM(
                    EXTRACT(EPOCH FROM piece.until - piece.begin) / 3600 * here.rate
                    / (1 + CASE WHEN here.filled THEN 0 ELSE (
                        SELECT COUNT(DISTINCT elsewhere.workorder_id) FROM elsewhere
                        WHERE elsewhere.person = piece.person
                            AND elsewhere.begin <= piece.begin AND elsewhere.until >= piece.until
                    ) END)
                )
                FROM piece
                CROSS JOIN LATERAL (
                    SELECT (ARRAY_AGG(own.rate ORDER BY own.id DESC))[1] AS rate, BOOL_OR(own.filled) AS filled
                    FROM own
                    WHERE own.person = piece.person AND own.begin <= piece.begin AND own.until >= piece.until
                    HAVING COUNT(*) > 0
                ) here
                WHERE piece.until IS NOT NULL
            ) END
            """,
            now=fields.Datetime.now(),
        )
