// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// What was not planned, orders without work orders, and what a tablet shows.
const {check, BASE, RUN} = require("./lib.cjs");
const {floor} = require("./floor.cjs");

module.exports = async ({f, shot}) => {
    const s = f.admin;
    const has = (product) => s.get("product.product", product, "qty_available");
    const u = await floor(f.operator2.login);
    const {page} = u;
    const card = (order) => page.locator(`.o_pan_floor_card:has-text("${order.name}")`);
    const more = async (name) => {
        await u.press("more");
        await page.click(`.o_pan_floor_sheet button:has-text("${name}")`);
    };
    // The tablet opens where it was.
    const home = async () => {
        await u.go("odoo/shop-floor");
        await page.waitForSelector(".o_pan_floor button[aria-label=Back], button[name=all_orders]");
        while (await page.locator(".o_pan_floor button[aria-label=Back]").count()) {
            await page.click(".o_pan_floor button[aria-label=Back]");
            await u.settle();
        }
        await page.waitForSelector("button[name=all_orders]");
    };
    const find = async (name) => {
        await page.fill(".o_pan_floor_sheet input[name=product]", name);
        await page.click(`.o_pan_floor_sheet button[name=choose_product]:has-text("${name}")`);
    };
    const finish = async (workorder, amount) => {
        await u.order(workorder);
        await u.press("done");
        if (amount) {
            await u.type(amount, ".o_pan_floor_sheet");
        }
        await u.confirm();
        await u.booked();
    };
    const screw = await f.product("Screw", {barcode: `SCREW${RUN}`});
    await f.quant(screw, 100);
    const byproducts = await s.ref("mrp.group_mrp_byproducts");
    await s.call("res.groups", "write", [[await s.ref("base.group_user")], {implied_ids: [[4, byproducts]]}]);

    await check("F38", "adds a component that was not planned, and one with a lot", async () => {
        const order = await f.order(f.shelf, 5);
        const [wood, glue] = [await has(f.wood), await has(f.glue)];
        await u.order(order.workorders[0]);
        await u.press("more");
        await shot(page, "more");
        await page.click('.o_pan_floor_sheet button:has-text("Add Component")');
        await page.waitForSelector("input[name=product]:focus");
        await page.keyboard.type(`SCREW${RUN}`, {delay: 2});
        await page.keyboard.press("Enter");
        await page.waitForSelector(".o_pan_floor_sheet .o_pan_floor_keys");
        await u.type("8", ".o_pan_floor_sheet");
        await shot(page, "add-component");
        await u.confirm();
        await u.booked();
        await more("Add Component");
        await find(`Glue ${RUN}`);
        await u.press("choose_lot");
        await u.confirm();
        await u.booked();
        const lines = await page.locator(".o_pan_floor_component").count();
        await shot(page, "added");
        await u.press("done");
        await u.type("3", ".o_pan_floor_sheet");
        await u.confirm();
        await u.booked();
        await u.press("close");
        await u.press("consumption");
        await u.press("backorder");
        await u.booked();
        const used = [await has(screw), wood - (await has(f.wood)), glue - (await has(f.glue))];
        return (lines === 3 && used.join() === "92,6,1") || `${lines} lines, ${used}`;
    });
    await check("F39", "adds a work order in between, and moves it to another work center", async () => {
        const lamp = await f.product("Desk");
        await f.bom(lamp, [[f.wood, 2]], ["Cutting", "Assembly"]);
        const order = await f.order(lamp, 2);
        await u.order(order.workorders[0]);
        await more("Add Work Order");
        await page.fill(".o_pan_floor_sheet input[name=name]", "Sanding");
        await page.selectOption(".o_pan_floor_sheet select[name=workcenter]", {label: `Saw ${RUN}`});
        await page.fill(".o_pan_floor_sheet input[name=minutes]", "5");
        await shot(page, "add-workorder");
        await u.confirm();
        await u.booked();
        const all = await s.call("mrp.workorder", "search_read", [[["production_id", "=", order.id]], ["name", "duration_expected"]]);
        const sanding = all[1];
        await u.order(sanding.id);
        await more("Move to Another Work Center");
        await page.click(`.o_pan_floor_sheet button:has-text("Assembly ${RUN}")`);
        await u.booked();
        const center = (await s.get("mrp.workorder", sanding.id, "workcenter_id"))[0];
        const title = await page.innerText("h1");
        return (
            (all.map((one) => one.name).join() === "Cutting,Sanding,Assembly" && sanding.duration_expected === 5 && center === f.paint && title === `Assembly ${RUN}`) ||
            `${JSON.stringify(all)} at ${center} ${title}`
        );
    });
    await check("F40", "logs a note, which the next work order shows; opens the order", async () => {
        const order = await f.order(f.shelf, 2);
        await u.order(order.workorders[0]);
        await more("Log Note");
        await page.fill(".o_pan_floor_sheet textarea", "Knot in the third plank");
        await u.confirm();
        await u.booked();
        const note = await page.innerText(".o_pan_floor_written");
        await more("Open Manufacturing Order");
        await page.waitForSelector(".o_form_view");
        const said = await page.innerText(".o_form_view");
        await page.waitForSelector("button[name=action_pan_shop_floor]");
        await shot(page, "order-form");
        await page.click("button[name=action_pan_shop_floor]:visible");
        await page.waitForSelector(".o_pan_floor_order");
        await shot(page, "order-page");
        const cards = await page.locator(".o_pan_floor_order .o_pan_floor_card").count();
        return (note.includes("Knot") && note.includes("Operator2") && said.includes(order.name) && cards === 1) || `${note} ${cards}`;
    });
    await check("F41", "an order without work orders: found in All Orders, registered and closed with a backorder", async () => {
        const box = await f.product("Box");
        await f.bom(box, [[f.wood, 2]], []);
        const order = await f.order(box, 5);
        const wood = await has(f.wood);
        await home();
        await u.press("all_orders");
        await page.waitForSelector("input[name=search]");
        await page.fill("input[name=search]", order.name);
        await page.waitForFunction((name) => {
            const cards = [...document.querySelectorAll(".o_pan_floor_card")];
            return cards.length === 1 && cards[0].innerText.includes(name);
        }, order.name);
        await shot(page, "all-orders");
        await card(order).click();
        await page.waitForSelector(".o_pan_floor_component");
        await shot(page, "whole-order");
        await u.press("done");
        await u.type("3", ".o_pan_floor_sheet");
        await u.confirm();
        await u.press("backorder");
        await u.booked();
        const state = await f.state("mrp.production", order.id);
        const made = [await has(box), wood - (await has(f.wood))];
        const left = await s.count("mrp.production", [["product_id", "=", box], ["state", "=", "confirmed"], ["product_qty", "=", 2]]);
        await page.click(".o_pan_floor button[aria-label=Back]");
        await page.waitForSelector("input[name=search]");
        return (state === "done" && made.join() === "3,6" && left === 1) || `${state} ${made} ${left}`;
    });
    await check("F42", "sees and filters whether the components are there", async () => {
        const gold = await f.product("Gold");
        const ring = await f.product("Ring");
        await f.bom(ring, [[gold, 1]], ["Cutting"]);
        const [short, there] = [await f.order(ring, 2), await f.order(f.shelf, 1)];
        await u.go(`odoo/shop-floor?screen=center-${f.saw}`);
        await card(short).waitFor();
        const said = await card(short).innerText();
        const good = await card(there).innerText();
        await shot(page, "available");
        await u.press("available");
        await card(short).waitFor({state: "detached"});
        const kept = await card(there).count();
        return (said.includes("Not Available") && /(^|\n) ?Available/.test(good) && kept === 1) || `${said} | ${good} | ${kept}`;
    });
    await check("F43", "chooses the work centers of this tablet; a reload keeps them", async () => {
        await home();
        await page.waitForSelector("button[name=choose_centers]");
        await u.press("choose_centers");
        await page.waitForSelector(".o_pan_floor_sheet button[aria-pressed]");
        for (const one of await page.locator(".o_pan_floor_sheet button[aria-pressed]").all()) {
            if (!(await one.innerText()).includes(`Saw ${RUN}`)) {
                await one.click();
            }
        }
        await shot(page, "choose-centers");
        await u.confirm();
        await page.reload();
        await page.waitForSelector("button[name=choose_centers]");
        const centers = (await page.locator(".o_pan_floor_card").allInnerTexts()).filter((text) => text.includes("in progress"));
        await shot(page, "chosen-centers");
        return (centers.length === 1 && centers[0].includes(`Saw ${RUN}`)) || JSON.stringify(centers);
    });
    await check("F44", "Done by mistake: undone, also without network; not after closing", async () => {
        const order = await f.order(f.shelf, 5);
        const wood = await has(f.wood);
        await u.order(order.workorders[0]);
        await u.press("done");
        await u.type("2", ".o_pan_floor_sheet");
        await u.confirm();
        await u.booked();
        await page.waitForSelector("button[name=undo_done]");
        await shot(page, "undo-done");
        await u.away();
        await u.press("undo_done");
        await page.waitForSelector(".o_pan_floor_waiting");
        const offline = await f.state("mrp.workorder", order.workorders[0]);
        await u.back();
        await u.booked();
        const undone = await f.state("mrp.workorder", order.workorders[0]);
        await finish(order.workorders[0]);
        await u.press("close");
        await u.booked();
        await page.waitForFunction(() => document.querySelector(".o_pan_floor_foot").innerText.includes("Production closed"));
        const can = await page.locator("button[name=undo_done]").count();
        const used = wood - (await has(f.wood));
        return (offline === "done" && undone === "ready" && !can && used === 10) || `${offline} ${undone} ${can} ${used}`;
    });
    await check("F45", "Install App: a page of Odoo that installs only Shop Floor, and the app opens there", async () => {
        await home();
        const [tab] = await Promise.all([u.context.waitForEvent("page"), u.press("install")]);
        await tab.waitForSelector(".o_install_scoped_app, .container, body:has-text('Shop Floor')");
        await tab.waitForTimeout(800);
        const link = await tab.locator("link[rel=manifest]").getAttribute("href");
        const answer = await tab.evaluate(async (url) => {
            const manifest = await (await fetch(url)).json();
            const icons = await Promise.all(manifest.icons.map(async (one) => (await fetch(one.src)).status));
            return {...manifest, icons, sources: manifest.icons.map((one) => one.src)};
        }, link);
        await shot(tab, "install");
        await tab.goto(new URL(answer.start_url, BASE).href);
        await tab.waitForSelector(".o_pan_floor_card");
        const again = await tab.locator("button[name=install]").count();
        await tab.close();
        return (answer.start_url.includes("shop-floor") && answer.icons.every((one) => one === 200) && answer.sources[0].includes("pan_shop_floor") && !again) || JSON.stringify(answer) + again;
    });
    await check("F46", "a by-product that was not planned", async () => {
        const chips = await f.product("Chips");
        const order = await f.order(f.shelf, 2);
        await u.order(order.workorders[0]);
        await more("Add By-Product");
        await find(`Chips ${RUN}`);
        await u.type("4", ".o_pan_floor_sheet");
        await u.confirm();
        await u.booked();
        await page.click(".o_pan_floor_byproduct");
        await u.type("6", ".o_pan_floor_sheet");
        await u.confirm();
        await u.booked();
        await shot(page, "byproduct");
        const before = await has(chips);
        await u.press("done");
        await u.confirm();
        await u.booked();
        await u.press("close");
        await u.booked();
        return (before === 0 && (await has(chips)) === 6) || `${before} ${await has(chips)}`;
    });
    await check("F18", "no error in the browser besides the network (orders)", () => {
        return u.errors.filter((text) => !/Failed to load resource|ERR_|\/pan.shop.floor\//.test(text)).join(" | ") || true;
    });
    await u.close();
};
