# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError

from .plm_guard import own_defaults, without
from .plm_snapshot import MODELS, watched

OPEN = ("draft", "progress", "scheduled")


class PanPlmChange(models.Model):
    """One change of a product or of a bill of materials, from the idea to the version that is used."""

    _name = "pan.plm.change"
    _description = "Engineering Change"
    _inherit = ["mail.thread.cc", "mail.activity.mixin"]
    _order = "priority desc, id desc"
    _check_company_auto = True

    name = fields.Char("Change", required=True, tracking=True)
    number = fields.Char(default="/", copy=False, readonly=True)
    active = fields.Boolean(default=True)
    color = fields.Integer()
    priority = fields.Selection([("0", "Normal"), ("1", "High")], default="0")
    type_id = fields.Many2one(
        "pan.plm.type",
        "Type",
        required=True,
        default=lambda self: self.env["pan.plm.type"].search([], limit=1),
        ondelete="restrict",
    )
    stage_id = fields.Many2one(
        "pan.plm.stage",
        "Stage",
        compute="_compute_stage_id",
        store=True,
        readonly=False,
        precompute=True,
        required=True,
        copy=False,
        tracking=True,
        index=True,
        group_expand="_group_expand_stage",
        domain="['|', ('type_ids', '=', False), ('type_ids', 'in', type_id)]",
        ondelete="restrict",
    )
    tag_ids = fields.Many2many("pan.plm.tag", string="Tags")
    user_id = fields.Many2one(
        "res.users",
        "Responsible",
        default=lambda self: self.env.user,
        tracking=True,
        check_company=True,
    )
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company
    )
    note = fields.Html("Description")

    apply_on = fields.Selection(
        [("bom", "Bill of Materials"), ("product", "Product Only")],
        "Applies to",
        default="bom",
        required=True,
    )
    product_tmpl_id = fields.Many2one(
        "product.template",
        "Product",
        check_company=True,
        domain="[('type', '=', 'consu')]",
        index=True,
    )
    bom_id = fields.Many2one(
        "mrp.bom",
        "Bill of Materials",
        check_company=True,
        domain="[('product_tmpl_id', '=', product_tmpl_id)]",
        index=True,
        ondelete="restrict",
    )
    new_bom_id = fields.Many2one(
        "mrp.bom",
        "New Version",
        copy=False,
        readonly=True,
        index="btree_not_null",
        ondelete="restrict",
    )
    production_id = fields.Many2one(
        "mrp.production", "Manufacturing Order", check_company=True, copy=False
    )
    state = fields.Selection(
        [
            ("draft", "To Do"),
            ("progress", "In Progress"),
            ("scheduled", "Scheduled"),
            ("done", "Applied"),
            ("cancel", "Cancelled"),
        ],
        "Status",
        default="draft",
        required=True,
        readonly=True,
        copy=False,
        tracking=True,
        index=True,
    )
    effectivity = fields.Selection(
        [("asap", "When Applied"), ("date", "On a Date")],
        "Effective",
        default="asap",
        required=True,
    )
    effectivity_date = fields.Datetime("Effective Date", tracking=True)
    done_date = fields.Datetime("Applied On", readonly=True, copy=False)
    version = fields.Integer(
        "New Version Number", readonly=True, copy=False, help="After it is applied."
    )

    base = fields.Json(readonly=True, copy=False)
    line_ids = fields.One2many(
        "pan.plm.change.line",
        "change_id",
        "What Changed",
        compute="_compute_difference",
        store=True,
        domain=[("side", "=", "ours")],
    )
    conflict_line_ids = fields.One2many(
        "pan.plm.change.line",
        "change_id",
        "Changed Since",
        compute="_compute_difference",
        store=True,
        domain=[("side", "=", "theirs")],
    )
    has_conflict = fields.Boolean(
        "Changed Meanwhile", compute="_compute_difference", store=True
    )
    fingerprint = fields.Char(compute="_compute_difference", store=True)
    approval_ids = fields.One2many(
        "pan.plm.approval", "change_id", "Approvals", readonly=True, copy=False
    )
    is_approved = fields.Boolean("Approved", compute="_compute_is_approved")
    can_approve = fields.Boolean(compute="_compute_is_approved")
    held_by = fields.Char(compute="_compute_held_by")
    can_apply = fields.Boolean(related="stage_id.allow_apply")
    is_late = fields.Boolean(compute="_compute_is_late")

    # -- fields ---------------------------------------------------------------------------------

    @api.depends("type_id")
    def _compute_stage_id(self):
        for change in self:
            stages = change._stages()
            if change.stage_id not in stages:
                change.stage_id = stages[:1]

    def _stages(self):
        """The stages this change goes through, in order."""
        return self.env["pan.plm.stage"].search(
            ["|", ("type_ids", "=", False), ("type_ids", "in", self.type_id.ids)]
        )

    @api.model
    def _group_expand_stage(self, stages, domain):
        kind = self.env.context.get("default_type_id")
        if not kind:
            return stages.search([])
        return stages.search(["|", ("type_ids", "=", False), ("type_ids", "=", kind)])

    @api.depends(
        lambda self: [
            "base",
            "state",
            "apply_on",
            "note",
            "bom_id.active",
            *watched("bom_id", self.env),
            *watched("new_bom_id", self.env),
        ]
    )
    def _compute_difference(self):
        Snapshot = self.env["pan.plm.snapshot"]
        for change in self:
            if change.state in ("done", "cancel"):
                # As it was when it was applied, whatever happens to that version later.
                for name in ("has_conflict", "fingerprint"):
                    change[name] = change[name]
                change.line_ids = change.line_ids
                change.conflict_line_ids = change.conflict_line_ids
                continue
            base = change.base or {}
            ours = theirs = []
            new = {}
            if base:
                new = change._take_new(base)
                ours = Snapshot._difference(base, new)
                theirs = Snapshot._difference(base, change._take_current(base))
            change.has_conflict = bool(theirs) or bool(
                change.new_bom_id and not change.bom_id.active
            )
            change.line_ids = [
                (5, 0, 0),
                *(
                    (0, 0, {**row, "side": "ours", "sequence": n})
                    for n, row in enumerate(ours)
                ),
            ]
            change.conflict_line_ids = [
                (5, 0, 0),
                *(
                    (0, 0, {**row, "side": "theirs", "sequence": n})
                    for n, row in enumerate(theirs)
                ),
            ]
            seen = change.note if change.apply_on == "product" else None
            change.fingerprint = Snapshot._fingerprint(base, new, str(seen or ""))

    def _take_current(self, known=()):
        """What is used now, as values."""
        bom = self._current_bom().sudo()
        return self.env["pan.plm.snapshot"].sudo()._take(bom, known)

    def _take_new(self, known=()):
        """What this change makes of it, as values."""
        bom = self.new_bom_id.sudo()
        return self.env["pan.plm.snapshot"].sudo()._take(bom, known)

    def _current_bom(self):
        return self.bom_id._pan_now()

    @api.depends("bom_id", "state")
    def _compute_held_by(self):
        for change in self:
            waits = change.state in ("progress", "scheduled") and change.new_bom_id
            change.held_by = change._held_by() if waits else ""

    @api.depends("effectivity_date", "state")
    def _compute_is_late(self):
        now = fields.Datetime.now()
        for change in self:
            change.is_late = bool(
                change.state in ("draft", "progress")
                and change.effectivity_date
                and change.effectivity_date < now
            )

    @api.onchange("product_tmpl_id")
    def _onchange_product_tmpl_id(self):
        if self.bom_id.product_tmpl_id != self.product_tmpl_id:
            boms = self.product_tmpl_id.bom_ids
            self.bom_id = boms if len(boms) == 1 else False

    @api.onchange("bom_id")
    def _onchange_bom_id(self):
        if self.bom_id:
            self.product_tmpl_id = self.bom_id.product_tmpl_id

    @api.depends("number", "name")
    def _compute_display_name(self):
        for change in self:
            number = change.number if change.number != "/" else ""
            change.display_name = " ".join(filter(None, (number, change.name)))

    # -- what may be written --------------------------------------------------------------------

    @api.model
    def _protected_fields(self):
        """What only the buttons write, see write()."""
        return {
            "number",
            "state",
            "base",
            "new_bom_id",
            "done_date",
            "version",
            "line_ids",
            "conflict_line_ids",
            "has_conflict",
            "fingerprint",
            "approval_ids",
        }

    @api.model
    def default_get(self, fields):
        return own_defaults(self, super().default_get(fields), self._protected_fields())

    def onchange(self, values, field_names, fields_spec):
        """The screen does not send these. What changed is worked out with all rights: not of what somebody sent."""
        if not self.env.su:
            values = without(values, self._protected_fields())
        return super().onchange(values, field_names, fields_spec)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            vals_list = [without(vals, self._protected_fields()) for vals in vals_list]
        for vals in vals_list:
            if vals.get("number", "/") == "/":
                vals["number"] = (
                    self.env["ir.sequence"].sudo().next_by_code("pan.plm.change") or "/"
                )
        changes = super().create(vals_list)
        for change in changes:
            stages = change._stages()
            if not self.env.su and change.stage_id != stages[:1]:
                raise UserError(
                    self.env._("A new change starts in %s.", stages[:1].name)
                )
        changes._enter_stage()
        return changes

    def write(self, vals):
        if not vals.get("active", True):
            for change in self.filtered(lambda c: c.active and c.state == "scheduled"):
                raise UserError(
                    self.env._("%s is scheduled. Cancel it first.", change.display_name)
                )
        if self.env.su:
            return super().write(vals)
        if self._protected_fields() & vals.keys():
            raise UserError(self.env._("Use the buttons of the engineering change."))
        fixed = {"bom_id", "product_tmpl_id", "apply_on", "type_id", "company_id"}
        for change in self:
            differs = [
                name
                for name in fixed & vals.keys()
                if self._fields[name].convert_to_write(change[name], change)
                != vals[name]
            ]
            if differs and change.state != "draft":
                raise UserError(
                    self.env._("%s was started already.", change.display_name)
                )
        when = {"effectivity", "effectivity_date"} & vals.keys()
        if when and self.filtered(lambda c: c.state == "done"):
            raise UserError(self.env._("It was applied already."))
        if "stage_id" in vals:
            self._check_move(self.env["pan.plm.stage"].browse(vals["stage_id"]))
        old = {change: change.stage_id for change in self}
        result = super().write(vals)
        if {"note", "active"} & vals.keys():
            self._ask_approvers()
        moved = self.filtered(lambda c: c.stage_id != old[c])
        # Two types can share the stage it is in, and not the ones after it.
        (self if "type_id" in vals else moved)._enter_stage()
        if when:
            # It has to be planned again, for the new date.
            self.filtered(lambda c: c.state == "scheduled").sudo().state = "progress"
        return result

    def _check_move(self, stage):
        """Forward only with the approvals of every stage it leaves; to the last one only by applying it."""
        for change in self:
            if stage == change.stage_id:
                continue
            stages = change._stages()
            if stage not in stages:
                raise UserError(
                    self.env._(
                        "%(stage)s is not a stage of %(type)s.",
                        stage=stage.name,
                        type=change.type_id.name,
                    )
                )
            if change.state == "done":
                raise UserError(
                    self.env._("%s was applied already.", change.display_name)
                )
            if stage.is_final:
                raise UserError(
                    self.env._("%s gets there when it is applied.", change.display_name)
                )
            order = stages.ids
            if order.index(stage.id) > order.index(change.stage_id.id):
                change._check_approved(stage)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_without_a_version(self):
        if self.filtered(lambda c: c.state != "draft" and c.new_bom_id):
            raise UserError(
                self.env._("A change with a new version stays. Cancel it instead.")
            )


class PanPlmChangeLine(models.Model):
    """One thing that is different, in words that stay readable after the parts are gone."""

    _name = "pan.plm.change.line"
    _description = "Engineering Change Line"
    _order = "side, sequence, id"

    change_id = fields.Many2one(
        "pan.plm.change", required=True, index=True, ondelete="cascade"
    )
    sequence = fields.Integer()
    side = fields.Selection(
        [("ours", "This Change"), ("theirs", "Meanwhile")],
        required=True,
        default="ours",
    )
    kind = fields.Selection(
        [
            ("bom", "Bill of Materials"),
            ("operation", "Operation"),
            ("component", "Component"),
            ("byproduct", "By-product"),
        ],
        required=True,
        string="Part",
    )
    action = fields.Selection(
        [("add", "Added"), ("remove", "Removed"), ("update", "Changed")],
        required=True,
        string="What",
    )
    name = fields.Char()
    field_name = fields.Char()
    field_label = fields.Char("Field", compute="_compute_field_label")
    old_value = fields.Char("Old")
    new_value = fields.Char("New")

    @api.depends("field_name", "kind")
    @api.depends_context("lang")
    def _compute_field_label(self):
        models_of = self._models()
        for line in self:
            model = self.env.get(models_of.get(line.kind))
            known = model is not None and line.field_name in model._fields
            line.field_label = (
                model.fields_get([line.field_name], ["string"])
                .get(line.field_name, {})
                .get("string")
                if known
                else line.field_name
            )

    @api.model
    def _models(self):
        return MODELS
