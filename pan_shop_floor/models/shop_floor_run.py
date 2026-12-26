# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import logging
import math
from datetime import timedelta

from psycopg2 import OperationalError

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .shop_floor import Ask, Refused

_logger = logging.getLogger(__name__)

ATONCE = 50
DAY = 24 * 3600


class PanShopFloor(models.AbstractModel):
    """Taking taps in. Each has a number (`uid`) and is booked once, also when it is sent again."""

    _inherit = "pan.shop.floor"

    @api.model
    def run(self, ops):
        """Book taps in order. One that is refused changes nothing and does not stop the next. The answer says of
        every tap whether it was booked, and how the work orders are now."""
        self._check_user()
        results, workorders = [], self.env["mrp.workorder"]
        operator = None
        for op in ops[:ATONCE]:
            workorder = self._readable("mrp.workorder", op.get("workorder"))
            results.append(self._take(workorder, op))
            workorders |= workorder
            operator = op.get("operator")
        employee = self._employee(operator, strict=False)
        return {
            "results": results,
            "workorders": [
                self._payload(workorder, employee) for workorder in workorders.exists()
            ],
        }

    @api.model
    def _take(self, workorder, op):
        uid = str(op.get("uid") or "")[:64]
        kind = str(op.get("kind") or "")[:32]
        if not uid:
            raise UserError(self.env._("A tap without a number."))
        Op = self.env["pan.shop.floor.op"]
        taken = Op._take(uid, kind)
        if not taken:
            earlier = Op._earlier(uid)
            result = earlier.result or {
                "ok": False,
                "code": "unknown",
                "message": self.env._("Look at the work order: this was sent before."),
            }
            return {**result, "uid": uid, "again": True}
        try:
            with self.env.cr.savepoint():
                self._apply(workorder, kind, op, taken)
                self.env.flush_all()
            result = {"ok": True}
        except Refused as refused:
            result = {"ok": False, "code": refused.code, "message": refused.message}
        except Ask as ask:
            result = {
                "ok": False,
                "code": "ask",
                "message": ask.message,
                "options": ask.options,
            }
        except (UserError, ValidationError, AccessError) as error:
            result = {"ok": False, "code": "error", "message": str(error)}
        except OperationalError:
            raise  # somebody else was busy with the same order: Odoo runs the whole call again
        except Exception:
            _logger.exception("Shop floor: %s on work order %s failed", kind, workorder)
            result = {
                "ok": False,
                "code": "error",
                "message": self.env._("Something went wrong. This was not booked."),
            }
        taken.result = result
        return {**result, "uid": uid}

    @api.model
    def _apply(self, workorder, kind, op, taken):
        if not workorder:
            raise Refused("gone", self.env._("This work order is not there any more."))
        handler = getattr(self, f"_op_{kind}", None)
        if not kind.isidentifier() or handler is None:
            raise Refused("unknown", self.env._("Unknown action."))
        age = self._age(op)
        employee = self._employee(op.get("operator"), age)
        workorder = workorder.with_company(workorder.company_id)
        if not self._is_allowed(workorder.workcenter_id, employee):
            raise Refused(
                "operator",
                self.env._(
                    "%(name)s cannot work at %(workcenter)s.",
                    name=employee.name or self.env.user.name,
                    workcenter=workorder.workcenter_id.name,
                ),
            )
        taken.write({"employee_id": employee.id, "workorder_id": workorder.id})
        workorder.check_access("write")
        self._lock(workorder.production_id)
        handler(workorder.with_context(pan_employee_id=employee.id), op, employee, age)

    @api.model
    def _lock(self, production):
        """One tap at a time per order. The second of two transactions fails here and is run again, with what the
        first one did."""
        production.flush_recordset()
        self.env.cr.execute(
            "UPDATE mrp_production SET write_date = write_date WHERE id = %s",
            [production.id],
        )

    @api.model
    def _age(self, op):
        """Seconds since the tap, as the device counted them. At most a day."""
        age = op.get("age")
        if (
            isinstance(age, bool)
            or not isinstance(age, int | float)
            or not math.isfinite(age)
        ):
            return 0
        return min(max(age, 0), DAY)

    @api.model
    def _number(self, op, name):
        value = op.get(name)
        if (
            isinstance(value, bool)
            or not isinstance(value, int | float)
            or not math.isfinite(value)
            or value < 0
        ):
            raise Refused("number", self.env._("Enter an amount."))
        return value

    @api.model
    def _check_open(self, workorder, blocked=True):
        if workorder.state == "done":
            by = self._done_by(workorder)
            raise Refused(
                "closed",
                self.env._("Done already, by %s.", by)
                if by
                else self.env._("This work order is done already."),
            )
        if workorder.state == "cancel" or workorder.production_state == "cancel":
            raise Refused("closed", self.env._("This work order was cancelled."))
        if workorder.production_state in ("draft", "done"):
            raise Refused(
                "closed", self.env._("%s is not open.", workorder.production_id.name)
            )
        if blocked and workorder.working_state == "blocked":
            raise Refused(
                "blocked",
                self.env._("%s is blocked.", workorder.workcenter_id.name),
            )

    @api.model
    def _done_by(self, workorder):
        last = (
            self.env["pan.shop.floor.op"]
            .sudo()
            .search([("workorder_id", "=", workorder.id), ("kind", "=", "done")])
            .filtered(lambda o: (o.result or {}).get("ok"))[:1]
        )
        return last.employee_id.name or last.user_id.name or ""

    @api.model
    def _check_seen(self, uom, seen, now, about):
        """The screen may be older than what somebody else did."""
        if (
            isinstance(seen, bool)
            or not isinstance(seen, int | float)
            or uom.compare(seen, now)
        ):
            raise Refused(
                "changed",
                self.env._(
                    "%(about)s was changed to %(amount)s in the meantime.",
                    about=about,
                    amount=f"{now:g} {uom.name}",
                ),
            )

    # -- time ----------------------------------------------------------------------------------

    @api.model
    def _own_times(self, workorder, employee):
        """The open time of who stands here."""
        return self._open_times(workorder).filtered(
            lambda t: self._is_own(
                {"user": t.user_id.id, "employee": t.pan_employee_id.id}, employee
            )
        )

    @api.model
    def _op_start(self, workorder, op, employee, age):
        self._check_open(workorder)
        if self._own_times(workorder, employee):
            return  # it runs: what the operator wants
        before = workorder.time_ids
        if self._open_times(workorder).filtered(lambda t: t.user_id == self.env.user):
            # Odoo has one time per user; here somebody else at the same tablet has it.
            self.env["mrp.workcenter.productivity"].create(
                workorder._prepare_timeline_vals(
                    workorder.duration, fields.Datetime.now()
                )
            )
        else:
            workorder.button_start()
        if age >= 1:
            for new in workorder.time_ids - before:
                new.date_start = self._moment(new.date_start, age, workorder, employee)

    @api.model
    def _moment(self, now, age, workorder, employee):
        """The moment of the tap, but not before this operator's last time here ended: no minute counts twice."""
        at = now - timedelta(seconds=round(age))
        ends = [
            t.date_end
            for t in workorder.time_ids
            if t.date_end
            and t.user_id == self.env.user
            and t.pan_employee_id == employee
        ]
        return max([at, *(end for end in ends if end <= now)])

    @api.model
    def _op_pause(self, workorder, op, employee, age):
        self._check_open(workorder, blocked=False)
        times = self._own_times(workorder, employee)
        if times:
            self._close_times(times, age)

    @api.model
    def _close_times(self, times, age):
        workorder = times.workorder_id
        before = workorder.time_ids - times
        times._close()
        self._cut_times(workorder.time_ids - before, age)

    @api.model
    def _cut_times(self, times, age):
        """Odoo closed these now; the operator stopped `age` seconds ago."""
        if age < 1:
            return
        at = fields.Datetime.now() - timedelta(seconds=round(age))
        for time in times.sorted("date_start", reverse=True):
            if time.date_end and time.date_end > at:
                if time.date_start < at or time == times.sorted("date_start")[:1]:
                    time.date_end = max(at, time.date_start)
                else:
                    time.unlink()

    # -- the work center -----------------------------------------------------------------------

    @api.model
    def _op_block(self, workorder, op, employee, age):
        center = workorder.workcenter_id
        if center.working_state == "blocked":
            return
        loss = self._readable("mrp.workcenter.productivity.loss", op.get("reason"))
        if not loss or loss.loss_type in ("productive", "performance"):
            raise Refused("reason", self.env._("Choose a reason."))
        block = self.env["mrp.workcenter.productivity"].create(
            {
                "workcenter_id": center.id,
                "loss_id": loss.id,
                "description": str(op.get("note") or "")[:500],
                "company_id": workorder.company_id.id,
                "pan_employee_id": employee.id,
            }
        )
        times = center.order_ids.time_ids.filtered(lambda t: not t.date_end)
        block.button_block()
        self._cut_times(times, age)
        if age >= 1:
            block.date_start -= timedelta(seconds=round(age))

    @api.model
    def _op_unblock(self, workorder, op, employee, age):
        center = workorder.workcenter_id
        if center.working_state == "blocked":
            center.unblock()
