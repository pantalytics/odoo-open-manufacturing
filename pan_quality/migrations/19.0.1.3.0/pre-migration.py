# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from collections import defaultdict

from odoo.tools import SQL, sql

QUESTION = ("name", "answer_type", "minimum", "maximum", "unit", "required")


def migrate(cr, version):
    if sql.column_exists(cr, "pan_quality_question", "point_id"):
        _templates(cr)
        _question_rule(cr)
    _exactly_zero(cr)


def _templates(cr):
    """The questions were on each control point. They go to a template, one for all points of a company that have the
    same title and ask the same."""
    cr.execute(
        """
        CREATE TABLE IF NOT EXISTS pan_quality_template (
            id SERIAL PRIMARY KEY,
            create_uid INTEGER, create_date TIMESTAMP,
            write_uid INTEGER, write_date TIMESTAMP,
            company_id INTEGER, name VARCHAR, active BOOLEAN
        );
        ALTER TABLE pan_quality_question ADD COLUMN IF NOT EXISTS template_id INTEGER;
        ALTER TABLE pan_quality_point ADD COLUMN IF NOT EXISTS template_id INTEGER;
        ALTER TABLE pan_quality_check ADD COLUMN IF NOT EXISTS template_id INTEGER;
        """
    )
    columns = SQL(", ").join(SQL.identifier("q", name) for name in QUESTION)
    cr.execute(
        SQL(
            """SELECT q.point_id, q.id, p.company_id, p.title, %s
                 FROM pan_quality_question q JOIN pan_quality_point p ON p.id = q.point_id
             ORDER BY q.point_id, q.sequence, q.id""",
            columns,
        )
    )
    points = defaultdict(list)
    about = {}
    for point, question, company, title, *values in cr.fetchall():
        points[point].append((question, tuple(values)))
        about[point] = company, title
    made = {}
    for point, lines in points.items():
        key = (*about[point], tuple(values for _question, values in lines))
        ids = [question for question, _values in lines]
        if key in made:
            cr.execute("DELETE FROM pan_quality_question WHERE id = ANY(%s)", [ids])
        else:
            cr.execute(
                """INSERT INTO pan_quality_template
                        (create_uid, create_date, write_uid, write_date, company_id, name, active)
                 VALUES (1, now() AT TIME ZONE 'UTC', 1, now() AT TIME ZONE 'UTC', %s, %s, true)
              RETURNING id""",
                about[point],
            )
            [made[key]] = cr.fetchone()
            cr.execute(
                "UPDATE pan_quality_question SET template_id = %s WHERE id = ANY(%s)",
                [made[key], ids],
            )
        cr.execute(
            "UPDATE pan_quality_point SET template_id = %s WHERE id = %s",
            [made[key], point],
        )
    cr.execute(
        """UPDATE pan_quality_check c SET template_id = p.template_id
             FROM pan_quality_point p
            WHERE p.id = c.point_id AND c.test_type = 'worksheet' AND c.state = 'none'"""
    )
    cr.execute("ALTER TABLE pan_quality_question DROP COLUMN point_id CASCADE")


def _question_rule(cr):
    """It is not updated by itself, and names a field that is gone."""
    cr.execute(
        """UPDATE ir_rule SET domain_force = %s
             FROM ir_model_data d
            WHERE d.module = 'pan_quality' AND d.name = 'rule_question_company'
              AND d.model = 'ir.rule' AND d.res_id = ir_rule.id""",
        ['[("template_id.company_id", "in", company_ids + [False])]'],
    )


def _exactly_zero(cr):
    """Zero to zero meant exactly zero, and means no limits now. A control point that asked for zero still does. One
    with another norm could never pass: that has no limits."""
    cr.execute(
        """WITH zero AS (
             UPDATE pan_quality_point SET tolerance_min = -0.000001, tolerance_max = 0.000001
              WHERE test_type = 'measure' AND COALESCE(norm, 0) = 0
                AND COALESCE(tolerance_min, 0) = 0 AND COALESCE(tolerance_max, 0) = 0
          RETURNING id)
           UPDATE pan_quality_check SET tolerance_min = -0.000001, tolerance_max = 0.000001
            WHERE point_id IN (SELECT id FROM zero) AND test_type = 'measure'
              AND (state = 'none' OR has_measure)"""
    )
