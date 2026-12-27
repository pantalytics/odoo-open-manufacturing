// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// Quality on a receipt and in the forms of Odoo.
const {check, open, RUN} = require("./lib.cjs");
const {floor} = require("./floor.cjs");

module.exports = async ({f, shot}) => {
    const s = f.admin;
    const paint = await f.product("Paint");
    const point = (title, vals) =>
        f.point(title, {picking_type_ids: [[4, f.receipts]], product_ids: [[4, paint]], ...vals});
    await point("Damage", {sequence: 1, test_type: "pass_fail"});
    await point("Viscosity", {sequence: 2, test_type: "measure", tolerance_min: 10, tolerance_max: 12, norm_unit: "mm"});
    const u = await open(f.worker.login);
    const {page} = u;
    const button = (name) => page.click(`.modal footer:not(.d-none) button[name=${name}]:visible`);

    await check("Q02-Q05", "Validate opens the checks; fail, check again, booked", async () => {
        const receipt = await f.receipt(paint, 10);
        await u.go(`odoo/action-stock.action_picking_tree_all/${receipt}`);
        await page.click("button[name=button_validate]");
        await page.waitForSelector(".modal >> text=Damage");
        await shot(page, "receipt-check");
        const before = await f.state("stock.picking", receipt);
        await button("action_pass");
        await page.waitForSelector(".modal >> text=Viscosity");
        await page.fill(".modal div[name=measure] input", "15");
        await button("action_pass");
        await page.waitForSelector(".modal >> text=You measured 15 mm and it should be between 10 mm and 12 mm.");
        await shot(page, "receipt-measure");
        await button("action_correct_measure");
        const kept = await page.inputValue(".modal div[name=measure] input");
        await button("action_pass");
        await button("action_confirm_measure");
        await page.waitForSelector(".modal >> text=Failed");
        await shot(page, "receipt-failed");
        await button("action_check_again");
        await page.waitForSelector(".modal div[name=measure] input");
        await page.fill(".modal div[name=measure] input", "11");
        await button("action_pass");
        await u.settle(500);
        if (await page.locator("button[name=button_validate]:visible").count()) {
            await page.click("button[name=button_validate]");
            await u.settle(500);
        }
        const after = await f.state("stock.picking", receipt);
        const checks = await s.count("pan.quality.check", [["picking_id", "=", receipt]]);
        await shot(page, "receipt-done");
        return (before !== "done" && after === "done" && checks === 3 && Number(kept) === 15) || `${before}, ${after}, ${checks}`;
    });
    const cog = async (who, name) => {
        await who.page.click(".o_control_panel .o_cp_action_menus button:visible >> nth=0");
        await who.page.click(`.o_menu_item:has-text("${name}"):visible, .dropdown-item:has-text("${name}"):visible`);
    };
    await check("Q35 Q36", "a check by hand from a transfer, and one that is on demand", async () => {
        const glue = await f.product("Glue");
        await f.point("Open the can", {picking_type_ids: [[4, f.receipts]], product_ids: [[4, glue]], frequency: "on_demand"});
        const receipt = await f.receipt(glue, 4);
        await u.go(`odoo/action-stock.action_picking_tree_all/${receipt}`);
        await cog(u, "Quality Check");
        await page.waitForSelector(".modal [name=title] input, .modal [name=title] textarea");
        const product = await page.inputValue(".modal [name=product_id] input");
        await page.fill(".modal [name=title] :is(input, textarea)", "Smell");
        await shot(page, "by-hand");
        await button("action_create");
        await page.waitForSelector(".modal [name=position]");
        await button("action_pass");
        await page.waitForSelector(".modal", {state: "detached"});
        await cog(u, "Quality Check");
        await page.click(".modal [name=point_id] input");
        await page.click('.o-autocomplete--dropdown-item:has-text("Open the can")');
        await shot(page, "by-hand-on-demand");
        await button("action_create");
        await page.waitForSelector(".modal [name=position]");
        await button("action_pass");
        await page.waitForSelector(".modal", {state: "detached"});
        const done = await s.count("pan.quality.check", [["picking_id", "=", receipt], ["state", "=", "pass"]]);
        return (product.startsWith("Glue") && done === 2) || `${product} ${done}`;
    });
    await check("Q00", "no error in the browser", () => u.errors.join(" | ") || true);
    await u.close();

    const admin = await open("admin");
    await check("Q01 Q16", "every screen of Quality opens", async () => {
        await s.create("pan.quality.alert", {title: `Dented can ${RUN}`, product_id: paint});
        const screens = [
            ["pan_quality.action_point", "quality-points"],
            ["pan_quality.action_check", "quality-checks"],
            ["pan_quality.action_alert", "quality-alerts"],
            ["pan_quality.action_check_report", "quality-report"],
            ["pan_quality.action_alert_report", "quality-alert-report"],
            ["pan_quality.action_team", ""],
            ["pan_quality.action_stage", ""],
            ["pan_quality.action_reason", ""],
            ["pan_quality.action_template", ""],
            ["pan_quality.action_tag", ""],
        ];
        for (const [action, name] of screens) {
            await admin.go(`odoo/action-${action}`);
            await admin.page.waitForSelector(".o_view_controller");
            if (name) {
                await shot(admin.page, name);
            }
        }
        await admin.go("odoo/action-pan_quality.action_point");
        await admin.page.click(".o_data_row >> nth=0 >> .o_data_cell >> nth=1");
        await admin.page.waitForSelector(".o_form_view");
        await admin.settle();
        await shot(admin.page, "quality-point");
        return admin.errors.join(" | ") || true;
    });
    await check("Q30", "the overview: the number of a team is the list behind it", async () => {
        const team = `Goods ${RUN}`;
        const id = await s.create("pan.quality.team", {name: team, alias_name: `goods-${RUN}`});
        for (const title of ["Wet box", "Wrong colour"]) {
            await s.create("pan.quality.alert", {title, team_id: id});
        }
        const card = admin.page.locator(`.o_kanban_record:has-text("${team}")`);
        await admin.go("odoo/quality");
        await card.waitFor();
        await shot(admin.page, "quality-overview");
        const number = (await card.innerText()).match(/Open Alerts\s*(\d+)/)?.[1];
        await card.locator("text=Open Alerts").click();
        await admin.page.waitForSelector('.o_kanban_record:has-text("Wet box")');
        const behind = await admin.page.locator(".o_kanban_record:not(.o_kanban_ghost)").count();
        await admin.go(`odoo/action-pan_quality.action_team/${id}`);
        await admin.page.waitForSelector(".o_form_view [name=alias_name] input");
        await shot(admin.page, "quality-team");
        return (number === "2" && behind === 2 && !admin.errors.length) || `${number} ${behind} ${admin.errors}`;
    });
    await check("Q38", "a picture that was taken is rejected after the receipt was booked", async () => {
        const vase = await f.product("Vase");
        await f.point("Photo", {picking_type_ids: [[4, f.receipts]], product_ids: [[4, vase]], test_type: "picture"});
        const receipt = await f.receipt(vase, 1);
        const [one] = await s.call("pan.quality.check", "search", [[["picking_id", "=", receipt]]]);
        const png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==";
        const wizard = await s.create("pan.quality.check.wizard", {check_id: one, check_ids: [[4, one]], picture: png});
        await s.call("pan.quality.check.wizard", "action_pass", [[wizard]]);
        await s.call("stock.picking", "button_validate", [[receipt]]);
        await admin.go(`odoo/action-pan_quality.action_check/${one}`);
        await admin.page.click("button[name=action_open_reject]:visible");
        await admin.page.fill(".modal [name=reason] textarea", "Not sharp");
        await shot(admin.page, "reject");
        await admin.page.click(".modal button[name=action_reject]:visible");
        await admin.page.waitForSelector(".modal button[name=action_create_alerts]:visible");
        await shot(admin.page, "rejected");
        await admin.page.click(".modal footer button[special=cancel]:visible, .modal footer button:has-text('Close'):visible");
        const [{state}] = await s.call("pan.quality.check", "read", [[one], ["state"]]);
        const booked = await f.state("stock.picking", receipt);
        return (state === "fail" && booked === "done") || `${state} ${booked}`;
    });
    await check("M07", "a check by hand from the manufacturing order", async () => {
        const order = await f.order(f.table, 1);
        await admin.go(`odoo/action-mrp.mrp_production_action/${order.id}`);
        await admin.page.waitForSelector(".o_form_view");
        await cog(admin, "Quality Check");
        await admin.page.fill(".modal [name=title] :is(input, textarea)", "Extra");
        await shot(admin.page, "by-hand-order");
        await admin.page.click(".modal footer:not(.d-none) button[name=action_create]:visible");
        await admin.page.waitForSelector(".modal [name=position]");
        return (await s.count("pan.quality.check", [["production_id", "=", order.id], ["is_manual", "=", true]])) === 1;
    });
    await check("M01 M02", "the manufacturing order asks for the checks of its operations", async () => {
        const order = await f.order(f.table, 1);
        await admin.go(`odoo/action-mrp.mrp_production_action/${order.id}`);
        await admin.page.waitForSelector(".o_form_view");
        await shot(admin.page, "manufacturing-order");
        await admin.page.click("button[name=button_mark_done]:visible");
        await admin.page.waitForSelector(".modal >> text=Safety");
        return (await f.state("mrp.production", order.id)) !== "done";
    });
    await check("F13", "operators of a work center, by a manufacturing manager without rights on Employees", async () => {
        const planner = await f.person("planner", "mrp.group_mrp_manager");
        const ann = await s.create("hr.employee", {name: `Zoe ${RUN}`});
        await s.call("mrp.workcenter", "write", [[f.paint], {pan_employee_ids: [[4, ann]]}]);
        const p = await open(planner.login);
        await p.go(`odoo/action-mrp.mrp_workcenter_action/${f.paint}`);
        await p.page.waitForSelector(".o_form_view");
        await p.settle();
        const text = await p.page.innerText(".o_form_view");
        await s.call("mrp.workcenter", "write", [[f.paint], {pan_employee_ids: [[5]]}]);
        const said = p.errors.join(" | ") || (text.includes(`Zoe ${RUN}`) ? true : "the name is not there");
        await p.close();
        return said;
    });
    await admin.close();

    await check("N10", "without Manufacturing: no menu, no screen", async () => {
        const w = await floor(f.worker.login);
        await w.go("odoo/shop-floor");
        await w.page.waitForSelector("text=Only for users of Manufacturing");
        const cards = await w.page.locator(".o_pan_floor_card").count();
        await w.close();
        return cards === 0;
    });
};
