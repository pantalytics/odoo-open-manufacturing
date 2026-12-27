// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// Manufacturing > Reporting: what orders cost (pan_mrp_analysis), and that Community's own reports are there.
const {RUN, open} = require("./lib.cjs");

module.exports = async ({f, shot, check}) => {
    const s = f.admin;
    const manager = await f.person("planner", "mrp.group_mrp_manager");
    const plank = await f.product("Plank", {standard_price: 3});
    await f.quant(plank, 1000);
    const bench = await f.product("Bench");
    await f.bom(bench, [[plank, 2]], ["Sawing"]);
    const close = async (order) => {
        await s.call("mrp.production", "write", [[order.id], {qty_producing: await s.get("mrp.production", order.id, "product_qty")}]);
        await s.call("mrp.production", "button_mark_done", [[order.id]], {context: {skip_backorder: true}});
    };
    for (const quantity of [1, 9]) {
        await close(await f.order(bench, quantity));
    }
    // Allocation is a setting. A page that is open keeps the screens it knows.
    const settings = await s.create("res.config.settings", {group_mrp_reception_report: true});
    await s.call("res.config.settings", "execute", [[settings]]);
    const desk = await open(manager.login);
    const {page} = desk;
    const report = async (name) => {
        await desk.go("odoo/action-mrp.mrp_production_action");
        await page.locator(".o_menu_sections button", {hasText: "Reporting"}).click();
        await page.locator(".o-dropdown-item", {hasText: name}).first().click();
        await desk.settle(700);
    };

    await check("A01", "the cost of one, per product and month, and the orders behind it", async () => {
        await report("Production Analysis");
        await page.locator(".o_searchview_input").fill(`Bench ${RUN}`);
        await page.keyboard.press("Enter");
        await desk.settle();
        const pivot = await page.locator(".o_pivot table").innerText();
        await shot(page, "analysis-pivot");
        await page.click(".o_switch_view.o_graph");
        await desk.settle(700);
        const drawn = await page.locator(".o_graph_renderer canvas").count();
        await shot(page, "analysis-graph");
        await page.click(".o_switch_view.o_list");
        await desk.settle();
        const rows = page.locator(".o_data_row");
        const count = await rows.count();
        const text = await page.locator(".o_list_table").innerText();
        await shot(page, "analysis-list");
        await rows.first().locator("td").nth(2).click();
        await desk.settle(500);
        const opened = await page.locator(".o_form_view [name=product_id]").first().innerText();
        return (pivot.includes("10.00") && drawn === 1 && count === 2 && /60\.00/.test(text) && opened.includes("Bench")) || {pivot, drawn, count, text, opened};
    });

    await check("A02", "Work Orders and Overall Equipment Effectiveness of Community, from the menu", async () => {
        await report("Work Orders");
        const work = await page.locator(".o_graph_renderer canvas").count();
        await shot(page, "community-work-orders");
        await report("Overall Equipment Effectiveness");
        const oee = await page.locator(".o_graph_renderer canvas").count();
        await shot(page, "community-oee");
        await desk.go(`odoo/action-mrp.mrp_workcenter_action/${f.saw}`);
        const buttons = await page.locator(".o-form-buttonbox").innerText();
        await shot(page, "community-work-center");
        const words = ["OEE", "Lost", "Load", "Performance"].filter((word) => !buttons.includes(word));
        return (work === 1 && oee === 1 && !words.length) || {work, oee, buttons};
    });

    await check("A03", "Allocation and late orders of Community", async () => {
        const customers = await s.ref("stock.stock_location_customers");
        const places = {location_id: f.stock, location_dest_id: customers};
        const [house] = await s.call("stock.warehouse", "search_read", [[["lot_stock_id", "=", f.stock]], ["out_type_id"]]);
        const delivery = await s.create("stock.picking", {
            picking_type_id: house.out_type_id[0], ...places,
            move_ids: [[0, 0, {product_id: bench, product_uom_qty: 40, ...places}]],
        });
        await s.call("stock.picking", "action_confirm", [[delivery]]);
        const order = await f.order(bench, 40);
        await desk.go(`odoo/action-mrp.mrp_production_action/${order.id}`);
        await page.locator("button[name=action_view_reception_report]:visible").first().click();
        await desk.settle(700);
        const allocation = await page.locator(".o_action_manager").innerText();
        await shot(page, "community-allocation");
        const late = await f.order(bench, 2);
        await s.call("mrp.production", "write", [[late.id], {date_start: "2026-01-05 08:00:00"}]);
        await desk.go("odoo/action-mrp.mrp_production_action");
        await page.click(".o_searchview_dropdown_toggler");
        const filters = await page.locator(".o_filter_menu").innerText();
        await page.locator(".o_filter_menu .o_menu_item", {hasText: "Late"}).first().click();
        await desk.settle();
        await page.keyboard.press("Escape");
        const list = await page.locator(".o_list_table").innerText();
        await shot(page, "community-late");
        return (allocation.includes("Assign") && filters.includes("Delayed Productions") && list.includes(late.name)) || {allocation: allocation.slice(0, 200), filters};
    });
    await desk.close();
};
