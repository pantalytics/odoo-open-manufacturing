# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import hashlib

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_round

TEST_TYPES = [
    ("pass_fail", "Pass or Fail"),
    ("measure", "Measure"),
    ("picture", "Picture"),
    ("instructions", "Instructions"),
    ("print_label", "Print Label"),
    ("worksheet", "Worksheet"),
]


class PanQualityPoint(models.Model):
    """What has to be checked, on what, and how often."""

    _name = "pan.quality.point"
    _description = "Quality Control Point"
    _inherit = ["mail.thread"]
    _order = "sequence, id"
    _check_company_auto = True

    name = fields.Char(
        "Reference", readonly=True, copy=False, default="/", index="trigram"
    )
    title = fields.Char(required=True, tracking=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True, tracking=True)
    company_id = fields.Many2one(
        "res.company", required=True, index=True, default=lambda self: self.env.company
    )
    team_id = fields.Many2one(
        "pan.quality.team",
        "Team",
        compute="_compute_team_id",
        store=True,
        readonly=False,
        precompute=True,
        check_company=True,
        index="btree_not_null",
    )
    user_id = fields.Many2one("res.users", "Responsible")
    picking_type_ids = fields.Many2many(
        "stock.picking.type", string="Operations", check_company=True
    )
    product_ids = fields.Many2many(
        "product.product",
        string="Products",
        check_company=True,
        help="Empty, and no categories: all products.",
    )
    product_category_ids = fields.Many2many(
        "product.category", string="Product Categories"
    )
    measure_on = fields.Selection(
        [
            ("operation", "Operation"),
            ("product", "Product"),
            ("line", "Lot or Line"),
        ],
        "Control Per",
        required=True,
        default="product",
        help="Operation: once per transfer or order. Product: once per product. "
        "Lot or Line: once per lot, or per line of a product without lots.",
    )
    frequency = fields.Selection(
        [
            ("all", "All"),
            ("random", "Randomly"),
            ("nth", "Every Nth"),
            ("periodical", "Periodically"),
            ("on_demand", "On Demand"),
        ],
        "Control Frequency",
        required=True,
        default="all",
    )
    frequency_percentage = fields.Float("Every %", default=10)
    frequency_nth = fields.Integer("Every Nth", default=10)
    frequency_uom_id = fields.Many2one(
        "uom.uom",
        "Counted In",
        help="Every 10th unit, or every 10th box. Empty: the unit of the product.",
    )
    frequency_count = fields.Integer("Every", default=1)
    frequency_unit = fields.Selection(
        [("day", "Days"), ("week", "Weeks"), ("month", "Months")], default="day"
    )
    test_type = fields.Selection(
        TEST_TYPES, "Type", required=True, default="pass_fail", tracking=True
    )
    norm = fields.Float(digits=(16, 6), tracking=True)
    norm_unit = fields.Char("Unit of Measure", default="mm")
    tolerance_min = fields.Float("Minimum", digits=(16, 6), tracking=True)
    tolerance_max = fields.Float(
        "Maximum",
        digits=(16, 6),
        tracking=True,
        help="Minimum and maximum both zero: no limits, who measures chooses Pass or Fail.",
    )
    must_pass = fields.Boolean(
        default=True,
        tracking=True,
        help="A failed check blocks the transfer or order until it is checked again, accepted by "
        "a quality manager, or the goods go to the failure location.",
    )
    sample_percentage = fields.Float(
        "Quantity to Test (%)", default=100, help="How many of the products to look at."
    )
    note = fields.Html("Instructions", translate=True)
    failure_message = fields.Html("Message If Failed", translate=True)
    reason = fields.Html("Notes")
    failure_location_ids = fields.Many2many(
        "stock.location",
        string="Failure Locations",
        check_company=True,
        domain="[('usage', '=', 'internal')]",
        help="Goods that failed can go here instead of to the destination.",
    )
    check_ids = fields.One2many("pan.quality.check", "point_id", copy=False)
    check_count = fields.Integer("Checks", compute="_compute_check_count")

    _percentage = models.Constraint(
        "CHECK (frequency != 'random' OR (frequency_percentage > 0 AND frequency_percentage <= 100))",
        "The percentage is above 0 and at most 100.",
    )
    _nth = models.Constraint(
        "CHECK (frequency != 'nth' OR frequency_nth > 0)",
        "Every Nth starts at 1.",
    )
    _period = models.Constraint(
        "CHECK (frequency != 'periodical' OR (frequency_count > 0 AND frequency_unit IS NOT NULL))",
        "The period is at least 1.",
    )
    _sample = models.Constraint(
        "CHECK (sample_percentage > 0 AND sample_percentage <= 100)",
        "The quantity to test is above 0 and at most 100 percent.",
    )

    @api.constrains("test_type", "tolerance_min", "tolerance_max")
    def _check_tolerance(self):
        for point in self.filtered(lambda p: p.test_type == "measure"):
            if point.tolerance_min > point.tolerance_max:
                raise ValidationError(
                    self.env._("%s: the minimum is above the maximum.", point.title)
                )

    @api.constrains("picking_type_ids")
    def _check_operations(self):
        for point in self:
            if not point._has_operations():
                raise ValidationError(self.env._("%s: choose operations.", point.title))

    def _has_operations(self):
        return bool(self.picking_type_ids)

    @api.depends("title", "name")
    def _compute_display_name(self):
        for point in self:
            point.display_name = point.title or point.name

    @api.depends("company_id")
    def _compute_team_id(self):
        Team = self.env["pan.quality.team"].sudo()
        for point in self:
            if not point.team_id.sudo()._serves(point.company_id):
                point.team_id = Team._usual(point.company_id)

    def _compute_check_count(self):
        counts = dict(
            self.env["pan.quality.check"]._read_group(
                [("point_id", "in", self.ids)], ["point_id"], ["__count"]
            )
        )
        for point in self:
            point.check_count = counts.get(point, 0)

    @api.onchange("norm")
    def _onchange_norm(self):
        if not self.tolerance_max:
            self.tolerance_max = self.norm
        if not self.tolerance_min:
            self.tolerance_min = self.norm

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "/") == "/":
                vals["name"] = (
                    self.env["ir.sequence"].sudo().next_by_code("pan.quality.point")
                    or "/"
                )
        return super().create(vals_list)

    def write(self, vals):
        res = super().write(vals)
        # An open check is judged by what the control point says now.
        if any(name in vals for name in self._check_values_names()):
            for point in self:
                checks = point.sudo().check_ids.filtered(lambda c: c.state == "none")
                if checks:
                    checks.write(point._check_values())
        return res

    # -- what a check takes over ---------------------------------------------------------------

    @api.model
    def _check_values_names(self):
        """Kept on the check, so that a result stays with what it was judged by."""
        return [
            "title",
            "test_type",
            "norm",
            "norm_unit",
            "tolerance_min",
            "tolerance_max",
            "must_pass",
            "team_id",
        ]

    def _check_values(self):
        self.ensure_one()
        return {
            name: self[name].id if name.endswith("_id") else self[name]
            for name in self._check_values_names()
        }

    # -- when ----------------------------------------------------------------------------------

    @api.model
    def _for_operation(self, picking_type, company, on_demand=False):
        return self.sudo().search(
            [
                ("picking_type_ids", "in", picking_type.ids),
                ("company_id", "=", company.id),
                ("frequency", "=" if on_demand else "!=", "on_demand"),
            ]
        )

    def _is_for(self, product):
        self.ensure_one()
        if not self.product_ids and not self.product_category_ids:
            return True
        if product in self.product_ids:
            return True
        path = [int(i) for i in (product.categ_id.parent_path or "").split("/") if i]
        return any(category.id in path for category in self.product_category_ids)

    def _is_due(self, document, product):
        """Whether this document gets a check. The same question gets the same answer: opening a transfer again
        may not change what has to be checked."""
        self.ensure_one()
        if self.frequency == "random":
            seed = f"{self.id}-{document._name}-{document.id}-{product.id}".encode()
            draw = int(hashlib.sha256(seed).hexdigest()[:8], 16) % 10000
            return draw < self.frequency_percentage * 100
        if self.frequency == "nth":
            products = product or document._pan_products(self)
            return any(self._nth_due(document, one) for one in products)
        if self.frequency == "periodical":
            period = relativedelta(**{f"{self.frequency_unit}s": self.frequency_count})
            domain = [
                ("point_id", "=", self.id),
                ("is_manual", "=", False),
                ("create_date", ">", fields.Datetime.now() - period),
            ]
            if product:
                domain.append(("product_id", "=", product.id))
            others = self.env["pan.quality.check"].sudo().search(domain)
            return not (others - document.sudo().pan_check_ids)
        return self.frequency == "all"

    def _nth_due(self, document, product):
        """Whether one of the counted units is on this document."""
        before, own = document._pan_counted(product)
        unit = product.uom_id
        return self._nth_of(before + own, unit) > self._nth_of(before, unit)

    def _nth_of(self, quantity, unit):
        """How many times the Nth is in this quantity."""
        if self.frequency_uom_id and self.frequency_uom_id._has_common_reference(unit):
            quantity = unit._compute_quantity(
                quantity, self.frequency_uom_id, round=False
            )
        return int(float_round(quantity / self.frequency_nth, precision_digits=6))

    def action_view_checks(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "pan_quality.action_check"
        )
        return dict(action, domain=[("point_id", "=", self.id)], context={})
