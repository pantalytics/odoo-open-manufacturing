# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError


class PanQualityDocument(models.AbstractModel):
    """What has checks: a transfer, and with Manufacturing an order. It knows which checks it needs, makes them, and
    says which hold it back."""

    _name = "pan.quality.document"
    _description = "Document with Quality Checks"

    pan_check_todo = fields.Integer("Checks To Do", compute="_compute_pan_checks")
    pan_check_count = fields.Integer("Quality Checks", compute="_compute_pan_checks")
    pan_check_state = fields.Selection(
        [("none", "To Do"), ("fail", "Failed"), ("pass", "Passed")],
        "Quality",
        compute="_compute_pan_checks",
    )

    @api.depends("pan_check_ids.state", "pan_check_ids.replaced_by_id")
    def _compute_pan_checks(self):
        for document in self:
            checks = document.sudo().pan_check_ids
            last = checks.filtered(lambda c: not c.replaced_by_id)
            document.pan_check_count = len(checks)
            document.pan_check_todo = len(last.filtered(lambda c: c.state == "none"))
            states = set(last.mapped("state"))
            document.pan_check_state = next(
                (state for state in ("none", "fail", "pass") if state in states), False
            )

    def _pan_touch(self):
        """Take the row, so that an answer and booking the document cannot pass each other: the second of two
        transactions fails to write it, and Odoo runs it again with what the first one did."""
        self.flush_recordset()
        self.env.cr.execute(
            f'UPDATE "{self._table}" SET write_date = write_date WHERE id IN %s',
            [tuple(self.ids)],
        )

    # -- which checks --------------------------------------------------------------------------

    def _pan_plan(self, on_demand=False):
        """What has to be checked on this document: (point, product, line, lot name, more values). The line is
        None when the check is about all of the product, or about the whole document. `on_demand`: of the control
        points that wait until somebody asks, instead."""
        return []

    def _pan_find_check(self, checks, point, product, line, lot, extra):
        """The check that is there already for one item of the plan. The last one, when it was checked again."""
        # One made by hand is a question more, and never answers the one of the control point.
        found = checks.filtered(
            lambda c: (
                c.point_id == point and c.product_id == product and not c.is_manual
            )
        )
        for name, value in extra.items():
            found = found.filtered(
                lambda c, name=name, value=value: (
                    (c[name].id if c._fields[name].relational else c[name]) == value
                )
            )
        if line is not None:
            # A part that was split off because it failed was checked with the line it comes from.
            lines = line | line.pan_split_from_id
            whole = found.filtered(
                lambda c: c.goes_along and not c.lot_name and not c._is_of_one_line()
            )
            if lot:
                same = found.filtered(lambda c: c.lot_name == lot)
                # The lot was entered after the check was made.
                found = same or found.filtered(
                    lambda c: (
                        c.move_line_id == line and not c.lot_name and c.state == "none"
                    )
                )
                # One that came along without its line is about all of the product.
                found = found or whole
            else:
                found = found.filtered(
                    lambda c: (
                        (c.move_line_id in lines or c.move_line_id == line)
                        and (not c.lot_name or c.state == "none")
                    )
                )
                found = found or whole
        return found

    def _pan_sync_checks(self, closed=False):
        """Make the checks this document needs now, and take away the open ones it does not need any more."""
        Check = self.env["pan.quality.check"].sudo()
        for document in self.sudo():
            if document.state in ("done", "cancel") and not closed:
                continue
            checks = document.pan_check_ids
            needed = Check
            touched = False
            for point, product, line, lot, extra in document._pan_plan():
                found = document._pan_find_check(
                    checks, point, product, line, lot, extra
                )
                if found:
                    needed |= found
                    todo = found.filtered(
                        lambda c, lot=lot: (
                            c.state == "none"
                            and c.lot_name != lot
                            and (c._is_of_one_line() or c.lot_name)
                        )
                    )
                    if line is not None and todo:
                        todo.lot_name = lot
                elif point._is_due(document, product):
                    if not touched:
                        # Two screens that open at the same moment do not both make it.
                        document._pan_touch()
                        touched = True
                    made = Check.create(
                        {
                            **point._check_values(),
                            **document._pan_check_link(),
                            **extra,
                            "point_id": point.id,
                            "company_id": document.company_id.id,
                            "product_id": product.id,
                            "move_line_id": line.id if line else False,
                            "lot_name": lot,
                        }
                    )
                    checks |= made
                    needed |= made
            (checks - needed).filtered(
                lambda c, document=document: (
                    c.state == "none"
                    and c.point_id
                    and not c.is_manual
                    and not document._pan_keeps(c)
                )
            ).unlink()

    def _pan_keeps(self, check):
        """Whether an open check stays although the plan does not ask for it."""
        return check.goes_along

    def _pan_check_link(self):
        """The values that link a check to this document."""
        raise NotImplementedError

    def _pan_send_failed(self, checks, moves):
        """Right before these moves are done: what failed goes to its failure location, and nothing else does."""
        lines = moves.move_line_ids.filtered("picked")
        (self.sudo().pan_check_ids - checks)._sent_lines()._pan_take_back()
        checks._send_to_failure_location(lines)

    # -- what holds it back --------------------------------------------------------------------

    def _pan_refuse(self, checks):
        """Say which checks hold this back, when there are."""
        checks = checks.filtered("is_blocking")
        if not checks:
            return
        todo = checks.filtered(lambda c: c.state == "none")
        name = self.display_name
        if todo:
            raise UserError(
                self.env._(
                    "%(document)s has quality checks to do: %(checks)s",
                    document=name,
                    checks=", ".join(map(self._pan_check_label, todo)),
                )
            )
        raise UserError(
            self.env._(
                "%(document)s has failed quality checks: %(checks)s",
                document=name,
                checks=", ".join(map(self._pan_check_label, checks)),
            )
        )

    def _pan_check_label(self, check):
        about = check.lot_name or check.product_id.display_name
        return f"{check.title} ({about})" if about else check.title

    def _pan_ask_checks(self, checks):
        """The dialog for the open checks among these, or for the failed ones; nothing when all is well."""
        blocking = checks.filtered("is_blocking")
        todo = blocking.filtered(lambda c: c.state == "none")
        if todo:
            return todo.sudo(False).action_open_wizard()
        failed = blocking.filtered(lambda c: c.state == "fail")
        return failed.sudo(False)._open_failed() if failed else False

    def _pan_products(self, point):
        """The products on this document that a control point is about."""
        return self.env["product.product"]

    def _pan_counted(self, product):
        """How many of a product went before this document, and how many are on it: for a check at every Nth."""
        return 0, 0

    def action_pan_quality_checks(self):
        """Open the checks of this document: the dialog when there is something to do, else the list."""
        self.ensure_one()
        self.check_access("write")
        self._pan_sync_checks()
        checks = self.pan_check_ids
        if any(check.state == "none" for check in checks):
            return checks.action_open_wizard()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "pan_quality.action_check"
        )
        return dict(action, domain=[("id", "in", checks.ids)], context={})

    def action_pan_view_checks(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "pan_quality.action_check"
        )
        return dict(action, domain=[("id", "in", self.pan_check_ids.ids)], context={})

    def action_pan_view_alerts(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "pan_quality.action_alert"
        )
        context = {f"default_{n}": v for n, v in self._pan_check_link().items()}
        return dict(
            action, domain=[("id", "in", self.pan_alert_ids.ids)], context=context
        )

    def action_pan_create_alert(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Quality Alert"),
            "res_model": "pan.quality.alert",
            "view_mode": "form",
            "context": {
                f"default_{name}": value
                for name, value in self._pan_alert_values().items()
                if value
            },
        }

    def _pan_alert_values(self):
        return {**self._pan_check_link(), "company_id": self.company_id.id}
