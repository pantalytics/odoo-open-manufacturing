# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError

CLOSE = {"type": "ir.actions.act_window_close"}


class PanQualityCheckWizard(models.TransientModel):
    """The open checks of a document, one after the other."""

    _name = "pan.quality.check.wizard"
    _description = "Do Quality Checks"

    check_ids = fields.Many2many("pan.quality.check", string="Checks", required=True)
    check_id = fields.Many2one("pan.quality.check", required=True, readonly=True)
    phase = fields.Selection(
        [("ask", "Ask"), ("failed", "Failed")], default="ask", readonly=True
    )
    position = fields.Char(compute="_compute_position")
    title = fields.Char(related="check_id.title")
    test_type = fields.Selection(related="check_id.test_type")
    note = fields.Html(related="check_id.note")
    has_worksheet = fields.Boolean(related="check_id.has_worksheet")
    worksheet_document_page = fields.Integer(related="check_id.worksheet_document_page")
    product_id = fields.Many2one(related="check_id.product_id")
    lot_name = fields.Char(related="check_id.lot_name")
    sample = fields.Char(related="check_id.sample")
    norm_unit = fields.Char(related="check_id.norm_unit")
    limits = fields.Char("Allowed", compute="_compute_limits")
    failure_message = fields.Html(related="check_id.failure_message")
    must_pass = fields.Boolean(related="check_id.must_pass")
    location_ids = fields.Many2many(
        "stock.location", compute="_compute_location_ids", compute_sudo=True
    )
    measure = fields.Float(digits=(16, 6))
    picture = fields.Image(max_width=1920, max_height=1920)
    additional_note = fields.Text("Note")
    failure_location_id = fields.Many2one(
        "stock.location", "Move to", domain="[('id', 'in', location_ids)]"
    )

    @api.depends_context("lang")
    @api.depends("check_id", "check_ids")
    def _compute_position(self):
        for wizard in self:
            checks = wizard._ordered().ids
            current = wizard.check_id.id
            place = checks.index(current) + 1 if current in checks else 1
            wizard.position = self.env._(
                "%(number)s of %(total)s", number=place, total=len(checks) or 1
            )

    def _ordered(self):
        return self.check_ids.filtered(lambda c: not c.replaced_by_id).sorted(
            lambda c: (c.point_id.sequence, c.id)
        )

    @api.depends("check_id")
    def _compute_limits(self):
        for wizard in self:
            wizard.limits = wizard.check_id._limits_text()

    @api.depends("check_id")
    def _compute_location_ids(self):
        for wizard in self:
            wizard.location_ids = wizard.check_id.point_id.failure_location_ids

    def _reopen(self, **vals):
        self.write(vals)
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Quality Check"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def _next(self):
        """The next open check of the list, or close."""
        todo = self._ordered().exists().filtered(lambda c: c.state == "none")
        if todo:
            return self._ask(todo[0])
        failed = self._ordered().filtered(lambda c: c.is_blocking and c.state == "fail")
        return failed._open_failed() if failed else CLOSE

    def _ask(self, check):
        return self._reopen(
            check_id=check.id,
            phase="ask",
            measure=0,
            picture=False,
            additional_note=False,
            failure_location_id=False,
        )

    def _give(self, result=None):
        self.ensure_one()
        measure = None
        if self.test_type == "measure" and result != "fail":
            measure = self.measure
            check = self.check_id
            if not measure and not check.tolerance_min <= 0 <= check.tolerance_max:
                raise UserError(self.env._("%s: enter the measure.", self.title))
        state = self.check_id._answer(
            result, measure, self.picture, self.additional_note
        )
        if state == "fail" and (
            self.must_pass or self.failure_message or self.location_ids
        ):
            return self._reopen(phase="failed")
        return self._next()

    def action_pass(self):
        return self._give("pass")

    def action_print(self):
        """Print the label; the browser passes the check after that."""
        self.ensure_one()
        return {
            "type": "ir.actions.client",
            "tag": "pan_quality_print_label",
            "params": {
                "report": self.check_id.action_print_label(),
                "wizard_id": self.id,
            },
        }

    def action_fail(self):
        return self._give("fail")

    def action_next(self):
        if self.failure_location_id:
            self.check_id._set_failure_location(self.failure_location_id)
        return self._next()

    def action_check_again(self):
        again = self.check_id.action_check_again()
        self.check_ids |= again
        return self._ask(again)

    def action_create_alert(self):
        return self.check_id.action_create_alert()


class PanQualityAcceptWizard(models.TransientModel):
    _name = "pan.quality.accept.wizard"
    _description = "Accept a Failed Quality Check"

    check_id = fields.Many2one("pan.quality.check", required=True, readonly=True)
    reason = fields.Text(required=True)

    def action_accept(self):
        self.check_id._accept(self.reason)
        return CLOSE
