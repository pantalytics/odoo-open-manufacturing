# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from importlib import util

from odoo.fields import Command
from odoo.tests import TransactionCase, new_test_user
from odoo.tools import file_path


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

    def _migrate(self, version):
        """The script at the end of an update, from this version."""
        path = file_path("pan_plm/migrations/19.0.1.4.0/end-migration.py")
        spec = util.spec_from_file_location("plm_migration", path)
        module = util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.env.flush_all()
        module.migrate(self.env.cr, version)
        self.env.invalidate_all()

    def _apply(self, change):
        change.stage_id = self.ready
        change.action_apply()
        self.assertEqual(change.state, "done")


class DocumentCommon(PlmCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product = cls.table.product_tmpl_id
        cls.drawing = cls._file(cls.product, "drawing.pdf", b"one")
        cls.manual = cls._file(cls.product, "manual.pdf", b"read")

    @classmethod
    def _file(cls, record, name, raw, user=None, **vals):
        return (
            cls.env["product.document"]
            .with_user(user or cls.env.user)
            .create(
                {
                    "name": name,
                    "raw": raw,
                    "res_model": record._name,
                    "res_id": record.id,
                    "attached_on_mrp": "bom",
                    **vals,
                }
            )
        )

    def _of(self, change, name):
        return change.document_ids.filtered(lambda d: d.name == name)

    def _now(self, documents):
        return {d.name: d.raw for d in documents}

    def _bom_files(self, bom):
        """Of the bill of materials itself."""
        found = self.env["product.document"].search(
            [("res_model", "=", "mrp.bom"), ("res_id", "=", bom.id)]
        )
        return self._now(found)

    def _product_files(self):
        found = self.env["product.document"].search(
            [("res_model", "=", "product.template"), ("res_id", "=", self.product.id)]
        )
        return self._now(found)
