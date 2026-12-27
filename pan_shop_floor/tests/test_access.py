# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.pan_shop_floor import turn_on_work_orders
from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from .common import ShopFloorCommon


@tagged("post_install", "-at_install")
class TestAccess(ShopFloorCommon):
    def test_only_manufacturing(self):
        workorder = self._order().workorder_ids[0]
        employee = new_test_user(self.env, "sf_other", "base.group_user")
        portal = new_test_user(self.env, "sf_portal", "base.group_portal")
        for user in (employee, portal):
            floor = self.floor(user)
            for call in (
                floor.home,
                floor.operators,
                floor.reasons,
                floor.all_orders,
                lambda floor=floor: floor.look_up(workorder.barcode),
                lambda floor=floor: floor.products(workorder.id, "Wood"),
                lambda floor=floor: floor.places(workorder.id),
                lambda floor=floor: floor.orders(self.saw_center.id),
                lambda floor=floor: floor.workorder(workorder.id),
                lambda floor=floor: floor.sign_in(badge="x"),
                lambda floor=floor: floor.run([]),
            ):
                with self.assertRaises(AccessError):
                    call()

    def test_other_company(self):
        company = self.env["res.company"].create({"name": "Other"})
        self.env.user.company_ids |= company
        env = self.env(context=dict(self.env.context, allowed_company_ids=company.ids))
        center = env["mrp.workcenter"].create(
            {"name": "Theirs", "company_id": company.id}
        )
        product = env["product.product"].create({"name": "x"})
        env["mrp.bom"].create(
            {
                "product_tmpl_id": product.product_tmpl_id.id,
                "company_id": company.id,
                "operation_ids": [(0, 0, {"name": "a", "workcenter_id": center.id})],
            }
        )
        order = env["mrp.production"].create({"product_id": product.id})
        order.action_confirm()
        workorder = order.workorder_ids
        self.assertTrue(self.floor().workorder(workorder.id)["gone"])
        self.refused("gone", workorder, "start")
        self.assertTrue(self.floor().orders(center.id)["gone"])
        self.refused("gone", order, "close", qty=1)
        self.assertTrue(self.floor().workorder(self.key(order))["gone"])
        self.assertFalse(self.floor().look_up(order.name))
        self.assertEqual(self.floor().places(workorder.id), [])
        self.assertEqual(self.floor().products(workorder.id, "Wood"), [])
        ours = self._order().workorder_ids[0]
        self.refused("gone", ours, "move", to=center.id)
        names = [c["name"] for c in self.floor().places(ours.id)]
        self.assertNotIn("Theirs", names)
        self.assertFalse(workorder.sudo().time_ids)

    def test_ready_to_use_after_the_install(self):
        self.assertTrue(self.operator.has_group("mrp.group_mrp_routings"))
        everybody = self.env.ref("base.group_user")
        routings = self.env.ref("mrp.group_mrp_routings")
        everybody._remove_group(routings)
        self.assertNotIn(routings, everybody.implied_ids)
        turn_on_work_orders(self.env)
        self.assertIn(routings, everybody.implied_ids)
        self.assertTrue(self.floor(self.boss).home()["can_create"])
        self.assertFalse(self.floor().home()["can_create"])
