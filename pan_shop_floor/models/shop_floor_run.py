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
LATE = 60
UNDO = timedelta(minutes=2)


class PanShopFloor(models.AbstractModel):
    """Taking taps in. Each has a number (`uid`) and is booked once, also when it is sent again."""

    _inherit = "pan.shop.floor"

    @api.model
    def run(self, ops):
        """Book taps in order. One that is refused changes nothing and does not stop the next. The answer says of
        every tap whether it was booked, and how the work orders are now."""
        self._check_user()
        results, works = [], []
        operator = None
        for op in ops[:ATONCE]:
            work = self._work(op.get("workorder"))
            results.append(self._take(work, op))
            if work and work not in works:
                works.append(work)
            operator = op.get("operator")
        return {
            "results": results,
            "workorders": [
                self._payload(work, operator) for work in works if work.exists()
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
        self = self.with_company(workorder.company_id)
        age = self._age(op)
        employee = self._employee(op.get("operator"), age)
        workorder = workorder.with_company(workorder.company_id)
        production = self._order_of(workorder)
        taken.write({"employee_id": employee.id, "production_id": production.id})
        workorder.check_access("write")
        if self._is_order(workorder):
            self._lock(production)
            self._check_order_tap(production, kind)
        else:
            if not self._is_allowed(workorder.workcenter_id, employee):
                raise Refused(
                    "not_allowed",
                    self._not_allowed_text(workorder.workcenter_id, employee),
                )
            taken.workorder_id = workorder
            self._lock(production)
        self._by_hand(production)
        if kind == "done":
            taken.before = self._before_done(workorder, op, age)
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
    def _by_hand(self, production):
        """What has lots is consumed by the lots that were scanned here. Odoo would take those it had set aside."""
        production.move_raw_ids.filtered(
            lambda m: (
                m.has_tracking != "none"
                and m.state not in ("done", "cancel")
                and not m.manual_consumption
            )
        ).manual_consumption = True
        # Odoo has it so for a component with an operation, not for the parts of a kit with one: it would go on setting
        # their amount, and what failed or is halfway would be missing.
        parts = production.move_raw_ids.filtered(
            lambda m: (
                m.workorder_id
                and m.has_tracking == "none"
                and not m.manual_consumption
                and not m.additional
                and not m.scrap_id
                and m.state not in ("done", "cancel")
            )
        )
        # Odoo's own, at Start.
        parts.filtered(lambda m: self._place(m).state != "done").picked = False
        parts.manual_consumption = True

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
    def _check_order_open(self, production):
        if production.state in ("draft", "done", "cancel"):
            raise Refused("closed", self.env._("%s is not open.", production.name))

    @api.model
    def _done_by(self, workorder):
        last = self._done_taps(workorder)[:1]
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
            lambda t: self._is_own(self._person(t), employee)
        )

    @api.model
    def _elsewhere(self, workorder, employee):
        """The open times of who stands here on other work orders."""
        own = (
            [("pan_employee_id", "=", employee.id)]
            if self.env.company.pan_shop_floor_sign_in
            else [("user_id", "=", self.env.uid)]
        )
        return self.env["mrp.workcenter.productivity"].search(
            [
                ("date_end", "=", False),
                ("workorder_id", "not in", [False, workorder.id]),
                *own,
            ]
        )

    @api.model
    def _op_start(self, workorder, op, employee, age):
        self._check_open(workorder)
        if self._own_times(workorder, employee):
            return  # it runs: what the operator wants
        others = self._elsewhere(workorder, employee)
        yes = self._yes(op)
        # Nobody stands at the tablet any more to answer for a tap of a while ago: no time is lost then.
        if others and not yes & {"pause_other", "both"} and age < LATE:
            raise Ask(
                self.env._(
                    "Your time runs on %s.",
                    ", ".join(others.workorder_id.mapped("display_name")),
                ),
                [
                    {"key": "pause_other", "label": self.env._("Pause That One")},
                    {"key": "both", "label": self.env._("Work on Both")},
                ],
            )
        if "pause_other" in yes:
            for other in others.workorder_id:
                self._close_times(
                    others.filtered(lambda t: t.workorder_id == other), employee, age
                )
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
            if t.date_end and self._is_own(self._person(t), employee)
        ]
        return max([at, *(end for end in ends if end <= now)])

    @api.model
    def _op_undo_start(self, workorder, op, employee, age):
        """Started by mistake: as if it was not."""
        self._check_open(workorder, blocked=False)
        times = self._own_times(workorder, employee)
        if not times:
            return
        at = fields.Datetime.now() - timedelta(seconds=round(age))
        if any(time.date_start < at - UNDO for time in times):
            raise Refused(
                "late", self.env._("It runs longer than 2 minutes. Pause it instead.")
            )
        times.unlink()
        if (
            workorder.state == "progress"
            and not workorder.time_ids
            and not workorder.qty_produced
        ):
            workorder.state = "ready"
            workorder._compute_state()

    @api.model
    def _op_pause(self, workorder, op, employee, age):
        """Of who stands here, or of a colleague whose time still runs."""
        whose = op.get("whose")
        if isinstance(whose, dict):
            person = {"user": whose.get("user"), "employee": whose.get("employee")}
            times = self._open_times(workorder).filtered(
                lambda t: self._person(t) == person
            )
        else:
            times = self._own_times(workorder, employee)
        if times:
            self._check_open(workorder, blocked=False)
            self._close_times(times, employee, age)
        elif age >= 1 and not whose and workorder.production_state != "done":
            # A colleague's Done, or a blocked work center, came first and ended this time later than it did.
            self._stop_earlier(workorder, employee, age)
        elif not whose:
            self._check_open(workorder, blocked=False)

    @api.model
    def _stop_earlier(self, workorder, employee, age):
        at = fields.Datetime.now() - timedelta(seconds=round(age))
        end = None
        for time in workorder.time_ids.sorted(lambda t: (t.date_start, t.id)):
            if not time.date_end or not self._is_own(self._person(time), employee):
                continue
            if time.date_start < at < time.date_end:
                end = time.date_end
                time.date_end = at
            elif end and time.date_start == end:
                end = time.date_end  # what Odoo split off above the expected duration
                time.unlink()

    @api.model
    def _person(self, time):
        return {"user": time.user_id.id, "employee": time.pan_employee_id.id}

    @api.model
    def _close_times(self, times, employee, age):
        workorder = times.workorder_id
        before = workorder.time_ids - times
        times._close()
        self._cut_times(workorder.time_ids - before, employee, age)

    @api.model
    def _cut_times(self, times, employee, age):
        """Odoo closed these now, and split off what is above the expected duration; it was over `age` seconds ago.
        Per person and work order: who started after that has worked, and keeps the time."""
        if age < 1:
            return
        at = fields.Datetime.now() - timedelta(seconds=round(age))
        people = {}
        for time in times.sorted(lambda t: (t.date_start, t.id)):
            person = tuple(self._person(time).items())
            people.setdefault((person, time.workorder_id.id), []).append(time)
        for (person, _workorder), rows in people.items():
            if rows[0].date_start >= at:
                # Of who tapped it is a start in the same second, not one after it.
                if self._is_own(dict(person), employee):
                    rows[0].date_end = rows[0].date_start
                    for row in rows[1:]:
                        row.unlink()
                continue
            for row in rows:
                if row.date_start >= at:
                    row.unlink()
                elif row.date_end and row.date_end > at:
                    row.date_end = at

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
        orders = center.order_ids
        before = orders.time_ids.filtered("date_end")
        block.button_block()
        self._cut_times(orders.time_ids - before, employee, age)
        if age >= 1:
            block.date_start -= timedelta(seconds=round(age))

    @api.model
    def _op_unblock(self, workorder, op, employee, age):
        center = workorder.workcenter_id
        if center.working_state == "blocked":
            center.unblock()
