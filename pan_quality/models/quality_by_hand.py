# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import is_html_empty


class PanQualityCheck(models.Model):
    """A check made by hand has its own instructions. Those of a control point are read there, in the language of who
    reads them."""

    _inherit = "pan.quality.check"

    note = fields.Html(inverse="_inverse_note")
    own_note = fields.Html("Own Instructions")
    reason = fields.Html("Notes")

    @api.depends("own_note")
    def _compute_note(self):
        super()._compute_note()
        for check in self:
            if not check.point_id and not is_html_empty(check.own_note):
                check.note = check.own_note

    def _inverse_note(self):
        for check in self:
            check.own_note = check.note

    def write(self, vals):
        if not self.env.su and {"note", "own_note"} & vals.keys():
            if any(check.point_id or check.state != "none" for check in self):
                raise UserError(
                    self.env._(
                        "Only an open check made by hand has its own instructions."
                    )
                )
        return super().write(vals)


class PanQualityDocument(models.AbstractModel):
    """A check that somebody asks for. Who may process the transfer or order can make one here, and has no other right
    to make checks."""

    _inherit = "pan.quality.document"

    def action_pan_create_check(self, **more):
        self.ensure_one()
        self._pan_check_by_hand()
        products = self._pan_by_hand_products()
        values = {
            **self._pan_check_link(),
            "team_id": self.env["pan.quality.team"]._usual(self.company_id).id,
            "product_id": products.id if len(products) == 1 else False,
            **more,
        }
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Quality Check"),
            "res_model": "pan.quality.new.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {f"default_{name}": v for name, v in values.items() if v},
        }

    def _pan_check_by_hand(self):
        self.check_access("write")
        if self.state in ("done", "cancel"):
            raise UserError(self.env._("%s is closed already.", self.display_name))

    def _pan_by_hand_products(self):
        """What a check by hand on this document can be about."""
        return self.env["product.product"]

    def _pan_lot_names(self, product):
        """The lots and serial numbers of a product on this document."""
        return set()

    @api.model
    def _pan_by_hand_fields(self):
        """What somebody chooses who makes a check without a control point."""
        return {
            "title",
            "test_type",
            "team_id",
            "norm",
            "norm_unit",
            "tolerance_min",
            "tolerance_max",
            "must_pass",
            "template_id",
            "test_report_type",
        }

    def _pan_on_demand(self, product=None, extra=None):
        """The plan of the control points that are on demand, for this product. `extra`: only with these values."""
        extra = extra or {}
        return [
            row
            for row in self.sudo()._pan_plan(on_demand=True)
            if (not product or not row[1] or row[1] == product)
            and extra.items() <= row[4].items()
        ]

    def _pan_make_check(self, values, product=None, lot_name=False, extra=None):
        """With `point_id` in `values`: the checks that control point asks for. Else one check, with what is in
        `values`."""
        self.ensure_one()
        self._pan_check_by_hand()
        self._pan_touch()
        product = product or self.env["product.product"]
        wrong = product - self._pan_by_hand_products()
        if wrong or (lot_name and lot_name not in self._pan_lot_names(product)):
            raise UserError(
                self.env._(
                    "%(product)s is not on %(document)s.",
                    product=wrong.display_name or lot_name,
                    document=self.display_name,
                )
            )
        point = self.env["pan.quality.point"].sudo().browse(values.get("point_id"))
        if point:
            rows = self._pan_by_point(point, product, lot_name, extra)
        else:
            own = {n: v for n, v in values.items() if n in self._pan_by_hand_fields()}
            rows = [
                {
                    **own,
                    **(extra or {}),
                    "own_note": values.get("note"),
                    "product_id": product.id,
                    "lot_name": lot_name,
                }
            ]
        common = {
            **self._pan_check_link(),
            "company_id": self.company_id.id,
            "is_manual": True,
            "reason": values.get("reason"),
        }
        checks = self.env["pan.quality.check"].sudo()
        return checks.create([{**common, **row} for row in rows]).sudo(self.env.su)

    def _pan_by_point(self, point, product, lot_name, extra):
        rows = [
            {
                **more,
                "point_id": point.id,
                "product_id": about.id,
                "move_line_id": line.id if line else False,
                "lot_name": lot,
            }
            for one, about, line, lot, more in self._pan_on_demand(product, extra)
            if one == point and lot_name in (False, lot)
        ]
        if not rows:
            raise UserError(
                self.env._(
                    "%(point)s has nothing to check on %(document)s.",
                    point=point.exists().display_name or self.env._("Control Point"),
                    document=lot_name or product.display_name or self.display_name,
                )
            )
        return rows


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _pan_by_hand_products(self):
        return self.move_ids.filtered(lambda m: m.state != "cancel").product_id

    def _pan_lot_names(self, product):
        lines = self.move_line_ids.filtered(lambda x: x.product_id == product)
        return {line._pan_lot_name() for line in lines} - {False}

    def _create_backorder(self, backorder_moves=None):
        """A check made by hand goes along with its product: no plan makes it again."""
        backorders = super()._create_backorder(backorder_moves=backorder_moves)
        for backorder in backorders.sudo():
            old = backorder.backorder_id
            left = (
                backorder.move_ids.product_id
                - old.move_ids.filtered(
                    lambda m: m.quantity > 0 and m.state != "cancel"
                ).product_id
            )
            old.pan_check_ids.filtered(
                lambda c, left=left: (
                    c.is_manual and c.state == "none" and c.product_id in left
                )
            ).picking_id = backorder
        return backorders
