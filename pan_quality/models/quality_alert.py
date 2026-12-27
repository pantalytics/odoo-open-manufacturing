# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class PanQualityAlert(models.Model):
    """Something is wrong with a product or an order, and somebody finds out why."""

    _name = "pan.quality.alert"
    _description = "Quality Alert"
    _inherit = ["mail.thread.cc", "mail.activity.mixin"]
    _order = "priority desc, id desc"
    _check_company_auto = True
    _primary_email = "email_from"

    name = fields.Char("Reference", readonly=True, copy=False, default="/")
    title = fields.Char(required=True, tracking=True)
    stage_id = fields.Many2one(
        "pan.quality.alert.stage",
        "Stage",
        required=True,
        index=True,
        tracking=True,
        copy=False,
        ondelete="restrict",
        default=lambda self: self.env["pan.quality.alert.stage"].search([], limit=1),
        group_expand="_read_group_stage_ids",
        domain="['|', ('team_ids', '=', False), ('team_ids', 'in', team_id)]",
    )
    is_closed = fields.Boolean(related="stage_id.done", store=True)
    company_id = fields.Many2one(
        "res.company", required=True, index=True, default=lambda self: self.env.company
    )
    team_id = fields.Many2one(
        "pan.quality.team", "Team", check_company=True, index="btree_not_null"
    )
    user_id = fields.Many2one("res.users", "Responsible", tracking=True)
    priority = fields.Selection(
        [("0", "Normal"), ("1", "Low"), ("2", "High"), ("3", "Very High")], default="0"
    )
    color = fields.Integer()
    tag_ids = fields.Many2many("pan.quality.tag", string="Tags")
    reason_id = fields.Many2one("pan.quality.reason", "Root Cause", tracking=True)
    partner_id = fields.Many2one("res.partner", "Vendor", check_company=True)
    email_from = fields.Char("Email")
    product_id = fields.Many2one("product.product", "Product", check_company=True)
    lot_ids = fields.Many2many(
        "stock.lot",
        string="Lots/Serial Numbers",
        domain="[('product_id', '=', product_id)]",
        check_company=True,
    )
    lot_name = fields.Char("Lot/Serial Number")
    picking_id = fields.Many2one(
        "stock.picking", "Transfer", index="btree_not_null", check_company=True
    )
    check_id = fields.Many2one(
        "pan.quality.check", "Check", index="btree_not_null", check_company=True
    )
    picture = fields.Image(max_width=1920, max_height=1920)
    description = fields.Html()
    corrective_action = fields.Html()
    preventive_action = fields.Html()
    date_assign = fields.Datetime("Assigned On", readonly=True, copy=False)
    date_close = fields.Datetime("Closed On", readonly=True, copy=False)

    @api.model
    def _read_group_stage_ids(self, stages, domain):
        return stages.search([])

    @api.depends("name", "title")
    def _compute_display_name(self):
        for alert in self:
            alert.display_name = " ".join(filter(None, [alert.name, alert.title]))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "/") == "/":
                vals["name"] = (
                    self.env["ir.sequence"].sudo().next_by_code("pan.quality.alert")
                    or "/"
                )
        alerts = super().create(vals_list)
        for alert in alerts:
            if not alert.team_id:
                alert.team_id = self.env["pan.quality.team"].search(
                    [("company_id", "in", [False, alert.company_id.id])],
                    order="company_id, sequence, id",
                    limit=1,
                )
            alert._tell_somebody()
            alert._set_dates()
            alert._link_lot()
        return alerts

    @api.model
    def message_new(self, msg_dict, custom_values=None):
        """A mail to the address of a team. The mail itself is the first message of the alert."""
        values = dict(custom_values or {})
        team = self.env["pan.quality.team"].browse(values.get("team_id"))
        if team.company_id:
            values["company_id"] = team.company_id.id
        values["name"] = "/"
        values["title"] = msg_dict.get("subject") or self.env._("No Subject")
        values.setdefault(
            "stage_id",
            self.env["pan.quality.alert.stage"]
            .search([("team_ids", "in", [False, *team.ids])], limit=1)
            .id,
        )
        return super().message_new(msg_dict, values)

    def write(self, vals):
        res = super().write(vals)
        if "stage_id" in vals or "user_id" in vals:
            for alert in self:
                alert._set_dates()
        return res

    def _tell_somebody(self):
        """An alert that nobody has to do is seen by nobody: its responsible, or else the team."""
        if self.is_closed:
            return
        for user in self.user_id or self.sudo().team_id.user_ids:
            self.sudo().activity_schedule(
                "mail.mail_activity_data_todo", user_id=user.id, summary=self.title
            )

    def _set_dates(self):
        now = fields.Datetime.now()
        if self.user_id and not self.date_assign:
            self.date_assign = now
        if self.stage_id.done and not self.date_close:
            self.date_close = now
        elif not self.stage_id.done and self.date_close:
            self.date_close = False

    def _link_lot(self):
        """The lot of a check can be a name only, while the goods come in."""
        if self.lot_name and self.product_id and not self.lot_ids:
            self.lot_ids = self.env["stock.lot"].search(
                [
                    ("name", "=", self.lot_name),
                    ("product_id", "=", self.product_id.id),
                    ("company_id", "in", [False, self.company_id.id]),
                ],
                limit=1,
            )
