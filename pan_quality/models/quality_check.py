# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import float_round, is_html_empty

from .quality_point import TEST_TYPES


class PanQualityCheck(models.Model):
    """One question about one transfer or order, and its answer.

    The answer, and what it is about, are only written by the methods below. They run as superuser after checking
    who asks; `write` refuses those fields to everybody else.
    """

    _name = "pan.quality.check"
    _description = "Quality Check"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"
    _check_company_auto = True

    name = fields.Char(
        "Reference", readonly=True, copy=False, default="/", index="trigram"
    )
    title = fields.Char(required=True)
    point_id = fields.Many2one(
        "pan.quality.point",
        "Control Point",
        index="btree_not_null",
        ondelete="restrict",
        check_company=True,
    )
    company_id = fields.Many2one(
        "res.company", required=True, index=True, default=lambda self: self.env.company
    )
    team_id = fields.Many2one("pan.quality.team", "Team", check_company=True)
    is_manual = fields.Boolean(readonly=True)
    picking_id = fields.Many2one(
        "stock.picking",
        "Transfer",
        index="btree_not_null",
        ondelete="cascade",
        check_company=True,
    )
    product_id = fields.Many2one(
        "product.product", "Product", index="btree_not_null", check_company=True
    )
    move_line_id = fields.Many2one(
        "stock.move.line", "Line", index="btree_not_null", ondelete="set null"
    )
    lot_name = fields.Char("Lot/Serial Number")
    test_type = fields.Selection(TEST_TYPES, "Type", required=True, default="pass_fail")
    norm = fields.Float(digits=(16, 6))
    norm_unit = fields.Char("Unit of Measure")
    tolerance_min = fields.Float("Minimum", digits=(16, 6))
    tolerance_max = fields.Float("Maximum", digits=(16, 6))
    must_pass = fields.Boolean(default=True)
    has_limits = fields.Boolean(compute="_compute_has_limits")
    note = fields.Html("Instructions", compute="_compute_note")
    failure_message = fields.Html(related="point_id.failure_message")
    sample = fields.Char("To Test", compute="_compute_sample")

    state = fields.Selection(
        [("none", "To Do"), ("pass", "Passed"), ("fail", "Failed")],
        "Status",
        required=True,
        default="none",
        copy=False,
        index=True,
        tracking=True,
    )
    measure = fields.Float(digits=(16, 6), copy=False, tracking=True)
    has_measure = fields.Boolean(readonly=True, copy=False)
    picture = fields.Image(max_width=1920, max_height=1920, copy=False)
    additional_note = fields.Text("Note", copy=False)
    user_id = fields.Many2one("res.users", "Checked By", copy=False)
    control_date = fields.Datetime("Checked On", copy=False, index=True)
    failure_location_id = fields.Many2one(
        "stock.location", "Failure Location", copy=False, check_company=True
    )
    accepted_by_id = fields.Many2one("res.users", "Accepted By", copy=False)
    accepted_reason = fields.Text("Accepted Because", copy=False)
    replaced_by_id = fields.Many2one(
        "pan.quality.check",
        "Checked Again In",
        copy=False,
        index="btree_not_null",
        ondelete="set null",
    )
    alert_ids = fields.One2many("pan.quality.alert", "check_id", copy=False)
    alert_count = fields.Integer("Alerts", compute="_compute_alert_count")
    good_qty = fields.Float(
        "Good Quantity",
        digits="Product Unit",
        readonly=True,
        copy=False,
        help="Of the goods that failed, how many are good and can go on.",
    )
    is_blocking = fields.Boolean("Blocks", compute="_compute_is_blocking")
    is_document_open = fields.Boolean(compute="_compute_is_document_open")

    # -- computes ------------------------------------------------------------------------------

    @api.depends("title", "name")
    def _compute_display_name(self):
        for check in self:
            check.display_name = " ".join(filter(None, [check.name, check.title]))

    @api.depends("tolerance_min", "tolerance_max")
    def _compute_has_limits(self):
        for check in self:
            check.has_limits = self._is_limited(
                check.tolerance_min, check.tolerance_max
            )

    @api.depends("point_id.note")
    def _compute_note(self):
        for check in self:
            note = check.point_id.note
            check.note = False if is_html_empty(note) else note

    @api.depends_context("lang")
    @api.depends("point_id.sample_percentage", "picking_id.move_ids.quantity")
    def _compute_sample(self):
        for check in self:
            check.sample = check._sample_text(*check._quantity())

    def _quantity(self):
        """What this check is about: how many, and their unit."""
        self.ensure_one()
        lines = self._lines()
        if not lines or not self.product_id:
            return 0, self.env["uom.uom"]
        return sum(lines.mapped("quantity_product_uom")), self.product_id.uom_id

    def _sample_text(self, quantity, uom):
        percentage = self.point_id.sample_percentage
        if quantity and self.point_id.frequency == "nth":
            test = self.point_id._nth_of(quantity, uom)
            return self.env._(
                "%(test)g of %(quantity)g %(unit)s",
                test=test,
                quantity=quantity,
                unit=uom.name,
            )
        if not quantity or not percentage or percentage >= 100:
            return False
        # Whole ones of a whole quantity: nobody tests half a bolt.
        rounding = 1 if float(quantity).is_integer() else uom.rounding
        test = float_round(
            quantity * percentage / 100,
            precision_rounding=rounding,
            rounding_method="UP",
        )
        return self.env._(
            "%(test)g of %(quantity)g %(unit)s",
            test=test,
            quantity=quantity,
            unit=uom.name,
        )

    @api.model
    def _number_text(self, value):
        """10.15, or 10,15 for who writes it that way. Never a thousands sign: in a measurement that is a mistake."""
        text = f"{value or 0:.6f}".rstrip("0").rstrip(".")
        lang = self.env["res.lang"]._get_data(code=self.env.lang or "en_US")
        return text.replace(".", lang.decimal_point or ".")

    def _limits_text(self):
        """10 to 10.2 mm"""
        self.ensure_one()
        if self.test_type != "measure" or not self.has_limits:
            return False
        return self.env._(
            "%(low)s to %(high)s %(unit)s",
            low=self._number_text(self.tolerance_min),
            high=self._number_text(self.tolerance_max),
            unit=self.norm_unit or "",
        ).strip()

    @api.depends("alert_ids")
    def _compute_alert_count(self):
        for check in self:
            check.alert_count = len(check.alert_ids)

    @api.depends(
        "state",
        "must_pass",
        "accepted_by_id",
        "replaced_by_id",
        "failure_location_id",
    )
    def _compute_is_blocking(self):
        for check in self:
            failed = (
                check.state == "fail"
                and check.must_pass
                and not check.accepted_by_id
                and not check.failure_location_id
            )
            check.is_blocking = not check.replaced_by_id and (
                check.state == "none" or failed
            )

    def _compute_is_document_open(self):
        for check in self:
            document = check.sudo()._document()
            check.is_document_open = not document or document.state not in (
                "done",
                "cancel",
            )

    # -- who may write what --------------------------------------------------------------------

    @api.model
    def _protected_fields(self):
        """What only the server writes, see the class."""
        return {
            "name",
            "title",
            "point_id",
            "company_id",
            "is_manual",
            "picking_id",
            "product_id",
            "move_line_id",
            "lot_name",
            "test_type",
            "norm",
            "norm_unit",
            "tolerance_min",
            "tolerance_max",
            "must_pass",
            "state",
            "measure",
            "has_measure",
            "picture",
            "additional_note",
            "user_id",
            "control_date",
            "failure_location_id",
            "accepted_by_id",
            "accepted_reason",
            "good_qty",
            "replaced_by_id",
        }

    @api.model
    def _result_fields(self):
        return {
            name
            for name in self._protected_fields()
            if name in self._fields and not self._fields[name].copy
        } - {"name", "is_manual"}

    def _take_defaults(self, vals_list):
        """`default_...` in the context goes past the values that `create` looks at. For who makes a check by hand they
        count as values, but never as a result; for the server itself they are not there: it says all it means."""
        given = {
            key.removeprefix("default_"): value
            for key, value in self.env.context.items()
            if key.startswith("default_")
        }
        if not self.env.su:
            hidden = self._result_fields() | {"name", "is_manual"}
            own = {k: v for k, v in given.items() if k in self._fields.keys() - hidden}
            vals_list = [{**own, **vals} for vals in vals_list]
        context = {
            key: value
            for key, value in self.env.context.items()
            if not key.startswith("default_")
        }
        return self.with_context(context), vals_list

    @api.model_create_multi
    def create(self, vals_list):
        self, vals_list = self._take_defaults(vals_list)
        for vals in vals_list:
            if not self.env.su:
                # Made by hand: a question, never an answer.
                for name in self._result_fields() & vals.keys():
                    if vals[name] and vals[name] != "none":
                        raise UserError(
                            self.env._("A new check has no result: use its buttons.")
                        )
                vals["is_manual"] = True
            point = self.env["pan.quality.point"].browse(vals.get("point_id"))
            if point:
                if self.env.su:
                    vals.update({**point._check_values(), **vals})
                else:
                    # What is asked is what the control point says, not who makes the check.
                    vals.update(point._check_values())
                vals.setdefault("company_id", point.company_id.id)
                # These are read at the control point.
                vals.pop("note", None)
                vals.pop("own_note", None)
            else:
                vals.update(self._by_hand_values(vals))
            if vals.get("name", "/") == "/":
                vals["name"] = (
                    self.env["ir.sequence"].sudo().next_by_code("pan.quality.check")
                    or "/"
                )
        return super().create(vals_list)

    @api.model
    def _by_hand_values(self, vals):
        """What follows from the values of a check without a control point."""
        return {}

    def write(self, vals):
        if not self.env.su and self._protected_fields() & vals.keys():
            raise UserError(
                self.env._("A check is only answered and changed with its buttons.")
            )
        return super().write(vals)

    @api.constrains("test_type", "tolerance_min", "tolerance_max")
    def _check_tolerance(self):
        for check in self:
            if (
                check.test_type == "measure"
                and check.tolerance_min > check.tolerance_max
            ):
                raise ValidationError(
                    self.env._("%s: the minimum is above the maximum.", check.title)
                )

    @api.ondelete(at_uninstall=False)
    def _unlink_only_by_hand_made(self):
        if not self.env.su and any(c.point_id or c.state != "none" for c in self):
            raise UserError(
                self.env._("Checks of a control point and given results stay.")
            )

    # -- the document --------------------------------------------------------------------------

    def _document(self):
        """The transfer or order this check holds back, if any."""
        self.ensure_one()
        return self.picking_id

    def _lines(self):
        """The move lines this check is about."""
        self.ensure_one()
        lines = self.sudo()._document_lines()
        if self.product_id:
            lines = lines.filtered(lambda line: line.product_id == self.product_id)
        if self.lot_name:
            return lines.filtered(lambda line: line._pan_lot_name() == self.lot_name)
        if self.point_id.measure_on == "line":
            return lines.filtered(
                lambda line: self.move_line_id in line | line.pan_split_from_id
            )
        return lines

    def _document_lines(self):
        return self.picking_id.move_line_ids

    def _processed_with(self, document):
        """What somebody has to be allowed to process, to answer a check of this document."""
        return document

    def _check_may_answer(self):
        """The one who may process the transfer or order may answer its checks."""
        self.ensure_one()
        self.check_access("read")
        document = self._document()
        if document:
            self._processed_with(document).check_access("write")
            document._pan_touch()
            if document.sudo().state in ("done", "cancel"):
                raise UserError(
                    self.env._("%s is closed already.", document.sudo().display_name)
                )
        elif not self.env.su and not self.env.user.has_group("pan_quality.group_user"):
            raise AccessError(self.env._("Only for users of Quality."))

    def _refuse_answered(self):
        self.ensure_one()
        check = self.sudo()
        if check.replaced_by_id:
            raise UserError(
                self.env._("%s was checked again in the meantime.", check.display_name)
            )
        if check.state != "none":
            states = dict(self._fields["state"]._description_selection(self.env))
            raise UserError(
                self.env._(
                    "%(check)s was answered already: %(state)s, by %(user)s.",
                    check=check.display_name,
                    state=states[check.state],
                    user=check._answered_by(),
                )
            )

    def _answered_by(self):
        return self.user_id.name or ""

    # -- screens -------------------------------------------------------------------------------

    def action_open_wizard(self):
        """Do these checks, one after the other."""
        checks = self.filtered(lambda c: c.state == "none").sorted(
            lambda c: (c.point_id.sequence, c.id)
        )
        if not checks:
            raise UserError(self.env._("There are no checks to do."))
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Quality Check"),
            "res_model": "pan.quality.check.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_check_ids": checks.ids,
                "default_check_id": checks[0].id,
            },
        }

    def action_open_accept(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Accept"),
            "res_model": "pan.quality.accept.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_check_id": self.id},
        }

    def action_open_reject(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Reject Picture"),
            "res_model": "pan.quality.reject.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_check_id": self.id},
        }

    def _alert_values(self):
        self.ensure_one()
        return {
            "check_id": self.id,
            "title": self.title,
            "team_id": self.team_id.id,
            "user_id": self.sudo().point_id.user_id.id,
            "partner_id": self.sudo().picking_id.partner_id.id,
            "product_id": self.product_id.id,
            "picking_id": self.picking_id.id,
            "company_id": self.company_id.id,
            "lot_name": self.lot_name,
        }

    def action_create_alert(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Quality Alert"),
            "res_model": "pan.quality.alert",
            "view_mode": "form",
            "context": {
                f"default_{name}": value
                for name, value in self._alert_values().items()
                if value
            },
        }

    def action_view_alerts(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "pan_quality.action_alert"
        )
        return dict(
            action,
            domain=[("check_id", "=", self.id)],
            context={"default_check_id": self.id},
        )
