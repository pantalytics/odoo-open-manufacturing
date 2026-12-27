// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// Maintenance of work centers (pan_mrp_maintenance), and Request Maintenance on the shop floor.
const {RUN, SIZES, open} = require("./lib.cjs");
const {floor} = require("./floor.cjs");

module.exports = async ({f, shot, check}) => {
    const s = f.admin;
    const desk = await open("admin");
    const {page} = desk;
    const field = (name) => page.locator(`.o_field_widget[name=${name}]`).first();
    const pick = async (name, text) => {
        if (page.viewportSize().width < 768) {
            await field(name).locator("input").click();
            await desk.dialog().locator(".o_kanban_record", {hasText: text}).first().click();
            return desk.settle();
        }
        await field(name).locator("input").fill(text);
        await page.locator(".o-autocomplete--dropdown-item", {hasText: text}).first().click();
    };
    const save = async () => {
        await page.click(".o_form_button_save");
        await desk.settle();
    };
    const stage = async (name) => {
        const button = page.locator(".o_statusbar_status button", {hasText: name});
        if (!(await button.first().isVisible())) {
            await page.locator(".o_statusbar_status .dropdown-toggle").locator("visible=true").first().click();
        }
        await page.locator(".o_statusbar_status button, .o-dropdown-item", {hasText: name}).locator("visible=true").first().click();
        await desk.settle(500);
    };
    const blade = await s.create("maintenance.equipment", {name: `Blade ${RUN}`, effective_date: "2026-01-01"});

    await s.create("maintenance.equipment", {name: `Motor ${RUN}`});

    await check("T01", "equipment on a work center, and its failures", async () => {
        await desk.go(`odoo/action-maintenance.hr_equipment_action/${blade}`);
        await pick("pan_workcenter_id", `Saw ${RUN}`);
        await save();
        await shot(page, "equipment");
        const done = await s.call("maintenance.stage", "search", [[["done", "=", true]]]);
        await s.call("mrp.workcenter", "write", [[f.saw], {pan_effective_date: "2026-01-01"}]);
        const broken = await s.create("maintenance.request", {name: "Blunt", equipment_id: blade, request_date: "2026-01-21"});
        await s.call("maintenance.request", "write", [[broken], {stage_id: done[0]}]);
        await s.call("maintenance.request", "write", [[broken], {close_date: "2026-01-24"}]);
        await desk.go(`odoo/action-mrp.mrp_workcenter_action/${f.saw}`);
        await page.locator(".nav-link[name=pan_equipment]").click();
        const line = await page.locator("[name=pan_equipment_ids] .o_data_row").innerText();
        await shot(page, "workcenter-equipment");
        await page.locator("[name=pan_equipment_ids] >> text=Add a line").click();
        await desk.dialog().locator(".o_searchview_input").fill(`Motor ${RUN}`);
        await page.keyboard.press("Enter");
        await desk.settle();
        await desk.dialog().locator(".o_data_row", {hasText: `Motor ${RUN}`}).locator("td[name=name]").click();
        await desk.settle();
        const add = desk.dialog().locator("button.o_select_button");
        if (await add.count()) {
            await add.click();
        }
        await save();
        const added = await s.count("maintenance.equipment", [["pan_workcenter_id", "=", f.saw]]);
        await page.locator(".nav-link[name=pan_maintenance]").click();
        const [mtbf, mttr] = [await field("pan_mtbf").innerText(), await field("pan_mttr").innerText()];
        await shot(page, "workcenter-maintenance");
        return (line.includes("Blade") && mtbf === "20" && mttr === "3" && added === 2) || {line, mtbf, mttr, added};
    });

    await check("T02", "blocks the work center where work is planned, and the next order goes around it", async () => {
        const shelf = await f.order(f.shelf, 3);
        await s.call("mrp.production", "button_plan", [[shelf.id]]);
        const [first] = shelf.workorders;
        const [start, end] = [await s.get("mrp.workorder", first, "date_start"), await s.get("mrp.workorder", first, "date_finished")];
        const until = new Date(new Date(`${end.replace(" ", "T")}Z`).getTime() + 3600e3).toISOString().slice(0, 19).replace("T", " ");
        const request = await s.create("maintenance.request", {
            name: `Overhaul ${RUN}`, pan_workcenter_id: f.saw, maintenance_type: "preventive", schedule_date: start, schedule_end: until,
        });
        await desk.go(`odoo/action-maintenance.hr_equipment_request_action/${request}`);
        await field("pan_block_workcenter").locator("input").check();
        await save();
        const leave = () => s.get("maintenance.request", request, "pan_leave_id");
        const before = await leave();
        // The work order is planned first: confirmed now, the maintenance would go after it.
        await page.locator(".o_statusbar_status button", {hasText: "In Progress"}).click();
        await desk.settle(500);
        const moved = await s.get("maintenance.request", request, "schedule_date");
        await shot(page, "request-blocks");
        const [slot] = await leave();
        await s.call("resource.calendar.leaves", "write", [[slot], {date_from: start, date_to: until}]);
        await s.call("maintenance.request", "write", [[request], {schedule_date: start, schedule_end: until}]);
        await desk.go(`odoo/action-maintenance.hr_equipment_request_action/${request}`);
        const planned = await page.locator("button[name=action_pan_planned]").innerText();
        await page.click("button[name=action_pan_planned]");
        await desk.settle(500);
        const rows = await page.locator(".o_data_row").count();
        await shot(page, "planned-work-orders");
        const other = await f.order(f.shelf, 3);
        await s.call("mrp.production", "button_plan", [[other.id]]);
        const begins = await s.get("mrp.workorder", other.workorders[0], "date_start");
        await s.call("maintenance.request", "archive_equipment_request", [[request]]);
        return (!before && moved >= end && planned.includes("1") && rows === 1 && begins >= until) || {before, moved, end, planned, rows, begins, until};
    });

    await check("T08", "a breakdown without a time, from new to repaired", async () => {
        const lathe = await s.create("mrp.workcenter", {name: `Lathe ${RUN}`});
        await desk.go("odoo/action-maintenance.hr_equipment_request_action/new");
        await field("name").locator("input, textarea").first().fill(`Broken ${RUN}`);
        await pick("pan_workcenter_id", `Lathe ${RUN}`);
        await field("pan_block_workcenter").locator("input").check();
        await save();
        const [request] = await s.call("maintenance.request", "search", [[["name", "=", `Broken ${RUN}`]]]);
        const read = async (name) => s.get("maintenance.request", request, name);
        const free = await read("pan_leave_id");
        await stage("In Progress");
        const held = [await read("pan_leave_id"), await read("schedule_date")];
        await shot(page, "request-first-free");
        const hours = (n) => new Date(Date.now() + n * 3600e3).toISOString().slice(0, 19).replace("T", " ");
        await s.call("maintenance.request", "write", [[request], {schedule_date: hours(-2), schedule_end: hours(2)}]);
        await desk.go(`odoo/action-maintenance.hr_equipment_request_action/${request}`);
        await stage("Repaired");
        const downtime = await s.call("mrp.workcenter.productivity", "search_read", [[["workcenter_id", "=", lathe]], ["loss_id", "date_start", "date_end"]]);
        await desk.go("odoo/action-mrp.mrp_workcenter_productivity_report");
        await shot(page, "oee");
        const [one] = downtime;
        return (!free && held[0] && held[1] && downtime.length === 1 && one.loss_id[1] === "Equipment Failure" && one.date_end <= hours(0.01)) || {free, held, downtime};
    });

    await check("T12", "a breakdown noted afterwards keeps its time, also on a phone", async () => {
        const said = [];
        for (const size of [SIZES.desk, SIZES.phone]) {
            const name = `Noted ${size.width} ${RUN}`;
            const drill = await s.create("mrp.workcenter", {name: `Drill ${size.width} ${RUN}`});
            await page.setViewportSize(size);
            await desk.go("odoo/action-maintenance.hr_equipment_request_action/new");
            await field("name").locator("input, textarea").first().fill(name);
            await pick("pan_workcenter_id", `Drill ${size.width} ${RUN}`);
            await field("pan_block_workcenter").locator("input").check();
            // The last working day on which 9:45 is over.
            const day = await page.evaluate(() => {
                const at = new Date();
                at.setMinutes(at.getMinutes() - 9 * 60 - 46);
                while ([0, 6].includes(at.getDay())) {
                    at.setDate(at.getDate() - 1);
                }
                return [at.getMonth() + 1, at.getDate(), at.getFullYear()].map((n) => String(n).padStart(2, "0")).join("/");
            });
            const typed = async (which, time) => {
                await page.locator(`[data-field=${which}]`).first().click();
                const input = page.locator(`input[data-field=${which}]`).first();
                await input.fill(`${day} ${time}`);
                await input.press("Tab");
            };
            await typed("schedule_date", "09:00:00");
            await typed("schedule_end", "09:45:00");
            await save();
            const [request] = await s.call("maintenance.request", "search", [[["name", "=", name]]]);
            const times = async () => (await s.call("maintenance.request", "read", [[request], ["schedule_date", "schedule_end"]]))[0];
            const before = await times();
            await stage("In Progress");
            await shot(page, `noted-in-progress-${size.width}`);
            await stage("Repaired");
            await shot(page, `noted-repaired-${size.width}`);
            const after = await times();
            const lines = await s.call("mrp.workcenter.productivity", "search_read", [[["workcenter_id", "=", drill]], ["loss_id", "date_start", "date_end"]]);
            const [one] = lines;
            const minutes = (new Date(before.schedule_end) - new Date(before.schedule_date)) / 60e3;
            const kept = JSON.stringify(before) === JSON.stringify(after);
            const booked = lines.length === 1 && one.loss_id[1] === "Equipment Failure" && one.date_start === before.schedule_date && one.date_end === before.schedule_end;
            if (minutes !== 45 || !kept || !booked) {
                said.push({size, before, after, lines});
            }
        }
        await page.setViewportSize(SIZES.desk);
        return said.length === 0 || said;
    });

    await check("T04", "a request from an order", async () => {
        const shelf = await f.order(f.shelf, 1);
        await desk.go(`odoo/action-mrp.mrp_production_action/${shelf.id}`);
        await page.click(".o_cp_action_menus button:has(.fa-cog)");
        await page.locator(".o-dropdown-item", {hasText: "Maintenance Request"}).click();
        await desk.settle(500);
        await field("name").locator("input, textarea").first().fill(`From the order ${RUN}`);
        await save();
        await shot(page, "request-from-order");
        const found = await s.count("maintenance.request", [["pan_production_id", "=", shelf.id], ["pan_workorder_id", "=", shelf.workorders[0]], ["pan_workcenter_id", "=", f.saw]]);
        return found === 1 || `${found} requests`;
    });

    await check("T05", "from the shop floor, also without network and on a phone", async () => {
        const u = await floor(f.operator.login);
        const shelf = await f.order(f.shelf, 2);
        await u.order(shelf.workorders[0]);
        await shot(u.page, "floor-order");
        await u.away();
        await u.press("maintenance");
        await u.page.fill("textarea[name=title]", "It smokes");
        await u.page.click("button[name=equipment]");
        await u.picture();
        await u.page.waitForSelector(".o_pan_floor_sheet img");
        await shot(u.page, "floor-request");
        await u.page.setViewportSize(SIZES.phone);
        await shot(u.page, "floor-request-phone");
        await u.confirm();
        const waiting = await u.waiting();
        await u.back();
        await u.booked();
        await shot(u.page, "floor-order-phone");
        const requests = await s.call("maintenance.request", "search_read", [[["pan_production_id", "=", shelf.id]], ["name", "equipment_id", "message_attachment_count"]]);
        await u.close();
        const [one] = requests;
        return (waiting && requests.length === 1 && one.name === "It smokes" && one.equipment_id[0] === blade && one.message_attachment_count === 1) || {waiting, requests};
    });

    await check("T06", "a mechanic without Manufacturing, a planner without Maintenance", async () => {
        const mechanic = await open((await f.person("mechanic", "maintenance.group_equipment_manager")).login);
        await mechanic.go("odoo/action-maintenance.hr_equipment_request_action/new");
        const of = (u, name) => u.page.locator(`.o_field_widget[name=${name}]`).first();
        await of(mechanic, "name").locator("input").fill(`Oil ${RUN}`);
        await of(mechanic, "pan_workcenter_id").locator("input").fill(`Saw ${RUN}`);
        await mechanic.page.locator(".o-autocomplete--dropdown-item", {hasText: `Saw ${RUN}`}).first().click();
        await mechanic.page.click(".o_form_button_save");
        await mechanic.settle();
        const orders = await of(mechanic, "pan_production_id").count();
        const planner = await open((await f.person("chief", "mrp.group_mrp_manager")).login);
        await planner.go(`odoo/action-mrp.mrp_workcenter_action/${f.saw}`);
        await planner.page.locator(".nav-link[name=pan_equipment]").click();
        await planner.page.waitForSelector("[name=pan_equipment_ids] .o_data_row");
        const rows = await planner.page.locator("[name=pan_equipment_ids] .o_data_row").count();
        const adds = await planner.page.locator("[name=pan_equipment_ids] >> text=Add a line").count();
        await planner.page.click("button[name=action_pan_maintenance]");
        await planner.settle(500);
        const seen = (await planner.page.locator(".o_kanban_view").innerText()).includes(`Oil ${RUN}`);
        await shot(planner.page, "requests-of-work-center");
        const menu = async (u) => {
            await u.go("odoo/action-maintenance.hr_equipment_request_action");
            await u.page.locator(".o_menu_sections button", {hasText: "Equipment"}).click();
            const names = await u.page.locator(".o-dropdown--menu .o-dropdown-item").allInnerTexts();
            await u.page.locator(".o-dropdown--menu .o-dropdown-item", {hasText: "Work Centers"}).click();
            await u.settle(500);
            await u.page.locator(".o_data_row", {hasText: `Saw ${RUN}`}).locator("td[name=name]").click();
            await u.settle(500);
            await u.page.locator(".nav-link[name=pan_equipment]").click();
            await u.page.waitForSelector("[name=pan_equipment_ids] .o_data_row");
            await shot(u.page, u === mechanic ? "work-center-mechanic" : "work-center-planner");
            return {names: names.join(), rows: await u.page.locator("[name=pan_equipment_ids] .o_data_row").count()};
        };
        const menus = [await menu(mechanic), await menu(planner)];
        const reached = menus.every((one) => one.names === "Machines & Tools,Work Centers" && one.rows === 2);
        const errors = [...mechanic.errors, ...planner.errors];
        await mechanic.close();
        await planner.close();
        return (!orders && rows === 2 && !adds && seen && reached && !errors.length) || {orders, rows, adds, seen, menus, errors};
    });

    await check("A06", "people planned on an operation, in the price of a bill of materials", async () => {
        const press = await s.create("mrp.workcenter", {name: `Press ${RUN}`, costs_hour: 60});
        await desk.go(`odoo/action-mrp.mrp_workcenter_action/${press}`);
        await field("pan_employee_cost").locator("input").check();
        await field("pan_cost_per_employee").locator("input").fill("25");
        await save();
        await shot(page, "workcenter-people");
        await s.call("mrp.routing.workcenter", "write", [f.tableBom.operations, {workcenter_id: press, time_cycle_manual: 60}]);
        const cost = await s.get("mrp.routing.workcenter", f.sawing, "cost");
        await desk.go(`odoo/action-mrp.mrp_routing_action/${f.sawing}`);
        await field("pan_employee_ratio").locator("input").fill("2");
        await save();
        await shot(page, "operation-people");
        const two = await s.get("mrp.routing.workcenter", f.sawing, "cost");
        return (cost === 85 && two === 110) || {cost, two};
    });
    const errors = desk.errors.filter((line) => !line.includes("net::"));
    await check("T09", "no error in the browser", async () => errors.length === 0 || errors);
    await desk.close();
};
