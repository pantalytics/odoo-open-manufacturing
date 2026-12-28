# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from functools import wraps

from odoo import Command, api, fields, models
from odoo.exceptions import UserError

from ..models.quality_check_answer import OutsideLimits

CLOSE = {"type": "ir.actions.act_window_close"}


def on_screen(method):
    """A button of the check that the screen shows. The dialog went on meanwhile, as with the second click of a double
    click: nothing is done, and the screen gets what is asked now."""

    @wraps(method)
    def button(self):
        self.ensure_one()
        shown = self.env.context.get("pan_shown")
        if shown and shown != self._shown():
            return self._reopen()
        return method(self)

    return button


class PanQualityCheckWizard(models.TransientModel):
    """The open checks of a document, one after the other."""

    _name = "pan.quality.check.wizard"
    _inherit = "pan.quality.dialog"
    _description = "Do Quality Checks"

    check_ids = fields.Many2many("pan.quality.check", string="Checks", required=True)
    check_id = fields.Many2one("pan.quality.check", required=True, readonly=True)
    phase = fields.Selection(
        [("ask", "Ask"), ("confirm", "Confirm"), ("failed", "Failed")],
        default="ask",
        readonly=True,
    )
    asked = fields.Text(readonly=True)
    result = fields.Char(readonly=True)
    position = fields.Char(compute="_compute_position")
    title = fields.Char(related="check_id.title", related_sudo=False)
    test_type = fields.Selection(related="check_id.test_type", related_sudo=False)
    note = fields.Html(related="check_id.note", related_sudo=False)
    has_worksheet = fields.Boolean(related="check_id.has_worksheet", related_sudo=False)
    worksheet_document_page = fields.Integer(
        related="check_id.worksheet_document_page", related_sudo=False
    )
    product_id = fields.Many2one(related="check_id.product_id", related_sudo=False)
    lot_name = fields.Char(related="check_id.lot_name", related_sudo=False)
    sample = fields.Char(related="check_id.sample", related_sudo=False)
    norm_unit = fields.Char(related="check_id.norm_unit", related_sudo=False)
    has_limits = fields.Boolean(related="check_id.has_limits", related_sudo=False)
    limits = fields.Char("Allowed", compute="_compute_limits")
    failure_message = fields.Html(
        related="check_id.failure_message", related_sudo=False
    )
    must_pass = fields.Boolean(related="check_id.must_pass", related_sudo=False)
    location_ids = fields.Many2many("stock.location", compute="_compute_location_ids")
    measure = fields.Float(digits=(16, 6))
    picture = fields.Image(max_width=1920, max_height=1920)
    additional_note = fields.Text("Note")
    failure_location_id = fields.Many2one(
        "stock.location", "Move to", domain="[('id', 'in', location_ids)]"
    )
    failed_qty = fields.Float("Failed Quantity", digits="Product Unit")
    failed_unit = fields.Char(compute="_compute_failed_unit")
    alert_ids = fields.Many2many(
        "pan.quality.alert", string="Alerts", compute="_compute_alert_ids"
    )
    failed_line_ids = fields.One2many(
        "pan.quality.check.wizard.lot", "wizard_id", "Failed Lots/Serial Numbers"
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
            points = self._read(wizard.check_id).point_id
            wizard.location_ids = points.failure_location_ids.sudo(self.env.su)

    @api.depends("check_id")
    def _compute_failed_unit(self):
        for wizard in self:
            check = self._read(wizard.check_id)
            unit = check._failed_product().uom_id if check else None
            wizard.failed_unit = unit.name if unit else False

    @api.depends("check_id.alert_ids")
    def _compute_alert_ids(self):
        for wizard in self:
            alerts = self._read(wizard.check_id).alert_ids
            wizard.alert_ids = alerts.sudo(self.env.su)

    def _shown(self):
        """What the buttons in the view send along."""
        return [self.check_id.id, self.phase]

    def _failed_values(self):
        """All of it, for who failed the check to make less."""
        there = self.check_id.sudo()._failed_from() if self.location_ids else {}
        by_lot = len(there) > 1 and False not in there
        return {
            "failed_qty": 0 if by_lot else sum(there.values()),
            "failed_line_ids": [Command.clear()]
            + [
                Command.create({"name": name, "quantity": qty, "failed_qty": qty})
                for name, qty in there.items()
                if by_lot
            ],
        }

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
        failed = self._failed_left()
        return failed._open_failed() if failed else CLOSE

    def _failed_left(self):
        """The failed checks that hold the document back, also those that failed before this dialog was opened.
        Not those whose goods are on another transfer by now: they have a check there."""
        checks = self._ordered().exists().sudo()
        for check in checks:
            if document := check._document():
                checks |= document.pan_check_ids.filtered(document._pan_still_has)
        # Of the others that failed the good ones were chosen already.
        return checks.filtered(
            lambda c: c.state == "fail" and c.is_blocking and not c.good_qty
        ).sudo(self.env.su)

    def _ask(self, check):
        return self._reopen(**self._ask_values(check))

    def _ask_values(self, check):
        return {
            "check_id": check.id,
            "phase": "ask",
            "asked": False,
            "result": False,
            "measure": 0,
            "picture": False,
            "additional_note": False,
            "failure_location_id": False,
        }

    def _answer_values(self):
        """What a type of check has more than a result, a measure, a picture and a note."""
        return {}

    def _give(self, result=None):
        confirmed = self.phase == "confirm"
        measure = None
        if self.test_type == "measure" and (result != "fail" or not self.has_limits):
            measure = self.measure
            if not measure and not confirmed:
                check = self.check_id
                if not self.has_limits:
                    # Nobody typed anything, or zero was measured: the field cannot tell.
                    unit = f"0 {self.norm_unit or ''}".strip()
                    return self._ask_confirm(
                        result, self.env._("You measured %s.", unit)
                    )
                if not check.tolerance_min <= 0 <= check.tolerance_max:
                    raise UserError(self.env._("%s: enter the measure.", self.title))
        try:
            state = self.check_id._answer(
                result,
                measure,
                self.picture,
                self.additional_note,
                confirmed=confirmed,
                **self._answer_values(),
            )
        except OutsideLimits as outside:
            return self._ask_confirm(result, str(outside))
        if state == "fail" and (
            self.must_pass or self.failure_message or self.location_ids
        ):
            return self._reopen(phase="failed", **self._failed_values())
        return self._next()

    @on_screen
    def action_pass(self):
        return self._answer_first("pass")

    def _ask_confirm(self, result, text):
        return self._reopen(phase="confirm", result=result, asked=text)

    @on_screen
    def action_correct_measure(self):
        return self._reopen(phase="ask")

    @on_screen
    def action_confirm_measure(self):
        if self.phase != "confirm":
            raise UserError(self.env._("%s: enter the measure.", self.title))
        return self._give(self.result)

    @on_screen
    def action_print(self):
        """Print the label; the browser passes the check after that."""
        return {
            "type": "ir.actions.client",
            "tag": "pan_quality_print_label",
            "params": {
                "report": self.check_id.action_print_label(),
                "wizard_id": self.id,
                "shown": self._shown(),
            },
        }

    @on_screen
    def action_fail(self):
        return self._answer_first("fail")

    def _answer_first(self, result):
        """Pass and Fail are never the yes to what was measured."""
        self.phase = "ask"
        return self._give(result)

    @on_screen
    def action_next(self):
        if self.failure_location_id:
            lines = self.failed_line_ids
            lots = {line.name: line.failed_qty for line in lines if line.failed_qty}
            if (lines and not lots) or (
                self.failed_unit and not lines and not self.failed_qty
            ):
                raise UserError(self.env._("%s: enter the quantity.", self.title))
            self.check_id._set_failure_location(
                self.failure_location_id,
                self.failed_qty if self.failed_unit else 0,
                None if all(x.failed_qty == x.quantity for x in lines) else lots,
            )
        return self._next()

    @on_screen
    def action_check_again(self):
        again = self.check_id.action_check_again()
        self.check_ids |= again
        return self._ask(again)

    @on_screen
    def action_create_alert(self):
        """Filled in, and the dialog goes on: there can be more checks."""
        self.check_id._create_alerts()
        return self._reopen()


class PanQualityCheckWizardLot(models.TransientModel):
    _name = "pan.quality.check.wizard.lot"
    _inherit = "pan.quality.dialog"
    _description = "Failed Lot or Serial Number"

    wizard_id = fields.Many2one("pan.quality.check.wizard", ondelete="cascade")
    name = fields.Char("Lot/Serial Number", required=True, readonly=True)
    quantity = fields.Float(digits="Product Unit", readonly=True)
    failed_qty = fields.Float("Failed Quantity", digits="Product Unit")


class PanQualityAcceptWizard(models.TransientModel):
    _name = "pan.quality.accept.wizard"
    _inherit = "pan.quality.dialog"
    _description = "Accept a Failed Quality Check"

    check_id = fields.Many2one("pan.quality.check", required=True, readonly=True)
    reason = fields.Text(required=True)

    def action_accept(self):
        self.check_id._accept(self.reason)
        return CLOSE
