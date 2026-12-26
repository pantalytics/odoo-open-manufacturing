# Open Manufacturing

Goal: a factory works on Odoo Community without missing Enterprise's Shop Floor, Quality and PLM, and can bring its Enterprise data along.

Done when: an operator does the day on a tablet (my work orders per work center, start, pause, done, amount made, components and lots, instructions, scrap, a problem reported, several operators with a badge or code); quality: control points on receipts, transfers, manufacturing orders and work orders, with pass or fail, a measure, a picture, instructions, how often; alerts with stages and causes; engineering changes: a new version of a bill of materials and its operations, what changed, approvals, applied at a date; barcode on manufacturing orders is a link module on Open Barcode; every column of Enterprise's apps has a place or a written reason.

Separate modules, so that a company takes only what it needs. Our own code, LGPL-3. Quality: first weigh the OCA's `quality_control_oca` family (use it, extend it, or write our own) and write down why.
