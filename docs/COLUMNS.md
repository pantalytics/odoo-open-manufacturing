# Where Enterprise's data goes

Every stored column of Enterprise 19.0's Quality, Shop Floor and PLM, and its place here. Names were read from a test database, not from code.
Nothing loads them yet: that is for Migrate, and this page is what it works from.

"Odoo's" means Community keeps the column itself. Messages, followers, activities and ratings (`message_ids`, `website_message_ids`,
`message_follower_ids`, `activity_ids`, `rating_ids`) are Odoo's records with another model name: they move along with their record.

## Quality

### quality.point to `pan.quality.point`

| Enterprise | Here |
|---|---|
| `active` `company_id` `name` `title` `sequence` `team_id` `user_id` `note` `reason` | The same name |
| `picking_type_ids` `product_ids` `product_category_ids` `failure_location_ids` `failure_message` `check_ids` | The same name |
| `norm` `norm_unit` `tolerance_min` `tolerance_max` | The same name. Both limits 0: no limits |
| `test_type_id` | `test_type`: instructions, pass_fail, measure, picture, print_label, worksheet. Register production, consumed or by-products: not a check here, the shop floor's own Done and Components do that; the instruction text comes in as instructions. Spreadsheet: instructions, with the file attached |
| `worksheet_template_id` | `template_id`: a `pan.quality.template` with `name`, `company_id` (empty: all companies) and `question_ids`, one per field of the template a person fills in: `name` is its label, `answer_type` measure for a number, pass_fail for a checkbox, else text; `required` off, as a template has no such rule. Its own pass rule is not kept: named in the report of the migration. A template without such a field: instructions |
| `measure_on` | `measure_on`: operation, product, move_line is per lot or line |
| `measure_frequency_type` | `frequency`; `nth` (every so many units) is a kind of ours |
| `measure_frequency_value` | `frequency_percentage` |
| `measure_frequency_unit_value` `measure_frequency_unit` | `frequency_count` `frequency_unit` |
| none | `frequency_nth` `frequency_uom_id`: with `nth`, how many and of what unit |
| `testing_percentage_within_lot` | `sample_percentage` |
| `operation_id` | `operation_id` (with Manufacturing) |
| `component_id` | Not kept: which component a step registers. Components are on the shop floor's own list |
| `worksheet_document` | The same name; only a PDF. Its file name goes in `worksheet_document_name` |
| none | `worksheet_document_page`: the page it opens at. Starts at 1 |
| `test_report_type` | The same name: pdf or zpl |
| `spreadsheet_template_id` | Not kept: Community has no spreadsheets to open it with |
| none | `must_pass` comes in off: a failed check does not block in Enterprise |

### quality.check to `pan.quality.check`

| Enterprise | Here |
|---|---|
| `name` `title` `company_id` `team_id` `user_id` `control_date` `point_id` `picking_id` `product_id` `additional_note` `picture` `measure` `alert_ids` `failure_location_id` `move_line_id` | The same name |
| `note` `reason` | `own_note`, only of a check without a control point: `note` shows that, or the one of the control point. `reason`: the same name |
| `worksheet_template_id` | `template_id`, for an open check |
| `quality_state` | `state` |
| `test_type_id` `measure_on` | As on the control point; `measure_on` is not kept on the check, its product and line say it |
| `measure_success` | `state`; for a measure the server judges again only when it is answered again |
| `lot_ids` `lot_line_id` | `lot_name`: one lot per check. More lots on one check: all names, with a comma |
| `qty_tested` `qty_passed` `qty_failed` | `sample` as text ("5 of 20 Units"); `qty_passed` of a failed check is `good_qty`, which goes on when the rest is processed; `qty_failed` with a `failure_location_id` is `failed_qty`, in the unit of the product, and 0 when all of it failed. A `qty_failed` without a location goes in `additional_note` |
| The filled in worksheet: a record of the model of its template | `questions` and `answers`, two lists of the same length and order. `questions`: `name` `answer_type` `minimum` `maximum` `unit` `required`; `answers`: `name` `value` ("pass" or "fail", a number, a text, or null) `state` ("pass", "fail" or "none"). Shown as a table on the check. `state` of the check stays what it was. Its pictures, files and signature: attachments on the check |
| none | `failed_lots`: per lot or serial number, `{"SN1": 1}`. Only for an open check of a product with lots; its sum is `failed_qty` |
| none | `stock.move.line` `pan_failed_check_id` `pan_planned_dest_id` `pan_planned_package_id`: worked out on what is open. Start empty |
| `production_id` `workorder_id` | The same name (with Manufacturing) |
| `employee_id` | `employee_id` (with the shop floor) |
| none | `test_report_type`: that of the control point. `label_made`: the label was asked. On for a print label check that was passed |
| `component_id` `move_id` `finished_product_sequence` | Not kept: how the tablet of Enterprise split a registration. What was consumed and made is in Odoo's stock moves |
| `next_check_id` `previous_check_id` | Not kept: the order comes from `sequence` of the control point and then the id |
| `is_deleted` | A deleted step comes in as passed with the note "Deleted" when its order is closed; on an open order it is left out |
| `worksheet_document` | Read from the control point. A check that had another file: an attachment on the check |
| `spreadsheet_id` `spreadsheet_template_id` | Not kept, as above; the result in `state` is |

### quality.alert to `pan.quality.alert`

| Enterprise | Here |
|---|---|
| `name` `title` `company_id` `team_id` `user_id` `stage_id` `reason_id` `tag_ids` `priority` `partner_id` `product_id` `picking_id` `check_id` `lot_ids` `description` `date_assign` `date_close` | The same name |
| `action_corrective` `action_preventive` | `corrective_action` `preventive_action` |
| `product_tmpl_id` | `product_id` when the product has one variant, else a line in `description` |
| `production_id` `workorder_id` `workcenter_id` | The same name (with Manufacturing) |
| `email_cc` | The same name |
| none | `email_from`: who sent the mail that made the alert. Starts empty; the address is in the messages |

### The rest of Quality

| Enterprise | Here |
|---|---|
| `quality.alert.stage` `name` `sequence` `done` `team_ids`; `folded` | `pan.quality.alert.stage`, the same; `fold` |
| `quality.alert.team` `name` `sequence` `color` `company_id` | `pan.quality.team`, the same |
| `quality.alert.team` `alias_id` | `pan.quality.team` `alias_name` `alias_contact` `alias_domain_id`, from its `mail.alias`, only when it has a name. Our alias is made by writing those; leave out the one of Enterprise, which holds the name |
| `quality.reason` `name`; `quality.tag` `name` `color` | `pan.quality.reason`; `pan.quality.tag` |
| `quality.point.test_type` `name` `technical_name` `active` | Not a table here: the types are fixed |
| `quality.check.wizard` `check_ids` `current_check_id` `failure_location_id` `qty_failed` | A screen that was open, no data |
| `quality.check.spreadsheet` and `quality.spreadsheet.template`: `name` `company_id` `check_cell` `spreadsheet_binary_data` `spreadsheet_snapshot` `spreadsheet_revision_ids` `thumbnail` | Not kept: a separate download, as with other Enterprise spreadsheets |
| `stock.picking` `check_ids` `quality_alert_ids` | `pan_check_ids` `pan_alert_ids` |
| `stock.move.line` `check_ids` | The other side of `move_line_id` |
| `mrp.production` `check_ids` `quality_alert_ids` | `pan_check_ids` `pan_alert_ids` |
| Groups `group_quality_user` `group_quality_manager` | `pan_quality.group_user` `pan_quality.group_manager` |

## Shop floor

| Enterprise | Here |
|---|---|
| `mrp.workcenter` `employee_ids` | `pan_employee_ids` |
| `mrp.workcenter` `employee_costs_hour` | `pan_cost_per_employee`, the same amount: the planned cost of one person for an hour. And `pan_employee_cost`, on when it was above 0. Odoo's own cost per hour of the work center stays |
| none | `mrp.workcenter` `pan_same_cost`: hours worked count at that amount too, not at the cost of each employee. Starts off, as in Enterprise |
| `mrp.workcenter.productivity` `employee_id` | `pan_employee_id` |
| `mrp.workcenter.productivity` `employee_cost` | `pan_hourly_cost`, of closed orders. Of open ones it stays empty and follows the employee |
| `mrp.workorder` `employee_ids` | Who is working now: the open time lines |
| `mrp.workorder` `employee_assigned_ids` | `pan_assigned_employee_ids` (table `pan_workorder_employee_rel`). Who is not in `pan_employee_ids` of the work center cannot be assigned |
| none | `mrp.workcenter.productivity` `pan_is_filled_in`: Odoo booked the expected time, nobody clocked it. Starts off |
| `mrp.workorder` `employee_costs_hour` | `pan_employee_costs_hour`, of closed orders |
| none | `mrp.workorder` `pan_planned_costs_hour`: what people were planned to cost in an hour, of closed orders. For those of Enterprise `employee_costs_hour` of the work center times `employee_ratio` of the operation; at 0 the planned cost in the report of a closed order has no people in it |
| none | `mrp.workorder` `pan_qty_failed`: how many failed at Done. Starts at 0 |
| none | `pan.shop.floor.op` `pan.shop.floor.pass` `pan.shop.floor.try`: taps, who is signed in, wrong PINs. Start empty |
| `mrp.workorder` `check_ids` `quality_alert_ids` | `pan_check_ids`, and `workorder_id` of the alert |
| `mrp.workorder` `quality_point_ids` | The control points of its operation |
| `mrp.workorder` `current_quality_check_id` `allow_producing_quantity_change` `worksheet_page` | What a tablet had open, no data |
| `mrp.routing.workcenter` `quality_point_ids` | `pan_point_ids` |
| `mrp.routing.workcenter` `employee_ratio` | `pan_employee_ratio`, the same. 1 for a new operation |
| `mrp.production` `log_note` | A message on the manufacturing order |
| `mrp.bom` `activity_ids` | Not kept: Community's bill of materials has no activities. Open ones are named in the report of the migration |
| `mrp_production.additional.workorder` `name` `production_id` `workcenter_id` `date_start` `duration_expected` `blocked_by_workorder_id` `employee_assigned_ids` | A screen that was open, no data |
| `propose.change` `title` `comment` `note` `picture` `change_type` `step_id` `workorder_id` | A screen that was open, no data. A proposal that was sent is an engineering change. New ones are `pan.plm.suggestion` on their change; an old one is not made into one: who sent it is in the messages |
| `stock.move` `check_id` `move_line_ids_picked` | Not kept, as `component_id`; the second is computed from Odoo's `picked` |
| `stock.picking.type` `auto_close_production` `prefill_shop_floor_lots` | Not kept: closing always asks, and lots are never filled in without a scan or a choice |
| `res.config.settings` `group_mrp_wo_shop_floor` `group_mrp_wo_tablet_timer` `wo_shop_floor_maximum_card_count` | A screen, no data. The first is the setting Operators Sign In when employees were used; the others have no counterpart: time always runs, and the list shows 100 |
| Groups `group_mrp_wo_tablet_timer` `group_mrp_wo_shop_floor` | Not kept: Manufacturing's own user group opens the shop floor |

## Maintenance of work centers

| Enterprise | Here |
|---|---|
| `maintenance.equipment` `workcenter_id` | `pan_workcenter_id` |
| `maintenance.request` `workcenter_id` | `pan_workcenter_id`. Of a request for equipment it is where that stands; written as it was, it stays |
| Request Confirmed on a maintenance stage | `maintenance.stage` `pan_confirmed` |
| `maintenance.request` `production_id` `workorder_id` | `pan_production_id` `pan_workorder_id` |
| `maintenance.request` `block_workcenter` `leave_ids` | `pan_block_workcenter`, and `pan_leave_id`: made again from the planned time when the request is written, so the old time off is not copied as well. Set the stages first: a request in a stage that is not confirmed has no time off |
| `mrp.workcenter` `equipment_ids` `maintenance_ids` | The other side of `pan_workcenter_id` |
| `mrp.workcenter` `effective_date` `expected_mtbf` | `pan_effective_date` `pan_expected_mtbf`. The time between failures, to repair and the next failure are computed |

## Engineering changes

### mrp.eco to `pan.plm.change`

| Enterprise | Here |
|---|---|
| `active` `name` `color` `company_id` `note` `priority` `product_tmpl_id` `bom_id` `new_bom_id` `production_id` `stage_id` `tag_ids` `type_id` `user_id` `approval_ids` `effectivity_date` | The same name |
| `type` | `apply_on`: bill of materials or product only |
| `state` | `state`: confirmed is To Do, progress is In Progress, done is Applied. Rebase and conflict are In Progress: here that is worked out from the versions (`has_conflict`) |
| `effectivity` | `effectivity`: asap is when applied, date is on a date |
| `current_bom_id` | Not kept: the version that is used now, always worked out |
| `will_update_version` | Not kept: a version of a bill of materials always gets the next number here |
| `kanban_state` | Not kept as a field: `approval_state` (To Approve, Approved, Rejected) is worked out from the approvals. A blocked one gets a message |
| `document_ids` | `document_ids`: `product.document` with `res_model` `pan.plm.change` and the change as `res_id`, `pan_origin_ref` as below. Of an applied change they stay on it |
| `displayed_image_id` | Not kept: a cover on the board. The picture is with the attachments |
| `email_cc` | `email_cc`. The sender of a mail is in `email_from` |
| `bom_change_ids` `bom_change_ids_on_line` `bom_change_ids_on_byproduct` `routing_change_ids` | `line_ids`, worked out from the two versions |
| `bom_rebase_ids` `previous_change_ids` | `conflict_line_ids`, worked out |

### The rest of PLM

| Enterprise | Here |
|---|---|
| `mrp.eco.approval` `eco_id` `user_id` `approval_date` `approval_template_id` | `pan.plm.approval` `change_id` `user_id` `date` `role_id` |
| `mrp.eco.approval` `status` `is_approved` `is_rejected` `is_closed` | `answer`: approved or rejected. Comment and none: no answer |
| `mrp.eco.approval.template` `name` `sequence` `stage_id` `user_ids` | `pan.plm.role`, the same |
| `mrp.eco.approval.template` `approval_type` | `is_required`: on for mandatory, off for optional and comment |
| `mrp.eco.bom.change` `eco_id` `rebase_id` `eco_rebase_id` `change_type` `product_id` `bom_line_id` `byproduct_id` `old_product_qty` `new_product_qty` `upd_product_qty` `old_uom_id` `new_uom_id` `old_operation_id` `new_operation_id` `conflict` | `pan.plm.change.line`, worked out again from the versions for open changes. Of an applied change the rows are written over as text (`name` `old_value` `new_value`): the versions can be edited since |
| `mrp.eco.routing.change` `eco_id` `change_type` `operation_id` `workcenter_id` `upd_time_cycle_manual` `upd_time_mode` `upd_time_mode_batch` | The same |
| `mrp.eco.stage` `name` `sequence` `description` `type_ids`; `folded`; `allow_apply_change`; `final_stage`; `approval_template_ids` | `pan.plm.stage`: the same; `fold`; `allow_apply`; `is_final`; `role_ids` |
| `mrp.eco.stage` `approval_roles` `is_blocking` | Worked out from the roles |
| none | `pan.plm.stage` `allow_own_approval`: comes in on, the default |
| none | `pan.plm.change` `base`: what the new version was copied from, as text for comparing. Not written by hand: the method that starts a change makes it, with the bill's `code` and `subcontractor_ids` in it |
| `mrp.eco.stage` `legend_blocked` `legend_done` `legend_normal` | Not kept, as `kanban_state` |
| `mrp.eco.tag` `name` `color`; `mrp.eco.type` `name` `sequence` `color` `stage_ids` | `pan.plm.tag`; `pan.plm.type` |
| `mrp.eco.type` `alias_id` | `alias_id`, required: an alias of model `pan.plm.change` with `{'type_id': id}` as its defaults. A type made without one gets one without an address |
| `mrp.bom` `active` | Odoo's |
| `mrp.bom` `version` `previous_bom_id` `eco_ids` | `pan_version` `pan_previous_bom_id` `pan_change_ids` |
| `product.template` `version` `eco_ids` | `pan_version` `pan_change_ids` |
| `mrp.production` `eco_ids` | `pan_change_ids` |
| `product.document` `origin_attachment_id` | `pan_origin_ref`: the id of the `product.document` it was copied from, not of its attachment; 0 when it was added |
| `ir.attachment` on `mrp.bom` | A `product.document` on the same attachment with `attached_on_mrp` `bom`, when it is not in a message: only then it is a design file. `_pan_adopt` of `product.document` does it for all of them |
| none | `product.document` `pan_of_product`: on for a copy, in a change or an old version, of a file of the product; off for a file of the bill of materials itself |
| none | `pan.plm.change` `applied_user_id`: who applied it. From the message in which `state` became done |
| Groups `group_plm_user` `group_plm_manager` | `pan_plm.group_user` `pan_plm.group_manager` |

`sale_mrp_renting` and `stock_barcode_mrp` add no columns. The empty lines in the list (models a module extends without a stored
column) have nothing to move.

## Master Production Schedule

By what the public documentation of Odoo 19 describes, not by column: the names in a database were not read. The places are fields of the OCA's
modules in [FORECAST.md](FORECAST.md), which have to be installed first. A database that has no schedule needs none of this.

| Enterprise | Here |
|---|---|
| Warehouse of a schedule | `mrp.area`: one per warehouse, `warehouse_id`, `location_id` its stock location, `estimate_demand_and_other_sources_strat` `ignore_overlapping`. The first warehouse has one already |
| Product on the schedule | `product.mrp.area`: `product_id`, `mrp_area_id`, `group_estimate_days` 366. One per product and area. Also one for every component and semi-finished product that is not on the schedule and is to be planned: without it nothing is proposed for it or below it |
| Safety Stock Target | `product.mrp.area` `mrp_minimum_stock` |
| Minimum to Replenish | `product.mrp.area` `mrp_minimum_order_qty`. Per order, not per period: the same when a period is one demand |
| Maximum to Replenish | Not kept. `mrp_maximum_order_qty` cuts the amount into more orders and still orders all of it. In the report of the migration when it was set |
| Forecasted Demand of a product in a period | `stock.demand.estimate`: `product_id`, `location_id` that of the area, `product_uom_qty`, `product_uom` that of the product, `company_id`. Periods that run or are still to come. A period without a forecast gets no record, one with 0 does when 0 was meant: a record of 0 leaves the sales orders out |
| Period | `date_range_id` with the grid installed, else `manual_date_from` and `manual_date_to`, both days included. With dates only it does not show in the grid, and is counted twice when typed again. Never write `date_from` `date_to` `duration` `product_qty`: they are worked out |
| Time range (year, month, week, day) and number of periods | `date.range.type`, one, and `date.range` per period: `name`, `type_id`, `date_start`, `date_end`. Only with the grid |
| Company | `company_id` of the estimate; an area has that of its warehouse |
| Amount to replenish changed by hand in a period | Not kept: a plan is worked out again at each run. In the report |
| What was ordered from the schedule | The orders are Odoo's own and are counted as supply. No link to a period |
| Bill of materials, route and vendor of a schedule | Not kept: the first bill of materials, the routes and the first vendor of the product. In the report when the schedule had another |
| Replenishment trigger: manual, automatic, never | Manual: as here. Automatic: not kept, somebody orders; in the report. Never: not a `product.mrp.area` with `mrp_exclude`, unless its components need no plan either |
| Indirect Demand (hides a product in a filter) | Not kept |
| Rows and filters shown, actual demand, sales of earlier years, available to promise | Not kept: views, worked out from orders |
| Lead times | Odoo's: `mrp.bom` `produce_delay`, `product.supplierinfo` `delay` |
| none | `res.partner` `group_rfq` `day` on the vendors of planned products, else periods are put together. A change to the way they work: ask |

Reordering rules on a planned product stay as they are and are named in the report: both would order.

## Updating a database that has these modules already

- Odoo does not install a new module by itself when everything it needs is there already. So install by hand, where they apply: `pan_shop_floor_plm` (Shop Floor and Engineering
  Changes), `pan_mrp_maintenance` and `pan_shop_floor_maintenance` (Maintenance), `pan_mrp_analysis` and `pan_mrp_analysis_labour` (cost), `pan_mrp_forecast` (the OCA's forecast).
- Approvals on engineering changes that are still open: the update script of `pan_plm` means to keep them, but in the update that was tried they did not count any more and had to be given
  again. Close open changes before the update, or ask again after it.
- A version of a bill of materials does not record `pan_employee_ratio` (people per operation): a change of only that does not show among what changed.
