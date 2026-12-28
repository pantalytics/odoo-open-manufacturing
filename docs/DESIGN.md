# Open Manufacturing: design

Written by Rutger's AI agent (Pantalytics), not reviewed by a human.

## Goal

A factory works on Odoo Community without missing Enterprise's Shop Floor, Quality and PLM, and can bring its Enterprise data along.

**Done when:**
1. An operator does the day on a tablet: my work orders per work center, start, pause, done, amount made, components and lots,
   instructions, scrap, a problem reported, several operators with a badge or code.
2. Quality: control points on receipts, transfers, manufacturing orders and work orders, with pass or fail, a measure, a
   picture, instructions, how often; alerts with stages and causes.
3. Engineering changes: a new version of a bill of materials and its operations, what changed, approvals, applied at a date.
4. Barcode on manufacturing orders is a link module on Open Barcode.
5. Every column of Enterprise's apps has a place or a written reason: [COLUMNS.md](COLUMNS.md).

## Parts

A company takes only what it needs. The modules marked "by itself" install when both sides are there.

| Module | What | Needs |
|---|---|---|
| `pan_quality` | Control points, checks and alerts on receipts, deliveries and transfers | `stock` |
| `pan_quality_mrp` | The same on manufacturing orders and work orders, by itself | `pan_quality`, `mrp` |
| `pan_shop_floor` | The operator's screen | `mrp`, `hr`, `barcodes` |
| `pan_shop_floor_quality` | Checks and instructions as steps on that screen, by itself | `pan_shop_floor`, `pan_quality_mrp` |
| `pan_shop_floor_cost` | What people cost in the cost of an order, by itself | `pan_shop_floor`, `mrp_account`, `hr_hourly_cost` |
| `pan_mrp_analysis` | Production Analysis over all orders that are done | `mrp_account` |
| `pan_mrp_analysis_labour` | What people cost in it, by itself | `pan_shop_floor_cost`, `pan_mrp_analysis` |
| `pan_mrp_maintenance` | Equipment and maintenance of work centers, and planning around it, by itself | `mrp`, `maintenance` |
| `pan_shop_floor_maintenance` | Request Maintenance on the operator's screen, by itself | `pan_shop_floor`, `pan_mrp_maintenance` |
| `pan_plm` | Engineering changes | `mrp` |
| `pan_plm_quality` | The checks of an operation in what changed, by itself | `pan_plm`, `pan_quality_mrp` |
| `pan_shop_floor_plm` | Suggest a change at a work order, by itself | `pan_shop_floor`, `pan_plm` |
| `pan_mrp_forecast` | Right amounts for components in another unit in the OCA's MRP Multi Level, by itself | `mrp_multi_level_estimate` of the OCA |

All our own code, LGPL-3. Only `pan_mrp_forecast` needs modules of others; it stays uninstalled without them.

## The OCA's quality control: weighed, not used

Read: `quality_control_oca` and `quality_control_stock_oca` on 19.0 and `quality_control_mrp_oca` on 18.0 (OCA/manufacture).

| What a factory needs | What the OCA has |
|---|---|
| A transfer or order that waits for its check | Nothing waits. The inspection is made beside the transfer, and the transfer is validated with it open or failed |
| A result that stays | `state` is a normal field: whoever may write an inspection writes Success |
| On an operation type, also manufacturing and work orders | A trigger per product, product template or category. Work orders: none. Manufacturing orders: not on 19.0 |
| How often: all, a share, once a period, on demand | Every time |
| A picture, instructions as a step | None |
| Alerts with stages and causes | None |
| Data of Enterprise: one point, one check, one result | A test with several questions and an inspection with an answer per question. A point becomes three records, and nothing takes the frequency, the picture and the operation |
| One licence | AGPL-3. The rest of this repository is LGPL-3, and the modules on top would have to be AGPL-3 too |

Extending it would replace its trigger, its states and its screens, and keep the question list, which we do not need. So: **our own**, on its own
model names (`pan.quality.*`), so that a database with the OCA's modules can have both. What is better there and is not in ours: several questions in one
test. Here that is several control points, shown one after the other.

## The OCA's MRP Multi Level: used, for planning from a forecast

What Enterprise's Master Production Schedule does. Tried on 19.0 at the commits in [FORECAST.md](FORECAST.md), with all our modules beside it.

- **Its sums are right.** 60 random plans over two levels, with stock, safety stock, minimums, multiples and lead times, are what a calculation of our own gives; so are the
  orders made from them, and a second run asks for nothing more.
- **Except with a component in another unit than its line**: 250 g of something kept in kg is planned as 250 kg, without a warning. Wrong amounts are the one thing a plan may
  not have, and bills of materials in grams are common. That is the whole of `pan_mrp_forecast`. When the OCA converts it themselves, the module can go; until
  then both together are right too.
- **The rest is setting up**, and no code: the defaults for sales next to a forecast, for spreading it over days and for grouping requests for quotation do
  not fit. They are the OCA's and Odoo's, so our module leaves them alone and FORECAST.md names them.
- **The grid is the OCA's too**, products by periods. A screen of our own would be the same one again. It is AGPL-3, so nothing of ours depends on it.
- Weighed and not chosen: only a page that says to keep every line in the unit of the component. A database that comes from Enterprise has its lines already.
- CI fetches the OCA's modules at a fixed commit. A new commit is a change here, with the tests run again.

## Decisions

**The server decides**
1. **A check blocks where the goods move, not on the screen.** The guard is in `stock.move._action_done` and in the write that finishes a work order or books
   a manufacturing order. So it holds for the form, a batch, a barcode screen, an import and RPC. Validate asks for the checks first; the guard is behind it.
2. **A result is only given through one method**, that takes the document's row first. Direct writes of a result, a limit or the
   document of a check are refused, for managers too. An answer to a check somebody else answered is refused and says by whom.
3. **A failed check stays failed.** Check Again makes a new check that points to the old one. What blocks is the last one.
4. **Must Pass** is on for a new control point. A failed check that must pass blocks until it is checked again with a good result, a quality manager
   accepts it with a reason, or the goods go to a failure location. Off: a result is needed, a good one is not. That is what Enterprise does, so its points come in with it off.
   The dialog of a failed check names the checks and who can accept them, makes the alert, and processes the rest of the transfer; what failed is on the backorder with a new check.
5. **Checks follow the goods.** They are made when a transfer or order is confirmed and looked at again before it is booked: for a product that was added the check is
   there, for one that went to the backorder it goes along. A random check does not change its mind: the draw is fixed per document.
6. **A control point is changed** and its open checks follow. Given results keep the limits they were judged with. A check that names a control point takes its
   question from there, whatever was sent with it; a check made by hand never answers for the plan of a control point. Of a done transfer the product, lot and amount of a line
   with a check cannot be changed.
7. Without network the shop floor keeps each tap on the device with a number of its own, sends them in order, and the server takes a number once. A tap that waits is
   amber and says Waiting. **Green is only what the server booked.** A refused tap stays on the screen until somebody read it.
   Only the same tap again, with nothing in between, is one tap; scrap and an alert only within 2 seconds. Taps go out while a page of Odoo is open: every screen of Odoo says how many wait.
8. A tap says what the operator saw (the amount, the result). When it is different by now, the server refuses and says who changed it.
9. Time counts from the tap, not from when the network came back, to at most a day. A late Done or block ends a colleague's time only when that started before it.

**Shop floor**
10. Odoo's own work order, time, stock move and scrap records, through Odoo's own methods. Amount made is Odoo's Quantity Done of the work order.
11. **Operators.** Without setting anything the user of Odoo is the operator. With Operators Sign In on, a tablet has one user and operators sign in with the badge or PIN of
    Employees; time is in their name, and is the same person's at every tablet. The server checks the badge or PIN once and gives the tablet a signed pass, valid for a day, and over when
    the operator signs out, gets another PIN or badge, or leaves. A PIN is a few digits: it tells people apart, it is no password. Wrong ones are counted per employee (5) and per tablet
    (10): then a minute, and twice as long every time, to an hour. A right one clears the count of that employee only. A manager gives a first PIN on the tablet.
    Signing out while time runs asks: pause, or keep running.
12. An operator can be allowed on some work centers only (on the work center; empty is everybody). When the only one is archived the work center stays closed: the tablet says so, and
    a manager sees the name on the work center and changes it. Who is the only one cannot be deleted. Checked at every tap, not only on the list. Companies are those of the work order,
    not the one that is chosen in Odoo.
13. **Done asks the amount**, with what is left filled in, and how many failed: scrapped, or in a quality alert. What failed took its components and is not in stock. More than asked needs
    a yes. Less is fine: at Close Production Odoo's question about the backorder follows. What comes into stock is what the last work order counted.
14. Components: what Odoo consumes by itself is shown with its amount and can be corrected until the order is closed. **Of what has lots only the scanned lots are used**, never what Odoo had
    reserved; less than needed is asked once, at Done. A component without an operation, which is Odoo's default, is at the last work order; one of a work order
    that is cancelled, or has nothing left to do in a backorder, at the next. Scrap is never more than there is.
15. The list and the open order are read again every 15 seconds and after every tap. No websocket: a proxy in a factory often breaks those. What runs, has a star or can be closed is always in
    the list; of the rest the first 100, and search or a scan of the paper finds the others.

**Quality**
16. One control point is one question, or one worksheet with several (61). Types: Instructions, Pass or Fail, Measure, Picture, Print Label, Worksheet. Per transfer, per product, or per line (lot).
17. Whoever may process a transfer or order answers its checks. Control points and accepting a failed check are for quality managers.
18. A periodical point looks at the last check of that point. Every so many units: counted from the last check, per product, over transfers or over what a work order made. On demand: only when
    somebody makes the check from the document. What a subcontractor made is checked at its receipt: by the control points of the receipt, and by those of the manufacturing order behind it.

**Engineering changes**
19. A change copies the bill of materials to a next version that is archived until it is applied. Work goes on with the current one, also orders that were made with it.
20. **An approval is for what was seen.** It holds the fingerprint of the new version, its code and its subcontractors too. A later change to that version makes the approval count no more: it
    says so, and who has to approve is asked again. The new version takes the place of the old one between the other bills of materials of the product, so the default stays the default.
21. A change moves forward one stage after the other when the approvals of each stage are in, also by dragging and over RPC. Approvals are per stage: a role with the people who can give it, required or optional.
    Asked are those of the stages it got to; what nobody answered goes when the type changes or it moves back.
22. The current bill of materials changed in the meantime: the change cannot be applied before somebody pressed Up to Date. When applying would undo what a colleague did, that asks per line
    whose to use, or all of one side; what is undone is in the history by name.
23. Apply at a date: a planned action applies it and checks everything again at that moment. When it cannot, the change comes back with an activity for its responsible;
    when that is nobody, or somebody who left or has no rights here, for who made it, else the approvers, else the administrators. A scheduled change is not archived before it is cancelled.
24. A change can also be for the product only, without a bill of materials.
25. Somebody who is named as approver can approve a change of their own. In a company of five that is often the same person. A setting of the stage, on for a new one.
26. What this version was copied from is kept per line. Up to Date merges nothing by itself: only what was chosen as the current version's is taken over, and the approvals start again.
27. An engineer writes only the new version of a change in progress, with its lines, by-products, operations and quality steps. Manufacturing managers keep all their rights.
28. The version of a bill of materials counts up by itself. The version of the product counts only the changes that are for the product only.
50. **Design files are a part of a version.** The files of the product for manufacturing, and those of the bill of materials itself (86), are copied into the change at Start. A replaced, added or removed one is in what changed and in the
    fingerprint, and conflicts like a component. Apply puts those of the product back on it, and first copies the files that were current onto the old version: an order made with it still shows those.
    When a file changed in the meantime the order in which two changes are applied decides nothing, also when they are for different bills of materials of one product.
51. **A suggestion from the shop floor** becomes a change of nobody yet, in the first stage. All suggestions about one bill of materials go on the same change until somebody moves it on: what an
    engineer looks at does not grow. With Quality a new step is a control point with instructions and a remark is added to the step, in the new version only; without, it is text. The operator
    has no rights on changes: the server checks what the tablet sent and writes it.
52. Back to an old version is a change with a copy of that version, compared with the current one. It gets the next number, with approvals and conflicts as always.
53. **Orders never go to a new version by themselves.** It is offered on the change and on the order, for draft and confirmed orders of every older version. Not when a work order was started, something
    was consumed, scrapped or picked, or a check was answered: the list says which. An order that went has what a new order of that version has, with the operation type and locations of the order, and what was
    reserved is reserved again, the same lots first.
    Whatever differs from a new order of its old version was done by hand and would be thrown away, so such an order keeps its version: a work order, component or by-product added or removed, another
    amount, cost share, location, operation or expected duration. Only an expected duration that Odoo takes from tracked time goes along, because it is another one after every order. Also kept: when the
    new version has another operation type, or needs another amount of what was bought or made for the order. It is checked afterwards too: an order that is not like a new one is put back, with the reason.
54. A mail to the address of a type makes a change without a product. It can be read and assigned, and starts when an engineer chose the product.
86. **A file that is attached to a bill of materials is of that one.** Odoo makes it a file of the product, and so of its other bills of materials too. Here Attach Files on the bill of materials keeps it
    there, on a new version it goes to the change, and on an old version it is refused. A file that is added in a change is of its bill of materials; one for all of them is added on the product, or in a
    change of the product only. What is no design file: a file or picture that came with a message. It stays with the message. The overview and the component lines of Odoo show the files of the product only.
    Files that were on a bill of materials before, and not in a message, become its design files.
87. Attaching to the current bill of materials takes the right to write it, so an engineer does it in a change. The files of a bill of materials or a change are read by who reads those; Odoo
    shows every employee all documents of products. Of a bill of materials for all companies an engineer sees, compares and changes the files of their own company; those of the others go along as they are.
88. The Changes button of a bill of materials counts and shows the changes of all its versions, also the cancelled ones: which version was used from when, and who applied it. Of one that was applied at its date
    that is who planned it.
89. **Rejected is a state that stays**, on the board, in the list and on the form, in whatever stage, until the change is edited or approved. It stays in My Approvals and All Approvals. An optional approver who rejects
    stops nothing, so the change does not say Rejected; the overview still has it.
90. What a part of a version is a copy of is only written by a change. From outside it is left out of what is made and refused when written, and of two parts that say they are the same one the second is shown as added.
91. What another module of ours adds to an operation and is in its planning or cost counts too: how many employees it takes, and of a quality step its team, responsible, notes and operation types.
94. The dialog of Up to Date is a table that its user can fill over RPC. What it takes over is worked out again when it is confirmed: other lines than there is something to choose about are refused.
95. A quality step of an operation that this change took out is not taken over, as without an operation it would be a check on every order. It is named in the history under what is undone, and in what changed.
96. The files of an old version, and of an applied or scheduled change, stay for everybody, also with the bin in the messages: Odoo deletes there with all rights, so the check is on who asked.
97. **Our modules are updated together.** Odoo updates what needs a module, not what that needs in its turn, and Quality in engineering changes needs both sides new. Upgrade in Apps takes the other side along.
    An update of `pan_plm` alone on the command line stops before it changes anything, with the command that works. The script at the end of an update leaves alone what was made or filled in since, so it can
    follow an update that stopped halfway.
110. **The operation of a quality step counts**, as that of a component: moving a step to another operation is in what changed, in the approvals and in the conflicts. Taken over, it goes to the same operation of
    the new version. When this change took that operation out, the step stays where it is and the history names it (95). For an open change the update takes the operation of the current version as where it started:
    an approval stays, except where a step was moved in the new version already. Nobody who approved saw that, so it is asked again.
111. In Up to Date an operation goes last, after the steps that moved out of it. What is still in it goes with it, also a step for which This Change was chosen. A step that moved to a new operation comes once.
112. **What is updated together is looked up all the way** (97): what a module needs, what that needs, and so on, also through one of ours that did not change. What is older in the database than on the disk is in it.
    Every module of ours that needs Quality or Engineering Changes looks, those of Shop Floor too. Shop Floor itself and its
    employee cost ask Quality and Engineering Changes when they are installed.
113. For Use New Version, manual consumption of a component with lots or serial numbers says nothing: the tablet turns it on at every tap, and scanning decides what is consumed. For one without it is still a change by hand (53).
114. **A request for quotation that was sent, or waits for approval, is ordered** (53): an order that would need another amount of it keeps its version, Components ordered. Of a draft Odoo changes the amount itself, so the order goes.
115. On a phone Odoo opens the first kanban of a model to choose a record. A model with an overview has a plain kanban for that, with only the name; the overview gets its own by its action and stands behind it.

**Smaller ones, found while building**
29. The amount asked at Done is what came out of the work orders before it, not what the order was for: 8 sawn is 8 to assemble.
30. The components follow the amount made, and so do by-products: those of an operation what came out of it, others what came out of the last one. A difference with the bill of
    materials is asked at Close Production. When something is halfway, the backorder is asked first (49).
31. A tablet with Operators Sign In needs a badge for an employee without a PIN. An employee whose pass is over signs in again; taps made before that still count.
32. The control points of an operation are managed by manufacturing managers too; all others only by quality managers.
33. Deleting a work order does not delete its checks. They move to the manufacturing order.
34. A second Start asks: pause the other order, or work on both. A start by mistake can be undone within 2 minutes.
35. A bill of materials of a kit that open sales orders still have to deliver cannot be replaced: Odoo works out what was delivered from it. It is said at Start, and refused at Apply.
    That stays so: letting it through changes what old orders say was delivered and invoiced.
36. Installing Shop Floor turns on Work Orders; uninstalling leaves it on.
37. Scrapping more than there is stays refused on the tablet: it would put stock below zero from a place where nobody can look why. The message says what to do: count it in Inventory
    first, then scrap it here.
38. A serial number that was typed by mistake and taken off is free again. One that failed, was ever in stock, or existed before the order, stays.
39. A step can be asked again, and a serial number taken off, after Done. Close Production looks at both once more.
49. **A backorder takes along what is halfway.** 5 sawn and 3 painted: the wood of the other 2 is consumed with the backorder, where there is nothing left to saw, and lots that were scanned
    for them go with it, the last ones first. With No Backorder it is used in this order. What failed at a later work order is made again from the first one on, with its checks; of
    operations that do not wait for each other, only the one that failed. A backorder that is split in the office gives each part its share of what is halfway. Closed
    in the office it goes as Odoo does it: that asks about the difference, and uses the wood of the other 2 again in the backorder.

**What was not planned, and orders without work orders**

69. **An order without work orders is registered and closed as a work order is**, by the same methods: the same questions, steps and guards. The amount is asked at closing, for there is no Done
    before it. It asks no failed pieces: nothing says at which moment they failed, so what failed is scrapped, or left for the backorder. An order that a subcontractor makes is not on the tablet.
70. **What is added is all used, or made, in this order.** A component or by-product that was not planned is one of this order only, as Odoo marks it (additional): it stays the amount that was
    entered however much is made, and a backorder does not get it. It leaves or enters the stock when the order is closed. When the consumption of the bill of materials is Blocked only a manufacturing
    manager can add a component.
71. A work order can be added until a work order after it was started, or every piece went past that place in an order before this one. A component that says no operation is used at the last work
    order: it stays at the one that was the last. In a backorder an added work order is there again, for the rest. Community gives a backorder what is left by the order in which work orders were made and not by
    the order of the work; with an added one those differ, and here each gets its own.
72. Moving a work order to another work center stops the time that runs: it was spent at the old one. What an hour costs is Odoo's: of the work center where the work order is at the end, for all of its time.
73. **Done can be undone as long as the order is open**, by who did it or somebody else, and no work order after it is done. Nothing has left or entered the stock then: at Done it is only
    written down. After Close Production there is no undo: stock moves that are done are never taken back; that is an unbuild order in Manufacturing. Minutes that were worked stay, and no clock runs.
    An amount that somebody corrected stays too, and so does an alert about what failed. A Done of the office has no undo: what it changed is not known.
74. Whether components are available is Odoo's own forecast, as on the order: available, expected at a date, or not available. On a work order it is about the components of that work order.
75. Which work centers a tablet shows is kept on the tablet, not on the user: one user can be on ten tablets. It hides, it does not forbid; Allowed Operators does that.

**Assigning people**
40. Two fields, two meanings. Allowed Operators, on the work center, is who can; empty is everybody. Assigned, on the work order, is who is asked to. Somebody who can and is not assigned
    can still take the work: the tablet puts it lower, under Other Work Orders.
41. My Work is on top for who signed in: what is assigned to them, over all work centers, also when it is not in the first 100.
42. Only somebody who can work at the work center can be assigned. When the work center of an order or the Allowed Operators change, who cannot any more is taken off, with a note on the order.
43. A backorder keeps who is assigned. A duplicate does not.

**What people cost**
44. A choice on the work center, Employee Cost: beside its own cost per hour, the hours of who worked count at the Hourly Cost of Employees. Odoo's own methods add it up, so the cost
    report, the value of the product and the labour entry have the same amount, once.
45. The machine counts once however many people are at it; two people at once are two hours in an hour. One person at two work orders at once is half an hour on each. Hours nobody clocked (47) are not
    shared: when that work was done is not known.
46. While an order is open its cost follows the Hourly Cost. When it closes or is cancelled the cost per hour is kept on the time lines and the work order: a raise, or the choice on the work
    center, changes no closed order. Time corrected after that changes the report, and not the booked value; that is how Odoo does it with the cost of the work center.
47. Time without an operator has no cost of people. When nobody timed a work order, Odoo books the expected time at closing: that is of the only one who worked or was assigned, else of nobody.
    An operation that is costed at its expected time takes who worked, else the average of who is assigned, else of who is allowed.
48. **Who sees it is as in Odoo: officers of Employees.** The cost per hour is on no screen or RPC for others, and for them the cost report of an order is without the people. What is left
    is what valuing it means: the value of the product has it in, so who knows the price of everything else can subtract. Of one order with one operator that is an hourly cost.
    The analytic lines of a work order are without the people for the same reason: they show hours next to an amount to whoever sees a project.
    So whoever may book time can pick a colleague and see in the cost of the product what that person costs. That stays, also for somebody of a
    sister company who helps out, but only who has that company themselves can book it.

**What a check can have and do**
55. A worksheet is a PDF on the control point, read through the check: who may see the check reads that file, and nothing on attachments is opened. The instruction of an operation is an
    Instructions step with a worksheet, because Community has no document or Google Slides link on an operation. The tablet reads the worksheets when an order opens and keeps the last ten in memory;
    one that did not come says No network.
56. A label is one of Community's own, for the product or lot the check is about, in the layout of the operation type. The check is passed after the browser had the file: a download that fails
    leaves it open, and the server refuses a pass without a label that was asked. Without network there is no label, so the step waits.
57. How many failed is said with the failure location: all of it, a number, or which lots. Which lines go there is worked out again right before the goods move, and what goes has a move of its own then,
    because deliveries, purchases and the next transfer look at moves and not at lines. Received or made goods are there whatever is wrong with them: no backorder. Goods that somebody still waits for
    (a delivery, a pick for another transfer) stay on the demand: the failed ones are on the backorder. For a pick or a pack the final location says so: Odoo makes the
    next transfer only after it. A move in another unit goes to the unit of the product when a part of it fails, because two pieces are no round number of dozens.
58. Two checks that both find a part failed mean different pieces: the numbers add up, never above what there is. With serial numbers the same piece counts once.
59. When fewer move than were checked, the failed ones are taken from what moves. When the lot that failed has another number since, the document waits until it is checked again.
60. A mail to a team makes an alert with Odoo's own alias, with nothing opened beside it: who may send is Odoo's choice on the alias. The sender is an address on the alert, not its Vendor: anybody can write any address.
61. A worksheet is a list of questions on the control point (pass or fail, a measure with limits, a text), answered in one go. It passes when every answer is good; there is no other rule to choose, and a text is never wrong.
    Questions and answers are kept together on the check, so a filled in one stays readable when the control point changes. The worksheets of Field Service are not used: those are a file per order with templates,
    pictures per line and an offline store of their own, and Quality would then need them. Signatures, a picture per question and a layout are not there: one picture and one note per check.

**Production Analysis**
62. One row per order that is done, with the amounts of Odoo's own overview of that order, worked out when it is opened: a correction shows at once. Where the overview and the value of the
    product differ, it follows the value, in two places. The cost of a subcontractor is in the total, as it was billed: the price of the purchase order for what has no bill. A by-product
    that was not made takes no part of the cost. Of a group the cost of one is all cost divided by all that was made, not the average of the orders. Landed costs, and a value somebody typed
    on the move, are in no amount.
63. It is a module of its own that comes with Shop Floor when there is accounting, and can be installed without it. What people cost is in it only for
    officers of Employees (48); for others it is in no total and no cost per unit.

**What people cost, planned**
64. A work center with Employee Cost can have a Cost per Employee, and an operation says how many Employees it takes (1 for a new one). That is what people cost in a bill of materials and
    in the planned cost of an order. Without that amount all stays as it was: a bill of materials is without people, and an order is planned at what its people cost.
65. What was worked still counts at the hourly cost of who did it. With Same for Everybody it counts at the amount of the work center, per person and hour. An operation that is costed
    at its planned time takes the planned amount. Closed orders keep both, the real and the planned one (46). The amount is of the work center and of nobody in particular, so who sees the work
    center sees it; what an order cost in people is still only for officers of Employees (48).

**Maintenance**
66. A maintenance request is for a work center: chosen, or where its equipment stands at that moment. Moving the equipment later moves no request. The time between failures and to repair are Odoo's
    own sums, over the work center and its equipment together, because either stops the work.
67. Block Work Center is a choice on the request, and holds in a stage with **Request Confirmed**. Its planned time is then time off of the work center, so everything that plans goes around it: work
    stops before it and goes on after it, as for the night, or goes to the alternative work center. Time off follows the request: another time, stage or work center, done, cancelled, reopened, deleted,
    repeated. Confirmed are, in a new installation, the open stages after the first one (In Progress). Where this module was there already every open stage is, so nothing that blocked stops blocking.
68. Who works with Manufacturing sees the requests and equipment of work centers and the requests for orders, and no other ones. Any employee can make a request in Odoo; blocking a work
    center is for who works with Manufacturing or manages equipment. Who may not block may also not change the dates, the work center or the repetition of a request that blocks, nor move it to a stage
    where it starts to block. Finishing or cancelling it is for every technician, also when Odoo then makes the next one, which blocks as this one did. What the module writes down as the superuser (the time off, the downtime, when it was finished) nobody can send with a request: it is left out, whoever sends it and also as a default.
76. **When a request blocks: who typed the time, when, and is it corrective.** All of it is in `maintenance_time.py`, and there is no other rule:

    | The time | Corrective | Preventive |
    |---|---|---|
    | None | Now: it is broken | The first free moment |
    | Cleared while it blocks | The first free moment | The first free moment |
    | Begun | Stays | Stays |
    | Over, typed just now | Stays: it is what happened | Stays: it is what happened |
    | Over, typed before it blocks, or made by Odoo as the next one | Stays | The first free moment from now |
    | Still to come | Stays, or the first free moment after it if it is taken | The same |

    Taken is a planned work order, time off, or other maintenance that blocks. The first free moment is found as Odoo finds it for a work order, in the working hours; a time somebody chose outside
    those is free. A request that moves says why. What is planned in the time of a breakdown stays there and the request shows it: somebody has to move it. **However it moves, it takes the working
    hours it had when it was typed**, also the next one of a request that repeats: Odoo's own duration counts breaks, nights and weekends, and grows with every move.
77. **A breakdown is Equipment Failure in the overall equipment effectiveness**: a corrective request that blocks its work center, from its start to when it was finished. Until then its planned end
    counts. One exception: an end that was over when somebody typed it is the end. The hour that Odoo makes of a date without an end is not typed, unless somebody changes only the end to it. So who
    finishes a request days too late corrects Scheduled End on it. Community keeps only the day it was closed, so we keep the moment beside it. It is booked in Odoo's own productivity records when it
    began, within the hour, and never before. Cancelled or deleted it did not happen; reopened and confirmed it counts again. The record is changed on the request only. At an update an end that is
    over is the end: nobody knows any more when it was typed.
78. A minute that a work center is down counts once. What somebody blocked by hand stays as it is and the breakdown gets the time around it, also when the block is made, ended or changed later; of two
    breakdowns at once the first one has the time they share. Downtime is in working hours, as Odoo counts it: the time off of the breakdown itself does not make it zero.
79. Preventive maintenance is time off, and no downtime. What was finished before this version is not booked afterwards.

### Quality, after comparing with the documentation

80. A measure outside the limits is asked once: Correct Measure or Confirm Measure. The server asks, not the screen: `_answer` raises `OutsideLimits` and writes nothing until it is called
    with `confirmed`. The dialog and the tablet turn that into a question; another caller gets it as an error, never as a failed check. A worksheet names each question that is outside.
81. Minimum and maximum both 0 is no limits, on a check as on a question. Nothing can judge such a Measure, so the one who measures says Pass or Fail. In the dialog an empty number and 0 look
    the same, so there 0 is asked. A control point that was 0 to 0 around a norm of 0 meant exactly 0: the update writes it as -0.000001 to 0.000001.
82. Questions are on a worksheet template, for as many control points and checks as want them. The update makes one template per company, title and list of questions. A change of a template changes
    all open checks of it, so only who may change every control point that uses it may change it; anybody else who makes templates makes a copy. An answered check has its own copy of the questions.
83. Who processes a transfer or order can make a check for it, through one method (`_pan_make_check`) that looks at the document, its products and its lots. They have no right to make checks
    in another way. A control point on demand makes what it would have made by itself: a check per product or lot. A check by hand is open like any other, and holds the document back.
    What it is about can end up on a backorder: then it goes along (92).
84. A picture passes when it is taken, as somebody has to go on. A user of Quality can fail it later, with a reason. When the document is done nothing moves by itself, as the goods can be
    anywhere by then: the dialog offers an alert.
85. A dialog is a table too, that anybody who may open it can fill over RPC. Every dialog of Quality inherits `pan.quality.dialog`, that looks whether its user may read each record it names, and
    its fields read the check as that user.
92. **What failed, or what nobody looked at yet, is never on another transfer without a check there.** It hangs on the goods, not on a button: a move or line that gets another transfer (a backorder,
    a split, a wave) takes the open and failed checks of it along, whatever the control point's frequency says there (`quality_along.py`). An open check moves when its goods have left altogether, else
    there is a new one beside it; a failed check stays where it was, with a new one on the other transfer that names it. A check that passed, was accepted, or does not have to pass is not asked again.
    A check about a lot is about that lot only, also when it was made by hand; while nothing is reserved the check waits on the transfer for it. An order that is split gives its open and failed checks to
    each part. The backorder of an order that is closed gets none: what failed is in its failure location, and the backorder makes others (but see 104).
93. What failed on a delivery or between two locations never left, so Return does not offer it: it is taken from the failure location by hand. What failed on a receipt came in, and can go back to the vendor.
    The quantity of a done order can be corrected after it is unlocked: what failed stays, the good ones take the difference, and fewer than failed is refused.
98. A button of a check's dialog answers the check that was on the screen when it was clicked: the browser sends which one, and the server only shows what is there now when that is another. So a double click
    never answers a check nobody read, without an error. On top the buttons do nothing in the first half second a dialog is there. A caller over RPC that does not say what was shown is answered as before.
99. **After the last check comes everything that failed and still holds the document back**, also from an earlier time. Process the Rest first asks about other checks of what it would move, and writes nothing
    before that. A failed check whose goods are on another transfer by now is not there: they have a check of their own there (92).
100. **Every check to do has a team that is there**, else no card of the overview counts it: that of its control point, else the usual one, the first team of the company, and Quality is made when there is none.
    A team that is archived, deleted or moves to another company hands its open checks over; the last team cannot. An update fills the empty teams, but not of the control points of a product with an
    engineering change that is not applied: that would be a difference nobody made, and void approvals (91). Their checks do have a team.
101. A measure in a worksheet is read as in the measure field of a check: a point and a comma are both the decimal sign, and there is no sign for thousands.
102. An update of `pan_quality` or `pan_quality_mrp` alone stops before it changes anything, with the command that works, and Upgrade in Apps takes the rest along, as in 97. The few lines are in `pan_quality` too,
    as it does not need `pan_plm`.
103. **A team of one company looks after nothing of another.** When a shared team gets a company, the control points, checks and alerts other companies have at it go to the usual team there, results too: the team
    is no part of a result, and Odoo refuses what is of two companies. A control point in an engineering change that is not applied keeps it (100), and its new checks get the usual team.
104. **An order that is split sends elsewhere per part.** The goods go back to where they were planned, the order is split, and what was said is worked out again: 8 of 10 failed and 5 are left here, then all 5 go
    to the failure location, and the other part has a check where somebody says which 3. The first check keeps saying 8, as that is what was seen. When an order closes with a backorder and more failed than it
    made, or all of it failed, the backorder has a check too. A lot is not known yet on a new part, so its check is about the product.
105. **Orders that are merged give their open and failed checks to the new one**, as in 92: an open check moves, a failed one stays with the cancelled order and names the new one. Every one goes, also when two
    orders had the same question by hand. Transfers cannot be merged in Community; merging batches leaves every transfer as it is.
106. When fewer are good than are on a line in dozens, line and move are counted in pieces from there on, as in 57: 5 good ones go and 19 are on the backorder.

## Not built

Barcode link (`pan_barcode_mrp`), the load of Enterprise's data in Migrate, a spreadsheet as a check.

## Known differences

What a user of Enterprise can run into. The number is the decision above.

| What | Here | Instead |
|---|---|---|
| A change on a kit with open sales orders | Refused, said at Start (35) | Deliver and invoice those first, or make a new product |
| Scrapping more than there is, on the tablet | Refused (37) | Count it in Inventory first, then scrap it |
| Two maintenances at one work center at the same time, one of them blocking | Allowed: two mechanics can work side by side (67). When both block, the second gets the first free moment (76) | The calendar of Maintenance shows both |
| Produce in the office while the work orders are not equally far | As in Community: a warning about the consumption, and the backorder uses the components again (49) | Close Production on the tablet, or put the amount right in the backorder |
| Splitting a backorder where a work order has nothing left to do | Refused by Odoo, as in Community | Make a backorder at Close Production |
| Taking back Close Production | Not on the tablet (73) | An unbuild order |
| Cancelling an order with work that is halfway | As in Community: what is in it is back in stock | Scrap it on the order first |
| A by-product that was planned and not made | Takes no part of the cost in Production Analysis, as in the value of the product. Odoo's overview of the order still gives it its part (62) | The value on stock is the one to compare with |
| The cost of people in analytic accounting | Not there (48) | The cost report of the order, and the labour entry |
| A component with a lot was added on the tablet, then the office changes the quantity to make | The added component is asked in proportion, at the last work order | Put it right on the tablet before Close Production |
| An order of which every work order was cancelled | No work order can be added on the tablet | Add one in Manufacturing |
| Undo Done after the office finished a reopened work order | The tablet takes back its own older Done. No wrong stock was seen | Look at the amounts before closing |
| Adding a kit that itself has lots | Not tried | Add its parts |
| An absurd amount of an added or untracked component | Booked without a question | Undo or put it right before Close Production |

## Rules

Our fields on others' models carry `pan_`, our models `pan.`. Odoo Enterprise's code is never opened, copied or quoted, and neither is
the code of other vendors' apps for the same job: work from this page, the public user documentation, Community's code and
the OCA's (with its licence and credit). Public repository: no customer names. English, no em-dashes. A Python file stays under
500 lines. Standard Odoo words and widgets, no explaining sentences on the screen.
