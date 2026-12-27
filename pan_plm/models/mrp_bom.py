# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError

from .plm_guard import own_defaults, without

COPYING = "pan_plm_new_version"
# Written by our methods only.
OWN = {"pan_version", "pan_previous_bom_id", "pan_change_id"}
ORIGIN = {"pan_origin_ref"}


class MrpBom(models.Model):
    _inherit = "mrp.bom"

    pan_version = fields.Integer("Version", default=1, copy=False, readonly=True)
    pan_previous_bom_id = fields.Many2one(
        "mrp.bom",
        "Previous Version",
        copy=False,
        readonly=True,
        index="btree_not_null",
        ondelete="set null",
    )
    pan_change_id = fields.Many2one(
        "pan.plm.change",
        "Made by",
        copy=False,
        readonly=True,
        index="btree_not_null",
        ondelete="set null",
        help="The engineering change this version comes from.",
    )
    pan_change_state = fields.Selection(related="pan_change_id.state")
    pan_change_ids = fields.One2many(
        "pan.plm.change", "bom_id", "Engineering Changes", copy=False
    )
    pan_change_count = fields.Integer(
        "Open Changes", compute="_compute_pan_change_count"
    )

    @api.depends("pan_change_ids.state")
    def _compute_pan_change_count(self):
        for bom in self:
            bom.pan_change_count = len(
                bom.pan_change_ids.filtered(lambda c: c.state not in ("done", "cancel"))
            )

    @api.depends("pan_version")
    def _compute_display_name(self):
        super()._compute_display_name()
        for bom in self:
            if bom.pan_version > 1 or bom.pan_change_id:
                bom.display_name = f"{bom.display_name} (V{bom.pan_version})"

    def _pan_now(self):
        """The version that is used now, when another change was applied since."""
        bom = seen = self
        while bom and not bom.active:
            newer = (
                self.env["pan.plm.change"]
                .sudo()
                .search(
                    [
                        ("bom_id", "=", bom.id),
                        ("state", "=", "done"),
                        ("new_bom_id", "!=", False),
                    ],
                    order="done_date desc, id desc",
                    limit=1,
                )
            )
            if not newer or newer.new_bom_id in seen:
                break
            bom = newer.new_bom_id.sudo(self.env.su)
            seen |= bom
        return bom

    def _is_not_applied(self):
        """A version that waits for its change."""
        return self.sudo().filtered(
            lambda b: (
                b.pan_change_id.new_bom_id == b
                and b.pan_change_id.state in ("progress", "scheduled")
            )
        )

    @api.model
    def default_get(self, fields):
        return own_defaults(self, super().default_get(fields), OWN)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            vals_list = [without(vals, OWN) for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            if OWN & vals.keys():
                raise UserError(
                    self.env._("Versions are only made by engineering changes.")
                )
            fixed = {"active", "product_tmpl_id", "product_id", "company_id"}
            if fixed & vals.keys() and (waiting := self._is_not_applied()):
                for bom in waiting:
                    if any(
                        self._fields[name].convert_to_write(bom[name], bom)
                        != vals[name]
                        for name in fixed & vals.keys()
                    ):
                        raise UserError(
                            self.env._(
                                "This version is used when its engineering change is applied: %s",
                                bom.pan_change_id.name,
                            )
                        )
        result = super().write(vals)
        self._pan_ask_again()
        return result

    def _pan_ask_again(self):
        """What was approved is not what is there now: the approvers hear it at once."""
        changes = self._is_not_applied().pan_change_id
        if changes.approval_ids.filtered("answer"):
            changes._ask_approvers()

    def action_pan_changes(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("pan_plm.action_change")
        return dict(
            action,
            domain=["|", ("bom_id", "=", self.id), ("new_bom_id", "=", self.id)],
            context={
                "default_bom_id": self.id,
                "default_product_tmpl_id": self.product_tmpl_id.id,
            },
        )


class PanPlmPart(models.AbstractModel):
    """What a new version copies: it knows what it is a copy of, so that a change is a change, and not one removed and
    one added."""

    _name = "pan.plm.part"
    _description = "Part of a version"

    # Not a many2one: it has to stay when the original is deleted.
    pan_origin_ref = fields.Integer("Copied from", copy=False, readonly=True)

    def copy_data(self, default=None):
        result = super().copy_data(default)
        if self.env.context.get(COPYING):
            for record, vals in zip(self, result, strict=True):
                vals["pan_origin_ref"] = record.id
        return result

    def _pan_bom(self):
        return self.bom_id

    @api.model
    def default_get(self, fields):
        return own_defaults(self, super().default_get(fields), ORIGIN)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            # Two parts that say they are the same one are one in what changed.
            vals_list = [without(vals, ORIGIN) for vals in vals_list]
        records = super().create(vals_list)
        records.sudo()._pan_bom()._pan_ask_again()
        return records

    def unlink(self):
        boms = self.sudo()._pan_bom()
        result = super().unlink()
        boms.exists()._pan_ask_again()
        return result

    def write(self, vals):
        if ORIGIN & vals.keys() and not self.env.su:
            raise UserError(
                self.env._("Versions are only made by engineering changes.")
            )
        result = super().write(vals)
        self.sudo()._pan_bom()._pan_ask_again()
        if "bom_id" in vals:
            # Rules look at where a record comes from. This one goes into another bill of materials.
            self.check_access("write")
        return result


class MrpBomLine(models.Model):
    _name = "mrp.bom.line"
    _inherit = ["mrp.bom.line", "pan.plm.part"]


class MrpBomByproduct(models.Model):
    _name = "mrp.bom.byproduct"
    _inherit = ["mrp.bom.byproduct", "pan.plm.part"]


class MrpRoutingWorkcenter(models.Model):
    _name = "mrp.routing.workcenter"
    _inherit = ["mrp.routing.workcenter", "pan.plm.part"]


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    pan_change_ids = fields.One2many(
        "pan.plm.change", "production_id", "Engineering Changes", copy=False
    )

    def action_pan_change(self):
        """Something about the bill of materials was wrong while making this."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "pan.plm.change",
            "views": [(False, "form")],
            "context": {
                "default_production_id": self.id,
                "default_bom_id": self.bom_id.id,
                "default_product_tmpl_id": self.product_id.product_tmpl_id.id,
                "default_company_id": self.company_id.id,
            },
        }
