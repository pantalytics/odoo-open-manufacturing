# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import Command, api, fields, models
from odoo.exceptions import UserError


class PanQualityCheck(models.Model):
    _inherit = "pan.quality.check"

    def _open_failed(self):
        """What holds this back, who can let it through, and what can be done now."""
        wizard = self.env["pan.quality.failed.wizard"].create(
            {"line_ids": [Command.create({"check_id": check.id}) for check in self]}
        )
        return wizard._open()

    def _create_alerts(self):
        """One for each of these without one, filled in: where the goods come from is known."""
        for check in self:
            check.check_access("read")
            if not check.sudo().alert_ids:
                values = {k: v for k, v in check._alert_values().items() if v}
                self.env["pan.quality.alert"].create(values)


class PanQualityFailedWizard(models.TransientModel):
    _name = "pan.quality.failed.wizard"
    _inherit = "pan.quality.dialog"
    _description = "Failed Quality Checks"

    line_ids = fields.One2many("pan.quality.failed.line", "wizard_id")
    who = fields.Char("Can Accept", compute="_compute_who")
    picking_id = fields.Many2one("stock.picking", compute="_compute_picking_id")
    is_open = fields.Boolean(compute="_compute_is_open")
    has_rest = fields.Boolean(compute="_compute_has_rest")
    alert_count = fields.Integer(compute="_compute_alert_count")
    needs_alert = fields.Boolean(compute="_compute_alert_count")

    @api.depends("line_ids")
    def _compute_who(self):
        """By name: a message that says a quality manager has to do it helps nobody who does not know who that is."""
        managers = self.env.ref("pan_quality.group_manager").sudo().all_user_ids
        for wizard in self:
            company = self._read(wizard.line_ids.check_id).company_id
            users = managers.filtered(
                lambda u, c=company: u.active and not u.share and c <= u.company_ids
            )
            wizard.who = ", ".join(users.sorted("name")[:5].mapped("name"))

    @api.depends("line_ids")
    def _compute_is_open(self):
        """Whether there is something left to let through."""
        for wizard in self:
            checks = self._read(wizard.line_ids.check_id)
            wizard.is_open = any(checks.mapped("is_document_open"))

    @api.depends("line_ids")
    def _compute_picking_id(self):
        for wizard in self:
            pickings = self._read(wizard.line_ids.check_id).picking_id
            wizard.picking_id = len(pickings) == 1 and pickings.sudo(self.env.su)

    @api.depends("line_ids.good_qty")
    def _compute_has_rest(self):
        """Whether there is something that did not fail."""
        for wizard in self:
            picking = wizard.picking_id.sudo()
            checks = self._read(wizard.line_ids.check_id)
            wizard.has_rest = bool(
                picking
                and picking.state not in ("done", "cancel")
                and all(check.product_id for check in checks)
                and any(
                    move.quantity > 0 and move.state not in ("done", "cancel")
                    for move in picking.move_ids
                )
            )

    @api.depends("line_ids.check_id.alert_ids")
    def _compute_alert_count(self):
        for wizard in self:
            checks = self._read(wizard.line_ids.check_id)
            wizard.alert_count = len(checks.alert_ids)
            wizard.needs_alert = any(not check.alert_ids for check in checks)

    def _open(self):
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Failed Quality Checks"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_create_alerts(self):
        self.line_ids.check_id._create_alerts()
        return self._open()

    def action_view_alerts(self):
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "pan_quality.action_alert"
        )
        alerts = self.line_ids.check_id.sudo().alert_ids
        return dict(action, domain=[("id", "in", alerts.ids)], context={})

    def action_rest(self):
        """Validate without what failed. That is on the backorder, with a check of its own."""
        self.ensure_one()
        picking = self.picking_id.sudo(False)
        if not self.has_rest:
            raise UserError(self.env._("Nothing else is on this transfer."))
        picking.check_access("write")
        lines = picking.move_ids.filtered(
            lambda m: m.state not in ("done", "cancel")
        ).move_line_ids.filtered(lambda x: x.quantity > 0)
        # When something was picked, only that was meant to go now.
        now = lines.filtered("picked") or lines
        if ask := self._ask_others(picking, now):
            return ask
        failed = lines.browse()
        for line in self.line_ids:
            failed |= line._keep_good(now)
        now -= failed
        if not now:
            raise UserError(self.env._("Nothing else is on this transfer."))
        (lines - now).picked = False
        now.picked = True
        return picking.with_context(skip_backorder=True).button_validate()

    def _ask_others(self, picking, now):
        """Other checks hold the rest back: those first, before anything is written. The failed ones come in this
        dialog, that keeps what was typed."""
        mine = self.line_ids.check_id
        behind = now.browse()
        for line in self.line_ids.filtered(lambda x: not x.good_qty):
            behind |= line.check_id._lines()
        rest = now - behind
        others = picking.sudo()._pan_checks_of(now.move_id) - mine
        others = others.filtered(lambda c: c.is_blocking and c._lines() & rest)
        if any(check.state == "none" for check in others):
            return picking._pan_ask_checks(others)
        if others:
            self.line_ids = [Command.create({"check_id": c.id}) for c in others]
            return self._open()
        return False


class PanQualityFailedLine(models.TransientModel):
    _name = "pan.quality.failed.line"
    _inherit = "pan.quality.dialog"
    _description = "Failed Quality Check"

    wizard_id = fields.Many2one("pan.quality.failed.wizard", ondelete="cascade")
    check_id = fields.Many2one(
        "pan.quality.check", "Check", required=True, readonly=True
    )
    product_id = fields.Many2one(related="check_id.product_id", related_sudo=False)
    lot_name = fields.Char(related="check_id.lot_name", related_sudo=False)
    quantity = fields.Float(digits="Product Unit", compute="_compute_quantity")
    good_qty = fields.Float("Good Quantity", digits="Product Unit")

    @api.depends("check_id")
    def _compute_quantity(self):
        for line in self:
            check = self._read(line.check_id)
            line.quantity = check._quantity()[0] if check else 0

    def _keep_good(self, now):
        """Leave the good ones on the lines of this check; gives the lines that stay behind."""
        self.ensure_one()
        check = self.check_id
        unit = check.product_id.uom_id
        lines = now & check._lines().sudo(False)
        total = sum(lines.mapped("quantity_product_uom"))
        if self.good_qty < 0 or (lines and unit.compare(self.good_qty, total) >= 0):
            raise UserError(
                self.env._(
                    "%(product)s: fewer than %(total)s are good.",
                    product=check.product_id.display_name,
                    total=f"{total:g} {unit.name}",
                )
            )
        check._set_good(self.good_qty)
        left, behind = self.good_qty, lines.browse()
        for line in lines:
            if unit.compare(left, 0) <= 0:
                behind |= line
            elif unit.compare(line.quantity_product_uom, left) > 0:
                line.move_id._pan_count_in_pieces()
                line._pan_keep(left)
                left = 0
            else:
                left -= line.quantity_product_uom
        return behind

    def action_open(self):
        self.ensure_one()
        return self.check_id.get_formview_action()

    def action_accept(self):
        self.ensure_one()
        return self.check_id.action_open_accept()
