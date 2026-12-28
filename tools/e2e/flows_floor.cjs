// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// The shop floor on a good day.
const {check, RUN} = require("./lib.cjs");
const {floor} = require("./floor.cjs");

module.exports = async ({f, shot}) => {
    const s = f.admin;
    const table = await f.order(f.table, 10);
    const [sawing, assembly] = table.workorders;
    const u = await floor(f.operator.login);
    const {page} = u;

    await check("F01", "home, work center, order; the tablet comes back to its work center", async () => {
        await u.go("odoo/shop-floor");
        await page.waitForSelector(".o_pan_floor_card");
        await shot(page, "home");
        await page.click(`.o_pan_floor_card:has-text("Saw ${RUN}")`);
        await page.waitForSelector(`.o_pan_floor_card:has-text("${table.name}")`);
        await shot(page, "work-center");
        await u.go("odoo/shop-floor");
        await page.click(`.o_pan_floor_card:has-text("${table.name}")`);
        await page.waitForSelector(".o_pan_floor_step");
        await shot(page, "order");
    });
    await check("F02", "Start, Pause, Start", async () => {
        await u.press("start");
        await u.booked();
        await u.press("pause");
        await u.booked();
        await u.press("start");
        await u.booked();
        const lines = await s.call("mrp.workcenter.productivity", "search_read", [[["workorder_id", "=", sawing]], ["date_end"]]);
        return lines.length === 2 && lines.filter((line) => !line.date_end).length === 1;
    });
    await check("F04", "Done with a step open opens the step", async () => {
        await u.press("done");
        await page.waitForTimeout(200);
        return (await page.locator(".o_pan_floor_sheet").count()) === 0 && (await s.get("mrp.workorder", sawing, "state")) === "progress";
    });
    await check("F03", "read, measure, fail, check again, pass, picture", async () => {
        await u.step("confirm");
        await u.booked();
        await shot(page, "step-measure");
        await u.type("130");
        await u.step("confirm");
        await page.waitForSelector(".o_pan_floor_question >> text=You measured 130 cm and it should be between 119.5 cm and 120.5 cm.");
        await shot(page, "step-outside");
        await page.click("button[name=correct_measure]");
        await page.waitForSelector("button[name=correct_measure]", {state: "detached"});
        const kept = await page.innerText(".o_pan_floor_step .o_pan_floor_number");
        await u.step("confirm");
        await page.click("button[name=confirm_measure]");
        await page.waitForSelector(".o_pan_floor_step_fail");
        await shot(page, "step-failed");
        await u.step("again");
        await u.booked();
        await u.type("120.2");
        await u.step("confirm");
        await u.booked();
        await u.step("pass");
        await u.booked();
        await u.picture();
        await page.waitForSelector(".o_pan_floor_photo");
        await u.step("confirm");
        await u.booked();
        const checks = await s.call("pan.quality.check", "search_read", [[["workorder_id", "=", sawing]], ["state"]], {order: "id"});
        const states = checks.map((one) => one.state).sort().join();
        return (states === "fail,pass,pass,pass,pass" && kept.includes("130")) || `${states} ${kept}`;
    });
    await check("F06", "uses more of a component", async () => {
        await page.click(".o_pan_floor_component");
        await u.type("42");
        await shot(page, "component");
        await u.confirm();
        await u.booked();
    });
    await check("F05", "8 of 10, Done, asked for the backorder once", async () => {
        await u.press("done");
        await u.type("8");
        await shot(page, "done");
        await u.confirm();
        await u.booked();
        if (!(await u.foot()).includes("Done")) {
            return u.foot();
        }
        await u.order(assembly);
        await u.press("done"); // the 8 that came out of the saw are filled in
        await u.confirm();
        await u.booked();
        await u.press("close");
        await page.waitForSelector(".o_pan_floor_question");
        await shot(page, "question");
        // First the 42 planks instead of 32, then the backorder.
        const asked = [];
        for (let n = 0; n < 2; n++) {
            asked.push(await page.innerText(".o_pan_floor_question"));
            await page.click(".o_pan_floor_sheet .btn-primary");
            await page.waitForTimeout(100);
            await u.booked();
        }
        if (!asked[0].includes("42") || !asked[1].includes("8 of 10")) {
            return asked.join();
        }
        await page.waitForSelector('.o_pan_floor_foot:has-text("closed")');
        await shot(page, "closed");
        const moves = await s.call("stock.move", "search_read", [[["raw_material_production_id", "=", table.id], ["state", "=", "done"]], ["quantity"]]);
        const made = await s.get("product.product", f.table, "qty_available");
        return (moves[0].quantity === 42 && made === 8) || `${moves[0].quantity} used, ${made} made`;
    });
    await check("F07", "Done asks for the lots, one after another", async () => {
        const chair = await f.order(f.chair, 5);
        await u.order(chair.workorders[0]);
        await u.press("done");
        await page.waitForSelector(".o_pan_floor_sheet input[name=lot]");
        await shot(page, "lot");
        await u.confirm();
        await u.booked();
        await u.press("done");
        await page.fill("input[name=lot]", `CH-${RUN}`);
        await u.confirm();
        await u.booked();
        await u.press("done");
        await u.confirm();
        await u.booked();
        await u.press("close");
        await page.waitForSelector('.o_pan_floor_foot:has-text("closed")');
        return (await s.count("stock.lot", [["name", "=", `CH-${RUN}`], ["product_qty", "=", 5]])) === 1;
    });
    await check("F08-F10", "scrap, block, unblock, alert", async () => {
        const shelf = await f.order(f.shelf, 3);
        await u.order(shelf.workorders[0]);
        await u.press("start");
        await u.press("scrap");
        await page.click(".o_pan_floor_sheet .btn-light.btn-lg");
        await u.confirm();
        await u.booked();
        await u.press("block");
        await page.click(".o_pan_floor_sheet .btn-light.btn-lg >> nth=0");
        await u.booked();
        await page.waitForSelector("button[name=unblock]");
        await shot(page, "blocked");
        await u.press("unblock");
        await u.booked();
        await u.press("alert");
        await page.fill("textarea[name=title]", "Crack in the plank");
        await shot(page, "alert");
        await u.confirm();
        await u.booked();
        const scraps = await s.count("stock.scrap", [["production_id", "=", shelf.id], ["state", "=", "done"]]);
        const alerts = await s.count("pan.quality.alert", [["production_id", "=", shelf.id]]);
        return (scraps === 1 && alerts === 1) || `${scraps} scraps, ${alerts} alerts`;
    });
    await check("F11", "two operators on one tablet, with a PIN and with a badge", async () => {
        await s.call("res.company", "write", [[f.company], {pan_shop_floor_sign_in: true}]);
        try {
            const ann = await s.create("hr.employee", {name: `Ann ${RUN}`, pin: "1234", barcode: `A${RUN}`});
            const bob = await s.create("hr.employee", {name: `Bob ${RUN}`, barcode: `B${RUN}`});
            const shelf = await f.order(f.shelf, 2);
            await u.order(shelf.workorders[0]);
            await page.click("button[name=operator]");
            await page.click(`.o_pan_floor_people >> text=Ann ${RUN}`);
            await u.type("9999", ".o_pan_floor_sheet");
            await u.confirm();
            await page.waitForSelector(".o_pan_floor_sheet .alert-danger");
            await u.type("1234", ".o_pan_floor_sheet");
            await shot(page, "sign-in");
            await u.confirm();
            await page.waitForSelector(".o_pan_floor_sheet", {state: "detached"});
            await u.press("start");
            await u.booked();
            await page.click("button[name=operator]");
            await page.waitForSelector(".o_pan_floor_people");
            await page.waitForTimeout(200);
            await page.keyboard.type(`B${RUN}`, {delay: 2});
            await page.keyboard.press("Enter");
            await page.waitForSelector(".o_pan_floor_sheet", {state: "detached"});
            await u.settle();
            await u.press("start");
            await u.booked();
            await shot(page, "two-operators");
            const lines = await s.call("mrp.workcenter.productivity", "search_read", [[["workorder_id", "=", shelf.workorders[0]], ["date_end", "=", false]], ["pan_employee_id"]]);
            const who = lines.map((line) => line.pan_employee_id[0]).sort((a, b) => a - b).join();
            return who === [ann, bob].join() || who;
        } finally {
            await s.call("res.company", "write", [[f.company], {pan_shop_floor_sign_in: false}]);
        }
    });
    await check("F00", "no error in the browser", () => u.errors.join(" | ") || true);
    await u.close();
};
