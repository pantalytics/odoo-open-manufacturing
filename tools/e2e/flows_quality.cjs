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
        return (before !== "done" && after === "done" && checks === 3) || `${before}, ${after}, ${checks}`;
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
        const cards = await w.page.locator(".o_pan_floor_card").count();
        await w.close();
        return cards === 0;
    });
};
