# Scenarios

What people in a factory do with these apps, and what goes wrong. One line is one expectation somebody can check. `must`: a factory
leaves over it. The last column says how each was run:

- `unit`: an Odoo test of what is booked
- `js`: a unit test of the screen's code (Hoot)
- `browser`: `tools/e2e/run.cjs`, a real browser, with the number of the check
- `hand`: run once on a lab database, not kept as a script
- `✗`: does not do what is expected, or was not tried, with the reason

## Quality on transfers

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| Q01 | Quality manager | Makes a control point for receipts of a product | The next receipt of it has a check; a receipt of something else has none | must | |
| Q02 | Receiver | Presses Validate with a check open | The check opens; nothing is booked | must | |
| Q03 | Receiver | Answers it and validates | Booked; the check says who and when | must | |
| Q04 | Receiver | Measures 10.4 where 10 to 10.2 is allowed | Fails by itself; blocked when it must pass | must | |
| Q05 | Receiver | Failed, repairs, Check Again, good | Booked; the failed check is still there | must | |
| Q06 | Receiver | Failed, sends it to the failure location | Booked, the stock is there and not on the shelf | must | |
| Q07 | Quality manager | Accepts a failed check with a reason | Booked; reason and name in the history. A receiver cannot | must | |
| Q08 | Receiver | Receives one of two products | Only the check of what came in is asked; the other goes to the backorder | must | |
| Q09 | Receiver | Adds a product after the checks were done | Its check is asked before it is booked | must | |
| Q10 | Receiver | Three lots, a check per line | Three checks, each with its lot | | |
| Q11 | Quality manager | Checks 20 percent, or once a week | About one in five; one, and the next a week later. Opening the transfer again changes nothing | | |
| Q12 | Warehouse | Validates a batch with an open check | Not booked, the check opens | must | |
| Q13 | Attacker, or a script | Writes a result, a limit, another transfer on a check, deletes it, or validates over RPC | Refused | must | |
| Q14 | Two receivers | Answer the same check | The second is told who was first; the first result stays | must | |
| Q15 | Quality manager | Corrects a limit while checks are open | Open checks use the new limit, given results keep theirs | must | |
| Q16 | Receiver | Receives something wrong | An alert with product, transfer and picture; stages and causes | must | |
| Q17 | User of company A | Looks at checks of company B | Not there | must | |

## Quality in manufacturing

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| M01 | Quality manager | Makes a control point on an operation | The work order of it has the check | must | |
| M02 | Production | Finishes the work order, or the whole order, with the check open or failed | Refused, on every screen and over RPC | must | |
| M03 | Production | Deletes or cancels the work order to get rid of the check | The check stays on the manufacturing order and blocks it | must | |
| M04 | Production | Makes 6 of 10 with a backorder | The backorder has its own checks | must | |
| M05 | Quality manager | Copies a bill of materials | The control points of its operations are copied too | must | |

## The shop floor

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| F01 | Operator | Opens the app on a tablet, chooses a work center | The work orders of it, the first to do on top; the tablet remembers the work center | must | |
| F02 | Operator | Start, Pause, Start | Time runs and stops; the time is on the work order | must | |
| F03 | Operator | Goes through the steps: reads, passes, measures, takes a picture | Each is booked as a check; the next one opens | must | |
| F04 | Operator | Presses Done with a step open | Not done; the step opens | must | |
| F05 | Operator | Makes 8 of 10, Done, Close Production | Asked for the backorder once; 8 in stock, 2 wait | must | |
| F06 | Operator | Used more of a component | The amount is corrected and consumed | must | |
| F07 | Operator | Component with lots, product with a lot or serial numbers | Lot chosen or scanned; Done refuses without | must | |
| F08 | Operator | Scraps a component | Out of stock, on the order | must | |
| F09 | Operator | Machine breaks | Work center blocked with a reason, time stops for everybody; Unblock | must | |
| F10 | Operator | Sees something wrong | Quality alert from the work order | | |
| F11 | Two operators | Sign in on one tablet with badge and PIN, work on one order | Both have their own time | must | |
| F12 | Operator | Types a wrong PIN, again and again | Refused; waits a minute after 5 | must | |
| F13 | Operator | Is not allowed on this work center | Cannot start there, also not over RPC | | |

## What goes wrong on the shop floor

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| N01 | Operator | Network drops, taps Start, passes a step, Done | Each waits in amber, nothing green; booked in order when it is back, with the time of the tap | must | |
| N02 | Operator | The answer of the server is lost after it booked | Sent again, booked once | must | |
| N03 | Operator | Closes the browser while offline | What waited is still sent | must | |
| N04 | Two tablets | Both change the amount | The second is told, nothing is overwritten | must | |
| N05 | Two tablets | Both press Done | Done once; the second is told by whom | must | |
| N06 | Operator | The order was cancelled in the office | The tap is refused and says so, readable until dismissed | must | |
| N07 | Operator | Another user logs in on the tablet while taps wait | Not sent in the wrong name; the screen says whose they are | must | |
| N08 | Operator | Session ended | Taps stay until signed in again | must | |
| N09 | Operator | Taps a button ten times | Booked once | must | |
| N10 | Employee without Manufacturing, portal user | Calls the app over RPC | Refused | must | |
| N11 | User of company A | Opens a work order of company B | Refused | must | |

## Engineering changes

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| E01 | Engineer | Starts a change on a bill of materials | Version 2, archived; production goes on with version 1 | must | |
| E02 | Engineer | Changes a quantity, adds and removes a component, changes the time of an operation | Each is in what changed, old and new | must | |
| E03 | Engineer | Moves it to the next stage without the approvals, by dragging or over RPC | Refused, says who still has to approve | must | |
| E04 | Approver | Approves; the engineer changes a line after that | The approval counts no more | must | |
| E05 | Approver | Approves on an old screen | Refused: changed since | must | |
| E06 | Engineer | Applies it | Version 2 is used for new orders, version 1 is archived, running orders keep theirs; reordering rules follow | must | |
| E07 | Engineer | Applies at a date | Nothing before that date; the planned action applies it | must | |
| E08 | Two engineers | Two changes on the same bill of materials, the first is applied | The second cannot be applied before it was looked at | must | |
| E09 | Engineer without rights on bills of materials | Edits the current version | Refused; the new version of an open change can be edited | must | |
| E10 | Engineer | Changes the instructions of an operation | In what changed | | |

## Installing and leaving

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| S01 | Administrator | Installs only one of the apps | Works without the others | must | |
| S02 | Administrator | Uninstalls | Nothing of ours is left; transfers, orders and bills of materials stay as they were | must | |
| S03 | Dutch user | Uses it in Dutch | Every word is Dutch | must | |
