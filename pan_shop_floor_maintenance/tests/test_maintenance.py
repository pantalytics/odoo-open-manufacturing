# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import base64

from odoo.addons.pan_shop_floor.tests.common import ShopFloorCommon
from odoo.tests import tagged

PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
    "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


@tagged("post_install", "-at_install")
class TestMaintenance(ShopFloorCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.blade, cls.brush = cls.env["maintenance.equipment"].create(
            [
                {"name": "Blade", "pan_workcenter_id": cls.saw_center.id},
                {"name": "Brush", "pan_workcenter_id": cls.paint_center.id},
            ]
        )
        cls.order = cls._order()
        cls.sawing = cls.order.workorder_ids[0]

    def _requests(self):
        return self.order.pan_maintenance_ids

    def test_request(self):
        screen = self.floor().workorder(self.sawing.id)
        self.assertEqual(
            screen["maintenance"]["equipment"], [{"id": self.blade.id, "name": "Blade"}]
        )
        self.ok(
            self.sawing,
            "maintenance",
            title=" Blunt ",
            equipment=self.blade.id,
            picture=PNG,
        )
        request = self._requests()
        self.assertEqual(request.name, "Blunt")
        self.assertEqual(request.pan_workorder_id, self.sawing)
        self.assertEqual(request.pan_workcenter_id, self.saw_center)
        self.assertEqual(request.equipment_id, self.blade)
        self.assertEqual(request.maintenance_type, "corrective")
        self.assertFalse(request.pan_block_workcenter)
        self.assertEqual(request.message_ids.attachment_ids.raw, base64.b64decode(PNG))

    def test_booked_once(self):
        for _ in range(2):
            self.ok(self.sawing, "maintenance", uid="same", title="Blunt")
        self.assertEqual(len(self._requests()), 1)

    def test_refused(self):
        self.refused("title", self.sawing, "maintenance", title="  ")
        self.refused(
            "equipment",
            self.sawing,
            "maintenance",
            title="Dry",
            equipment=self.brush.id,
        )
        self.refused(
            "picture",
            self.sawing,
            "maintenance",
            title="Blunt",
            picture=base64.b64encode(b"<svg/>").decode(),
        )
        self.env["maintenance.team"].search([]).active = False
        self.refused("team", self.sawing, "maintenance", title="Blunt")
        self.assertFalse(self._requests())

    def test_who_stands_there(self):
        """Signed in at the tablet: the request is of that employee, not of the tablet."""
        self.env.company.pan_shop_floor_sign_in = True
        ann = self.env["hr.employee"].create({"name": "Ann", "barcode": "BADGE1"})
        key = self.floor().sign_in(badge="BADGE1")["pass"]
        self.ok(
            self.sawing,
            "maintenance",
            title="Blunt",
            operator=key,
        )
        self.assertEqual(self._requests().employee_id, ann)
