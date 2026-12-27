# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError

from .mrp_bom import COPYING
from .plm_snapshot import PARTS

_logger = logging.getLogger(__name__)


class PanPlmChange(models.Model):
    """From the first version to the next."""

    _inherit = "pan.plm.change"

    def _take_row(self):
        """One at a time: what is decided here is decided on what is there now."""
        self.check_access("write")
        self.env.flush_all()
        self.env.cr.execute(
            "SELECT id FROM pan_plm_change WHERE id IN %s ORDER BY id FOR UPDATE",
            [tuple(self.ids)],
        )
        self.invalidate_recordset()
        self.env["pan.plm.approval"].invalidate_model()

    def _refuse_unless(self, *states):
        for change in self:
            if change.state not in states:
                raise UserError(
                    self.env._(
                        "%(change)s is %(state)s.",
                        change=change.display_name,
                        state=dict(
                            self._fields["state"]._description_selection(self.env)
                        )[change.state],
                    )
                )

    def action_start(self):
        """Make the next version, to work on. Production goes on with the current one."""
        self._take_row()
        self._refuse_unless("draft")
        for change in self:
            vals = {"state": "progress"}
            if not change.product_tmpl_id:
                raise UserError(self.env._("Choose the product."))
            if change.apply_on == "bom":
                bom = change.bom_id
                if not bom:
                    raise UserError(self.env._("Choose the bill of materials."))
                if not bom.active:
                    raise UserError(
                        self.env._("%s is archived.", bom.display_name),
                    )
                # Whoever may make a change may have its version made; the rest of the bill of materials stays closed.
                source = change._version_to_copy()
                new = (
                    source.sudo()
                    .with_context(**{COPYING: True})
                    .copy({"active": False, "code": bom.code})
                )
                new.write(
                    {
                        "pan_version": bom.pan_version + 1,
                        "pan_previous_bom_id": bom.id,
                        "pan_change_id": change.id,
                    }
                )
                vals |= {"new_bom_id": new.id, "version": new.pan_version}
            else:
                vals["version"] = change.product_tmpl_id.pan_version + 1
            change._documents_to_copy()._pan_copy(
                change, company_id=change.company_id.id
            )
            change.sudo().write(vals)
            if change.source_bom_id:
                change.sudo()._match_source()
            change.sudo().base = change._take_current()
            held = change._held_by()
            if held:
                change.message_post(body=held)
        return self.action_open_version() if len(self) == 1 else True

    def action_open_version(self):
        self.ensure_one()
        if not self.new_bom_id:
            return True
        return {
            "type": "ir.actions.act_window",
            "res_model": "mrp.bom",
            "res_id": self.new_bom_id.id,
            "views": [(False, "form")],
            "context": {"active_test": False},
        }

    def action_open_current(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "mrp.bom",
            "res_id": self._current_bom().id,
            "views": [(False, "form")],
        }

    def _match_parts(self, current, documents, known):
        """What this version was copied from is now what the current version has in its place."""
        for kind, (field, _names) in PARTS.items():
            self._match(current[field], self.new_bom_id[field], known.get(kind, {}))

    @api.model
    def _match(self, there, here, known):
        key = self.env["pan.plm.snapshot"]._key
        there = {key(record, known): record.id for record in there}
        for record in here:
            record.pan_origin_ref = there.get(key(record, known), 0)

    def action_apply(self):
        """Use the new version, now or on its date."""
        self._take_row()
        self._refuse_unless("progress", "scheduled")
        now = fields.Datetime.now()
        for change in self:
            change._check_can_apply()
            if change.effectivity == "date":
                if not change.effectivity_date:
                    raise UserError(self.env._("Choose the effective date."))
                if change.effectivity_date > now:
                    if not change.active:
                        raise UserError(
                            self.env._("%s is archived.", change.display_name)
                        )
                    change.sudo().state = "scheduled"
                    self.env.ref("pan_plm.cron_apply").sudo()._trigger(
                        change.effectivity_date
                    )
                    continue
            change.sudo()._apply()
        return True

    def _check_can_apply(self):
        self.ensure_one()
        if not self.stage_id.allow_apply:
            raise UserError(
                self.env._(
                    "Changes are not applied in the stage %s.", self.stage_id.name
                )
            )
        self._check_approved()
        if self.apply_on == "product":
            if self.has_conflict:
                self._refuse_conflict(self.product_tmpl_id)
        else:
            # The current version is not changed by somebody else until this is through.
            self.env.cr.execute(
                "SELECT id FROM mrp_bom WHERE id IN %s ORDER BY id FOR UPDATE",
                [tuple((self.bom_id | self.new_bom_id).ids)],
            )
            self.env["mrp.bom"].invalidate_model(["active"])
            if self.has_conflict or not self.bom_id.active:
                self._refuse_conflict(self.bom_id)
            held = self._held_by()
            if held:
                raise UserError(held)

    def _refuse_conflict(self, record):
        raise UserError(
            self.env._(
                "%s was changed in the meantime. Look at what changed and press Up to Date.",
                record.display_name,
            )
        )

    def _held_by(self):
        """Odoo keeps the version of a kit as long as it counts deliveries of open sales orders by it: with another one
        those orders would order again, or show another delivered quantity."""
        self.ensure_one()
        bom = self.bom_id.sudo()
        check = getattr(bom, "_ensure_bom_is_free", None)
        if not check or not bom.active or bom.type != "phantom":
            return ""
        try:
            check()
        except UserError:
            return self.env._(
                "%s is a kit in open sales orders. The new version can be applied when those are delivered and invoiced.",
                bom.display_name,
            )
        return ""

    def _apply(self):
        """Server side only, after _check_can_apply."""
        self.ensure_one()
        # Applied first: another change of the same version looks up what replaced it.
        vals = {"state": "done", "done_date": fields.Datetime.now()}
        final = self._stages().filtered("is_final")[:1]
        if final:
            vals["stage_id"] = final.id
        self.write(vals)
        self._apply_documents()
        if self.new_bom_id:
            # Only the field: Odoo's archive takes the operations from the components, and orders still use this version.
            self._take_place()
            self.bom_id.active = False
            self.new_bom_id.active = True
            self.env["stock.warehouse.orderpoint"].with_context(
                active_test=False
            ).search([("bom_id", "=", self.bom_id.id)]).bom_id = self.new_bom_id
            self.bom_id.message_post(
                body=self.env._(
                    "Replaced by version %(version)s: %(change)s",
                    version=self.version,
                    change=self._get_html_link(),
                )
            )
            self.new_bom_id.message_post(
                body=self.env._("Made by %s", self._get_html_link())
            )
        else:
            self.product_tmpl_id.pan_version += 1
            self.version = self.product_tmpl_id.pan_version
        self._ask_approvers()

    def _take_place(self):
        """The new version stands where the old one stood. Odoo makes the first bill of materials of a product: a new
        version of the second one may not become that."""
        old, new = self.bom_id, self.new_bom_id
        boms = old.product_tmpl_id.bom_ids.search(
            [("product_tmpl_id", "=", old.product_tmpl_id.id)],
            order="sequence, product_id, id",
        )
        if any(bom.sequence == old.sequence for bom in boms - old):
            # Among equals the id decides, and the new one has the highest: number them as they stand.
            for number, bom in enumerate(boms, start=1):
                bom.sequence = number
        new.sequence = old.sequence

    @api.model
    def _cron_apply(self):
        """What was planned for a date that is there. What cannot be applied goes back to somebody who can
        do something about it."""
        due = self.search(
            [
                ("state", "=", "scheduled"),
                ("effectivity_date", "<=", fields.Datetime.now()),
            ],
            order="effectivity_date, id",
        )
        for change in due:
            try:
                with self.env.cr.savepoint():
                    change._take_row()
                    change._refuse_unless("scheduled")
                    change._check_can_apply()
                    change._apply()
            except UserError as error:
                change.invalidate_recordset()
                if change.state != "scheduled":
                    continue
                _logger.info("Change %s was not applied: %s", change.id, error)
                change.state = "progress"
                for user in change._who_applies():
                    change.activity_schedule(
                        "mail.mail_activity_data_todo",
                        summary=self.env._("Not applied"),
                        note=str(error),
                        user_id=user.id,
                    )
        # An approval that counts no more is asked again.
        self.search([("state", "in", ("progress", "scheduled"))])._enter_stage()

    def _who_applies(self):
        """The responsible, or who made it; else the approvers; else the administrators. A change from a mail or from the
        shop floor can be of nobody, or of somebody who has no rights here."""
        self.ensure_one()
        change = self.sudo()
        nobody = self.env["res.users"]
        for users in (
            change.user_id,
            change.create_uid,
            change._stages().role_ids.user_ids,
            self.env.ref("pan_plm.group_manager").sudo().all_user_ids,
        ):
            able = users.filtered(
                lambda u: (
                    u.active
                    and u.has_group("pan_plm.group_user")
                    and change.company_id in u.company_ids
                )
            )
            if able:
                return able
        return nobody

    def action_cancel(self):
        self._take_row()
        self._refuse_unless("draft", "progress", "scheduled")
        self.sudo().state = "cancel"
        self._ask_approvers()
        return True

    def action_reopen(self):
        self._take_row()
        self._refuse_unless("cancel")
        for change in self:
            change.sudo().state = "progress" if change.version else "draft"
        self._enter_stage()
        return True
