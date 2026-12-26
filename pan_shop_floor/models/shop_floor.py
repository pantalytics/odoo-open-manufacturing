# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import AccessError

LIMIT = 100


class Refused(Exception):
    """A tap that is not booked, and why. `code` is for the screen, `message` for the operator."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


class Ask(Exception):
    """A tap that needs a yes first: `options` are the keys and labels to choose from."""

    def __init__(self, message, options):
        super().__init__(message)
        self.message, self.options = message, options


class PanShopFloor(models.AbstractModel):
    """Everything the shop floor screen asks and sends. It is no table: the work is in Odoo's own work orders, times
    and stock moves. Every public method starts with `_check_user`."""

    _name = "pan.shop.floor"
    _description = "Shop Floor"

    @api.model
    def _check_user(self):
        if not self.env.user.has_group("mrp.group_mrp_user"):
            raise AccessError(self.env._("Only for users of Manufacturing."))

    @api.model
    def _readable(self, model, res_id):
        """A record by the id a device sent, or nothing when it is not there or not for this user."""
        if isinstance(res_id, bool) or not isinstance(res_id, int):
            return self.env[model]
        record = self.env[model].browse(res_id).exists()
        return record._filtered_access("read") if record else record

    # -- home ----------------------------------------------------------------------------------

    @api.model
    def home(self, operator=None):
        """The work centers, and how much there is to do at each."""
        self._check_user()
        employee = self._employee(operator, strict=False)
        centers = self.env["mrp.workcenter"].search(
            [("company_id", "in", self.env.companies.ids)]
        )
        counts = {}
        for center, state, count in self.env["mrp.workorder"]._read_group(
            [
                ("workcenter_id", "in", centers.ids),
                ("state", "in", ("ready", "progress", "blocked")),
                ("production_state", "in", ("confirmed", "progress", "to_close")),
            ],
            ["workcenter_id", "state"],
            ["__count"],
        ):
            counts[center.id, state] = count
        return {
            **self._who(employee),
            "workcenters": [
                {
                    "id": center.id,
                    "name": center.name,
                    "blocked": center.working_state == "blocked",
                    "allowed": self._is_allowed(center, employee),
                    "progress": counts.get((center.id, "progress"), 0),
                    "ready": counts.get((center.id, "ready"), 0),
                    "waiting": counts.get((center.id, "blocked"), 0),
                }
                for center in centers
            ],
        }

    @api.model
    def _who(self, employee):
        return {
            "sign_in": self.env.company.pan_shop_floor_sign_in,
            "operator": {"id": employee.id, "name": employee.name}
            if employee
            else False,
        }

    @api.model
    def orders(self, workcenter_id, operator=None):
        """The work orders of a work center, what is running first."""
        self._check_user()
        center = self._readable("mrp.workcenter", workcenter_id)
        if not center:
            return {"gone": True}
        Workorder = self.env["mrp.workorder"]
        domain = [("workcenter_id", "=", center.id)]
        open_states = ("confirmed", "progress", "to_close")
        found = Workorder.search(
            [
                *domain,
                ("state", "in", ("ready", "progress", "blocked")),
                ("production_state", "in", open_states),
            ],
            order="date_start, sequence, id",
            limit=LIMIT + 1,
        )
        # Everything is made, but the order still has to be closed: here, at its last work center.
        to_close = Workorder.search(
            [
                *domain,
                ("state", "=", "done"),
                ("production_state", "in", open_states),
            ],
            limit=LIMIT,
        ).filtered(self._is_to_close)
        rank = {"progress": 0, "done": 1, "ready": 2, "blocked": 3}
        far = fields.Datetime.to_datetime("9999-01-01")
        records = (found[:LIMIT] | to_close).sorted(
            lambda w: (
                rank[w.state],
                -int(w.production_id.priority or 0),
                w.date_start or w.production_id.date_start or far,
                w.production_id.id,
                w.sequence,
                w.id,
            )
        )
        employee = self._employee(operator, strict=False)
        return {
            **self._who(employee),
            "workcenter": self._center(center, employee),
            "orders": [self._card(workorder) for workorder in records],
            "more": len(found) > LIMIT,
        }

    @api.model
    def _center(self, center, employee):
        block = self.env["mrp.workcenter.productivity"]
        if center.working_state == "blocked":
            block = block.search(
                [("workcenter_id", "=", center.id), ("date_end", "=", False)], limit=1
            )
        return {
            "id": center.id,
            "name": center.name,
            "blocked": center.working_state == "blocked",
            "blocked_by": block.loss_id.name or "",
            "allowed": self._is_allowed(center, employee),
        }

    @api.model
    def _is_to_close(self, workorder):
        """The last work order of an order that is made and not closed."""
        production = workorder.production_id
        others = production.workorder_ids.filtered(lambda w: w.state != "cancel")
        return (
            production.state in ("confirmed", "progress", "to_close")
            and workorder == others[-1:]
            and all(other.state == "done" for other in others)
        )

    @api.model
    def _card(self, workorder):
        production = workorder.production_id
        late = workorder.date_finished or production.date_deadline
        return {
            "id": workorder.id,
            "name": workorder.name,
            "order": production.name,
            "product": production.product_id.display_name,
            "state": "close" if self._is_to_close(workorder) else workorder.state,
            "qty": self._asked(workorder),
            "made": workorder.qty_produced,
            "unit": workorder.product_uom_id.name,
            "start": fields.Datetime.to_string(
                workorder.date_start or production.date_start
            ),
            "late": bool(late and late < fields.Datetime.now()),
            "priority": production.priority == "1",
            "running": self._running(workorder),
            "todo": self._steps_todo(workorder),
        }

    @api.model
    def _asked(self, workorder):
        """How many this work order has to make: not more than came out of the ones before it."""
        asked = workorder.qty_production - workorder.qty_reported_from_previous_wo
        before = workorder.blocked_by_workorder_ids.filtered(
            lambda w: w.state == "done"
        )
        return workorder.product_uom_id.round(
            min([asked, *before.mapped("qty_produced")])
        )

    @api.model
    def _open_times(self, workorder):
        return workorder.time_ids.filtered(lambda time: not time.date_end)

    @api.model
    def _running(self, workorder):
        """Who works on it now."""
        return [
            {
                "name": time.pan_employee_id.sudo().name or time.user_id.name,
                "employee": time.pan_employee_id.id,
                "user": time.user_id.id,
            }
            for time in self._open_times(workorder)
        ]

    # -- steps, filled in by the module that has them ------------------------------------------

    @api.model
    def _steps(self, workorder):
        """The steps of a work order for the screen. Every one has an id, a title, a type (instructions, pass_fail,
        measure, picture) and a state (none, pass, fail)."""
        return []

    @api.model
    def _steps_todo(self, workorder):
        """How many steps still hold this work order back."""
        return 0
