# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
# For `odoo shell`, by ci_test.sh: use what is installed, uninstall it, and look at what is left. An installed module that
# was never used says nothing: its tables are empty.
# ruff: noqa: F821
Module = env["ir.module.module"]
ours = Module.search([("name", "=like", "pan_%"), ("state", "=", "installed")])
names = set(ours.mapped("name"))
print("USED", sorted(names))
warehouse = env["stock.warehouse"].search([], limit=1)
stock = warehouse.lot_stock_id
wood = env["product.product"].create({"name": "CI wood", "is_storable": True})
env["stock.quant"]._update_available_quantity(wood, stock, 100)
supplier = env.ref("stock.stock_location_suppliers")
places = {"location_id": supplier.id, "location_dest_id": stock.id}

if "pan_quality" in names:
    point = env["pan.quality.point"].create(
        {"title": "CI", "picking_type_ids": [(6, 0, warehouse.in_type_id.ids)]}
    )
    env["pan.quality.team"].search([], limit=1).alias_name = "ci-quality"
    env["pan.quality.alert"].create({"title": "CI"}).activity_schedule(
        "mail.mail_activity_data_todo", user_id=2
    )
picking = env["stock.picking"].create(
    {
        "picking_type_id": warehouse.in_type_id.id,
        **places,
        "move_ids": [(0, 0, {"product_id": wood.id, "product_uom_qty": 5, **places})],
    }
)
picking.action_confirm()
if "pan_quality" in names:
    assert picking.pan_check_ids
    picking.pan_check_ids.action_pass()
picking.button_validate()
assert picking.state == "done"

order = bom = env["res.partner"]
if "mrp" in Module.search([("state", "=", "installed")]).mapped("name"):
    table = env["product.product"].create({"name": "CI table", "is_storable": True})
    center = env["mrp.workcenter"].create({"name": "CI saw"})
    bom = env["mrp.bom"].create(
        {
            "product_tmpl_id": table.product_tmpl_id.id,
            "operation_ids": [(0, 0, {"name": "Saw", "workcenter_id": center.id})],
            "bom_line_ids": [(0, 0, {"product_id": wood.id, "product_qty": 2})],
        }
    )
    if "pan_mrp_maintenance" in names:
        request = env["maintenance.request"].create(
            {
                "name": "CI",
                "pan_workcenter_id": center.id,
                "schedule_date": "2040-01-02 10:00:00",
                "pan_block_workcenter": True,
                "stage_id": env["maintenance.stage"]
                .search([("pan_confirmed", "=", True)], limit=1)
                .id,
            }
        )
        assert request.pan_leave_id
    if "pan_quality_mrp" in names:
        env["pan.quality.point"].create(
            {"title": "CI step", "operation_id": bom.operation_ids.id}
        )
    if "pan_plm" in names:
        env["product.document"].create(
            {
                "name": "CI drawing",
                "raw": b"one",
                "res_model": "product.template",
                "res_id": table.product_tmpl_id.id,
                "attached_on_mrp": "bom",
            }
        )
        jig = {"name": "CI jig", "raw": b"one"}
        jig = env["ir.attachment"].create(
            {**jig, "res_model": "mrp.bom", "res_id": bom.id}
        )
        jig._post_add_create()
        env["pan.plm.type"].create({"name": "CI", "alias_name": "ci-changes"})
        change = env["pan.plm.change"].create(
            {
                "name": "CI",
                "product_tmpl_id": table.product_tmpl_id.id,
                "bom_id": bom.id,
                "stage_id": env["pan.plm.change"]
                .new({"type_id": env["pan.plm.type"].search([], limit=1).id})
                ._stages()[:1]
                .id,
            }
        )
        change.action_start()
        change.new_bom_id.bom_line_ids.product_qty = 3
        change.document_ids.raw = b"two"
        change.stage_id = change._stages().filtered("allow_apply")[:1]
        change.action_apply()
        assert change.state == "done" and change.line_ids
        open_change = change.copy({"bom_id": change.new_bom_id.id})
        open_change.action_start()
        bom = change.new_bom_id
    order = env["mrp.production"].create({"product_id": table.id, "product_qty": 2})
    order.action_confirm()
    order.action_assign()
    if "pan_shop_floor" in names:
        floor, workorder = env["pan.shop.floor"], order.workorder_ids

        def tap(kind, **values):
            op = {"uid": f"ci-{kind}", "kind": kind, "workorder": workorder.id}
            result = floor.run([{**op, "age": 0, **values}])["results"][0]
            assert result["ok"], result

        person = env["hr.employee"].create({"name": "CI", "user_id": env.uid})
        center.pan_employee_ids = workorder.pan_assigned_employee_ids = person
        if "pan_shop_floor_cost" in names:
            person.hourly_cost, center.pan_employee_cost = 30, True
        if "pan_shop_floor_plm" in names:
            tap("suggest", what="new", title="CI look", note="Twice")
            assert env["pan.plm.suggestion"].search([]).change_id.bom_id == bom
        if "pan_shop_floor_maintenance" in names:
            tap("maintenance", title="CI")
        tap("start")
        for step in floor.workorder(workorder.id)["steps"]:
            tap("step", step=step["id"], result="pass")
        tap("done", qty=2, seen=0)
        assert workorder.state == "done"
        if "pan_shop_floor_cost" in names:
            tap("close")
            assert workorder.pan_employee_costs_hour == 30
    if "pan_mrp_analysis" in names:
        if order.state != "done":
            order.qty_producing = 2
            order._set_qty_producing()
            order.button_mark_done()
        assert env["pan.mrp.analysis"].browse(order.id).quantity_produced == 2

env.cr.commit()
kept = [
    (record._name, record.id, record._fields["state"] and record.state)
    if "state" in record._fields
    else (record._name, record.id, record.active)
    for record in (picking, order, bom)
    if record
]

ours.button_immediate_uninstall()
env = env(cr=env.registry.cursor())
left = 0
for query in (
    "SELECT count(*) FROM ir_module_module WHERE name LIKE 'pan\\_%' AND state NOT IN ('uninstalled', 'uninstallable')",
    "SELECT count(*) FROM ir_model WHERE model LIKE 'pan.%'",
    "SELECT count(*) FROM ir_model_fields WHERE name LIKE 'pan\\_%'",
    "SELECT count(*) FROM ir_model_data WHERE module LIKE 'pan\\_%'",
    "SELECT count(*) FROM information_schema.tables WHERE table_name LIKE 'pan\\_%' OR table_name LIKE '%\\_pan\\_%'",
    "SELECT count(*) FROM information_schema.columns WHERE column_name LIKE 'pan\\_%'",
    "SELECT count(*) FROM pg_constraint WHERE conname LIKE 'pan\\_%'",
    "SELECT count(*) FROM mail_alias WHERE alias_name = 'ci-quality'",
    "SELECT count(*) FROM mail_activity WHERE res_model LIKE 'pan.%'",
    "SELECT count(*) FROM mail_message WHERE model LIKE 'pan.%'",
    "SELECT count(*) FROM mail_followers WHERE res_model LIKE 'pan.%'",
    "SELECT count(*) FROM ir_attachment WHERE res_model LIKE 'pan.%'",
    "SELECT count(*) FROM ir_attachment WHERE res_field LIKE 'pan\\_%'",
    "SELECT count(*) FROM mail_alias a LEFT JOIN ir_model m ON m.id = a.alias_model_id WHERE m.id IS NULL OR m.model LIKE 'pan.%'",
    "SELECT count(*) FROM product_document d JOIN ir_attachment a ON a.id = d.ir_attachment_id WHERE a.name LIKE 'CI %' AND a.res_model NOT IN ('product.template', 'product.product', 'mrp.bom')",
    "SELECT count(*) FROM resource_calendar_leaves WHERE date_from >= '2040-01-01'",
    "SELECT count(*) FROM ir_sequence WHERE code LIKE 'pan.%'",
    "SELECT count(*) FROM ir_cron c JOIN ir_act_server a ON a.id = c.ir_actions_server_id WHERE a.name->>'en_US' LIKE 'Engineering Changes%'",
    "SELECT count(*) FROM res_groups WHERE name->>'en_US' = 'CI'",
):
    env.cr.execute(query)
    found = env.cr.fetchone()[0]
    if found:
        print("LEFT BEHIND", found, query)
        left += found
for model, record_id, was in kept:
    record = env[model].browse(record_id)
    now = record.exists() and (
        record.state if "state" in record._fields else record.active
    )
    if now != was:
        print("LEFT BEHIND changed", model, was, now)
        left += 1
if bom:
    # The bill of materials still works.
    again = env["mrp.production"].create({"product_id": order.product_id.id})
    again.action_confirm()
    assert again.bom_id.id == bom.id and again.workorder_ids
env.cr.rollback()
env.cr.close()
print("UNINSTALLED" if not left else "NOT CLEAN")
