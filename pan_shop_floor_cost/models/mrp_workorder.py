# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from collections import defaultdict

from odoo import api, fields, models


class MrpWorkorder(models.Model):
    _inherit = "mrp.workorder"

    pan_employee_costs_hour = fields.Float(
        "Employee Cost per Hour",
        copy=False,
        readonly=True,
        groups="hr.group_hr_user",
        help="What the operators cost in an hour of this work order when its manufacturing order was closed.",
    )
    pan_planned_costs_hour = fields.Float(
        "Planned Employee Cost per Hour",
        copy=False,
        readonly=True,
        groups="hr.group_hr_user",
        help="What people were planned to cost in an hour of this work order when its manufacturing order was closed.",
    )

    def _prepare_timeline_vals(self, duration, date_start, date_end=False):
        vals = super()._prepare_timeline_vals(duration, date_start, date_end)
        # With an end it is Odoo that fills in hours, as if they ended just now. A clock starts without one.
        vals["pan_is_filled_in"] = bool(date_end)
        return vals

    def _pan_is_closed(self):
        return self.production_state in ("done", "cancel")

    def _pan_rate_of(self, employee):
        """The hourly cost of an employee now, in the currency of this order. Nothing where it is not counted."""
        self.ensure_one()
        employee, center = employee.sudo(), self.sudo().workcenter_id
        if not employee or not center.pan_employee_cost:
            return 0.0
        if center.pan_same_cost and center.pan_cost_per_employee:
            return center.pan_cost_per_employee
        company = self.company_id
        currency = employee.currency_id or company.currency_id
        return currency._convert(
            employee.hourly_cost,
            company.currency_id,
            company,
            fields.Date.context_today(self),
            round=False,
        )

    def _pan_labour(self, date=False):
        """Hours and cost of who worked here. Two people at once are two hours in an hour; one person at once on
        two work orders is half an hour on each. Hours that were filled in are shared with nothing: nobody knows when they
        were.

        :param datetime date: only what ended before it, as in Odoo's `_cal_cost`
        """
        self.ensure_one()
        times = self.sudo().time_ids.filtered(
            lambda t: (
                t.pan_employee_id and t.date_end and (not date or t.date_end < date)
            )
        )
        # Nothing to look up where nobody has a cost.
        rates = {time: time._pan_rate() for time in times}
        if not any(rates.values()):
            return 0.0, 0.0
        elsewhere = self._pan_times_elsewhere(times)
        hours = cost = 0.0
        for employee in times.pan_employee_id:
            own = times.filtered(lambda t, e=employee: t.pan_employee_id == e)
            others = elsewhere[employee.id]
            moments = {m for t in own for m in (t.date_start, t.date_end)}
            moments |= {m for start, end, _order in others for m in (start, end)}
            moments = sorted(moments)
            for start, end in zip(moments, moments[1:], strict=False):
                here = own.filtered(
                    lambda t, s=start, e=end: t.date_start <= s and t.date_end >= e
                )
                if not here:
                    continue
                orders = {o for s, e, o in others if s <= start and e >= end}
                if any(here.mapped("pan_is_filled_in")):
                    orders = ()
                part = (end - start).total_seconds() / 3600 / (1 + len(orders))
                hours += part
                cost += part * rates[here[0]]
        return hours, cost

    def _pan_times_elsewhere(self, times):
        """When these people worked on other work orders in the same time, per employee."""
        now = fields.Datetime.now()
        found = defaultdict(list)
        for time in times.search(
            [
                ("pan_employee_id", "in", times.pan_employee_id.ids),
                ("workorder_id", "not in", [False, self.id]),
                ("pan_is_filled_in", "=", False),
                ("date_start", "<", max(times.mapped("date_end"))),
                "|",
                ("date_end", "=", False),
                ("date_end", ">", min(times.mapped("date_start"))),
            ]
        ):
            end = time.date_end or max(now, time.date_start)
            found[time.pan_employee_id.id].append(
                (time.date_start, end, time.workorder_id.id)
            )
        return found

    def _pan_labour_per_hour(self):
        """What people cost in an hour of this work order: who worked, else who is asked to, else who can."""
        self.ensure_one()
        workorder = self.sudo()
        if workorder._pan_is_closed():
            return workorder.pan_employee_costs_hour
        _hours, cost = workorder._pan_labour()
        duration = workorder._get_actual_duration()
        if cost and duration:
            return cost / duration
        people = (
            workorder.pan_assigned_employee_ids
            or workorder.workcenter_id.pan_employee_ids.filtered("active")
        )
        rates = [workorder._pan_rate_of(employee) for employee in people]
        return sum(rates) / len(rates) if rates else 0.0

    def _pan_planned_per_hour(self):
        """What people cost in an hour as it was planned: how many it takes at the cost the work center has for one.
        Where it has none, what these people cost."""
        self.ensure_one()
        workorder = self.sudo()
        rate = workorder.workcenter_id._pan_planned_rate()
        if workorder._pan_is_closed():
            kept = workorder.pan_planned_costs_hour
            return kept if kept or rate else workorder.pan_employee_costs_hour
        if not rate:
            return workorder._pan_labour_per_hour()
        operation = workorder.operation_id
        return rate * (operation.pan_employee_ratio if operation else 1)

    def _pan_labour_cost(self, date=False):
        """Beside the cost of the work center: of the time that was worked, or as the operation says of the expected
        time."""
        self.ensure_one()
        if self._should_estimate_cost():
            return self.duration_expected / 60 * self._pan_planned_per_hour()
        return self._pan_labour(date)[1]

    def _cal_cost(self, date=False):
        return super()._cal_cost(date) + sum(w._pan_labour_cost(date) for w in self)

    def _pan_keep_labour(self):
        """The order closes: what people cost then is what it cost."""
        for workorder in self.sudo():
            planned = workorder._pan_planned_per_hour()
            workorder.pan_employee_costs_hour = (
                planned
                if workorder._should_estimate_cost()
                else workorder._pan_labour_per_hour()
            )
            workorder.pan_planned_costs_hour = planned
            for time in workorder.time_ids:
                time.pan_hourly_cost = time._pan_rate()

    # -- the cost report -----------------------------------------------------------------------

    @api.model
    def _pan_sees_labour(self):
        """Who may see the hourly cost of an employee: as in Odoo, whatever the rights of the report itself."""
        return self.env.user.has_group("hr.group_hr_user")

    def _compute_expected_operation_cost(self, without_employee_cost=False):
        cost = super()._compute_expected_operation_cost(without_employee_cost)
        if without_employee_cost or not self._pan_sees_labour():
            return cost
        return cost + self.duration_expected / 60 * self._pan_planned_per_hour()

    def _compute_current_operation_cost(self):
        cost = super()._compute_current_operation_cost()
        return cost + (self._pan_labour()[1] if self._pan_sees_labour() else 0)

    def _get_current_theorical_operation_cost(self, without_employee_cost=False):
        cost = super()._get_current_theorical_operation_cost(without_employee_cost)
        if without_employee_cost or not self._pan_sees_labour():
            return cost
        return cost + self.get_duration() / 60 * self._pan_planned_per_hour()
