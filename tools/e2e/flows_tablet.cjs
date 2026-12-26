// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// What hasty people do on the tablet: scan an order, start twice, start by mistake, walk away, make some that failed.
const {check, open, RUN} = require("./lib.cjs");
const {floor} = require("./floor.cjs");

module.exports = async ({f, shot}) => {
    const s = f.admin;
    const running = (domain) => s.call("mrp.workcenter.productivity", "search_read", [[["date_end", "=", false], ...domain], ["workorder_id"]]);
    const u = await floor(f.operator2.login);
    const {page} = u;

    await check("F14", "looks for an order; scans the paper of it", async () => {
        const [one, two] = [await f.order(f.shelf, 5), await f.order(f.shelf, 5)];
        await u.go(`odoo/shop-floor?screen=center-${f.saw}`);
        await page.waitForSelector(`.o_pan_floor_card:has-text("${one.name}")`);
        await page.fill("input[name=search]", two.name);
        await page.waitForSelector(`.o_pan_floor_card:has-text("${one.name}")`, {state: "detached"});
        await shot(page, "search");
        const found = await page.locator(".o_pan_floor_card").count();
        await page.fill("input[name=search]", "");
        await page.waitForSelector(`.o_pan_floor_card:has-text("${one.name}")`);
        await page.evaluate(() => document.activeElement.blur());
        await page.keyboard.type(two.name, {delay: 2});
        await page.keyboard.press("Enter");
        await page.waitForSelector(".o_pan_floor_foot");
        return (found === 1 && (await page.innerText(".o_pan_floor_main")).includes(two.name)) || `${found} found`;
    });
    await check("F15", "starts by mistake: undone; starts a second order: asked about the first", async () => {
        const [one, two] = [await f.order(f.shelf, 5), await f.order(f.shelf, 5)];
        await u.order(one.workorders[0]);
        await u.press("start");
        await u.booked();
        await u.press("undo_start");
        await u.booked();
        const left = await s.count("mrp.workcenter.productivity", [["workorder_id", "=", one.workorders[0]]]);
        const state = await s.get("mrp.workorder", one.workorders[0], "state");
        await u.press("start");
        await u.booked();
        await u.order(two.workorders[0]);
        await u.press("start");
        await page.waitForSelector(".o_pan_floor_question");
        await shot(page, "second-start");
        await u.press("pause_other");
        await u.booked();
        const now = await running([["workorder_id", "in", [one.workorders[0], two.workorders[0]]]]);
        await u.press("pause");
        await u.booked();
        return (!left && state === "ready" && now.length === 1 && now[0].workorder_id[0] === two.workorders[0]) || `${left} ${state} ${JSON.stringify(now)}`;
    });
    await check("F16", "2 of 10 failed", async () => {
        const order = await f.order(f.shelf, 10);
        await u.order(order.workorders[0]);
        await u.press("done");
        await u.press("failed", ".o_pan_floor_sheet");
        await u.type("2", ".o_pan_floor_sheet");
        await shot(page, "failed");
        await u.confirm();
        await u.booked();
        const [made, failed] = [await s.get("mrp.workorder", order.workorders[0], "qty_produced"), await s.get("mrp.workorder", order.workorders[0], "pan_qty_failed")];
        return (made === 8 && failed === 2) || `${made} made, ${failed} failed`;
    });
    await check("F28", "5 cut, 3 assembled, a backorder: the other 2 are not cut again", async () => {
        const lamp = await f.product("Lamp");
        await f.bom(lamp, [[f.wood, 2]], ["Cutting", "Assembly"]);
        const wood = () => s.get("product.product", f.wood, "qty_available");
        const before = await wood();
        const order = await f.order(lamp, 5);
        const make = async (workorder, amount) => {
            await u.order(workorder);
            await u.press("done");
            await u.type(amount, ".o_pan_floor_sheet");
            await u.confirm();
            await u.booked();
        };
        await make(order.workorders[0], "5");
        await make(order.workorders[1], "3");
        await u.press("close");
        await page.waitForSelector(".o_pan_floor_question");
        await shot(page, "halfway");
        await u.press("backorder");
        await u.booked();
        const used = before - (await wood());
        const [rest] = await s.call("mrp.production", "search_read", [[["product_id", "=", lamp], ["state", "!=", "done"]], ["workorder_ids"]]);
        const states = [];
        for (const id of rest.workorder_ids) {
            states.push(await f.state("mrp.workorder", id));
        }
        await u.order(rest.workorder_ids[1]);
        await shot(page, "halfway-rest");
        await u.press("done");
        await u.confirm();
        await u.booked();
        await u.press("close");
        await u.booked();
        const all = before - (await wood());
        return (used === 6 && all === 10 && states.join() === "cancel,ready") || `${used} and ${all} wood, ${states}`;
    });
    await check("F17", "signs out while time runs: asked", async () => {
        await s.call("res.company", "write", [[f.company], {pan_shop_floor_sign_in: true}]);
        try {
            const eve = await s.create("hr.employee", {name: `Eve ${RUN}`, pin: "4321"});
            const order = await f.order(f.shelf, 2);
            await u.order(order.workorders[0]);
            await u.press("start"); // sign in first: the panel opens
            await page.click(`.o_pan_floor_people >> text=Eve ${RUN}`);
            await u.type("4321", ".o_pan_floor_sheet");
            await u.confirm();
            await page.waitForSelector(".o_pan_floor_sheet", {state: "detached"});
            await u.settle();
            await u.press("start");
            await u.booked();
            await page.click("button[name=operator]");
            await u.press("sign_out");
            await page.waitForSelector("button[name=pause_leave]");
            await shot(page, "sign-out");
            await u.press("pause_leave");
            await u.booked();
            await u.settle();
            const now = await running([["pan_employee_id", "=", eve]]);
            return now.length === 0 || JSON.stringify(now);
        } finally {
            await s.call("res.company", "write", [[f.company], {pan_shop_floor_sign_in: false}]);
        }
    });
    await check("N12", "what waits is said on every screen of Odoo", async () => {
        const order = await f.order(f.shelf, 2);
        await u.order(order.workorders[0]);
        await page.route("**/pan.shop.floor/**", (route) => route.abort());
        await u.press("start");
        await page.waitForSelector(".o_pan_floor_waiting");
        await u.go("odoo/action-mrp.mrp_production_action");
        await page.waitForSelector(".o_pan_floor_systray");
        await shot(page, "waiting-elsewhere");
        await page.unroute("**/pan.shop.floor/**");
        await page.waitForSelector(".o_pan_floor_systray", {state: "detached", timeout: 60000});
        return (await running([["workorder_id", "=", order.workorders[0]]])).length === 1;
    });
    await check("F18", "no error in the browser besides the network", () => {
        return u.errors.filter((text) => !/Failed to load resource|ERR_|\/pan.shop.floor\//.test(text)).join(" | ") || true;
    });
    await u.close();

    await check("Q18", "one product of a receipt failed: an alert, and the rest is received", async () => {
        const [bad, good] = [await f.product("Varnish"), await f.product("Screws")];
        await f.point("Colour", {picking_type_ids: [[4, f.receipts]], product_ids: [[4, bad]], test_type: "pass_fail"});
        const receipt = await f.receipt(bad, 10);
        const places = {location_id: f.supplier, location_dest_id: f.stock};
        await s.create("stock.move", {picking_id: receipt, product_id: good, product_uom_qty: 4, ...places});
        await s.call("stock.picking", "action_confirm", [[receipt]]);
        const w = await open(f.worker.login);
        const button = (name) => w.page.click(`.modal footer:not(.d-none) button[name=${name}]:visible`);
        await w.go(`odoo/action-stock.action_picking_tree_all/${receipt}`);
        await w.page.click("button[name=button_validate]");
        await button("action_fail");
        await w.settle(500);
        if (await w.page.locator(".modal button[name=action_next]:visible").count()) {
            await button("action_next");
            await w.settle(500);
        }
        await w.page.waitForSelector(".modal button[name=action_rest]");
        await shot(w.page, "receipt-rest");
        await button("action_create_alerts");
        await w.settle(500);
        await button("action_rest");
        await w.settle(800);
        await shot(w.page, "receipt-rest-done");
        const state = await f.state("stock.picking", receipt);
        const [had, got] = [await s.get("product.product", bad, "qty_available"), await s.get("product.product", good, "qty_available")];
        const alerts = await s.count("pan.quality.alert", [["product_id", "=", bad]]);
        const said = w.errors.join(" | ");
        await w.close();
        return (state === "done" && !had && got === 4 && alerts === 1 && !said) || `${state}, ${had} bad, ${got} good, ${alerts} alerts ${said}`;
    });
};
