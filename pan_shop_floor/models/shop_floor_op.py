# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import api, fields, models

KEEP_DAYS = 90
TRIES = 5
WAIT = timedelta(minutes=1)


class PanShopFloorOp(models.Model):
    """What a tablet sent, one row per tap. The number of a tap is unique, so it is booked once, however often the
    tablet sends it; a tap that comes again gets the answer of the first time."""

    _name = "pan.shop.floor.op"
    _description = "Shop Floor Tap"
    _order = "id desc"

    uid = fields.Char(required=True, readonly=True)
    kind = fields.Char(readonly=True)
    user_id = fields.Many2one("res.users", readonly=True, ondelete="cascade")
    employee_id = fields.Many2one("hr.employee", readonly=True, ondelete="set null")
    workorder_id = fields.Many2one(
        "mrp.workorder", readonly=True, ondelete="cascade", index="btree_not_null"
    )
    result = fields.Json(readonly=True)

    _uid_uniq = models.Constraint("unique (uid)", "This tap was sent already.")

    @api.model
    def _take(self, uid, kind):
        """A new record, or nothing when this number was taken before. A second request with the same number at the
        same moment waits here, and is run again by Odoo with what the first one did."""
        self.env.cr.execute(
            """INSERT INTO pan_shop_floor_op (uid, kind, user_id, create_uid, create_date, write_uid, write_date)
               VALUES (%s, %s, %s, %s, now() at time zone 'UTC', %s, now() at time zone 'UTC')
               ON CONFLICT (uid) DO NOTHING RETURNING id""",
            [uid, kind, self.env.uid, self.env.uid, self.env.uid],
        )
        row = self.env.cr.fetchone()
        return self.sudo().browse(row[0] if row else [])

    @api.model
    def _earlier(self, uid):
        return self.sudo().search(
            [("uid", "=", uid), ("user_id", "=", self.env.uid)], limit=1
        )

    @api.autovacuum
    def _gc_ops(self):
        limit = fields.Datetime.now() - timedelta(days=KEEP_DAYS)
        self.sudo().search([("create_date", "<", limit)], limit=10000).unlink()


class PanShopFloorTry(models.Model):
    """Wrong badges and PINs per user of Odoo, so per tablet."""

    _name = "pan.shop.floor.try"
    _description = "Shop Floor Sign In Attempts"

    user_id = fields.Many2one("res.users", required=True, ondelete="cascade")
    count = fields.Integer()
    until = fields.Datetime()

    _user_uniq = models.Constraint("unique (user_id)", "One row per user.")

    @api.model
    def _mine(self):
        """The row of this user, taken: guessing in ten requests at once counts as ten."""
        self.env.cr.execute(
            """INSERT INTO pan_shop_floor_try (user_id, count) VALUES (%s, 0)
               ON CONFLICT (user_id) DO UPDATE SET count = pan_shop_floor_try.count RETURNING id""",
            [self.env.uid],
        )
        mine = self.sudo().browse(self.env.cr.fetchone()[0])
        mine.invalidate_recordset()
        return mine

    def _is_waiting(self):
        return bool(self.until and self.until > fields.Datetime.now())

    def _wrong(self):
        self.count += 1
        if self.count >= TRIES:
            self.write({"count": 0, "until": fields.Datetime.now() + WAIT})

    def _right(self):
        self.write({"count": 0, "until": False})
