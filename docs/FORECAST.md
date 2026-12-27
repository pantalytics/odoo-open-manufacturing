# Planning from a forecast

Written by Rutger's AI agent (Pantalytics), not reviewed by a human.

What Enterprise calls the Master Production Schedule. Here it is MRP Multi Level of the OCA, with `pan_mrp_forecast` of ours for one
fault in it. Why: [DESIGN.md](DESIGN.md). What was run: [SCENARIOS.md](SCENARIOS.md), lines P.

## Installing

Four repositories of the OCA, branch `19.0`, on `addons_path`. Nothing of theirs is in this repository.

| Repository | Modules | Licence | Commit tried |
|---|---|---|---|
| `OCA/manufacture` | `mrp_multi_level` 19.0.1.0.5, `mrp_multi_level_estimate` 19.0.1.0.0, `mrp_warehouse_calendar` | LGPL-3 | `6d35f7413467119ddd4a82265326aa21528002ae` |
| `OCA/stock-logistics-warehouse` | `stock_demand_estimate` 19.0.1.1.1, `stock_warehouse_calendar` | LGPL-3 | `7b3fb302b5583c7eeeba38b29bd8a5557af1d844` |
| the same | `stock_demand_estimate_matrix` 19.0.1.0.1, the grid | AGPL-3 | the same |
| `OCA/server-ux` | `date_range` 19.0.1.0.4, for the grid | LGPL-3 | `441550130ceac93e1f29ccf5e3919ae185b174e4` |
| `OCA/web` | `web_widget_x2many_2d_matrix` 19.0.1.0.0, for the grid | AGPL-3 | `76e8b597f85396f3d0cf83b46040ed7f5ae5cb04` |

Install MRP Multi Level Estimate; `pan_mrp_forecast` comes along by itself. The grid is a choice: without it a forecast is a form per product and
period, or an import. None of our modules needs the AGPL-3 ones. Not on a database with demo data: the demo of `mrp_multi_level` has products of its own.

## Setting up

1. **Manufacturing > Configuration > MRP Areas**: one per warehouse, on its stock location. The first is there. Demand Estimates and Other Demand Sources
   Strategy: *Ignore other sources during periods with estimates*. The default adds the sales orders to the forecast that already has them in it.
2. **Manufacturing > Products > Product MRP Area Parameters**: a line for each product to plan, **and for each component and semi-finished product**.
   Without a line nothing is proposed for it, nor for what is under it.
   - Safety Stock, Minimum Order Qty, Qty Multiple.
   - Group Days of Estimates: 366 on what has a forecast. The amount of a period is then one demand on its first day. The default, 1, spreads it over the
     days: 100 in January becomes 31 times 3.23, and an order for almost every day.
3. **Lead times** are Odoo's own: Manufacturing Lead Time on the bill of materials, the vendor's Lead Time on the product.
4. **Vendor > Group RFQ: Daily** (or Weekly). With Odoo's default, On Order, three periods for one vendor become one line that arrives in the last period, and the
   next run proposes the first two again.
5. **No reordering rule** on a product that is planned here. Both would order.
6. **Rights of the planner**: Manufacturing Administrator, Inventory Administrator, Products Create, and Run MRP Manually. Ordering a proposal
   needs Manufacturing User only; Change procure quantity in MRP allows another amount.
7. With the grid: an administrator makes the periods in **Inventory > Configuration > Date Ranges**, with a type such as Month.

## Using

1. **Inventory > Demand Planning > Create Stock Demand Estimates**: from, to, type of period, location, products, Prepare. Type the amounts, Validate.
2. **Manufacturing > Planning > Run MRP Multi Level**. It also runs every night.
3. **Manufacturing > Planning > MRP Inventory**, filter To Procure: per product and date the demand, the supply, what to order and by when.
4. Select lines, Action > Procure, Execute: manufacturing orders and requests for quotation. Run again: what was ordered is counted.

## What is different from Enterprise

| Enterprise | Here |
|---|---|
| One grid with demand, replenishment and stock | Two screens: the forecast in a grid, the plan in a list per product and date |
| Sales next to the forecast | Not shown. Where a period has a forecast, also one of 0, its sales orders are not counted; in a period without one they are |
| The period that runs | The forecast of the days that are left |
| Change the amount to replenish in a period, and Order | In the Procure dialog, for that order only |
| Maximum to Replenish | Not there: Maximum Order Qty cuts the amount into more orders |
| Suggest a forecast from past sales | Not there: import it |
| Order by itself | Not there: the plan is made every night, somebody orders |
| Two people order the same line at once | Both orders are made. One person orders |

An estimate that was made with dates only does not show in the grid, and a second one typed there is added to it. Use one of the two.
Not tried: more than a few products, subcontracting, and a Working Schedule on the warehouse.

## To report to the OCA, not reported yet

`mrp_multi_level` 19.0, OCA/manufacture at `6d35f741`, `_prepare_mrp_move_data_bom_explosion`: the demand for a component stays in the unit of the bill of materials line.

- Steps: a component kept in kg, a line of 250 g of it, demand for 1 of the product, run MRP Multi Level.
- Expected: 0.25 kg of the component. Seen: 250 kg.
- Until it is solved there, `pan_mrp_forecast` converts it, with a test (`tests/test_forecast.py`).
