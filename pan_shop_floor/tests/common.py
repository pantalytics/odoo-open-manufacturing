# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import uuid

from odoo.tests import TransactionCase, new_test_user


class ShopFloorCommon(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(
            context=dict(cls.env.context, tracking_disable=True, lang="en_US")
        )
        cls.company = cls.env.company
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.company.id)], limit=1
        )
        cls.stock = cls.warehouse.lot_stock_id
        cls.make = cls.warehouse.manu_type_id
        cls.operator = new_test_user(
            cls.env, "sf_operator", "mrp.group_mrp_user", tz="UTC"
        )
        cls.operator_2 = new_test_user(
            cls.env, "sf_operator_2", "mrp.group_mrp_user", tz="UTC"
        )
        cls.boss = new_test_user(cls.env, "sf_boss", "mrp.group_mrp_manager", tz="UTC")
        cls.saw_center, cls.paint_center = cls.env["mrp.workcenter"].create(
            [{"name": "Saw"}, {"name": "Paint"}]
        )
        Product = cls.env["product.product"].create
        cls.wood = Product({"name": "Wood", "is_storable": True, "barcode": "WOOD"})
        cls.glue = Product({"name": "Glue", "is_storable": True, "tracking": "lot"})
        cls.table = Product({"name": "Table", "is_storable": True})
        cls.quant = cls.env["stock.quant"]
        cls.quant._update_available_quantity(cls.wood, cls.stock, 1000)
        cls.lots = cls.env["stock.lot"].create(
            [{"name": name, "product_id": cls.glue.id} for name in ("G1", "G2")]
        )
        for lot in cls.lots:
            cls.quant._update_available_quantity(cls.glue, cls.stock, 10, lot_id=lot)
        cls._bom(cls.table)
        # As Odoo makes one: nobody says at which operation a component is consumed.
        cls.shelf = Product({"name": "Shelf", "is_storable": True})
        bom = cls._bom(cls.shelf, [(cls.wood, 2), (cls.glue, 1)])
        bom.bom_line_ids.operation_id = False

    @classmethod
    def _bom(cls, product, components=None, **vals):
        bom = cls.env["mrp.bom"].create(
            {
                "product_tmpl_id": product.product_tmpl_id.id,
                "product_qty": 1,
                "consumption": "warning",
                "bom_line_ids": [
                    (0, 0, {"product_id": component.id, "product_qty": quantity})
                    for component, quantity in (components or [(cls.wood, 2)])
                ],
                "operation_ids": [
                    (0, 0, {"name": "Sawing", "workcenter_id": cls.saw_center.id}),
                    (0, 0, {"name": "Painting", "workcenter_id": cls.paint_center.id}),
                ],
                **vals,
            }
        )
        bom.bom_line_ids.operation_id = bom.operation_ids[0]
        return bom

    @classmethod
    def _order(cls, product=None, quantity=5):
        order = cls.env["mrp.production"].create(
            {"product_id": (product or cls.table).id, "product_qty": quantity}
        )
        order.action_confirm()
        order.action_assign()
        return order

    def floor(self, user=None):
        return self.env["pan.shop.floor"].with_user(user or self.operator)

    def key(self, work):
        """How the screen calls a work order, or an order as a whole."""
        return f"mo-{work.id}" if work._name == "mrp.production" else work.id

    def on_hand(self, product, lot=None):
        """As the stock itself says it."""
        self.env.flush_all()
        self.env.cr.execute(
            """SELECT COALESCE(SUM(quantity), 0) FROM stock_quant q JOIN stock_location l ON l.id = q.location_id
               WHERE l.usage = 'internal' AND q.product_id = %s AND (%s IS NULL OR q.lot_id = %s)""",
            [product.id, lot and lot.id, lot and lot.id],
        )
        return self.env.cr.fetchone()[0]

    def finish(self, order, quantity, *yes):
        """Done at every work order that is left, and closed."""
        for workorder in order.workorder_ids:
            if workorder.state not in ("done", "cancel"):
                self.ok(workorder, "done", qty=quantity, seen=0)
        self.ok(order.workorder_ids[-1:], "close", yes=list(yes))

    def tap(self, workorder, kind, user=None, uid=None, **values):
        """One tap; gives its result."""
        self.last = self.floor(user).run(
            [
                {
                    "uid": uid or str(uuid.uuid4()),
                    "kind": kind,
                    "workorder": self.key(workorder),
                    **values,
                }
            ]
        )
        self.env.invalidate_all()
        return self.last["results"][0]

    def ok(self, workorder, kind, **values):
        result = self.tap(workorder, kind, **values)
        self.assertTrue(result["ok"], result)
        return result

    def refused(self, code, workorder, kind, **values):
        result = self.tap(workorder, kind, **values)
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["code"], code, result)
        return result["message"]
