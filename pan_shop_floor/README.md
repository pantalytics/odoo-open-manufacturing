# Open Shop Floor

Work orders on a tablet, for Odoo 19 Community. It works on Odoo's own work orders, times and stock moves.

- The work orders of a work center; start, pause, done, the amount made and what failed, components with their lots, scrap, a blocked machine.
- All Orders: every open order, also those without work orders, and whether the components are available.
- Add a component, a by-product or a work order, move to another work center, log a note, undo Done.
- Several operators on one tablet, with the badge or PIN of Employees. Who can work at a work center, and who is assigned to a work order.
- Close Production from the tablet, with a backorder of what is left.
- When the network drops, taps wait on the tablet and are booked once, in order, when it is back.

## Setting up

1. Install Open Shop Floor. It needs Manufacturing and Employees, and turns on Work Orders.
2. Make the work centers in Manufacturing, and a bill of materials with operations.
3. Open Shop Floor and choose a work center.

Optional:

- Operators Sign In, in the settings of Manufacturing: operators sign in on the tablet, and time is in their name.
- Allowed Operators, on the work center. Empty is everybody. When the only one is archived nobody can work there until a manager changes it.
- Assigned, on the work order: it is on top for them, under My Work.
- Work Centers, on the first screen of the tablet: which ones it shows.
- Install App, on the first screen of the tablet: only Shop Floor, with an icon of its own.
- By-Products, in the settings of Manufacturing: they can be added on the tablet too.

Users need the rights of Manufacturing. The camera needs HTTPS.

Quality checks as steps come with `pan_shop_floor_quality`, and what people cost with `pan_shop_floor_cost`; both install themselves when what they need is there.

LGPL-3.0 or later. The decisions, and what differs from Enterprise, are in `docs/DESIGN.md` of the repository.
