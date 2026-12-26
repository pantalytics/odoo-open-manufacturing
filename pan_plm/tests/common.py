# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.fields import Command
from odoo.tests import TransactionCase, new_test_user


class PlmCommon(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        groups = "pan_plm.group_user"
        cls.engineer = new_test_user(cls.env, "plm-engineer", groups=groups)
        cls.approver = new_test_user(cls.env, "plm-approver", groups=groups)
        cls.operator = new_test_user(
            cls.env, "plm-operator", groups="mrp.group_mrp_user"
        )
        cls.manager = new_test_user(
            cls.env, "plm-manager", groups="mrp.group_mrp_manager"
        )
        cls.table, cls.wood, cls.screw, cls.glue = cls.env["product.product"].create(
            [
                {"name": name, "is_storable": True}
                for name in ("Table", "Wood", "Screw", "Glue")
            ]
        )
        cls.saw = cls.env["mrp.workcenter"].create({"name": "Saw"})
        cls.bom = cls.env["mrp.bom"].create(
            {
                "product_tmpl_id": cls.table.product_tmpl_id.id,
                "operation_ids": [
                    Command.create(
                        {
                            "name": name,
                            "workcenter_id": cls.saw.id,
                            "time_cycle_manual": 10,
                            "sequence": n,
                        }
                    )
                    for n, name in enumerate(("Cut", "Drill"))
                ],
                "bom_line_ids": [
                    Command.create({"product_id": cls.wood.id, "product_qty": 4}),
                    Command.create({"product_id": cls.screw.id, "product_qty": 8}),
                ],
            }
        )
        cls.bom.bom_line_ids[0].operation_id = cls.bom.operation_ids[0]
        # Stages of our own: what a database has is not ours to lean on.
        cls.type = cls.env["pan.plm.type"].create({"name": "Test"})
        cls.new, cls.review, cls.ready, cls.final = cls.env["pan.plm.stage"].create(
            [
                {"name": name, "sequence": -100 + n, "type_ids": cls.type.ids, **vals}
                for n, (name, vals) in enumerate(
                    (
                        ("New", {}),
                        ("Review", {}),
                        ("Ready", {"allow_apply": True}),
                        ("Applied", {"is_final": True}),
                    )
                )
            ]
        )
        other = cls.env["pan.plm.type"].search([("id", "!=", cls.type.id)])
        cls.env["pan.plm.stage"].search([("type_ids", "=", False)]).type_ids = other

    @classmethod
    def _role(cls, stage, users, **vals):
        return cls.env["pan.plm.role"].create(
            {"name": "Production", "stage_id": stage.id, "user_ids": users.ids, **vals}
        )

    def _change(self, start=True, user=None, **vals):
        change = (
            self.env["pan.plm.change"]
            .with_user(user or self.engineer)
            .create(
                {
                    "name": "Stronger",
                    "type_id": self.type.id,
                    "product_tmpl_id": self.bom.product_tmpl_id.id,
                    "bom_id": self.bom.id,
                    **vals,
                }
            )
        )
        if start:
            change.action_start()
        return change

    def _line(self, bom, product):
        return bom.bom_line_ids.filtered(lambda line: line.product_id == product)

    def _rows(self, lines):
        return {(x.kind, x.action, x.name, x.field_name or "") for x in lines}

    def _answer(self, change, user, answer="approve"):
        change = change.with_user(user)
        change = change.with_context(pan_seen=change.fingerprint)
        return getattr(change, f"action_{answer}")()
