# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import Command, fields
from odoo.tests import TransactionCase


class AnalysisCommon(TransactionCase):
    """A table takes 2 wood of 3.00 and 10 minutes at a saw of 60.00 an hour."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids += cls.env.ref("mrp.group_mrp_routings")
        cls.stock = cls.env["stock.warehouse"].search([], limit=1).lot_stock_id
        cls.category = cls.env["product.category"].create(
            {"name": "Average", "property_cost_method": "average"}
        )
        cls.wood = cls._product("Wood", standard_price=3)
        cls.table = cls._product("Table")
        cls.saw = cls.env["mrp.workcenter"].create({"name": "Saw", "costs_hour": 60})
        cls.bom = cls._bom(cls.table, cls.wood, cls.saw)
        cls._stock(cls.wood, cls.stock)
        cls.begin = fields.Datetime.now().replace(microsecond=0) - timedelta(days=2)

    @classmethod
    def _product(cls, name, **vals):
        return cls.env["product.product"].create(
            {"name": name, "is_storable": True, "categ_id": cls.category.id, **vals}
        )

    @classmethod
    def _stock(cls, product, location, quantity=1000, **vals):
        cls.env["stock.quant"]._update_available_quantity(
            product, location, quantity, **vals
        )

    @classmethod
    def _bom(cls, product, component, center, **vals):
        return cls.env["mrp.bom"].create(
            {
                "product_tmpl_id": product.product_tmpl_id.id,
                "bom_line_ids": [
                    Command.create({"product_id": component.id, "product_qty": 2})
                ],
                "operation_ids": [
                    Command.create(
                        {
                            "name": "Saw",
                            "workcenter_id": center.id,
                            "time_mode": "manual",
                            "time_cycle_manual": 10,
                        }
                    )
                ],
                **vals,
            }
        )

    @classmethod
    def _order(cls, quantity=5, product=None, **vals):
        order = cls.env["mrp.production"].create(
            {
                "product_id": (product or cls.table).id,
                "product_qty": quantity,
                **vals,
            }
        )
        order.action_confirm()
        order.action_assign()
        return order

    def _time(self, workorder, start, end, **vals):
        """Hours after the begin."""
        return self.env["mrp.workcenter.productivity"].create(
            {
                "workorder_id": workorder.id,
                "workcenter_id": workorder.workcenter_id.id,
                "date_start": self.begin + timedelta(hours=start),
                "date_end": self.begin + timedelta(hours=end),
                "loss_id": self.env.ref("mrp.block_reason7").id,
                "company_id": workorder.company_id.id,
                **vals,
            }
        )

    def _close(self, order, quantity=None, backorder=False):
        """Gives the backorder."""
        order.qty_producing = quantity or order.product_qty
        order._set_qty_producing()
        if backorder:
            order.with_context(
                skip_backorder=True, mo_ids_to_backorder=order.ids
            ).button_mark_done()
        else:
            order.with_context(skip_backorder=True).button_mark_done()
        self.assertEqual(order.state, "done")
        return order.production_group_id.production_ids - order

    def _line(self, order):
        line = self.env["pan.mrp.analysis"].browse(order.id)
        line.invalidate_recordset()
        return line

    def _compare(self, order, people=0):
        """Every amount with the overview of the order, to the cent."""
        report = (
            self.env["report.mrp.report_mo_overview"]
            .with_company(order.company_id)
            ._get_report_data(order.id)
        )
        line, currency = self._line(order), order.company_id.currency_id
        unit = order.product_uom_id._compute_quantity(
            1, order.product_id.uom_id, round=False
        )
        extras = report["extras"]
        for mine, theirs in (
            (line.component_cost, extras["total_real_cost_components"]),
            (line.operation_cost, extras["total_real_cost_operations"] - people),
            (line.byproduct_cost, report["byproducts"]["summary"]["real_cost"]),
            (line.total_cost, report["summary"]["real_cost"]),
            (line.unit_cost * unit, extras["unit_real_cost"]),
        ):
            self.assertEqual(currency.compare_amounts(mine, theirs), 0, (mine, theirs))
        self.assertAlmostEqual(
            line.duration, report["operations"]["summary"]["quantity"]
        )
        self.assertAlmostEqual(
            line.quantity_produced, report["summary"]["quantity"] * unit
        )
        # The breakdown divides by what was asked, also when less was made.
        made_all = order.qty_produced == order.product_qty
        for product in report["cost_breakdown"][:1] if made_all else []:
            self.assertAlmostEqual(
                line.unit_component_cost, product["unit_avg_cost_component"], 2
            )
        return line
