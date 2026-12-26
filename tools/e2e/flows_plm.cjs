// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// An engineering change from the idea to the version that is used, by an engineer and an approver.
const {check, open, RUN} = require("./lib.cjs");

module.exports = async ({f, shot}) => {
    const s = f.admin;
    const engineer = await f.person("engineer", "pan_plm.group_user");
    const approver = await f.person("approver", "pan_plm.group_user");
    const kind = await s.create("pan.plm.type", {name: `Improvement ${RUN}`});
    // The stages for every type become those of the type that came with the app.
    const general = await s.call("pan.plm.stage", "search", [[["type_ids", "=", false]]]);
    if (general.length) {
        await s.call("pan.plm.stage", "write", [general, {type_ids: [[4, await s.ref("pan_plm.type_change")]]}]);
    }
    const stage = (name, sequence, vals = {}) =>
        s.create("pan.plm.stage", {name, sequence, type_ids: [[4, kind]], ...vals});
    await stage("Draft", 1);
    await stage("Review", 2, {role_ids: [[0, 0, {name: "Production", user_ids: [[4, approver.id]]}]]});
    await stage("Ready", 3, {allow_apply: true});
    await stage("Applied", 4, {is_final: true});
    const e = await open(engineer.login);
    const {page} = e;
    let id;
    const go = async (u) => {
        await u.go(`odoo/engineering-changes/${id}`);
        await u.page.waitForSelector(".o_form_view");
    };
    const toStage = async (name) => {
        await go(e); // the status bar stays folded after a screenshot at the size of a phone
        await page.click(`.o_statusbar_status button:visible:has-text("${name}")`);
        await e.settle(400);
    };

    await check("E01 E02", "an engineer starts a change and edits the new version", async () => {
        id = await s.create("pan.plm.change", {
            name: "Stronger table",
            type_id: kind,
            product_tmpl_id: (await s.call("mrp.bom", "read", [[f.tableBom.id], ["product_tmpl_id"]]))[0].product_tmpl_id[0],
            bom_id: f.tableBom.id,
            user_id: engineer.id,
        });
        await go(e);
        await page.click("button[name=action_start]");
        await page.waitForSelector(".o_field_widget[name=bom_line_ids]");
        await e.settle();
        await shot(page, "new-version");
        await page.click(".o_field_widget[name=bom_line_ids] .o_data_cell[name=product_qty]");
        await page.fill(".o_field_widget[name=bom_line_ids] .o_selected_row div[name=product_qty] input", "5");
        await page.click(".o_form_button_save");
        await e.settle();
        await go(e);
        await page.click(".nav-link[name=changed]");
        await shot(page, "change");
        const text = await page.innerText(".o_field_widget[name=line_ids]");
        return (text.includes("Oak plank") && text.includes("4") && text.includes("5")) || text;
    });
    await check("E03", "not to the next stage without the approval", async () => {
        await toStage("Review");
        await toStage("Ready");
        const said = await page.locator(".modal, .o_notification").allInnerTexts();
        await shot(page, "not-approved");
        await go(e);
        return said.join().includes("Approver") || said.join();
    });
    await check("E04 E05", "approved on an old screen: refused; again: approved", async () => {
        const a = await open(approver.login);
        await go(a);
        const bom = await s.get("pan.plm.change", id, "new_bom_id");
        const lines = await s.call("mrp.bom.line", "search", [[["bom_id", "=", bom[0]]]]);
        await s.call("mrp.bom.line", "write", [lines, {product_qty: 6}]);
        await a.page.click("button[name=action_approve]");
        await a.page.waitForSelector(".modal >> text=changed since");
        await a.page.click(".modal footer button");
        await go(a);
        await a.page.click("button[name=action_approve]");
        await a.settle(500);
        await a.page.click(".nav-link[name=approvals]");
        await shot(a.page, "approved");
        const text = await a.page.innerText(".o_field_widget[name=approval_ids]");
        const errors = a.errors.join(" | ");
        await a.close();
        return errors || text.includes("Approved") || text;
    });
    await check("E08", "changed meanwhile: said, looked at, up to date, approved again", async () => {
        await go(e);
        await toStage("Ready");
        await s.call("mrp.bom", "write", [[f.tableBom.id], {produce_delay: 3}]);
        await go(e);
        await page.waitForSelector("button[name=action_up_to_date]");
        await page.click(".nav-link[name=meanwhile]");
        await shot(page, "meanwhile");
        await page.click("button[name=action_up_to_date]");
        await page.waitForSelector(".modal button[name=action_mine]");
        await shot(page, "whose");
        await page.click(".modal button[name=action_mine]");
        await e.settle(500);
        if (await page.locator("button[name=action_apply]:visible").count()) {
            return "can be applied without a new approval";
        }
        const a = await open(approver.login);
        await go(a);
        await a.page.click("button[name=action_approve]");
        await a.settle(500);
        await a.close();
    });
    await check("E06", "applied: the new version is used, the old one archived", async () => {
        await go(e);
        await page.click("button[name=action_apply]");
        await e.settle(500);
        await shot(page, "applied");
        const [change] = await s.call("pan.plm.change", "read", [[id], ["state", "new_bom_id"]]);
        const boms = await s.call("mrp.bom", "search", [[["product_tmpl_id.product_variant_ids", "in", [f.table]]]]);
        return (change.state === "done" && boms.join() === String(change.new_bom_id[0])) || `${change.state} ${boms}`;
    });
    await check("E00", "every screen opens, no error in the browser", async () => {
        await e.go("odoo/engineering-changes");
        await page.waitForSelector(".o_kanban_view");
        await shot(page, "changes");
        const admin = await open("admin");
        for (const action of ["action_stage", "action_type", "action_tag"]) {
            await admin.go(`odoo/action-pan_plm.${action}`);
            await admin.page.waitForSelector(".o_view_controller");
        }
        const errors = [...e.errors, ...admin.errors];
        await admin.close();
        return errors.join(" | ") || true;
    });
    await e.close();
};
