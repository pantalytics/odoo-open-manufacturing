# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.pan_quality.tests.test_quality_label import LabelCommon
from odoo.tests import new_test_user


class QualityMrpCommon(LabelCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.operator = new_test_user(
            cls.env, "q_operator", "mrp.group_mrp_user", tz="UTC"
        )
        cls.planner = new_test_user(
            cls.env,
            "q_planner",
            "mrp.group_mrp_manager,mrp.group_mrp_routings",
            tz="UTC",
        )
        cls.workcenter = cls.env["mrp.workcenter"].create({"name": "Saw"})
        cls.workcenter_2 = cls.env["mrp.workcenter"].create({"name": "Paint"})
        cls.wood = cls.env["product.product"].create(
            {"name": "Wood", "is_storable": True}
        )
        cls.env["stock.quant"]._update_available_quantity(cls.wood, cls.stock, 1000)
        cls.table = cls.env["product.product"].create(
            {"name": "Table", "is_storable": True}
        )
        cls.bom = cls._bom(cls.table)
        cls.saw, cls.paint = cls.bom.operation_ids
        cls.make = cls.warehouse.manu_type_id

    @classmethod
    def _bom(cls, product):
        return cls.env["mrp.bom"].create(
            {
                "product_tmpl_id": product.product_tmpl_id.id,
                "product_qty": 1,
                "bom_line_ids": [(0, 0, {"product_id": cls.wood.id, "product_qty": 2})],
                "operation_ids": [
                    (0, 0, {"name": "Sawing", "workcenter_id": cls.workcenter.id}),
                    (0, 0, {"name": "Painting", "workcenter_id": cls.workcenter_2.id}),
                ],
            }
        )

    @classmethod
    def _step(cls, operation=None, **vals):
        return cls.env["pan.quality.point"].create(
            {
                "title": "Look",
                "operation_id": (operation or cls.saw).id,
                "test_type": "pass_fail",
                **vals,
            }
        )

    @classmethod
    def _order(cls, product=None, quantity=5, user=None):
        order = cls.env["mrp.production"].create(
            {"product_id": (product or cls.table).id, "product_qty": quantity}
        )
        order.action_confirm()
        return order.with_user(user or cls.operator)
