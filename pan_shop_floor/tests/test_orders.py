# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import HttpCase, tagged

from .common import ShopFloorCommon


@tagged("post_install", "-at_install")
class TestOrders(ShopFloorCommon):
    """All open orders, and those without work orders from the first tap to the stock."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Product = cls.env["product.product"].create
        cls.box = Product({"name": "Box", "is_storable": True, "barcode": "BOX"})
        cls._bom(cls.box, [(cls.wood, 2), (cls.glue, 1)], operation_ids=[])
        cls.pump = Product({"name": "Pump", "is_storable": True, "tracking": "serial"})
        cls._bom(cls.pump, operation_ids=[])
        cls.varnish_center = cls.env["mrp.workcenter"].create({"name": "Varnish"})

    @classmethod
    def _bom(cls, product, components=None, **vals):
        if "operation_ids" not in vals:
            return super()._bom(product, components, **vals)
        return cls.env["mrp.bom"].create(
            {
                "product_tmpl_id": product.product_tmpl_id.id,
                "consumption": "warning",
                "bom_line_ids": [
                    (0, 0, {"product_id": component.id, "product_qty": quantity})
                    for component, quantity in (components or [(cls.wood, 2)])
                ],
            }
        )

    def _glue(self, order):
        return order.move_raw_ids.filtered(lambda m: m.product_id == self.glue)

    def test_the_list(self):
        table, box = self._order(), self._order(self.box)
        draft = self.env["mrp.production"].create({"product_id": self.box.id})
        cards = {card["id"]: card for card in self.floor().all_orders()["orders"]}
        self.assertEqual(cards[self.key(table)]["name"], "Sawing")
        self.assertEqual(cards[self.key(box)]["state"], "ready")
        self.assertNotIn(self.key(draft), cards)
        found = self.floor().all_orders(search=box.name)["orders"]
        self.assertEqual([card["id"] for card in found], [self.key(box)])

    def test_scan(self):
        order, table = self._order(self.box), self._order()
        look_up = self.floor().look_up
        self.assertEqual(look_up(order.name), self.key(order))
        self.assertEqual(look_up("BOX"), self.key(order))
        self.assertEqual(
            look_up(table.workorder_ids[0].barcode), table.workorder_ids[0].id
        )
        self.assertFalse(look_up("nothing"))
        self.assertFalse(look_up(""))
        self._order(self.box)
        self.assertFalse(look_up("BOX"), "which of the two?")

    def test_close(self):
        order = self._order(self.box)
        shown = self.floor().workorder(self.key(order))
        self.assertEqual([c["needed"] for c in shown["components"]], [10, 5])
        ask = self.tap(order, "close", qty=5)
        self.assertEqual(ask["options"][0]["key"], "less")
        self.assertEqual(order.qty_producing, 0, "nothing of a question")
        self.ok(order, "component", move=self._glue(order).id, qty=5, seen=0, lot="G2")
        self.ok(order, "close", qty=5)
        self.assertEqual(order.state, "done")
        self.assertEqual(self.on_hand(self.wood), 990)
        self.assertEqual(self.on_hand(self.glue, self.lots[1]), 5)
        self.assertEqual(self.on_hand(self.box), 5)
        self.refused("closed", order, "close", qty=5)

    def test_close_with_a_backorder(self):
        order = self._order(self.box)
        self.ok(order, "component", move=self._glue(order).id, qty=3, seen=0, lot="G1")
        ask = self.tap(order, "close", qty=3)
        self.assertEqual(
            {o["key"] for o in ask["options"]}, {"backorder", "no_backorder"}
        )
        self.ok(order, "close", qty=3, yes=["backorder"])
        rest = order.production_group_id.production_ids - order
        self.assertEqual(rest.product_qty, 2)
        self.ok(rest, "component", move=self._glue(rest).id, qty=2, seen=0, lot="G1")
        self.ok(rest, "close", qty=2)
        self.assertEqual(self.on_hand(self.wood), 990)
        self.assertEqual(self.on_hand(self.glue, self.lots[0]), 5)
        self.assertEqual(self.on_hand(self.box), 5)

    def test_close_without_a_backorder_and_with_more(self):
        order = self._order(self.box)
        self.ok(order, "close", qty=3, yes=["less", "consumption", "no_backorder"])
        self.assertEqual(self.on_hand(self.wood), 994)
        more = self._order(self.box)
        self.assertEqual(self.tap(more, "close", qty=6)["options"][0]["key"], "more")
        self.ok(more, "close", qty=6, yes=["more", "less", "consumption"])
        self.assertEqual(self.on_hand(self.wood), 994 - 12)
        self.assertEqual(self.on_hand(self.box), 9)

    def test_a_corrected_component_stays(self):
        order = self._order(self.box)
        wood = order.move_raw_ids - self._glue(order)
        self.ok(order, "component", move=wood.id, qty=13, seen=10)
        self.ok(order, "close", qty=5, yes=["less", "consumption"])
        self.assertEqual(self.on_hand(self.wood), 987)

    def test_serial_numbers(self):
        order = self._order(self.pump, 3)
        self.refused("lot", order, "close", qty=2)
        for name in ("P1", "P2"):
            self.ok(order, "lot", name=name)
        self.refused("lot", order, "close", qty=3)
        self.ok(order, "close", qty=2, yes=["backorder"])
        self.assertEqual(self.on_hand(self.pump), 2)
        self.assertEqual(self.on_hand(self.wood), 996)
        rest = order.production_group_id.production_ids - order
        self.ok(rest, "lot", name="P3")
        self.ok(rest, "close", qty=1)
        self.assertEqual(self.on_hand(self.wood), 994)

    def test_scrap_and_add(self):
        order = self._order(self.box)
        self.ok(order, "scrap", product=self.wood.id, qty=1)
        self.assertEqual(order.scrap_ids.product_id, self.wood)
        self.ok(order, "add_component", product=self.wood.id, qty=2)
        self.ok(order, "close", qty=5, yes=["less", "consumption"])
        self.assertEqual(self.on_hand(self.wood), 1000 - 1 - 2 - 10)

    def test_a_work_order_is_added(self):
        order = self._order(self.box)
        wood = order.move_raw_ids - self._glue(order)
        self.ok(order, "component", move=wood.id, qty=12, seen=10)
        self.ok(
            order, "add_workorder", name="Varnish", workcenter=self.varnish_center.id
        )
        self.refused("changed", order, "close", qty=5)
        self.refused("changed", order, "component", move=wood.id, qty=1, seen=12)
        shown = self.floor().workorder(self.key(order))
        self.assertEqual([w["name"] for w in shown["workorders"]], ["Varnish"])
        self.assertFalse(shown["components"])
        varnish = order.workorder_ids
        self.ok(
            varnish, "component", move=self._glue(order).id, qty=5, seen=0, lot="G1"
        )
        self.ok(varnish, "done", qty=5, seen=0)
        self.ok(varnish, "close", yes=["consumption"])
        self.assertEqual(self.on_hand(self.wood), 988)
        self.assertEqual(self.on_hand(self.box), 5)

    def test_what_goes_by_work_orders(self):
        order = self._order()
        self.refused("changed", order, "close", qty=5)
        self.refused("unknown", order, "done", qty=5, seen=0)
        self.refused("unknown", order, "start")
        self.ok(order, "note", text="x")
        self.assertEqual(order.state, "confirmed")

    def test_not_an_order_of_here(self):
        for key in ("mo-0", "mo-x", "mo-", "12", None, True, 0):
            self.assertTrue(self.floor().workorder(key)["gone"], key)
        order = self._order(self.box)
        order.action_cancel()
        self.refused("closed", order, "close", qty=5)
        self.refused("closed", order, "component", move=1, qty=5, seen=0)

    # -- whether the components are there ------------------------------------------------------

    def test_available(self):
        there = self._order()
        short = self._order(quantity=600)
        cards = {c["id"]: c["available"] for c in self.floor().all_orders()["orders"]}
        self.assertEqual(cards[self.key(there)], {"state": "available"})
        self.assertEqual(cards[self.key(short)], {"state": "missing"})
        cards = self.floor().orders(self.saw_center.id, None, None, True)["orders"]
        self.assertEqual([c["id"] for c in cards], there.workorder_ids[0].ids)
        cards = self.floor().orders(self.paint_center.id, None, None, True)["orders"]
        self.assertEqual(len(cards), 2, "nothing is used at the painting")
        found = self.floor().all_orders(None, None, True)["orders"]
        self.assertNotIn(self.key(short), [c["id"] for c in found])
        shown = self.floor().workorder(short.workorder_ids[0].id)["components"]
        self.assertTrue(shown[0]["missing"])

    def test_buttons(self):
        order = self._order()
        screen = order.action_pan_shop_floor()["params"]["screen"]
        self.assertEqual(screen, f"order-mo-{order.id}")
        screen = order.workorder_ids[0].action_pan_shop_floor()["params"]["screen"]
        self.assertEqual(screen, f"order-{order.workorder_ids[0].id}")


@tagged("post_install", "-at_install")
class TestInstall(HttpCase):
    def test_the_app_has_its_own_icon(self):
        url = (
            "/web/manifest.scoped_app_manifest?path=%2Fscoped_app%2Fshop-floor&app_id="
        )
        manifest = self.url_open(f"{url}pan_shop_floor").json()
        self.assertEqual(manifest["start_url"], "/scoped_app/shop-floor")
        icon = self.url_open(manifest["icons"][0]["src"])
        self.assertEqual(icon.headers["Content-Type"], "image/png")
        self.assertIn("pan_shop_floor", icon.url)
        other = self.url_open(f"{url}mrp").json()
        self.assertIn("/mrp/", other["icons"][0]["src"])
