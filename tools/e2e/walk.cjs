// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// Three jobs by somebody who never saw it: only taps on what is on the screen, by the words on it. No address, no RPC to get
// further; RPC only looks afterwards. For an empty database, without demo data, with pan_shop_floor_quality and admin/admin:
//   BASE=http://127.0.0.1:8069 DB=empty node tools/e2e/walk.cjs
// SHOTS=folder: a picture of every step.
const {check, done, open, quit, Session} = require("./lib.cjs");

(async () => {
    const s = await new Session().login("admin");
    const u = await open("admin");
    const {page} = u;
    let step = 0;
    const seen = async () => {
        await u.settle(400);
        if (process.env.SHOTS) {
            await page.screenshot({path: `${process.env.SHOTS}/walk-${String(++step).padStart(2, "0")}.png`});
        }
    };
    // A button, a link, a tab or a card with these words, that can be seen.
    const tap = async (words, {inside = "body", exact = true} = {}) => {
        const at = page.locator(inside).last();
        const pattern = exact ? new RegExp(`^\\s*${words}\\s*$`) : new RegExp(words);
        const found = at.locator("button, a, .o_pan_floor_card, .dropdown-item, .o_data_cell, .o_app").filter({hasText: pattern, visible: true}).first();
        await found.click();
        await seen();
    };
    const app = async (name) => {
        await page.locator(".o_navbar_apps_menu button").click();
        await tap(name, {inside: ".o-dropdown--menu"});
    };
    // A product, typed in a cell or field and made on the spot, as Odoo offers.
    const make = async (input, name) => {
        await input.click();
        await page.keyboard.type(name, {delay: 30});
        await page.locator(`.o-autocomplete--dropdown-item:has-text('Create "${name}"')`).first().click();
        await u.settle(400);
    };
    const menu = async (first, second) => {
        await page.locator(".o_menu_sections").getByText(first, {exact: true}).click();
        if (second) {
            await page.locator(".o-dropdown--menu").getByText(second, {exact: true}).click();
        }
        await seen();
    };
    const key = async (keys) => {
        for (const one of keys) {
            await page.locator(`.o_pan_floor_sheet .o_pan_floor_keys button:has-text("${one}")`).first().click();
        }
        await seen();
    };

    await check("W1", "owner: from an empty database to a tablet that works", async () => {
        await seen();
        await app("Shop Floor");
        await tap("New Work Center");
        await page.locator(".o_form_view .o_field_widget[name=name] input").first().fill("Saw");
        await page.locator(".o_form_button_save:visible").click();
        await seen();
        await app("Manufacturing");
        await menu("Products", "Bills of Materials");
        await tap("New", {inside: ".o_control_panel"});
        await make(page.locator(".o_field_widget[name=product_tmpl_id] input").first(), "Table");
        await tap("Operations", {inside: ".o_notebook_headers"});
        await tap("Add Operation", {inside: ".o_notebook"});
        await page.locator(".o_field_widget[name=name] input, .o_field_widget[name=name] textarea").first().fill("Sawing");
        const center = page.locator(".o_field_widget[name=workcenter_id] input").first();
        if (!(await center.inputValue())) {
            await center.click();
            await page.locator(".o-autocomplete--dropdown-item:has-text('Saw')").first().click();
        }
        await page.locator(".o_form_button_save:visible").click();
        await seen();
        await menu("Operations", "Manufacturing Orders");
        await tap("New", {inside: ".o_control_panel"});
        await page.locator(".o_field_widget[name=product_id] input").first().click();
        await page.locator(".o-autocomplete--dropdown-item:has-text('Table')").first().click();
        await page.locator(".o_field_widget[name=product_qty] input").first().fill("10");
        await seen();
        await tap("Confirm", {inside: ".o_form_view"});
        await app("Shop Floor");
        await tap("Saw", {exact: false, inside: ".o_pan_floor"});
        await tap("Table", {exact: false, inside: ".o_pan_floor"});
        await tap("Start", {inside: ".o_pan_floor"});
        const orders = await s.call("mrp.workorder", "search_read", [[], ["state"]]);
        return (orders.length === 1 && orders[0].state === "progress") || JSON.stringify(orders);
    });
    await check("W2", "operator: 2 of 10 failed", async () => {
        await tap("Done", {inside: ".o_pan_floor_foot"});
        await tap("Failed", {inside: ".o_pan_floor_sheet", exact: false});
        await key("2");
        await tap("Done", {inside: ".o_pan_floor_sheet"});
        await tap("Close Production", {inside: ".o_pan_floor"});
        await tap("No Backorder", {inside: ".o_pan_floor"});
        const [order] = await s.call("mrp.production", "search_read", [[], ["state", "qty_produced", "workorder_ids"]]);
        const failed = await s.get("mrp.workorder", order.workorder_ids[0], "pan_qty_failed");
        return (order.state === "done" && order.qty_produced === 8 && failed === 2) || JSON.stringify([order, failed]);
    });
    await check("W3", "receiver: one of two products of a receipt failed", async () => {
        // Close the shop floor first, as somebody would.
        await page.locator(".o_pan_floor_top button[aria-label=Back]").click();
        await page.waitForTimeout(500);
        while (await page.locator(".o_pan_floor_top button[aria-label=Back]:visible").count()) {
            await page.locator(".o_pan_floor_top button[aria-label=Back]").click();
            await page.waitForTimeout(500);
        }
        if (!(await page.locator(".o_navbar_apps_menu button:visible").count())) {
            await page.locator(".o_pan_floor_top button[aria-label=Close]").click();
        }
        await seen();
        await app("Quality");
        await menu("Quality Control", "Control Points");
        await tap("New", {inside: ".o_control_panel"});
        await page.locator(".o_field_widget[name=title] input").first().fill("Damage");
        await make(page.locator(".o_field_widget[name=product_ids] input").first(), "Paint");
        const types = page.locator(".o_field_widget[name=picking_type_ids] input").first();
        if (await types.isVisible()) {
            await types.click();
            await page.locator(".o-autocomplete--dropdown-item:has-text('Receipts')").first().click();
        }
        const kind = page.locator(".o_field_widget[name=test_type]").first();
        await kind.click();
        await page.locator("[role=option]:has-text('Pass or Fail'), .o-dropdown-item:has-text('Pass or Fail'), .o_select_menu_item:has-text('Pass or Fail')").first().click({timeout: 3000}).catch(() => {});
        await page.keyboard.press("Escape");
        await page.locator(".o_form_button_save:visible").click();
        await seen();
        await app("Inventory");
        await menu("Operations", "Receipts");
        await tap("New", {inside: ".o_control_panel"});
        for (const [name, amount] of [["Paint", "10"], ["Screws", "4"]]) {
            await tap("Add a (Product|line)", {inside: ".o_notebook"});
            const input = page.locator(".o_notebook .o_selected_row .o_field_widget[name=product_id] input");
            if (name === "Paint") {
                await input.click();
                await page.keyboard.type(name, {delay: 30});
                await page.locator(`.o-autocomplete--dropdown-item:has-text("${name}")`).first().click();
            } else {
                await make(input, name);
            }
            await page.locator(".o_notebook .o_selected_row .o_field_widget[name=product_uom_qty] input").fill(amount);
        }
        await tap("Mark as Todo", {inside: ".o_form_view"});
        await tap("Validate", {inside: ".o_form_view"});
        await tap("Fail", {inside: ".modal"});
        await tap("Create Alert", {inside: ".modal"});
        await page.locator(".o_form_button_save:visible").click();
        await seen();
        await page.locator(".o_breadcrumb a, .breadcrumb a, .o_breadcrumb button").filter({hasText: "WH/IN"}).first().click();
        await seen();
        await tap("Validate", {inside: ".o_form_view"});
        await tap("Process the Rest", {inside: ".modal"});
        await seen();
        const [receipt] = await s.call("stock.picking", "search_read", [[["backorder_id", "=", false]], ["state"]]);
        const moves = await s.call("stock.move", "search_read", [[["picking_id", "=", receipt.id]], ["product_id", "quantity"]]);
        const alerts = await s.count("pan.quality.alert", []);
        const names = moves.map((move) => `${move.quantity} ${move.product_id[1]}`).join();
        return (receipt.state === "done" && names === "4 Screws" && alerts === 1) || `${receipt.state}, ${names}, ${alerts} alerts`;
    });
    await check("W0", "no error in the browser", () => u.errors.join(" | ") || true);
    await quit();
    done();
})().catch(async (error) => {
    console.error(error);
    await quit();
    process.exit(1);
});
