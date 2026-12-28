# Scenarios

What people in a factory do with these apps, and what goes wrong. One line is one expectation somebody can check. `must`: a factory
leaves over it. The last column says how each was run:

- `unit`: an Odoo test of what is booked
- `js`: a unit test of the screen's code (Hoot)
- `browser`: `tools/e2e/run.cjs`, a real browser, with the number of the check
- `random`: `tools/random_run.py`, random taps against a small model of its own; a few seeds in `tools/ci_test.sh`, hundreds by hand
- `chain`: `tools/random_chain.py`, an order that goes on in backorders until all is made, counted over all orders together; run the same way
- `hand`: run once on a lab database, not kept as a script
- `✗`: does not do what is expected, or was not tried, with the reason

## Quality on transfers

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| Q01 | Quality manager | Makes a control point for receipts of a product | The next receipt of it has a check; a receipt of something else has none | must | unit, browser Q01 |
| Q02 | Receiver | Presses Validate with a check open | The check opens; nothing is booked | must | unit, browser Q02 |
| Q03 | Receiver | Answers it and validates | Booked; the check says who and when | must | unit, browser Q02 |
| Q04 | Receiver | Measures 10.4 where 10 to 10.2 is allowed | Asked once: Correct Measure keeps what was typed, Confirm Measure fails it. Blocked when it must pass | must | unit, browser Q02 |
| Q05 | Receiver | Failed, repairs, Check Again, good | Booked; the failed check is still there | must | unit, browser Q02 |
| Q06 | Receiver | Failed, sends it to the failure location | Booked, the stock is there and not on the shelf | must | unit |
| Q07 | Quality manager | Accepts a failed check with a reason | Booked; reason and name in the history. A receiver cannot | must | unit |
| Q08 | Receiver | Receives one of two products | Only the check of what came in is asked; the other goes to the backorder | must | unit |
| Q09 | Receiver | Adds a product after the checks were done | Its check is asked before it is booked | must | unit, with a control point made after the transfer. With a product added: the same code, not run apart |
| Q10 | Receiver | Three lots, a check per line | Three checks, each with its lot | | unit |
| Q11 | Quality manager | Checks 20 percent, or once a week | About one in five; one, and the next a week later. Opening the transfer again changes nothing | | unit, with the dates moved |
| Q19 | Quality manager | Checks every 50th unit, over several receipts | One check at 50 and one at 100, never one per transfer | | unit |
| Q12 | Warehouse | Validates a batch with an open check | Not booked, the check opens | must | unit |
| Q13 | Attacker, or a script | Writes a result, a limit, another transfer on a check, deletes it, or validates over RPC | Refused | must | unit |
| Q14 | Two receivers | Answer the same check | The second is told who was first; the first result stays | must | unit, two real transactions |
| Q15 | Quality manager | Corrects a limit while checks are open | Open checks use the new limit, given results keep theirs | must | unit |
| Q16 | Receiver | Receives something wrong | An alert with product, transfer and picture; stages and causes | must | unit, browser Q01 |
| Q17 | User of company A | Looks at checks of company B | Not there | must | unit |
| Q18 | Receiver | One of the products failed, or 2 of 10 | An alert with product, vendor and team; the good ones are received, the rest is on the backorder with a new check | must | unit, browser Q18 |
| Q20 | Script | Makes a check over RPC with a control point's name and easier limits | Gets the limits of the control point; one made by hand does not count for the plan | must | unit |
| Q21 | Warehouse | Changes the lot or amount of a done transfer that was checked | Refused | must | unit |
| Q22 | Dutch receiver | Types 10,2 or 10.2 | Both are 10.2 | must | js |
| Q23 | Receiver | Opens a check with a PDF | It is in the dialog and on the check, at the page the control point says. A colleague without Inventory, another company and nobody at all cannot read it; a file that is not a PDF is refused | must | unit, browser Q23 |
| Q24 | Receiver | Has to print the label of what came in, as PDF or ZPL | One per unit, one per lot, also of a lot that is only a name yet; the check is passed after the download and not before; asked for the lot when there is none. Again from the check | must | unit, js, browser Q24. Not on a real label printer |
| Q25 | Receiver | Two of ten failed, sends those to the failure location | Eight on the shelf and two there, in one validation, without a backorder. Right with lots, serial numbers, packages, reservations, another unit, a part that comes in, two checks, a batch, and with the location or number changed after; compared with a count of the stock table | must | unit, browser Q25 |
| Q26 | Shipper | Two of ten failed on a delivery | Eight are delivered on the sales order, two are on the backorder. Also when they fail at the pick or the pack of a delivery in two or three steps, by the dozen, and with a kit; more ordered after that asks for nothing twice | must | unit |
| Q27 | Receiver | Two of ten failed and the goods go on to a next transfer | The next transfer is for eight and never takes the failed ones | must | unit |
| Q28 | Receiver | Checked again after it went to the failure location, and passed | It goes where it was planned. With Control per Lot or Line of a product without lots, a part that failed stays with the check of its line: nothing is asked twice | must | unit |
| Q29 | Receiver | Two people say how many failed while a third validates | One of the two counts, and all ten are there | must | unit, three transactions |
| Q30 | Quality manager | Opens Quality | A card per team with its checks to do and open alerts; the number is the list behind it, for the companies of the user | must | unit, browser Q30 |
| Q31 | Vendor | Mails the address of a team | An alert of that team, in its company and its first stage, with the subject, the sender and the mail; its members have an activity. Whoever Accept Emails From keeps out makes nothing. A real mail server was not used | must | unit |
| Q32 | Quality manager | Gives a team an address that is taken | Refused; without an address nothing is made, and who is no manager changes nothing | must | unit |
| Q33 | Receiver | Fills in a worksheet: pass or fail, a measure, a text | Passed when every answer is good; a missing answer, or one that is none, is refused. Checked again, both stay readable | must | unit, browser Q33 |
| Q34 | Quality manager | Changes the questions of a worksheet template | Every control point and open check with it asks the new ones, given answers stay. Somebody who may not change all those control points cannot | must | unit |
| Q35 | Receiver | Makes a check from the transfer | Product, transfer and team are filled in; the check opens and holds the transfer back. Another product, a lot that is not there, a closed transfer, another company, or another way over RPC: refused | must | unit, browser Q35 |
| Q36 | Receiver | Chooses a control point that is on demand | Only those that fit are there; a check per product or lot, as the control point says. What is left on the backorder keeps its check | must | unit, browser Q35 |
| Q37 | Receiver | Measures without limits, 0 and 0 | Says Pass or Fail; an empty measure is not one | must | unit |
| Q38 | Quality user | Rejects a picture that passed | Failed, with the reason and who did it; also when the transfer is done, and then nothing moves and an alert is offered. A receiver cannot | must | unit, browser Q38 |
| Q39 | Quality user | Types instructions and notes on a check by hand | They are there for who does the check; instructions stay as they were once it is answered | | unit |
| Q40 | Receiver of company A | Makes a dialog over RPC with a check of company B | Refused, and nothing of it is read. A result, or another company, as a default in the context: not taken | must | unit |
| Q41 | Quality manager | Updates to templates with questions on control points | Every control point asks what it asked, open and answered checks too | must | hand: an update of a database with the old version |
| Q42 | Shipper | Processes, splits or puts in a wave a part, while a check is open or failed on the rest | The rest cannot go without a check: for every frequency and by hand, per transfer, product, line and lot. Not over RPC either, nor by adding it to the done transfer | must | unit, every combination |
| Q43 | Shipper | A check by hand on lot B is open or failed, ships lot A | A goes; B is on the backorder with a check | must | unit |
| Q44 | Warehouse | Return All, or Return for Exchange, of a delivery of which 4 of 10 failed | The 6 that were delivered come back; nothing is delivered in the end, and the 4 stay rejected. Of a receipt all 10 go back | must | unit |
| Q45 | Quality manager | Gives a shared worksheet template to one company while another uses it | Refused, with the control point that uses it | must | unit |
| Q50 | Receiver | Clicks twice on Pass, Fail or Confirm Measure while there is another check behind it | One check is answered, the next one is shown and still to do; no error | must | unit, js, browser Q50 |
| Q51 | Receiver | Fails a check of one product, closes, later does the others and makes an alert in between | Stays in the dialog, with the alert in it. At the end all that failed is there, and Create Alert makes only the ones that are missing. Not what failed and is on another transfer by now | must | unit, browser Q51 |
| Q52 | Quality manager | Makes a control point without choosing a team, archives a team, or updates with control points without one | Every check to do is on a card of the overview; approvals of engineering changes stay | must | unit, browser Q52; hand: an update of a database with the old version |
| Q53 | Receiver | Makes a check by hand with a measure, on a computer and on a phone | It fits: nothing scrolls sideways | | browser Q53 |
| Q54 | Receiver | Fills in a worksheet on a phone, with 10.5 in Dutch or 10,5 in English | The whole question and its limits can be read, and both are 10.5 | must | unit, browser Q54 |
| Q55 | Receiver | Sees what failed on a phone and types how many are good | Check, product, Good Quantity and Open are there, and the good ones go on | must | browser Q55 |
| Q57 | Administrator | Updates only `pan_quality`, on the command line or in Apps | On the command line it stops before anything changes, with the command that works; Apps takes the others along | must | unit; hand: updates of a database with the old version |
| Q58 | Quality manager | Gives the shared team to one company while another one uses it | What the other company has at it goes to its own usual team; its receipts and orders go on, and Check Again works | must | unit; hand: an update of a database with the old version |
| Q59 | Shipper | Two dozen, five pieces are good, processes the rest | Five are delivered and 19 are on the backorder with a check | must | unit |

## Quality in manufacturing

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| M01 | Quality manager | Makes a control point on an operation | The work order of it has the check | must | unit, browser M01 |
| M02 | Production | Finishes the work order, or the whole order, with the check open or failed | Refused, on every screen and over RPC | must | unit, browser M01 |
| M03 | Production | Deletes or cancels the work order to get rid of the check | The check stays on the manufacturing order and blocks it | must | unit |
| M04 | Production | Makes 6 of 10 with a backorder | The backorder has its own checks | must | unit |
| M05 | Quality manager | Copies a bill of materials | The control points of its operations are copied too | must | unit |
| M06 | Receiver | Receives what a subcontractor made, with a control point on the manufacturing order | Asked at the receipt; not booked without it | must | unit |
| M07 | Production | Makes a check from the manufacturing order or the work order | It is on that one, and has to be done before it is finished; on the tablet it is a step. The control points on demand of its operation can be chosen | must | unit, browser M07 |
| M08 | Production | Splits an order with an open or failed check | Every part has the check, a step at the same work order | must | unit |
| M09 | Production | Corrects the quantity of a done order of which 3 failed, from 10 to 9, or by the dozen | 6 good and 3 rejected; fewer than 3 is refused. In the form and over RPC, with lots and serial numbers | must | unit |
| M10 | Production | Splits an order, merges two, or makes a backorder, while a check is open or failed | No part closes without a check: for every frequency and by hand, per order, product, lot and step, with and without a failure location | must | unit, every combination |
| M11 | Production | The same after 3, 8 or all 10 of 10 failed and go to the failure location | As many are there as was said, all others are in stock | must | unit, every combination |
| M12 | Manager | Corrects the quantity of a done order of which a part failed, also one that was split, merged or a backorder | What failed stays and the good ones take the difference; fewer than failed is refused | must | unit; hand: units, dozens, lots, serial numbers, two failure locations, a by-product, after an unbuild |

## The shop floor

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| F01 | Operator | Opens the app on a tablet, chooses a work center | The work orders of it, the first to do on top; the tablet remembers the work center | must | unit, browser F01 |
| F02 | Operator | Start, Pause, Start | Time runs and stops; the time is on the work order | must | unit, browser F02 |
| F03 | Operator | Goes through the steps: reads, passes, measures, takes a picture | Each is booked as a check; the next one opens | must | unit, browser F03 |
| F04 | Operator | Presses Done with a step open | Not done; the step opens | must | unit, browser F04 |
| F05 | Operator | Makes 8 of 10, Done, Close Production | Asked for the backorder once; 8 in stock, 2 wait | must | unit, browser F05 |
| F06 | Operator | Used more of a component | The amount is corrected and consumed | must | unit, browser F06 |
| F07 | Operator | Component with lots, product with a lot or serial numbers | Lot chosen or scanned; only what was scanned is used, less needs a yes | must | unit, random, browser F07 |
| F08 | Operator | Scraps a component, or a lot that was scanned | Out of stock, on the order, not in the product; never more than there is | must | unit, random, browser F08 |
| F09 | Operator | Machine breaks | Work center blocked with a reason, time stops for everybody; Unblock | must | unit, browser F08 |
| F10 | Operator | Sees something wrong | Quality alert from the work order | | unit, browser F08 |
| F11 | Two operators | Sign in on one tablet with badge and PIN, work on one order | Both have their own time | must | unit, browser F11 (badge typed, no scanner) |
| F12 | Operator | Types a wrong PIN, again and again | Refused; waits a minute after 5, then twice as long. Another tablet or a good PIN in between does not help | must | unit |
| F13 | Operator | Is not allowed on this work center | Cannot start there, also not over RPC | | unit, browser F13 |
| F14 | Operator | Looks for an order, or scans the paper of it | It is there, also when it is not in the first 100 | must | unit, browser F14 |
| F15 | Operator | Starts by mistake, or starts a second order | Undone within 2 minutes; asked to pause the other one or work on both | must | unit, random, browser F15 |
| F16 | Operator | 2 of 10 failed | 8 go on, 2 are scrapped or in an alert, components of 10 are used | must | unit, random, browser F16 |
| F17 | Operator | Signs out, time still runs | Asked: pause or keep running | must | unit, browser F17 |
| F19 | Operator | Bill of materials that does not say at which operation a component is used | It is at the last work order | must | unit, random |
| F20 | Owner | Installs it on an empty database and opens it | New Work Center on the empty screen, and work orders are on | must | unit, `tools/e2e/walk.cjs` |
| F21 | Planner | Assigns somebody who is not allowed at the work center, or changes the work center after it | Refused with the name; taken off with a note on the order | must | unit, browser F27 |
| F22 | Owner | Counts what people cost at a work center | In the cost report, the value of the product and the labour entry, once; two people at once count twice and the machine once | must | unit, random, browser F22 |
| F23 | Owner | Gives somebody a raise, or corrects time after an order was closed | The closed order keeps its cost per hour; the report follows the corrected time | must | unit, random |
| F24 | Operator, planner, script | Looks for what a colleague costs, on the tablet, in the office and over RPC | Not there. Only for officers of Employees, as in Odoo. Time for somebody of a company they do not have is refused | must | unit, browser F22 |
| F25 | Operator | Types a wrong serial number and takes it off | It can be used for the piece it belongs to | must | unit, random |
| F26 | Operator | Everything is done, then a step is asked again or a serial number taken off | The order does not close before it is right | must | unit, random |
| F27 | Planner | Assigns people from the work order, its list, and the order | On the tablet it is on top under My Work for them, over all work centers; somebody else can still take it | must | unit, random, browser F27 |
| F28 | Operator | 5 sawn, 3 painted, closes with a backorder | Nothing to saw in the backorder; the wood of 5 is used once, over both orders, with its lots | must | unit, random |
| F29 | Operator | 5 sawn, 2 failed at painting, closes with a backorder | The backorder asks to saw again what failed, with its steps | must | unit, random |
| F30 | Operator | Makes less or more than was asked, with a by-product | As much of the by-product as came with what was made | must | unit, random |
| F31 | Planner | Cancels an order while somebody works on it | Time stops, all of it stays, and what it cost | must | unit, random |
| F32 | Operator | Backorder after backorder, with one to four work orders, failed pieces at each, components at any of them | Over all orders: components, lots and by-products of what was made, once | must | unit, chain |
| F33 | Operator | Serial numbers in a backorder of what is halfway | Closes with as many as were made | must | unit, random, chain |
| F34 | Planner | Splits a backorder in parts | What is halfway is in one of them, and is not made again | must | unit, chain |
| F35 | Operator | No Backorder on a backorder with pieces halfway | Their components are used too, after a yes | must | unit, chain |
| F36 | Office | Never uses the tablet: uneven work orders, splits, kits, steps, own orders for components, subcontracting, unbuild | The same as without Shop Floor | must | hand: 70 random orders beside Community, nothing differs |
| F37 | Manager | Archives or deletes the only Allowed Operator | The work center stays closed and says why; deleting is refused | must | unit |
| F38 | Operator | Uses a component that was not planned, with a lot too, or a kit | All of it is used in this order, and none in its backorder | must | unit, random, chain, browser F38 |
| F39 | Operator | Adds a work order in between, or moves one to another work center | It gets what came out of the one before it; a backorder uses nothing twice | must | unit, chain, browser F39 |
| F40 | Operator | Logs a note, opens the order in Manufacturing and comes back with its button | The note is on every work order of it | | unit, browser F40 |
| F41 | Operator | Makes 3 of 5 on an order without work orders | Found in All Orders and by scan, closed with the same questions, a backorder for 2 | must | unit, chain, browser F41 |
| F42 | Operator | Looks for what can be made | The card says if the components are available, and a filter leaves out the rest | | unit, js, browser F42 |
| F43 | Operator | Chooses which work centers this tablet shows | Those only, also after a reload | | browser F43 |
| F44 | Operator | Presses Done by mistake | Undone while the order is open and nothing after it is done; no component or lot is used twice | must | unit, random, chain, browser F44 |
| F45 | Manager | Presses Install App | Odoo's page to install only Shop Floor; the app opens at its own address | | browser F45; the icon on a real tablet: ✗ not tried |
| F46 | Operator | Registers a by-product that was not planned, and puts the amount right | In stock when the order is closed, never in the backorder | must | unit, chain, browser F46 |
| F47 | Operator | Closes an order without work orders that has a quality check | Refused until the check is answered | must | unit |
| F48 | Operator | Comes to a step with a PDF | It is there at its page, one page at a time, larger with a tap | must | unit, browser F48 |
| F49 | Operator | Comes to a step that prints the label of what is made, before the order is closed | Printed and passed; without network it says so and waits; Print Again | must | unit, browser F49 |
| F50 | Operator | Two of five failed at a step, also without network | Two of the finished product go to the failure location when the order is closed; more than there is, is refused. With serial numbers: which. Also on an order of a subcontractor, in three steps, with a backorder, and by the dozen: the quantity produced, the cost and an unbuild stay right | must | unit, js, browser F50. The subcontractor: run `all` |
| F51 | Operator | Fills in a worksheet at a step, also without network | Sent once in one go; a wrong measure is asked, then fails the step, and it is done again | must | unit, js, browser F51 |
| F52 | Operator | Measures outside the limits at a step | Asked: Correct Measure goes back to what was typed, Confirm Measure fails it. Without limits: Pass or Fail | must | unit, js, browser F03 |
| F53 | Operator | Some fail, or are halfway, with a kit in them | The parts of the kit go with what they are in, as other components do | must | unit |

## What goes wrong on the shop floor

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| N01 | Operator | Network drops, taps Start, passes a step, Done | Each waits in amber, nothing green; booked in order when it is back, with the time of the tap | must | js, browser N01 |
| N02 | Operator | The answer of the server is lost after it booked | Sent again, booked once | must | unit, js, browser N02 |
| N03 | Operator | Closes the browser while offline | What waited is still sent | must | browser N03 |
| N04 | Two tablets | Both change the amount | The second is told, nothing is overwritten | must | unit, browser N04 |
| N05 | Two tablets | Both press Done | Done once; the second is told by whom | must | unit, two real transactions; browser N04 |
| N06 | Operator | The order was cancelled in the office | The tap is refused and says so, readable until dismissed | must | unit, browser N06 |
| N07 | Operator | Another user logs in on the tablet while taps wait | Not sent in the wrong name; the screen says whose they are | must | js, browser N07 |
| N08 | Operator | Session ended | Taps stay until signed in again | must | browser N08 |
| N09 | Operator | Taps a button ten times | Booked once | must | unit, browser N09 |
| N10 | Employee without Manufacturing, portal user | Calls the app over RPC | Refused | must | unit, browser N10 |
| N11 | User of company A | Opens a work order of company B | Refused | must | unit |
| N12 | Operator | Leaves the shop floor while taps wait | Every screen of Odoo says how many; they go out from there | must | browser N12 |
| N13 | Operator | Changes 3 to 4 to 3 without network, or scraps twice | Every tap is booked; only a finger that hits twice is one | must | js |
| N14 | Two operators | One works on after the Done or the block of the other, which arrives late | Each keeps their own minutes | must | unit, random |
| N15 | Operator, user of two companies | Taps on a work order of the company that is not chosen | Sign in and rules are those of the company of the work order | must | unit |
| N16 | Two operators | One undoes Done while the other closes the order | Closed with what was made, or open with nothing done | must | unit, two real transactions |
| N17 | Operator | A component that is added is sent twice, also at the same moment | Added once | must | unit, two real transactions |
| N18 | Two operators | Both close an order without work orders | One closes it, the other is told | must | unit, two real transactions |
| N19 | Operator | No network at a step with a PDF | The PDFs of the open order are there; one that was not read yet says No network, and comes with Try Again | must | js, browser N19 |
| N20 | Operator | Taps twice on a button that opens a panel | The second tap is not one on the button that comes under the finger | must | js, browser N20 |
| N21 | Operator | Undoes Done without network, meanwhile a colleague undid it and did it again | Refused: the Done of the colleague stays | must | unit |
| N22 | Office | Has Change Quantity open while a tablet closes the order | Refused: the stock is what was made | must | unit, hand: at the same moment over HTTP, 4 times |
| N23 | Office | Asks for more after a work order was done | It is open again, and the next Done uses the components of all; what was put right by hand stays | must | unit |

## Engineering changes

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| E01 | Engineer | Starts a change on a bill of materials | Version 2, archived; production goes on with version 1 | must | unit, browser E01 |
| E02 | Engineer | Changes a quantity, adds and removes a component, changes the time of an operation | Each is in what changed, old and new | must | unit, browser E01 |
| E03 | Engineer | Moves it to the next stage without the approvals, by dragging or over RPC | Refused, says who still has to approve | must | unit, browser E03 (status bar; dragging writes the same field) |
| E04 | Approver | Approves; the engineer changes a line after that | The approval counts no more, that is said, and the approver is asked again | must | unit |
| E05 | Approver | Approves on an old screen | Refused: changed since | must | unit, browser E04 |
| E06 | Engineer | Applies it | Version 2 is used for new orders, version 1 is archived, running orders keep theirs; reordering rules follow | must | unit, browser E06 |
| E07 | Engineer | Applies at a date | Nothing before that date; the planned action applies it | must | unit |
| E08 | Two engineers | Two changes on the same bill of materials, the first is applied | The second cannot undo the first before somebody chose per line whose to use; the history names what is undone | must | unit, two real transactions; browser E08 |
| E09 | Engineer without rights on bills of materials | Edits the current version | Refused; the new version of an open change can be edited | must | unit |
| E10 | Engineer | Changes the instructions of an operation, or for which products a step is | In what changed, and approvals count no more | | unit |
| E11 | Engineer | Applies a change on a bill of materials that is not the first of the product | It takes the same place: the default does not change | must | unit |
| E12 | Engineer | Changes a kit that open sales orders still deliver | Said at Start, refused at Apply | must | unit |
| E13 | Engineer named as approver | Approves an own change | Allowed; not when the stage says so | | unit |
| E14 | Engineer | Replaces, adds and removes a design file in a change, and applies it | In what changed and in the approvals; the product has the new files, an order of the old version shows the old ones | must | unit, browser E14 |
| E15 | Two engineers | Two changes with files of one product | The second is told, also when they are for two bills of materials | must | unit, two real transactions |
| E16 | Operator | Suggests a change of a step, a new step or something else, with a picture, also without network | Made once, on one change for the engineers; production goes on as it was | must | unit, js, browser E16 |
| E17 | Two operators | Suggest something about one bill of materials at once | One change with both | must | unit, two real transactions |
| E18 | Operator | Sends a step of another work order, a file that is no picture, or an order of another company | Refused | must | unit |
| E19 | Engineer | Goes back to an old version | A change compared with the current version, with approvals and conflicts as always | must | unit, browser E19 |
| E20 | Planner | Moves orders to the new version after Apply | Components, by-products, work orders and what is reserved are those of the new version, also what is booked after it; a started order stays and is named | must | unit, counted by hand; browser E20 |
| E21 | Approver | Opens the overview | Open changes, own approvals, all approvals and what can be applied, per type | | unit, browser E21 |
| E22 | Customer | Mails the address of a type | A change with the text and files of the mail; an answer goes to the same change | | unit |
| E23 | Engineer | Attaches a file to a bill of materials or its new version, with Attach Files; replaces or takes it out in a change | It is of that bill of materials and no other one, in what changed and in the conflicts; an operator sees it after Apply, and on the old version the old one | must | unit, over the chatter's own upload; two real transactions; browser E23 |
| E24 | Manufacturing user, or somebody without Manufacturing | Attaches a file to a bill of materials; reads one over RPC | Refused | must | unit |
| E25 | Quality manager | Looks for a recall which version was used when | Changes on the bill of materials, on every version of it: all versions with who applied them and when | must | unit, browser E25 |
| E26 | Approver | Rejects a change | Rejected on the card, in the list and the form and in both filters of approvals, until it is edited or approved | must | unit, browser E26 |
| E27 | Engineer | Makes a part look like the copy of another one over RPC, to keep it out of what changed | Left out or refused; one that is there already is shown as added | must | unit |
| E28 | Engineers of two companies | One applies a change on a bill of materials for both | The old and the new version have the files of both; each sees its own | must | unit |
| E29 | Planner | Presses Use New Version on an order with a work order, component, by-product, amount, cost share, location or expected duration changed by hand | It keeps its version, and the list says what was changed | must | unit |
| E30 | Planner | The same with a kit in it, or lots that were chosen | The work orders of the kit are there; the chosen lots stay as far as they are needed | must | unit |
| E31 | Engineer | Sends a state, a version or an origin along as a default or in a call | Ignored or refused, also in what the screen shows before saving | must | unit |
| E32 | Operator | Opens an engineering change from a bill of materials | Opens, read only | must | unit |
| E33 | Engineer | Changes the type of a change, or moves it back | Approvers of stages it is not in are not asked | must | unit |
| E34 | Engineer | Archives a scheduled change | Refused: cancel it first | must | unit |
| E35 | Engineer | A scheduled change without a responsible cannot be applied | Somebody who can do something about it gets the activity | must | unit |
| E36 | Engineer | Takes over from the current version that a step became a Worksheet | The type comes with its questions, limits come together | | unit |
| E37 | Engineer | Sends other lines to the dialog of Up to Date than it shows | Refused, nothing is written | must | unit |
| E38 | Engineer | Takes over a step of a colleague, of an operation that this change took out | No step without an operation; the history says what is undone | must | unit |
| E39 | Manufacturing manager | Deletes a file of an old version or of an applied or scheduled change with the bin in the messages | Refused; of a change in progress it goes | must | unit, over HTTP |
| E40 | Engineer | Applies an archived change | Refused, also without a date | must | unit |
| E41 | Administrator | Updates a database with open, scheduled and applied changes: in Apps with Upgrade on Quality or on Engineering Changes, on the command line, or after an update that stopped halfway | The same result each way: no change says Changed Meanwhile by itself, approvals count, planned changes are applied, files and Applied By are filled in. `-u pan_plm` alone is refused with the right command | must | unit; hand: a database of 58e10d3 with data, six ways |
| E42 | Planner | Presses Use New Version on an order with a component that was bought or made for it, lots typed on the receipt | The receipt and its lots stay as they are; when the new version needs another amount of it, the order keeps its version | must | unit |
| E43 | Engineer | Up to Date, Use All of the Current Version, after a colleague took out an operation with quality steps, or moved a step out of it first | The operation and what is in it are gone, the step that moved is at its new operation | must | unit |
| E44 | Engineer | Moves a quality step to another operation, in an approved change or on the current version | In what changed and approved again; a conflict in the other changes, and it can be taken over | must | unit |
| E45 | Administrator | Updates one module on the command line or in Apps, with one between them that did not change | Refused with the right command, or the rest comes along; approvals of open changes stay | must | unit; hand: databases of three older versions, each of seven modules alone, both ways |
| E46 | Planner | Presses Use New Version on an order that an operator tapped on, without starting it, with a component with lots | It goes to the new version | must | unit; hand: a suggestion from the tablet |
| E47 | Planner | Presses Use New Version when the request for quotation of a component was sent or waits for approval | Another amount: keeps its version, Components ordered. A draft follows | must | unit |
| E48 | Engineer on a phone | Chooses the type of a change, or a quality team | A list of names, a tap chooses | must | unit, browser E48 |

## Reporting

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| A01 | Owner | Looks what a product costs per month | Cost per unit, components, operations, by-products, duration and yield; each order the same to the cent as its own overview, with other units, by-products, backorders, scrap, wood of a customer and another currency | must | unit, 8 random orders beside the overview, browser A01 |
| A02 | Production manager | Opens the reports of work centers | Work Orders and Overall Equipment Effectiveness under Reporting; OEE, Lost, Load and Performance on the work center. Community's own | | browser A02 |
| A03 | Planner | Looks what is late, and gives what is made to a delivery | Late and Delayed Productions in the filters of the orders; Allocation on the order when that setting is on. Community's own | | browser A03 |
| A04 | Production manager without rights on employees | Looks for what a colleague costs in the analysis, on the screen and over RPC | Not there, and in no total | must | unit |
| A05 | Officer of Employees | Looks what people cost over all orders | The same as the cost report of each order: two people at once, one person at two orders, corrected time | must | unit, random |
| A06 | Owner | Computes the price of a bill of materials with two people of 25.00 an hour at an operation of an hour | 50.00 on top of the work center, in the bill of materials, the planned cost of an order and its report; nothing changes where no amount is filled in | must | unit, browser A06 |
| A07 | Owner | Lets all hours at a work center count at one amount | The value on stock, the report and the labour entry have it, equal to a sum of our own; orders that were closed before keep their cost | must | unit |
| A08 | Owner | Gets a bill of a subcontractor at another price than the order, in parts, with a credit note, in another currency | Cost, total and cost per unit are what was billed, and the order's price for what was not; the total is the value of the product | must | unit, counted by hand |
| A09 | Owner | Closes an order without one of its by-products | It takes no part of the cost; the total is the value of the product | must | unit, counted by hand |
| A10 | Officer of Employees | Opens the analysis over 5,000 orders | 2 to 3 seconds, growing with the number of orders | | hand, on 1,250 to 20,000 copied orders |

## Maintenance

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| T01 | Equipment manager | Puts equipment at a work center | On the work center, with its time between failures and to repair; a request for it is a request for the work center | must | unit, browser T01 |
| T02 | Planner | Plans maintenance and blocks the work center | From a stage with Request Confirmed orders are planned around it, or at the alternative work center; changed, cancelled, reopened, done, deleted and repeated the time off follows | must | unit, browser T02 |
| T03 | Planner | Blocks a time where work is planned already, or time off, or no time at all | Preventive maintenance gets the first free moment, a breakdown without a time begins now. However it moves, it takes the same working hours. A time that began stays, and shows how many work orders are planned there | must | unit, browser T02 and T08 |
| T04 | Planner | Requests maintenance from an order | Order, work order and work center are filled in; it is on the order | | unit, browser T04 |
| T05 | Operator | Taps Request Maintenance, says what is wrong, for which equipment, with a picture | One request, also when the tap is sent twice or without network; an empty one or equipment of another work center is refused | must | unit, browser T05 |
| T06 | Employee without Manufacturing or Maintenance | Blocks a work center over RPC, also by a default, a confirmed stage or other dates; looks at requests of others; sends the time off of somebody else along | Refused, and that time off stays as it is. Finishing a request that repeats is allowed | must | unit; browser T06: a mechanic and a planner with one of the two |
| T07 | User of one company | Work centers, equipment and requests of another company | Not seen, and never mixed: each its own hours, holidays, time off and downtime | must | unit |
| T08 | Production manager | Looks at the overall equipment effectiveness after a breakdown | Equipment Failure for as long as it took, once, also with the work center blocked by hand at the same time or two breakdowns at once; moved, finished earlier or later, cancelled, reopened or deleted it is corrected; noted afterwards it counts as noted | must | unit, also two transactions at once; browser T08 |
| T12 | Production manager | Notes at 10:25 a breakdown from 9:00 to 9:45: New, In Progress, Repaired | The times stay, 45 minutes of Equipment Failure. Preventive maintenance whose time is over is planned from now, and says so | must | unit, browser T12 |
| T10 | Mechanic, planner | Opens Maintenance, Equipment, Work Centers | The work centers with their equipment, also without rights in Manufacturing | | unit, browser T06 |
| T11 | Administrator | Updates a database with requests that block | They block the same time as before, also in New Request and in stages of their own | must | unit; hand: a database of 19.0.1.0.0 with data |

## Planning from a forecast

With the OCA's modules at the commits in [FORECAST.md](FORECAST.md), set up as it says.

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| P01 | Planner | A forecast for three months, two levels, stock, safety stock, minimums, multiples, lead times | Every amount and date as worked out by hand | must | unit |
| P02 | Planner | Makes the orders from it | Manufacturing orders and requests for quotation of the same amounts and dates; a second run proposes nothing | must | unit; the orders also by hand in a browser, as Manufacturing User |
| P03 | Planner | A component in grams that is kept in kg, a bill of materials per dozen, a kit | The amount in the unit of the component | must | unit; without `pan_mrp_forecast` 18,745 instead of 13.75 kg |
| P04 | Planner | Random forecasts, stock and parameters | As a calculation of our own | must | hand: 60 plans, 0 different, with a component in grams that is kept in kg |
| P05 | Planner | Types a forecast in the grid | Saved per product and period | | hand, in a browser at 1440 wide |
| P06 | Planner | A sales order in a period with a forecast, and in one without | Not counted; counted | must | hand |
| P07 | Planner | Plans two warehouses | Each its own forecast and proposals | | hand |
| P08 | Two planners | Order the same line at once | ✗ both orders are made: the OCA's dialog does not look again | | hand |
| P09 | Administrator | Installs it beside all our modules | Our tests and the OCA's stay green | must | hand: `tools/ci_test.sh` run all with them installed too, 275 tests; the 85 of the OCA in a database without demo data |

## Installing and leaving

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| S01 | Administrator | Installs only one of the apps | Works without the others | must | `tools/ci_test.sh`, runs quality, floor, plm, suggest, cost, analysis, maintenance and forecast |
| S02 | Administrator | Uninstalls | Nothing of ours is left; transfers, orders and bills of materials stay as they were | must | `tools/ci_test.sh`, after making a transfer, an order and a change |
| S03 | Dutch user | Uses it in Dutch | Every word is Dutch | must | hand: every term has a translation; Quality, a change and the shop floor looked at in Dutch. Not read by a Dutch factory |

## Not tried

- A real tablet with a real badge reader or lot scanner, and gloves. The browser checks type what a scanner would send.
- iPad Safari. Only Chromium ran; the queue uses the browser's own storage, which Safari clears after 7 days without a visit.
- A factory of real size. The list shows what runs and the first 100 other work orders of a work center; search finds the rest.
- Data that comes from Enterprise: nothing loads it yet ([COLUMNS.md](COLUMNS.md) says where it goes).
- The labour entry with a chart of accounts of a real company. It was tried with accounts of a test.
