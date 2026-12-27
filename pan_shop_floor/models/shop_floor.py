# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import AccessError

LIMIT = 100
WIDE = 1000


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

        def is_allowed(center):
            floor = self.with_company(center.company_id)
            employee = floor._employee(operator, strict=False)
            return floor._is_allowed(center, employee)

        return {
            **self._who(operator),
            "sign_in": bool(self._companies_with_sign_in()),
            "mine": self._my_work(operator),
            "can_create": self.env["mrp.workcenter"].has_access("create"),
            "workcenters": [
                {
                    "id": center.id,
                    "name": center.name,
                    "blocked": center.working_state == "blocked",
                    "allowed": is_allowed(center),
                    "progress": counts.get((center.id, "progress"), 0),
                    "ready": counts.get((center.id, "ready"), 0),
                    "waiting": counts.get((center.id, "blocked"), 0),
                }
                for center in centers
            ],
        }

    @api.model
    def _who(self, operator):
        """Who stands here, for the company that is active."""
        employee = self._employee(operator, strict=False)
        return {
            "sign_in": self.env.company.pan_shop_floor_sign_in,
            # The tablet forgets a pass that is over.
            "signed_out": bool(operator) and not self._holder(operator),
            "operator": {"id": employee.id, "name": employee.name}
            if employee
            else False,
        }

    @api.model
    def orders(self, workcenter_id, operator=None, search=None, available=False):
        """The work orders of a work center, what is running first. What runs, what has a star and what is assigned to who
        stands here is always there."""
        self._check_user()
        center = self._readable("mrp.workcenter", workcenter_id)
        if not center:
            return {"gone": True}
        self = self.with_company(center.company_id)
        Workorder = self.env["mrp.workorder"]
        domain = [
            ("workcenter_id", "=", center.id),
            ("production_state", "in", ("confirmed", "progress", "to_close")),
            *self._search_domain(search),
        ]
        employee = self._employee(operator, strict=False)
        records = Workorder.search(
            [
                *domain,
                "|",
                "|",
                ("state", "=", "progress"),
                "&",
                ("state", "in", ("ready", "blocked")),
                *self._mine_domain(employee),
                "&",
                ("state", "in", ("ready", "blocked")),
                ("production_id.priority", "=", "1"),
            ]
        )
        more = False
        limit = WIDE if available else LIMIT
        for state in ("ready", "blocked"):
            # In the order of the manufacturing orders: what is cut off is what comes last.
            found = Workorder.search(
                [*domain, ("state", "=", state), ("id", "not in", records.ids)],
                order="production_id, sequence, id",
                limit=max(limit - len(records), 0) + 1,
            )
            room = max(limit - len(records), 0)
            more = more or len(found) > room
            records |= found[:room]
        # Everything is made, but the order still has to be closed: here, at its last work center.
        records |= Workorder.search(
            [
                *domain,
                ("state", "=", "done"),
                (
                    "production_id.workorder_ids",
                    "not any",
                    [("state", "not in", ("done", "cancel"))],
                ),
            ]
        ).filtered(self._is_to_close)
        if available:
            records = records.filtered(
                lambda w: self._is_available(self._components(w))
            )
        return {
            **self._who(operator),
            "workcenter": self._center(center, employee),
            "orders": [
                {**self._card(w), "mine": self._is_mine(w, employee)}
                for w in self._in_order(records)
            ],
            "more": more,
        }

    @api.model
    def _in_order(self, workorders):
        """What runs, what has to be closed, what can start, what waits."""
        rank = {"progress": 0, "done": 1, "ready": 2, "blocked": 3}
        far = fields.Datetime.to_datetime("9999-01-01")
        return workorders.sorted(
            lambda w: (
                rank[w.state],
                -int(w.production_id.priority or 0),
                w.date_start or w.production_id.date_start or far,
                w.production_id.id,
                w.sequence,
                w.id,
            )
        )

    @api.model
    def _search_domain(self, search):
        """What somebody typed or scanned: the order, the work order or the product."""
        search = str(search or "").strip()
        if not search:
            return []
        return [
            "|",
            "|",
            "|",
            "|",
            ("name", "ilike", search),
            ("barcode", "=", search),
            ("production_id.name", "ilike", search),
            ("production_id.product_id", "ilike", search),
            ("production_id.product_id.barcode", "=", search),
        ]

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
            "assigned": workorder.sudo().pan_assigned_employee_ids.mapped("name"),
            "todo": self._steps_todo(workorder),
            "available": self._availability(self._components(workorder)),
        }

    @api.model
    def _asked(self, workorder):
        """How many this work order has to make: not more than came out of the ones before it."""
        there = workorder.qty_reported_from_previous_wo
        asked = workorder.qty_production - there
        before = workorder.blocked_by_workorder_ids.filtered(
            lambda w: w.state == "done"
        )
        return workorder.product_uom_id.round(
            min([asked, *(max(w._pan_qty_out() - there, 0) for w in before)])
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
                "minutes": (fields.Datetime.now() - time.date_start).total_seconds()
                / 60,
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
