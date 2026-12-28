# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class ReportMrpReportMoOverview(models.AbstractModel):
    _inherit = "report.mrp.report_mo_overview"

    def _get_report_data(self, production_id):
        """Who may not see what people cost gets no planned cost of them either: the columns compare the same."""
        if not self.env["mrp.workorder"]._pan_sees_labour():
            self = self.with_context(pan_without_people=True)
        return super()._get_report_data(production_id)

    def _get_finished_operation_data(self, production, level=0, current_index=False):
        """A line for the people under every work order, for who may see what they cost."""
        data = super()._get_finished_operation_data(production, level, current_index)
        if not production.workorder_ids._pan_sees_labour():
            return data
        currency = (production.company_id or self.env.company).currency_id
        details, total, total_expected = [], 0.0, 0.0
        for workorder, line in zip(
            production.workorder_ids, data["details"], strict=True
        ):
            details.append(line)
            cost = workorder._pan_labour_cost()
            expected = (
                workorder.duration_expected / 60 * workorder._pan_planned_per_hour()
                if workorder.duration_expected
                else cost
            )
            if currency.is_zero(cost) and currency.is_zero(expected):
                continue
            hours = (
                workorder.duration_expected / 60
                if workorder._should_estimate_cost()
                else workorder._pan_labour()[0]
            )
            bom_cost = line["bom_cost"]
            if bom_cost is not False:
                operation = workorder.operation_id.with_context(
                    product=production.product_id,
                    quantity=production.product_qty,
                    unit=production.product_uom_id,
                )
                bom_cost = currency.round(operation._pan_people_cost())
                line["bom_cost"] = currency.round(line["bom_cost"] - bom_cost)
            total += cost
            total_expected += expected
            details.append(
                {
                    **line,
                    "index": f"{line['index']}E",
                    "name": self.env._(
                        "%s: Employee Cost", workorder.workcenter_id.display_name
                    ),
                    "quantity": hours,
                    "unit_cost": cost / hours if hours else 0.0,
                    "mo_cost": currency.round(expected),
                    "bom_cost": bom_cost,
                    "real_cost": currency.round(cost),
                    "real_cost_decorator": self._get_comparison_decorator(
                        expected, cost, currency.rounding
                    ),
                }
            )
        summary = data["summary"]
        summary["mo_cost"] += total_expected
        summary["real_cost"] += total
        summary["real_cost_decorator"] = self._get_comparison_decorator(
            summary["mo_cost"], summary["real_cost"], currency.rounding
        )
        return {"summary": summary, "details": details}

    def _get_mo_summary(self, production, *args):
        """The unit cost of what was made has the people in it. Who may not see their cost gets it of what the report
        does show."""
        summary = super()._get_mo_summary(production, *args)
        workorders = production.workorder_ids
        if production.state == "done" and not workorders._pan_sees_labour():
            hidden = sum(w._pan_labour_cost() for w in workorders)
            if not summary["currency"].is_zero(hidden):
                quantity = summary["quantity"] or 1
                summary["unit_cost"] = summary["real_cost"] / quantity
        return summary
