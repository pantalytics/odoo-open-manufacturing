Written by Rutger's AI agent (Pantalytics), not reviewed by a human.

# Compared with Odoo 19 Enterprise

What the public Odoo 19 documentation describes for Shop Floor, Quality, PLM and Manufacturing, and what is here.
`there`: does it. `partly`: does some of it. `missing`: not built. `not doing`: a choice, with the reason.
Order: what a manufacturer of 5 to 50 people needs first, 1 before 2. The numbers run over all tables.

**Odoo Community does this already, so it has no row:** the Plan button with alternative work centers, working hours and time off of a work center, work order dependencies,
lists, calendar and reports of work orders and work center loads, OEE and productivity losses, blocking a work center, the allocation report, the overview and cost of an order and of a bill of
materials, work in progress entries, split, merge, backorders, by-products, unbuild, scrap, subcontracting, and labels of finished products printed when an order is done.

## Shop Floor

| Feature | Enterprise | Here | What is missing or why not | Order |
|---|---|---|---|---|
| Work orders per work center | Cards of the work orders of a work center | there | | |
| Search and scan | Find an order by name or barcode | there | | |
| My work | What is assigned to the operator who is signed in | there | | |
| Operators | Several people on one tablet, with badge or PIN | there | Without a badge or PIN nobody signs in: a choice | |
| Time | Start, pause, continue | there | An undo of Start within 2 minutes | |
| Register production | Quantity, lot and serial numbers | there | | |
| Components | Register what is used, with lots, by hand or by scan | there | | |
| Close production | Finish the order, with a backorder for the rest | there | | |
| Scrap | Scrap a component or product from the card | there | No choice of location, no replenishment | |
| Block a work center | Block with a reason, and unblock | there | | |
| Quality alert | Make an alert from the card | there | With Quality | |
| Quality checks as steps | The checks of an operation on the card | there | With Quality | |
| Allowed operators | Only chosen employees can work at a work center | there | | |
| Add a component | Use a product that was not planned | missing | Only planned components can be registered | 1 |
| Add a work order, move to another work center | Change the routing of this order from the card | missing | Only in the back office | 1 |
| Log a note, open the order | Leave a note on the order, open it in Manufacturing | missing | | 1 |
| Overview of all orders | One page with every order that is open, not only per work center | missing | The first screen has work centers and My Work | 2 |
| Orders without work orders | Register and close them on the tablet | missing | They are not on the tablet at all | 2 |
| Components available | Show only what is ready to be made | partly | The state of the work order shows, whether its components are in stock does not | 2 |
| Worksheet in PDF | The work instruction of an operation as PDF or Google Slides | there | As a step of the operation with the PDF on its control point. No Google Slides: Community has no field for the link | |
| Open Shop Floor from an order | A button on the order and the work order | partly | Only on the work center | 4 |
| Work centers on this tablet | Choose which ones show | partly | The tablet opens its last work center; the first screen always lists them all | 4 |
| Undo Done | Take back Mark as Done or Close Production before the card is gone | missing | Only Start can be undone | 6 |
| Install as an app | An icon on the tablet, only for Shop Floor | partly | Has the address Odoo needs for it, but no button on its own screen; not tried | 6 |
| Request maintenance | A maintenance request from the card | missing | Needs the link between work centers and equipment, see Manufacturing | 7 |
| Suggest other instructions | An operator proposes a change of a step, which becomes an engineering change | there | With Engineering Changes. A new step or other steps with Quality, else as text | |
| Add a by-product | Register a by-product that was not planned | missing | | 9 |
| Close orders on the tablet, on or off | A setting | not doing | Closing on the tablet is always possible and always asks first | |
| Devices | Foot pedals, cameras, scales and printers over an IoT box | not doing | Needs Odoo's IoT box, which is Enterprise | |

## Quality

| Feature | Enterprise | Here | What is missing or why not | Order |
|---|---|---|---|---|
| Control points | Per operation type, product, category and work order operation | there | | |
| Control per | Operation, product or quantity, with a part to test | there | | |
| Frequency | All, randomly, periodically, on demand | there | | |
| Instructions, Pass - Fail, Measure, Take a Picture | Types of check | there | | |
| Checks on transfers and orders | Answer them there, and the document waits | there | Also over the API and in a batch | |
| Checks by hand | One check without a control point | there | | |
| Quality alerts | Stages, team, root cause, tags, priority, corrective and preventive actions | there | | |
| Failure location | What failed goes to a chosen location | there | All of it, a number, or the lots and serial numbers that failed, in one validation | |
| Print Label | A step that prints the label of the product or lot | there | With the labels and layouts of Community. No choice of printer: that is what the browser or a printer module does | |
| Worksheet in PDF | A document on a check | there | | |
| Overview per team | Teams with the number of open checks and alerts | there | | |
| Reports | Pivot and graph of checks and of alerts | there | | |
| Email address of a team | A mail to it becomes an alert | there | With Odoo's own mail alias, and its choice of who may send | |
| Worksheet | A form with several questions, and a rule for when it passes | there | Pass or fail, measures with limits, and text. Passes when every answer is good: no own rule per template, no designer for the page | |
| Register Production, Register Consumed Materials as a step | A place in the order of the steps | not doing | Shop Floor has its own place for both | |
| Spreadsheet | A check in a spreadsheet | not doing | The spreadsheet editor is Enterprise | |

## PLM

| Feature | Enterprise | Here | What is missing or why not | Order |
|---|---|---|---|---|
| Changes with types, stages and tags | A board per type of change | there | | |
| Approvals | Required and optional approvers per stage | there | Asked again when the change was edited after it | |
| New version | A copy of the bill of materials that nobody produces with yet | there | | |
| What changed | Components, operations and by-products, line by line | there | Also the quality steps, with Quality | |
| Apply | Now or at a date | there | | |
| Two changes at once | Solve what conflicts | there | A choice per line | |
| Version | On the bill of materials and on the orders made with it | there | | |
| Change from an order | Start a change from a manufacturing order | there | | |
| Documents | Design files in a change, replacing the old ones when applied | there | An old version keeps its own files | |
| Suggestions from the shop floor | See Shop Floor | there | | |
| Back to an old version | Make an earlier version current again | there | A change as any other, with approvals | |
| Orders that are still draft | Move them to the new version | there | Also confirmed ones that nobody started. Only when somebody asks for it | |
| Overview | Types with the open changes, my approvals and all approvals | there | | |
| Email address of a type | A mail to it becomes a change | there | The product is chosen by an engineer | |
| Changes on a time line | A Gantt view of changes | partly | Has a calendar. Our own Gantt view is in another repository, and a change has a date only when it is applied at one: a bar has nothing to show | 11 |
| Approver who only comments | A third role | not doing | Optional does the same: it does not stop the change | |

## Manufacturing

| Feature | Enterprise | Here | What is missing or why not | Order |
|---|---|---|---|---|
| Planning by work center | Work orders on a Gantt, moved by dragging | there | `pan_mrp_timeline` of Open Planning, which installs itself next to Manufacturing | |
| Planning by order | The same per manufacturing order, with arrows between work orders | there | Same: arrows, and red when one starts before the one it waits for is finished | |
| Moving what depends on it | Later work orders move along, with or without the time between them | partly | Moving an order plans its work orders again; moving one work order moves nothing else and marks the conflict. Belongs in Open Planning | |
| Manufacturing orders on a Gantt | The orders themselves on a time line | there | Same module | |
| Production Analysis | Cost per unit, components, labour, operations, duration and yield over all orders | missing | Community has the cost of one order at a time | 4 |
| Equipment of a work center | Equipment and maintenance requests on the work center, time between failures | missing | Community has Maintenance and Manufacturing, and nothing between them | 7 |
| Employee cost | What operators cost, in the cost of an order | partly | Of who worked, at their own hourly cost. No amount per work center, and not in the expected cost of a bill of materials | 10 |
| Orders in Barcode | Components and products of an order in the Barcode app | there | `pan_barcode_mrp` of Open Barcode | |
| Master Production Schedule | Forecast per product and period, and what to make or buy for it | partly | With MRP Multi Level of the OCA and `pan_mrp_forecast`: [FORECAST.md](FORECAST.md). Forecast in a grid, plan over all levels of the bill of materials, orders from it. Not there: one screen for all, a maximum per period, a forecast suggested from past sales, ordering by itself. Most companies of this size do with reordering rules | |
