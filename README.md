# Open Manufacturing for Odoo Community

The shop floor, quality checks and engineering changes on Odoo 19 Community.

**In development.** Nothing here is released yet. What it has to do is in [docs/DESIGN.md](docs/DESIGN.md). What was tried, and what
came out, is in [docs/SCENARIOS.md](docs/SCENARIOS.md), with a list of what was not tried.

![A work order on a tablet](docs/screens/order-1024.png)

## What it does

**Shop Floor**, for operators on a tablet
- The work orders of a work center; start, pause, done, the amount made, components and lots, scrap, a blocked machine.
- All open orders on one page, also those without work orders, and which have their components there.
- What was not planned: a component, a by-product, a work order, another work center, a note. Done can be undone until the order is closed.
- Several operators on one tablet, with the badge or PIN of Employees. Who is assigned to a work order sees it first, under My Work.
- The hourly cost of who worked in the cost of an order, as a choice on the work center, and planned people in the cost of a bill of materials.
- Without network for a moment the taps wait on the tablet and are booked once, in order, when it is back. Green is only what is booked.

**Quality**
- Control points on receipts, deliveries, transfers, manufacturing orders and operations: instructions, pass or fail, a measure, a picture,
  a label to print, a worksheet with several questions. With a PDF to look at.
- A transfer or order waits for its checks, also in a batch and over the API. A failed check is done again, accepted by a quality manager, or the
  goods that failed go to a failure location.
- Alerts with stages, causes and actions, also made by a mail to the address of a team.
- An overview of the teams with what is open, and reports of checks and alerts.
- On the shop floor the checks of an operation are its steps.

**Production Analysis**
- Under Manufacturing > Reporting: cost per unit, components, operations, people, duration and yield of the orders that are done, per product and month, in a pivot, graph or list.

**Maintenance of work centers**
- Equipment and maintenance requests on the work center, with the time between failures and to repair. Orders are planned around maintenance that blocks it.
- A breakdown counts as Equipment Failure in the overall equipment effectiveness, once.
- Operators request maintenance from the shop floor.

**Engineering Changes**
- A change makes the next version of a bill of materials. Production goes on with the current one until the change is applied, now or at a date.
- What changed, line by line. Approvals per stage; they count for what was seen, so a later edit asks again.
- Design files are a part of it: an order made with an old version still shows the files of that version. They are of the product or of one bill of materials.
- Every version shows its whole history: what was used from when, and who applied it.
- Operators suggest a change from the shop floor, also without network. A mail to the address of a type is a change too.
- Back to an old version, and orders that nobody started to the new one.

In English and Dutch.

## Modules

| Module | What | Needs |
|---|---|---|
| `pan_quality` | Quality on transfers | `stock` |
| `pan_quality_mrp` | Quality in manufacturing; installs itself | `pan_quality`, `mrp` |
| `pan_shop_floor` | The shop floor | `mrp`, `hr`, `barcodes` |
| `pan_shop_floor_quality` | Checks as steps on the shop floor; installs itself | `pan_shop_floor`, `pan_quality_mrp` |
| `pan_shop_floor_cost` | What people cost in the cost of an order; installs itself | `pan_shop_floor`, `mrp_account`, `hr_hourly_cost` |
| `pan_mrp_analysis` | Production Analysis: what orders cost, how long they took and what they yielded | `mrp_account` |
| `pan_mrp_analysis_labour` | What people cost in Production Analysis; installs itself, and Production Analysis with it | `pan_shop_floor_cost`, `pan_mrp_analysis` |
| `pan_mrp_maintenance` | Equipment and maintenance of work centers; installs itself | `mrp`, `maintenance` |
| `pan_shop_floor_maintenance` | Request Maintenance on the shop floor; installs itself | `pan_shop_floor`, `pan_mrp_maintenance` |
| `pan_plm` | Engineering changes | `mrp` |
| `pan_plm_quality` | Quality steps in an engineering change; installs itself | `pan_plm`, `pan_quality_mrp` |
| `pan_shop_floor_plm` | Suggest a change from the shop floor; installs itself | `pan_shop_floor`, `pan_plm` |
| `pan_mrp_forecast` | Planning from a forecast with MRP Multi Level of the OCA; installs itself next to it | `mrp_multi_level_estimate` of the OCA, see [docs/FORECAST.md](docs/FORECAST.md) |

## Installing

1. Get this repository on the server, branch `19.0` once there is a release, `main` until then.
2. Put its folder on `addons_path`, next to Odoo's own: `addons_path = /path/to/odoo/addons,/path/to/odoo-open-manufacturing`
3. Restart Odoo, choose Update Apps List, and install Quality, Shop Floor or Engineering Changes. Production Analysis comes with Shop Floor when there is accounting, and can be
   installed without it.

The shop floor needs HTTPS for the camera. Uninstalling an app removes its records; transfers, orders and bills of materials stay.

## Updating

Put the new version in place, restart Odoo, and press Upgrade in Apps on any of these modules: Engineering Changes takes those along that have to go with it.
On the command line name all that are installed, names of others do no harm:

```bash
odoo -d DATABASE --stop-after-init -u pan_quality,pan_quality_mrp,pan_shop_floor,pan_mrp_analysis,pan_mrp_maintenance,pan_plm
```

## Layout

| Path | What it is |
|---|---|
| `pan_*/` | The Odoo modules |
| `tools/ci_test.sh` | Installs the modules in fresh databases, runs their tests and uninstalls them. Docker by default; `ODOO_SRC=` for a local Odoo |
| `tools/e2e/run.cjs` | Does the work in a browser (Node, Playwright), also without network and on two tablets |
| `docs/DESIGN.md` | The goal and the decisions |
| `docs/SCENARIOS.md` | What people do with it and what goes wrong, and how each was run |
| `docs/FORECAST.md` | Planning from a forecast: what to install, how to set it up |
| `docs/COLUMNS.md` | Where the data of Enterprise goes |

## Licence

LGPL-3.0 or later (`LICENSE`). There is no code from Odoo Enterprise in this repository.

Written by Rutger's AI agent (Pantalytics), not reviewed by a human.
