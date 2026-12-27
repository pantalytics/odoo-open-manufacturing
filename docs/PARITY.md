Written by Rutger's AI agent (Pantalytics), not reviewed by a human.

# Compared with Odoo 19 Enterprise

What the public Odoo 19 documentation describes for Shop Floor, Quality, PLM and Manufacturing, and what is here.
`there`: does it. `partly`: does some of it. `missing`: not built. `not doing`: a choice, with the reason.
Order: what a manufacturer of 5 to 50 people needs first, 1 before 2. The numbers run over all tables.

**Odoo Community does this already, so it has no row:** the Plan button with alternative work centers, working hours and time off of a work center, work order dependencies,
lists, calendar and reports of work orders and work center loads, the OEE report and its productivity losses, blocking a work center by hand, the allocation report, the overview and cost of an order and of a bill of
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
| Add a component | Use a product that was not planned | there | Only in this order, never in its backorder. With consumption Blocked only a manager | |
| Add a work order, move to another work center | Change the routing of this order from the card | there | Not before a work order that was started | |
| Log a note, open the order | Leave a note on the order, open it in Manufacturing | there | Opening it takes the right to see manufacturing orders | |
| Overview of all orders | One page with every order that is open, not only per work center | there | | |
| Orders without work orders | Register and close them on the tablet | there | No question how many failed | |
| Components available | Show only what is ready to be made | there | On the card, and a filter | |
| Worksheet in PDF | The work instruction of an operation as PDF or Google Slides | there | As a step of the operation with the PDF on its control point. No Google Slides: Community has no field for the link | |
| Open Shop Floor from an order | A button on the order and the work order | there | | |
| Work centers on this tablet | Choose which ones show | there | Kept per tablet | |
| Undo Done | Take back Mark as Done or Close Production before the card is gone | partly | Mark as Done until the order is closed; Close Production cannot be taken back: a choice | |
| Install as an app | An icon on the tablet, only for Shop Floor | there | Over the page of Community; not tried on a real tablet | |
| Request maintenance | A maintenance request from the card | there | `pan_shop_floor_maintenance`, with the equipment of the work center and a picture | |
| Suggest other instructions | An operator proposes a change of a step, which becomes an engineering change | there | With Engineering Changes. A new step or other steps with Quality, else as text | |
| Add a by-product | Register a by-product that was not planned | there | With By-Products on in the settings | |
| Close orders on the tablet, on or off | A setting | not doing | Closing on the tablet is always possible and always asks first | |
| Devices | Foot pedals, cameras, scales and printers over an IoT box | not doing | Needs Odoo's IoT box, which is Enterprise | |

## Quality

| Feature | Enterprise | Here | What is missing or why not | Order |
|---|---|---|---|---|
| Control points | Per operation type, product, category and work order operation | there | | |
| Control per | Operation, product or quantity, with a part to test | there | Per quantity is per lot, or per line of a product without lots | |
| Frequency | All, randomly, periodically, on demand | there | Also every Nth. On demand is chosen when somebody makes a check from the transfer or order | |
| Instructions, Pass - Fail, Take a Picture | Types of check | there | A picture passes when it is taken. A user of Quality can fail it afterwards, also when the transfer or order is done | |
| Measure | A norm and limits; outside them Correct Measure or Confirm Measure | there | Without limits, 0 and 0, the one who measures says Pass or Fail. Also asked for a measure in a worksheet | |
| Checks on transfers and orders | Answer them there, and the document waits | there | Also over the API and in a batch. What failed or is still to check has its check on the backorder too | |
| Checks by hand | From a transfer, a manufacturing order or a work order, or in Quality | there | Also the control points on demand that fit. With its own instructions and notes. The warehouse and manufacturing make them from the document only, for its products and lots | |
| Quality alerts | Stages, team, root cause, tags, priority, date assigned, corrective and preventive actions | there | | |
| Failure location | What failed goes to a chosen location | there | All of it, a number, or the lots and serial numbers that failed, in one validation | |
| Print Label | A step that prints the label of the product or lot | there | With the labels and layouts of Community. No choice of printer: that is what the browser or a printer module does | |
| Worksheet in PDF | A document on a check | there | | |
| Overview per team | Teams with the number of open checks and alerts | there | Every check to do has a team, so it is on a card | |
| Reports | Pivot and graph of checks and of alerts | there | | |
| Email address of a team | A mail to it becomes an alert | there | With Odoo's own mail alias, and its choice of who may send | |
| Worksheet | A template with several questions, for more control points and checks, and a rule for when it passes | partly | Pass or fail, measures with limits, and text; no pictures, signature or other fields in it. Passes when every answer is good: no own rule per template, no designer for the page | |
| Register Production, Register Consumed Materials as a step | A place in the order of the steps | not doing | Shop Floor has its own place for both | |
| Spreadsheet | A check in a spreadsheet | not doing | The spreadsheet editor is Enterprise | |

## PLM

| Feature | Enterprise | Here | What is missing or why not | Order |
|---|---|---|---|---|
| Changes with types, stages and tags | A board per type of change | there | | |
| Approvals | Required and optional approvers per stage. A card says Done (approved) or Blocked (rejected) | there | Asked again when the change was edited after it. The card, list and form say To Approve, Approved or Rejected, and can be filtered on it | |
| New version | A copy of the bill of materials that nobody produces with yet | there | | |
| What changed | Components, operations and by-products, line by line | there | Also the quality steps, with Quality | |
| Apply | Now or at a date | there | | |
| Two changes at once | Solve what conflicts | there | A choice per line | |
| Version | On the bill of materials and on the orders made with it | there | | |
| Version history | From the bill of materials: its former, current and future versions, with the responsible and the effective date | there | On every version, with who applied each change and when, also when it had no date | |
| Change from an order | Start a change from a manufacturing order | there | | |
| Documents | Design files attached to the bill of materials, in a change, replacing the old ones when applied | there | Those of the product and those of the bill of materials itself. An old version keeps its own files. A file that is taken out of a change is not kept in it as archived; it is with the old version | |
| Suggestions from the shop floor | See Shop Floor | there | | |
| Back to an old version | Make an earlier version current again | there | A change as any other, with approvals | |
| Orders that are still draft | Move them to the new version | there | Also confirmed ones that nobody started. Only when somebody asks for it | |
| Overview | Types with the open changes, my approvals and all approvals, with the rejected ones, and what can be applied | there | | |
| Email address of a type | A mail to it becomes a change | there | The product is chosen by an engineer | |
| Screen behind a type | The changes of a type by stage. One page of the documentation calls it a Kanban view, another a Gantt view | there | A board by stage, a list and a calendar of effective dates. There is no Gantt view: most changes have no date | |
| Change for all companies | The company of a change can be left empty | missing | A change is of one company. It can be about a bill of materials for all companies | |
| Approver who only comments | A third role | not doing | Optional does the same: it does not stop the change | |

## Manufacturing

| Feature | Enterprise | Here | What is missing or why not | Order |
|---|---|---|---|---|
| Planning by work center | Work orders on a Gantt, moved by dragging | there | `pan_mrp_timeline` of Open Planning, which installs itself next to Manufacturing | |
| Planning by order | The same per manufacturing order, with arrows between work orders | there | Same: arrows, and red when one starts before the one it waits for is finished | |
| Moving what depends on it | Later work orders move along, with or without the time between them | partly | Moving an order plans its work orders again; moving one work order moves nothing else and marks the conflict. Belongs in Open Planning | |
| Manufacturing orders on a Gantt | The orders themselves on a time line | there | Same module | |
| Production Analysis | Cost per unit, components, labour, operations, duration and yield over all orders | there | Orders that are done | |
| Equipment of a work center | Equipment and maintenance requests on the work center, time between failures, a Work Centers menu in Maintenance | there | `pan_mrp_maintenance` | |
| Maintenance that blocks a work center | From a stage with Request Confirmed, at the planned date or as soon as possible | there | Community's work center has the time off. Maintenance that does not block can still be planned at the same time | |
| Equipment failure in OEE | The time a work center is down for a maintenance request | partly | Of corrective requests that block, in Community's report, from their start (without a date: when they are confirmed) to when they are finished. Not of preventive ones: those are time off | |
| Custom Maintenance Worksheets | A template on a request, to be filled in by who does the maintenance | missing | Community has instructions as PDF, Google Slides or text on the request, to read. A form to fill in is not built | |
| Employee cost | What operators cost, in the cost of an order | there | Of who worked, at their own hourly cost or one for everybody at the work center; planned with that amount and how many people an operation takes | |
| Orders in Barcode | Components and products of an order in the Barcode app | there | `pan_barcode_mrp` of Open Barcode | |
| Master Production Schedule | Forecast per product and period, and what to make or buy for it | partly | With MRP Multi Level of the OCA and `pan_mrp_forecast`: [FORECAST.md](FORECAST.md). Forecast in a grid, plan over all levels of the bill of materials, orders from it. Not there: one screen with demand, replenishment and stock per period; a forecast suggested from past sales; the actual demand of now and of one and two years ago next to it; an amount to replenish typed over per period, and a maximum (the OCA's cuts it into more orders); available to promise; colours and filters for what was ordered too little or too much; ordering by itself (Replenishment Trigger Automatic) | |
