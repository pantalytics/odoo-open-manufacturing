# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import Command, fields
from odoo.addons.pan_shop_floor.tests.common import ShopFloorCommon


class LabourCommon(ShopFloorCommon):
    """A table takes 2 wood of 1.00. An hour at the saw is 60.00, of Ann 30.00 and of Bob 20.00. Painting is free."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ann, cls.bob = cls.env["hr.employee"].create(
            [
                {"name": "Ann", "hourly_cost": 30, "barcode": "BADGE1"},
                {"name": "Bob", "hourly_cost": 20, "barcode": "BADGE2"},
            ]
        )
        cls.saw_center.write({"costs_hour": 60, "pan_employee_cost": True})
        category = cls.env["product.category"].create(
            {"name": "Average", "property_cost_method": "average"}
        )
        (cls.wood | cls.table).categ_id = category
        cls.wood.standard_price = 1
        cls.begin = fields.Datetime.now().replace(microsecond=0) - timedelta(days=2)

    def _time(self, workorder, employee, start, end, **vals):
        """Hours after the begin."""
        return self.env["mrp.workcenter.productivity"].create(
            {
                "workorder_id": workorder.id,
                "workcenter_id": workorder.workcenter_id.id,
                "pan_employee_id": employee and employee.id,
                "date_start": self.begin + timedelta(hours=start),
                "date_end": self.begin + timedelta(hours=end),
                "loss_id": self.env.ref("mrp.block_reason7").id,
                **vals,
            }
        )

    def _close(self, order, quantity=None):
        order.qty_producing = quantity or order.product_qty
        order._set_qty_producing()
        order.with_context(skip_backorder=True).button_mark_done()
        self.assertEqual(order.state, "done")
        return order.move_finished_ids

    def _entry_of_labour(self, **vals):
        """An hour of the press at 60.00 and of Cor at 30.00, in a company with accounts: the journal entry."""
        company = self.env["res.company"].create({"name": "With accounts"})
        self.env["account.chart.template"]._load(
            "generic_coa", company, install_demo=False
        )
        self.env.user.company_ids |= company
        env = self.env(context=dict(self.env.context, allowed_company_ids=company.ids))
        table = self.table.with_env(env)
        account = env["account.account"].create(
            {"name": "Production", "code": "100199", "account_type": "asset_current"}
        )
        table.categ_id.write(
            {"property_cost_method": "average", "property_valuation": "real_time"}
        )
        table.property_stock_production.valuation_account_id = account
        self.wood.with_env(env).standard_price = 1
        center = env["mrp.workcenter"].create(
            {"name": "Press", "costs_hour": 60, "pan_employee_cost": True, **vals}
        )
        ann = env["hr.employee"].create({"name": "Cor", "hourly_cost": 30})
        operation = {"name": "Pressing", "workcenter_id": center.id}
        bom = self._bom(
            table, company_id=company.id, operation_ids=[Command.create(operation)]
        )
        order = env["mrp.production"].create(
            {"product_id": table.id, "product_qty": 5, "bom_id": bom.id}
        )
        order.action_confirm()
        self._time(order.workorder_ids, ann, 0, 1, company_id=company.id)
        self._close(order)
        value = 10 + 60 + (vals.get("pan_cost_per_employee") or 30)
        self.assertAlmostEqual(order.move_finished_ids.value, value)
        return env["account.move"].search([("ref", "=", f"{order.name} - Labour")])
