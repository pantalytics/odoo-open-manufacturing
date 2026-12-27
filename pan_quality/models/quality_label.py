# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError

REPORT_TYPES = [("pdf", "PDF"), ("zpl", "ZPL")]


class PanQualityPoint(models.Model):
    _inherit = "pan.quality.point"

    test_report_type = fields.Selection(
        REPORT_TYPES, "Report Type", required=True, default="pdf"
    )

    @api.model
    def _check_values_names(self):
        return [*super()._check_values_names(), "test_report_type"]


class PanQualityCheck(models.Model):
    """A check that prints the label of the product or lot it is about, with the labels of Odoo itself."""

    _inherit = "pan.quality.check"

    test_report_type = fields.Selection(
        REPORT_TYPES, "Report Type", required=True, default="pdf"
    )
    label_made = fields.Boolean(readonly=True, copy=False)

    @api.model
    def _protected_fields(self):
        return super()._protected_fields() | {"test_report_type", "label_made"}

    def _judge(self, result=None, measure=None, picture=None):
        if self.test_type != "print_label":
            return super()._judge(result, measure, picture)
        if not self.label_made:
            raise UserError(self.env._("%s: print the label first.", self.title))
        return "pass"

    def action_print_label(self):
        """The label, for the browser to download or a printer to take. Also again, after the check was passed."""
        self.ensure_one()
        self.check_access("read")
        check = self.sudo()
        if check.test_type != "print_label":
            raise UserError(self.env._("%s prints no label.", check.display_name))
        if check.state == "none":
            self._check_may_answer()
        action = self._label_action()
        if check.state == "none":
            check.label_made = True
        return action

    def _label_rows(self):
        """What gets a label: (product, lot, lot name, quantity in the unit of the product)."""
        return [
            (
                line.product_id,
                line.lot_id,
                line._pan_lot_name(),
                line.quantity_product_uom,
            )
            for line in self._lines()
            if line.quantity > 0
        ]

    def _label_action(self):
        rows = self._label_rows()
        for product, _lot, name, _quantity in rows:
            if product.tracking != "none" and not name:
                raise UserError(
                    self.env._(
                        "%s: enter the lot or serial number first.",
                        product.display_name,
                    )
                )
        if not rows:
            raise UserError(self.env._("%s: there is nothing to label.", self.title))
        kind = self.sudo()._document().picking_type_id
        if all(lot for _product, lot, _name, _quantity in rows):
            return self._lot_labels(rows, kind.lot_label_format or "")
        return self._product_labels(rows, kind.product_label_format or "")

    @api.model
    def _label_count(self, product, quantity):
        """One per unit; of what is weighed or measured there is one, as Odoo does it."""
        unit = self.env.ref("uom.product_uom_unit")
        if not product.uom_id._has_common_reference(unit):
            return 1
        return max(int(quantity), 1)

    def _lot_labels(self, rows, usual):
        """One per lot, or one per unit where the operation type says so."""
        lots = []
        for product, lot, _name, quantity in rows:
            if usual.endswith("_units"):
                lots += [lot.id] * self._label_count(product, quantity)
            elif lot.id not in lots:
                lots.append(lot.id)
        report = "stock.action_report_lot_label"
        if self.test_report_type == "zpl":
            report = "stock.label_lot_template"
        return self.env.ref(report).report_action(lots, config=False)

    def _product_labels(self, rows, usual):
        """Also of a lot that is only a name until the goods are in. The layout is that of the operation type, when it
        is of the right kind."""
        zpl = self.test_report_type == "zpl"
        if not usual or usual.startswith("zpl") != zpl:
            usual = "zpl" if zpl else "2x7xprice"
        plain, named = defaultdict(int), defaultdict(list)
        for product, _lot, name, quantity in rows:
            count = self._label_count(product, quantity)
            if name:
                named[product.id].append((name, count))
            else:
                plain[product.id] += count
        layout = self.env["product.label.layout"].create(
            {
                "product_ids": [(6, 0, [*{*plain, *named}])],
                "print_format": usual,
            }
        )
        report, data = layout._prepare_report_data()
        data.update(quantity_by_product=dict(plain), custom_barcodes=dict(named))
        return self.env.ref(report).report_action(None, data=data, config=False)
