// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// Who is assigned to work, and what people cost (with pan_shop_floor_cost).
const {RUN, check, open} = require("./lib.cjs");
const {floor} = require("./floor.cjs");
const ASSIGNED = "[name=pan_assigned_employee_ids]";

module.exports = async ({f, shot}) => {
    const s = f.admin;
    const planner = await f.person("foreman", "mrp.group_mrp_manager");
    const people = {};
    for (const [name, user] of [["Olga", f.operator], ["Omar", f.operator2]]) {
        people[name] = await s.create("hr.employee", {name: `${name} ${RUN}`, user_id: user.id, hourly_cost: 30});
    }
    const desk = await open(planner.login);
    const {page} = desk;
    const choose = async (cell, name) => {
        await cell.click();
        const input = cell.locator("input").last();
        await input.fill(`${name} ${RUN}`);
        await page.locator(".o-autocomplete--dropdown-item", {hasText: `${name} ${RUN}`}).first().click();
        await desk.settle(200);
    };
    const save = async () => {
        await page.click(".o_form_button_save");
        await desk.settle(500);
    };
    const assigned = (id) => s.get("mrp.workorder", id, "pan_assigned_employee_ids");
    const mine = await f.order(f.table, 3);
    // A product of its own: the list has shelves of the other checks.
    const stool = await f.product("Stool");
    await f.bom(stool, [[f.wood, 1]], ["Cutting"]);
    const other = await f.order(stool, 2);

    await check("F27", "a planner assigns from the work order, its list and the order", async () => {
        await desk.go(`odoo/action-mrp.mrp_workorder_todo/${mine.workorders[0]}`);
        await choose(page.locator(`.o_field_widget${ASSIGNED}`), "Olga");
        await save();
        await shot(page, "assign-workorder");
        await desk.go(`odoo/action-mrp.mrp_production_action/${mine.id}`);
        await page.click(".o_notebook .nav-link:has-text('Work Orders')");
        // Odoo opens a work order of the order in a dialog.
        await page.locator(`.o_data_row td${ASSIGNED}`).nth(1).click();
        await choose(page.locator(`.modal .o_field_widget${ASSIGNED}`), "Olga");
        await page.click(".modal .o_form_button_save");
        await desk.settle(500);
        if (await page.locator(".o_form_button_save:visible").count()) {
            await save();
        }
        await shot(page, "assign-order");
        await desk.go("odoo/action-mrp.mrp_workorder_todo");
        const row = page.locator(".o_data_row", {hasText: `Stool ${RUN}`}).first();
        // Odoo edits the lines that are ticked, one or many at once. A line that is edited has no text any more.
        await row.locator(".o_list_record_selector input").click();
        await row.locator(`td${ASSIGNED}`).click();
        await choose(page.locator(`.o_selected_row td${ASSIGNED}`), "Omar");
        await page.click(".o_list_footer");
        await desk.settle(500);
        await shot(page, "assign-list");
        const got = [await assigned(mine.workorders[0]), await assigned(mine.workorders[1]), await assigned(other.workorders[0])];
        const want = [[people.Olga], [people.Olga], [people.Omar]];
        return JSON.stringify(got) === JSON.stringify(want) || JSON.stringify(got);
    });
    await check("F27", "My Work is on top on the tablet, over all work centers", async () => {
        const u = await floor(f.operator.login);
        await u.go("odoo/shop-floor?screen=home");
        await u.page.waitForSelector(".o_pan_floor_mine");
        await shot(u.page, "my-work");
        const text = await u.page.innerText(".o_pan_floor_mine");
        const both = text.split(mine.name).length === 3 && !text.includes(other.name);
        await u.page.locator(".o_pan_floor_mine button, .o_pan_floor_mine a, .o_pan_floor_mine .o_pan_floor_card").first().click();
        await u.page.waitForSelector(".o_pan_floor_foot");
        await u.close();
        return both || text;
    });
    await check("F27", "somebody who cannot work there is refused by name", async () => {
        const center = await s.create("mrp.workcenter", {name: `Laser ${RUN}`, pan_employee_ids: [[4, people.Olga]]});
        const order = await f.order(f.shelf, 1);
        await s.call("mrp.workorder", "write", [order.workorders, {workcenter_id: center}]);
        await desk.go(`odoo/action-mrp.mrp_workorder_todo/${order.workorders[0]}`);
        await choose(page.locator(`.o_field_widget${ASSIGNED}`), "Omar");
        await page.click(".o_form_button_save");
        await page.waitForSelector(".modal-dialog");
        const said = await page.innerText(".modal-body");
        await shot(page, "assign-refused");
        await page.click(".modal-footer button");
        await page.click(".o_form_button_cancel");
        const u = await floor(f.operator2.login);
        await u.order(order.workorders[0]);
        await shot(u.page, "not-allowed");
        const screen = await u.page.innerText(".o_pan_floor");
        await u.close();
        const names = [`Omar ${RUN}`, `Laser ${RUN}`];
        const missing = names.filter((name) => !said.includes(name) || !screen.includes(name));
        return !missing.length || `${said} / ${screen}`;
    });
    const installed = await s.count("ir.module.module", [["name", "=", "pan_shop_floor_cost"], ["state", "=", "installed"]]);
    if (installed) {
        await check("F22", "what people cost: chosen on the work center, in the overview of the order, for HR only", async () => {
            await s.call("mrp.workcenter", "write", [[f.saw], {costs_hour: 60}]);
            await desk.go(`odoo/action-mrp.mrp_workcenter_action/${f.saw}`);
            await page.click("[name=pan_employee_cost] input");
            await save();
            await shot(page, "employee-cost");
            // Not the shelf: the engineers gave its work a step of its own by now.
            const rack = await f.product("Rack");
            await f.bom(rack, [[f.wood, 2]], ["Cutting"]);
            const order = await f.order(rack, 1);
            const time = {workorder_id: order.workorders[0], workcenter_id: f.saw, pan_employee_id: people.Olga};
            const loss = await s.call("mrp.workcenter.productivity.loss", "search", [[["loss_type", "=", "productive"]]], {limit: 1});
            await s.create("mrp.workcenter.productivity", {...time, loss_id: loss[0], date_start: "2026-01-05 08:00:00", date_end: "2026-01-05 10:00:00"});
            const u = await floor(f.operator.login);
            await u.order(order.workorders[0]);
            await u.press("done");
            await u.confirm();
            await u.booked();
            await u.press("close");
            await u.booked();
            await u.settle();
            const tablet = await u.page.content();
            await u.close();
            const seen = [];
            for (const login of ["admin", planner.login]) {
                const w = await open(login);
                await w.go(`odoo/action-mrp.mrp_production_action/${order.id}`);
                await w.page.click("button:has-text('Overview')");
                await w.page.waitForSelector(".o_mrp_report_mo_overview, .o_mo_overview, table");
                await w.settle(800);
                await w.page.waitForSelector(".o_action_manager .fa-caret-right, .o_action_manager .fa-caret-down");
                for (const fold of await w.page.locator(".fa-caret-right:visible").all()) {
                    await fold.click().catch(() => {});
                }
                await w.settle(300);
                await shot(w.page, `overview-${login === "admin" ? "hr" : "planner"}`);
                seen.push((await w.page.innerText(".o_action_manager")).includes("Employee Cost"));
                await w.close();
            }
            const leaks = /hourly_cost/.test(tablet);
            const state = await f.state("mrp.production", order.id);
            return (state === "done" && seen[0] && !seen[1] && !leaks) || `${state}, HR ${seen[0]}, planner ${seen[1]}, tablet ${leaks}`;
        });
    }
    await check("F27", "no error in the browser", () => desk.errors.filter((text) => !/Failed to load resource/.test(text)).join(" | ") || true);
    await desk.close();
};
