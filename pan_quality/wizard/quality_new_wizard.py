# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError

from ..models.quality_label import REPORT_TYPES
from ..models.quality_point import TEST_TYPES


class PanQualityNewWizard(models.TransientModel):
    """A check by hand, for who processes the transfer or order."""

    _name = "pan.quality.new.wizard"
    _inherit = "pan.quality.dialog"
    _description = "New Quality Check"

    picking_id = fields.Many2one("stock.picking", "Transfer", readonly=True)
    company_id = fields.Many2one("res.company", compute="_compute_company_id")
    point_ids = fields.Many2many("pan.quality.point", compute="_compute_point_ids")
    point_id = fields.Many2one(
        "pan.quality.point", "Control Point", domain="[('id', 'in', point_ids)]"
    )
    product_ids = fields.Many2many(
        "product.product", string="Products", compute="_compute_product_ids"
    )
    product_id = fields.Many2one(
        "product.product", "Product", domain="[('id', 'in', product_ids)]"
    )
    has_lots = fields.Boolean(compute="_compute_has_lots")
    lot_name = fields.Char("Lot/Serial Number")
    team_id = fields.Many2one(
        "pan.quality.team",
        "Team",
        domain="[('company_id', 'in', [False, company_id])]",
    )
    title = fields.Char()
    test_type = fields.Selection(TEST_TYPES, "Type", required=True, default="pass_fail")
    norm = fields.Float(digits=(16, 6))
    norm_unit = fields.Char("Unit of Measure", default="mm")
    tolerance_min = fields.Float("Minimum", digits=(16, 6))
    tolerance_max = fields.Float("Maximum", digits=(16, 6))
    must_pass = fields.Boolean(default=True)
    test_report_type = fields.Selection(
        REPORT_TYPES, "Report Type", required=True, default="pdf"
    )
    template_id = fields.Many2one(
        "pan.quality.template",
        "Worksheet Template",
        domain="[('company_id', 'in', [False, company_id])]",
    )
    note = fields.Html("Instructions")
    reason = fields.Html("Notes")

    @api.model
    def _document_fields(self):
        """Where a check can be made, the closest first."""
        return ["picking_id"]

    def _document(self):
        for name in self._document_fields():
            if self[name]:
                return self[name]
        raise UserError(self.env._("Choose a transfer or order."))

    @api.depends(lambda self: self._document_fields())
    def _compute_company_id(self):
        for wizard in self:
            wizard.company_id = wizard._document().company_id

    @api.depends(lambda self: [*self._document_fields(), "product_id"])
    def _compute_point_ids(self):
        for wizard in self:
            document = wizard._document()
            document.check_access("read")
            points = self.env["pan.quality.point"].sudo()
            for row in document._pan_on_demand(wizard.product_id):
                points |= row[0]
            wizard.point_ids = points.sudo(self.env.su)

    @api.depends(lambda self: self._document_fields())
    def _compute_product_ids(self):
        for wizard in self:
            wizard.product_ids = wizard._document()._pan_by_hand_products()

    @api.depends("product_id")
    def _compute_has_lots(self):
        for wizard in self:
            document, product = wizard._document(), wizard.product_id
            wizard.has_lots = bool(product and document._pan_lot_names(product))

    @api.onchange("norm")
    def _onchange_norm(self):
        if not self.tolerance_max:
            self.tolerance_max = self.norm
        if not self.tolerance_min:
            self.tolerance_min = self.norm

    @api.onchange("product_id")
    def _onchange_product_id(self):
        self.lot_name = False
        if self.point_id and self.point_id._origin not in self.point_ids._origin:
            self.point_id = False

    def action_create(self):
        """Make it, and open it."""
        self.ensure_one()
        document = self._document()
        names = document._pan_by_hand_fields() | {"point_id", "note", "reason"}
        values = {
            name: self[name].id if self._fields[name].relational else self[name]
            for name in names
        }
        if not self.point_id and not (self.title or "").strip():
            raise UserError(self.env._("Give a title."))
        lot_name = (self.lot_name or "").strip() or False
        checks = document._pan_make_check(values, self.product_id, lot_name)
        return checks.action_open_wizard()


class PanQualityRejectWizard(models.TransientModel):
    _name = "pan.quality.reject.wizard"
    _inherit = "pan.quality.dialog"
    _description = "Reject the Picture of a Quality Check"

    check_id = fields.Many2one("pan.quality.check", required=True, readonly=True)
    picture = fields.Image(related="check_id.picture", related_sudo=False)
    reason = fields.Text(required=True)

    def action_reject(self):
        """What can be done after it: as for any failed check, or only an alert when the goods are gone already."""
        self.ensure_one()
        check = self.check_id
        check._reject_picture(self.reason)
        if not check.is_document_open:
            return check._open_failed()
        wizard = self.env["pan.quality.check.wizard"].create(
            {"check_id": check.id, "check_ids": [(4, check.id)]}
        )
        return wizard._reopen(phase="failed", **wizard._failed_values())
