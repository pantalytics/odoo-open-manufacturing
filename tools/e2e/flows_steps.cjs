// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// What a check can have and do, in the office and on the tablet: a worksheet, a label, a part that failed.
const {check, open, RUN} = require("./lib.cjs");
const {floor, pdf} = require("./floor.cjs");

module.exports = async ({f, shot}) => {
    const s = f.admin;
    const worksheet_document = pdf("Page one", "Page two", "Page three");
    const u = await floor(f.operator.login);
    const {page} = u;
    // Whether something was drawn on the page: not only white.
    const drawn = () =>
        page.waitForFunction(() => {
            const canvas = document.querySelector(".o_pan_floor_worksheet canvas");
            const {data} = canvas?.width ? canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height) : {data: []};
            return data.some((value, at) => at % 4 === 0 && value < 100 && data[at + 3] > 0);
        });

    await check("F48", "a step with a worksheet: at its page, further and back", async () => {
        const bench = await f.product("Bench");
        const {operations} = await f.bom(bench, [[f.wood, 1]], ["Cutting"]);
        await f.point("Instructions", {operation_id: operations[0], test_type: "instructions", sequence: 1, worksheet_document, worksheet_document_page: 2});
        await f.point("Second", {operation_id: operations[0], test_type: "instructions", sequence: 2, worksheet_document: pdf("Other")});
        f.bench = await f.order(bench, 2);
        await u.order(f.bench.workorders[0]);
        await drawn();
        await shot(page, "worksheet");
        const text = () => page.innerText(".o_pan_floor_worksheet");
        const first = await text();
        await u.press("next_page");
        await drawn();
        const wide = () => page.evaluate(() => document.querySelector(".o_pan_floor_worksheet canvas").width);
        const before = await wide();
        await page.click(".o_pan_floor_paper");
        await page.waitForTimeout(300);
        const large = (await wide()) / before;
        await shot(page, "worksheet-large");
        await page.click(".o_pan_floor_paper");
        return (large > 2 && first.includes("2 / 3") && (await text()).includes("3 / 3")) || first;
    });
    await check("N19", "no network: the worksheets of the open order are there, another one says so and comes back", async () => {
        await u.away();
        await u.step("confirm");
        await drawn();
        const second = await page.innerText(".o_pan_floor_step");
        await u.back();
        await u.booked();
        const other = await f.order(await s.get("mrp.production", f.bench.id, "product_id").then((one) => one[0]), 1);
        let blocked = true;
        await page.route("**/worksheet_document*", (route) => (blocked ? route.abort("internetdisconnected") : route.continue()));
        await u.order(other.workorders[0]);
        await page.waitForSelector('.o_pan_floor_worksheet:has-text("No network")');
        await shot(page, "worksheet-no-network");
        blocked = false;
        await u.press("retry");
        await drawn();
        await page.unroute("**/worksheet_document*");
        return second.includes("Second") || second;
    });

    await check("F49", "a step that prints the label: passed when the file is there, not without network", async () => {
        const crate = await f.product("Crate", {barcode: `ST${RUN}`});
        const {operations} = await f.bom(crate, [[f.wood, 1]], ["Cutting"]);
        await f.point("Label", {operation_id: operations[0], test_type: "print_label", test_report_type: "zpl"});
        const order = await f.order(crate, 2);
        await u.order(order.workorders[0]);
        const state = async () => (await s.call("pan.quality.check", "search_read", [[["production_id", "=", order.id]], ["state"]]))[0].state;
        await u.away();
        await u.step("print");
        await page.waitForSelector('.o_pan_floor_step:has-text("No network")');
        await shot(page, "label");
        await u.back();
        let download = page.waitForEvent("download");
        await u.step("print");
        await download;
        await u.booked();
        await page.waitForSelector(".o_pan_floor_steps .text-success");
        await page.click('.o_pan_floor_steps button:has-text("Label")');
        const after = await state();
        download = page.waitForEvent("download");
        await u.step("print");
        const text = require("fs").readFileSync(await (await download).path(), "utf8");
        await shot(page, "label-printed");
        return (after === "pass" && text.split("^XA").length === 3 && text.includes(`ST${RUN}`)) || `${after} ${text}`;
    });

    // What is on hand, in the quants themselves: {location: quantity}
    const onHand = async (product) => {
        const quants = await s.call("stock.quant", "search_read", [[["product_id", "=", product], ["location_id.usage", "=", "internal"]], ["location_id", "quantity"]]);
        const count = {};
        for (const {location_id, quantity} of quants) {
            const name = location_id[1].split("/").pop();
            count[name] = (count[name] || 0) + quantity;
        }
        return JSON.stringify(Object.fromEntries(Object.entries(count).filter(([, quantity]) => quantity).sort()));
    };
    const [rejected] = await s.call("stock.location", "create", [[{name: `Rejected ${RUN}`, usage: "internal"}]]);
    const failure_location_ids = [[4, rejected]];

    await check("F50", "two of five fail: two go to the failure location, also sent without network", async () => {
        const shelf = await f.product("Shelf");
        const {operations} = await f.bom(shelf, [[f.wood, 1]], ["Cutting"]);
        await f.point("Straight", {operation_id: operations[0], failure_location_ids});
        const order = await f.order(shelf, 5);
        await u.order(order.workorders[0]);
        await u.step("fail");
        await u.booked();
        await u.away();
        await u.step("location");
        await page.click('.o_pan_floor_sheet [data-key="6"]');
        await page.waitForSelector(".o_pan_floor_sheet button[name=confirm]:disabled");
        await page.click('.o_pan_floor_sheet [data-key="Backspace"]');
        await page.click('.o_pan_floor_sheet [data-key="2"]');
        await shot(page, "failed-part");
        await page.click(".o_pan_floor_sheet button[name=confirm]");
        await u.back();
        await u.booked();
        await page.waitForSelector('.o_pan_floor_steps button:has-text("Straight")');
        await s.call("mrp.production", "button_mark_done", [[order.id]]);
        const count = await onHand(shelf);
        return count === JSON.stringify({[`Rejected ${RUN}`]: 2, Stock: 3}) || count;
    });

    const question_ids = [
        [0, 0, {name: "Clean", sequence: 1}],
        [0, 0, {name: "Depth", sequence: 2, answer_type: "measure", minimum: 1, maximum: 2.5, unit: "mm"}],
        [0, 0, {name: "Remark", sequence: 3, answer_type: "text", required: false}],
    ];
    const template_id = await f.template(`Inspection ${RUN}`, question_ids);
    const answers = async (domain) => {
        const [one] = await s.call("pan.quality.check", "search_read", [domain, ["state", "answers"]], {order: "id desc", limit: 1});
        return `${one.state} ${(one.answers || []).map(({value}) => value).join(",")}`;
    };

    await check("F51", "a worksheet with questions at a step, sent without network", async () => {
        const rack = await f.product("Rack");
        const {operations} = await f.bom(rack, [[f.wood, 1]], ["Cutting"]);
        await f.point("Final look", {operation_id: operations[0], test_type: "worksheet", template_id});
        const order = await f.order(rack, 2);
        await u.order(order.workorders[0]);
        await page.click("button[name=question_pass]");
        const early = await page.isDisabled(".o_pan_floor_step button[name=confirm]");
        await page.click("button[name=question_measure]");
        await page.click('.o_pan_floor_question [data-key="2"]');
        await shot(page, "questions");
        await page.fill(".o_pan_floor_question textarea", "Fine");
        await u.away();
        await u.step("confirm");
        await u.back();
        await u.booked();
        const given = await answers([["production_id", "=", order.id]]);
        await page.click('.o_pan_floor_steps button:has-text("Final look")');
        await page.waitForSelector(".o_pan_floor_step >> text=2 mm");
        await shot(page, "questions-done");
        return (early && given === "pass pass,2,Fine") || `${early} ${given}`;
    });

    const w = await open(f.worker.login);
    await check("Q23", "the worksheet of a check on a receipt", async () => {
        const resin = await f.product("Resin");
        await f.point("Colour", {picking_type_ids: [[4, f.receipts]], product_ids: [[4, resin]], worksheet_document, worksheet_document_page: 3});
        const receipt = await f.receipt(resin, 10);
        await w.go(`odoo/action-stock.action_picking_tree_all/${receipt}`);
        await w.page.click("button[name=button_validate]");
        const shown = async () => {
            const frame = w.page.frameLocator("iframe.o_pan_worksheet");
            await frame.locator('.page[data-page-number="3"] .textLayer >> text=Page three').waitFor();
        };
        await shown();
        await shot(w.page, "worksheet-receipt");
        await w.page.click(".modal footer:not(.d-none) button[name=action_pass]:visible");
        const [one] = await s.call("pan.quality.check", "search", [[["picking_id", "=", receipt]]]);
        await w.go(`odoo/action-pan_quality.action_check/${one}`);
        await shown();
        await shot(w.page, "worksheet-check");
    });
    await check("Q24", "Validate asks for the label of what comes in, as PDF, and goes on after it", async () => {
        const tile = await f.product("Tile");
        await f.point("Tile label", {picking_type_ids: [[4, f.receipts]], product_ids: [[4, tile]], test_type: "print_label", sequence: 1});
        await f.point("Tile colour", {picking_type_ids: [[4, f.receipts]], product_ids: [[4, tile]], sequence: 2});
        const receipt = await f.receipt(tile, 2);
        await w.go(`odoo/action-stock.action_picking_tree_all/${receipt}`);
        await w.page.click("button[name=button_validate]");
        await w.page.waitForSelector(".modal >> text=Tile label");
        await shot(w.page, "label-receipt");
        const download = w.page.waitForEvent("download");
        await w.page.click(".modal footer:not(.d-none) button[name=action_print]:visible");
        const file = require("fs").readFileSync(await (await download).path());
        await w.page.waitForSelector(".modal >> text=Tile colour");
        return file.subarray(0, 4).toString() === "%PDF";
    });
    await check("Q25", "two of ten fail on a receipt: eight come in, two go to the failure location, in one validation", async () => {
        const pipe = await f.product("Pipe");
        await f.point("Pipe check", {picking_type_ids: [[4, f.receipts]], product_ids: [[4, pipe]], failure_location_ids});
        const receipt = await f.receipt(pipe, 10);
        await w.go(`odoo/action-stock.action_picking_tree_all/${receipt}`);
        await w.page.click("button[name=button_validate]");
        await w.page.click(".modal footer:not(.d-none) button[name=action_fail]:visible");
        await w.page.click(".modal [name=failure_location_id] input");
        await w.page.click(`.o-autocomplete--dropdown-item:has-text("Rejected ${RUN}")`);
        await w.page.fill(".modal [name=failed_qty] input", "2");
        await shot(w.page, "failed-receipt");
        await w.page.click(".modal footer:not(.d-none) button[name=action_next]:visible");
        await w.page.waitForSelector(".modal", {state: "detached"});
        await w.page.click("button[name=button_validate]");
        await w.page.waitForSelector(".o_arrow_button_current:has-text('Done')");
        await shot(w.page, "failed-receipt-done");
        const count = await onHand(pipe);
        return count === JSON.stringify({[`Rejected ${RUN}`]: 2, Stock: 8}) || count;
    });
    await check("Q33", "a worksheet on a receipt, one answer outside the limits, and again", async () => {
        const lamp = await f.product("Lamp");
        const point = await f.point("Arrival", {picking_type_ids: [[4, f.receipts]], product_ids: [[4, lamp]], test_type: "worksheet", template_id});
        const receipt = await f.receipt(lamp, 3);
        await w.go(`odoo/action-stock.action_picking_tree_all/${receipt}`);
        await w.page.click("button[name=button_validate]");
        const fill = async (depth) => {
            const row = (name) => w.page.locator(`.modal [name=question_ids] .o_data_row:has-text("${name}")`);
            await row("Clean").locator("td[name=result]").click();
            await row("Clean").locator("td[name=result] :is(select, input)").first().waitFor();
            const select = row("Clean").locator("td[name=result] select");
            if (await select.count()) {
                await select.selectOption({label: "Pass"});
            } else {
                await row("Clean").locator("td[name=result] input").click();
                await w.page.click('.o_select_menu_item:has-text("Pass")');
            }
            await row("Depth").locator("td[name=answer]").click();
            await row("Depth").locator("td[name=answer] input").fill(depth);
            await shot(w.page, "questions-receipt");
            await w.page.click(".modal footer:not(.d-none) button[name=action_pass]:visible");
        };
        await fill("3");
        await w.page.click(".modal footer:not(.d-none) button[name=action_confirm_measure]:visible");
        await w.page.waitForSelector(".modal .alert-danger:visible");
        await shot(w.page, "questions-receipt-failed");
        const first = await answers([["picking_id", "=", receipt]]);
        await w.page.click(".modal footer:not(.d-none) button[name=action_check_again]:visible");
        await w.page.waitForSelector(".modal .alert-danger", {state: "hidden"});
        await fill("1.5");
        await w.page.waitForSelector(".modal", {state: "detached"});
        const second = await answers([["picking_id", "=", receipt]]);
        const admin = await open("admin");
        await admin.go(`odoo/action-pan_quality.action_point/${point}`);
        await admin.page.waitForSelector(".o_form_view [name=question_ids] .o_data_row");
        await shot(admin.page, "questions-point");
        await admin.go(`odoo/action-pan_quality.action_template/${template_id}`);
        await admin.page.waitForSelector(".o_form_view [name=question_ids] .o_data_row");
        await admin.settle();
        await shot(admin.page, "questions-template");
        await admin.close();
        return (first === "fail pass,3," && second === "pass pass,1.5,") || `${first} / ${second}`;
    });
    await check("Q00", "no error in the browser", () => {
        const errors = [...u.errors, ...w.errors].filter((line) => !line.includes("ERR_INTERNET_DISCONNECTED"));
        return errors.join(" | ") || true;
    });
    await u.close();
    await w.close();
};
