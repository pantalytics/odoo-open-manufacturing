# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.tools import SQL

# Of a group these are not the average of its orders, but all of it divided by all of this.
PER = {
    "unit_cost": "quantity_produced",
    "unit_component_cost": "quantity_produced",
    "unit_operation_cost": "quantity_produced",
    "unit_subcontracting_cost": "quantity_produced",
    "unit_duration": "quantity_produced",
    "yield_rate": "quantity_demanded",
}


class PanMrpAnalysis(models.Model):
    """An order that is done, with the amounts of its overview. Nothing is stored: a correction shows at once."""

    _name = "pan.mrp.analysis"
    _description = "Production Analysis"
    _auto = False
    _rec_name = "production_id"
    _order = "date_finished desc, id desc"

    production_id = fields.Many2one(
        "mrp.production", "Manufacturing Order", readonly=True
    )
    date_finished = fields.Datetime("End Date", readonly=True)
    product_id = fields.Many2one("product.product", "Product", readonly=True)
    product_tmpl_id = fields.Many2one(
        "product.template", "Product Template", readonly=True
    )
    categ_id = fields.Many2one("product.category", "Product Category", readonly=True)
    bom_id = fields.Many2one("mrp.bom", "Bill of Materials", readonly=True)
    picking_type_id = fields.Many2one(
        "stock.picking.type", "Operation Type", readonly=True
    )
    company_id = fields.Many2one("res.company", "Company", readonly=True)
    currency_id = fields.Many2one("res.currency", "Currency", readonly=True)
    product_uom_id = fields.Many2one("uom.uom", "Unit", readonly=True)

    quantity_demanded = fields.Float(
        "Quantity Demanded", digits="Product Unit", readonly=True
    )
    quantity_produced = fields.Float(
        "Quantity Produced", digits="Product Unit", readonly=True
    )
    yield_rate = fields.Float("Yield (%)", readonly=True, aggregator="avg")

    component_cost = fields.Monetary("Component Cost", readonly=True)
    operation_cost = fields.Monetary("Operation Cost", readonly=True)
    subcontracting_cost = fields.Monetary("Subcontracting Cost", readonly=True)
    byproduct_cost = fields.Monetary(
        "By-Products Cost",
        readonly=True,
        help="The part of the cost that goes to the by-products.",
    )
    total_cost = fields.Monetary(
        "Total Cost", readonly=True, help="Without what goes to the by-products."
    )
    unit_cost = fields.Monetary("Cost/Unit", readonly=True, aggregator="avg")
    unit_component_cost = fields.Monetary(
        "Component Cost/Unit", readonly=True, aggregator="avg"
    )
    unit_operation_cost = fields.Monetary(
        "Operation Cost/Unit", readonly=True, aggregator="avg"
    )
    unit_subcontracting_cost = fields.Monetary(
        "Subcontracting Cost/Unit", readonly=True, aggregator="avg"
    )

    duration_expected = fields.Float("Expected Duration (hours)", readonly=True)
    duration = fields.Float("Duration (hours)", readonly=True)
    unit_duration = fields.Float(
        "Duration/Unit (hours)", readonly=True, aggregator="avg"
    )

    _depends = {
        "mrp.production": [
            "bom_id",
            "company_id",
            "date_finished",
            "extra_cost",
            "picking_type_id",
            "product_id",
            "product_qty",
            "product_uom_id",
            "state",
        ],
        "mrp.workcenter": ["costs_hour"],
        "mrp.workcenter.productivity": ["date_end", "date_start", "workorder_id"],
        "mrp.workorder": [
            "cost_mode",
            "costs_hour",
            "duration_expected",
            "production_id",
            "state",
            "workcenter_id",
        ],
        "product.product": ["product_tmpl_id"],
        "product.template": ["categ_id", "uom_id"],
        "product.value": ["move_id"],
        "res.company": ["currency_id"],
        "stock.location": ["company_id", "usage"],
        "stock.move": [
            "cost_share",
            "is_in",
            "is_out",
            "location_dest_id",
            "picked",
            "price_unit",
            "product_id",
            "product_uom",
            "production_id",
            "quantity",
            "raw_material_production_id",
            "state",
            "value",
        ],
        "stock.move.line": [
            "location_dest_id",
            "location_id",
            "move_id",
            "owner_id",
            "picked",
            "quantity_product_uom",
        ],
        "uom.uom": ["factor"],
    }

    @property
    def _table_query(self):
        """One row per order. As `report.mrp.report_mo_overview` adds it up; the cost of a subcontractor, which that leaves
        out and the value of the product has in it, is in the total here."""
        # Postgres takes this for so much work that it compiles it first, and that takes seconds: longer than the answer.
        self.env.cr.execute("SET LOCAL jit = off")
        return SQL(
            """
            SELECT
                mo.id,
                mo.id AS production_id,
                mo.date_finished,
                mo.product_id,
                product.product_tmpl_id,
                template.categ_id,
                mo.bom_id,
                mo.picking_type_id,
                mo.company_id,
                company.currency_id,
                template.uom_id AS product_uom_id,
                asked.quantity AS quantity_demanded,
                made.quantity AS quantity_produced,
                100 * made.quantity / NULLIF(asked.quantity, 0) AS yield_rate,
                component.cost AS component_cost,
                operation.cost AS operation_cost,
                operation.people AS employee_cost,
                bought.cost AS subcontracting_cost,
                ROUND((summed.cost * made.shared)::numeric / money.rounding) * money.rounding AS byproduct_cost,
                total.cost AS total_cost,
                total.cost / NULLIF(made.quantity, 0) AS unit_cost,
                component.cost * made.part / NULLIF(made.quantity, 0) AS unit_component_cost,
                operation.cost * made.part / NULLIF(made.quantity, 0) AS unit_operation_cost,
                operation.people * made.part / NULLIF(made.quantity, 0) AS unit_employee_cost,
                bought.cost * made.part / NULLIF(made.quantity, 0) AS unit_subcontracting_cost,
                operation.expected AS duration_expected,
                operation.hours AS duration,
                operation.hours / NULLIF(made.quantity, 0) AS unit_duration
            FROM mrp_production mo
            JOIN product_product product ON product.id = mo.product_id
            JOIN product_template template ON template.id = product.product_tmpl_id
            JOIN uom_uom mo_uom ON mo_uom.id = mo.product_uom_id
            JOIN uom_uom product_uom ON product_uom.id = template.uom_id
            JOIN res_company company ON company.id = mo.company_id
            JOIN res_currency money ON money.id = company.currency_id
            CROSS JOIN LATERAL (
                SELECT (mo.product_qty * mo_uom.factor / product_uom.factor)::float AS quantity
            ) asked
            CROSS JOIN LATERAL (%(made)s) made
            CROSS JOIN LATERAL (%(components)s) component
            CROSS JOIN LATERAL (%(operations)s) operation
            CROSS JOIN LATERAL (%(billed)s) billed
            CROSS JOIN LATERAL (
                SELECT (COALESCE(mo.extra_cost, 0) * made.quantity + billed.more)::float AS cost
            ) bought
            CROSS JOIN LATERAL (
                SELECT component.cost + operation.cost + operation.people + bought.cost AS cost
            ) summed
            CROSS JOIN LATERAL (
                SELECT ROUND((summed.cost * made.part)::numeric / money.rounding) * money.rounding AS cost
            ) total
            WHERE mo.state = 'done'
            """,
            made=self._made_sql(),
            components=self._components_sql(),
            operations=self._operations_sql(),
            billed=self._billed_sql(),
        )

    @api.model
    def _made_sql(self):
        """What came out, and which part of the cost the by-products take. One that was not made takes nothing, as in the
        value of the product; the overview gives it its part."""
        return SQL(
            """
            SELECT
                COALESCE(SUM(move.quantity * move_uom.factor / product_uom.factor) FILTER (
                    WHERE move.product_id = mo.product_id AND move.picked AND move.state != 'cancel'
                ), 0)::float AS quantity,
                share.taken AS shared,
                ROUND((1 - share.taken)::numeric, 4)::float AS part
            FROM (
                SELECT COALESCE(SUM(byproduct.cost_share), 0)::float / 100 AS taken
                FROM stock_move byproduct
                JOIN stock_location place ON place.id = byproduct.location_dest_id
                WHERE byproduct.production_id = mo.id
                    AND byproduct.product_id != mo.product_id
                    AND byproduct.state != 'cancel'
                    AND byproduct.quantity > 0
                    AND place.usage != 'inventory'
            ) share
            LEFT JOIN (
                stock_move move
                JOIN uom_uom move_uom ON move_uom.id = move.product_uom
                JOIN stock_location place ON place.id = move.location_dest_id AND place.usage != 'inventory'
            ) ON move.production_id = mo.id
            GROUP BY share.taken
            """
        )

    @api.model
    def _billed_sql(self):
        """What the bills of the subcontractor are more or less than `extra_cost`, the price when it was received. A bill
        and a credit note give the finished move another value and leave its price and `extra_cost` as they were, so the
        difference is in that value. Not when somebody typed the value: then nothing says what was billed."""
        Move = self.env["stock.move"]
        # There with mrp_subcontracting and purchase_stock, which this module does not need.
        if not {"is_subcontract", "purchase_line_id"} <= Move._fields.keys():
            return SQL("SELECT 0::float AS more")
        # Odoo multiplies the price of one by the quantity in the unit of the move, so that is what it is divided by. Without
        # a bill and a price on the order it multiplies by the quantity in the unit of the product: then nothing was billed.
        return SQL(
            """
            SELECT COALESCE(SUM(
                ROUND((move.value - landed.cost - move.price_unit * move.quantity)::numeric / money.rounding)
                * money.rounding * move_uom.factor / product_uom.factor
            ), 0)::float AS more
            FROM stock_move move
            JOIN uom_uom move_uom ON move_uom.id = move.product_uom
            CROSS JOIN LATERAL (%(landed)s) landed
            WHERE move.production_id = mo.id
                AND move.product_id = mo.product_id
                AND move.state = 'done'
                AND move.is_in
                AND EXISTS (
                    SELECT FROM stock_move_move_rel link
                    JOIN stock_move receipt ON receipt.id = link.move_dest_id
                    WHERE link.move_orig_id = move.id
                        AND receipt.state = 'done'
                        AND %(subcontracted)s
                        AND %(ordered)s IS NOT NULL
                )
                AND ROUND((
                    move.value - landed.cost - move.price_unit * move.quantity * move_uom.factor / product_uom.factor
                )::numeric / money.rounding) != 0
                AND NOT EXISTS (SELECT FROM product_value typed WHERE typed.move_id = move.id)
            """,
            landed=self._landed_sql(),
            subcontracted=SQL.identifier(
                "receipt", "is_subcontract", to_flush=Move._fields["is_subcontract"]
            ),
            ordered=SQL.identifier(
                "receipt", "purchase_line_id", to_flush=Move._fields["purchase_line_id"]
            ),
        )

    @api.model
    def _landed_sql(self):
        """The landed costs in the value of a finished move (`move`). They are in no amount here."""
        if "stock.valuation.adjustment.lines" not in self.env:
            return SQL("SELECT 0 AS cost")
        added = self.env["stock.valuation.adjustment.lines"]._fields
        state = self.env["stock.landed.cost"]._fields["state"]
        return SQL(
            """
            SELECT COALESCE(SUM(%(cost)s), 0) AS cost
            FROM stock_valuation_adjustment_lines added
            JOIN stock_landed_cost landing ON landing.id = added.cost_id
            WHERE added.move_id = move.id AND %(state)s = 'done'
            """,
            cost=SQL.identifier(
                "added",
                "additional_landed_cost",
                to_flush=added["additional_landed_cost"],
            ),
            state=SQL.identifier("landing", "state", to_flush=state),
        )

    @api.model
    def _components_sql(self):
        """The value of what was used, rounded per component. Of what somebody else owns the overview takes the cost of
        our own part for all of it."""
        return SQL(
            """
            SELECT COALESCE(SUM(
                ROUND((
                    move.value / valued.quantity * move.quantity * move_uom.factor / own_uom.factor
                )::numeric / money.rounding) * money.rounding
            ), 0)::float AS cost
            FROM stock_move move
            JOIN stock_location place ON place.id = move.location_dest_id AND place.usage != 'inventory'
            JOIN uom_uom move_uom ON move_uom.id = move.product_uom
            JOIN product_product used ON used.id = move.product_id
            JOIN product_template used_template ON used_template.id = used.product_tmpl_id
            JOIN uom_uom own_uom ON own_uom.id = used_template.uom_id
            CROSS JOIN LATERAL (
                SELECT NULLIF(SUM(line.quantity_product_uom), 0)::float AS quantity
                FROM stock_move_line line
                JOIN stock_location source ON source.id = line.location_id
                JOIN stock_location target ON target.id = line.location_dest_id
                WHERE line.move_id = move.id
                    AND line.picked
                    AND (line.owner_id IS NULL OR line.owner_id = company.partner_id)
                    AND source.company_id IS NOT NULL AND source.usage IN ('internal', 'transit')
                    AND NOT (target.company_id IS NOT NULL AND target.usage IN ('internal', 'transit'))
            ) valued
            WHERE move.raw_material_production_id = mo.id
                AND move.state = 'done'
                AND move.is_out
                AND move.picked
            """
        )

    @api.model
    def _operations_sql(self):
        """The work center counts once however many people clocked at the same time; an operation can be costed at its
        expected time."""
        return SQL(
            """
            SELECT
                COALESCE(SUM(work.duration_expected) FILTER (WHERE work.state != 'cancel'), 0)::float / 60 AS expected,
                COALESCE(SUM(spent.hours), 0)::float AS hours,
                COALESCE(SUM(spent.hours * COALESCE(NULLIF(work.costs_hour, 0), center.costs_hour, 0)), 0)::float AS cost,
                COALESCE(SUM(%(people)s), 0)::float AS people
            FROM mrp_workorder work
            JOIN mrp_workcenter center ON center.id = work.workcenter_id
            CROSS JOIN LATERAL (
                SELECT work.cost_mode = 'estimated' AND work.state IN ('progress', 'done')
                    AND COALESCE(work.duration_expected, 0) != 0 AS by_plan
            ) costed
            CROSS JOIN LATERAL (
                SELECT CASE WHEN costed.by_plan THEN work.duration_expected / 60 ELSE (
                    SELECT SUM(EXTRACT(EPOCH FROM GREATEST(
                        clock.date_end - GREATEST(clock.date_start, clock.until), INTERVAL '0'
                    ))) / 3600
                    FROM (
                        SELECT date_start, date_end, MAX(date_end) OVER (
                            ORDER BY date_start, id ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                        ) AS until
                        FROM mrp_workcenter_productivity
                        WHERE workorder_id = work.id AND date_end IS NOT NULL
                    ) clock
                ) END AS hours
            ) spent
            WHERE work.production_id = mo.id
            """,
            people=self._people_sql(),
        )

    @api.model
    def _people_sql(self):
        """What the people of a work order (`work`, `costed`) cost. Nothing knows that here."""
        return SQL("0")

    def _read_group_select(self, aggregate_spec, query):
        name, _colon, function = aggregate_spec.partition(":")
        if name not in self._per() or function not in ("avg", "sum_currency"):
            return super()._read_group_select(aggregate_spec, query)
        field = self._fields[name]
        rate = SQL("1.0")
        if function == "sum_currency":
            super()._read_group_select(aggregate_spec, query)  # joins the rates
            alias = query.make_alias(
                self._table, f"{field.get_currency_field(self)}__rates"
            )
            rate = SQL("COALESCE(%s, 1.0)", SQL.identifier(alias, "rate"))
        per = self._field_to_sql(self._table, self._per()[name], query)
        return SQL(
            "SUM(%(one)s * %(per)s / %(rate)s) / NULLIF(SUM(%(per)s), 0.0)",
            one=self._field_to_sql(self._table, name, query),
            per=per,
            rate=rate,
        )

    @api.model
    def _per(self):
        return PER

    def action_open_order(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "mrp.production",
            "res_id": self.production_id.id,
            "views": [(False, "form")],
        }
