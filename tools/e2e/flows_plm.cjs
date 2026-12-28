// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// An engineering change from the idea to the version that is used, by an engineer and an approver.
const {check, open, RUN} = require("./lib.cjs");
const {floor} = require("./floor.cjs");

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
    const template = await s.get("product.product", f.table, "product_tmpl_id");
    const file = (name, text) => ({name, mimeType: "text/plain", buffer: Buffer.from(text)});
    await s.create("product.document", {
        name: "drawing.txt",
        raw: Buffer.from("one").toString("base64"),
        res_model: "product.template",
        res_id: template[0],
        attached_on_mrp: "bom",
    });
    // Two orders with the version of now: one is started, the other waits.
    const waits = await f.order(f.table, 2);
    const started = await f.order(f.table, 2);
    await s.call("mrp.workorder", "button_start", [[started.workorders[0]]]);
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
    await check("E14", "a design file is added in the change", async () => {
        await go(e);
        await page.click("button[name=action_documents]");
        await page.waitForSelector(".o_kanban_view >> text=drawing.txt");
        await page.setInputFiles(".o_control_panel input[type=file], .o_kanban_view input[type=file]", file("photo.txt", "two"));
        await page.waitForSelector(".o_kanban_view >> text=photo.txt");
        await e.settle();
        await shot(page, "documents");
        await go(e);
        await page.click(".nav-link[name=changed]");
        const text = await page.innerText(".o_field_widget[name=line_ids]");
        return (text.includes("photo.txt") && !text.includes("drawing.txt")) || text;
    });
    await check("E23", "a file is attached to the bill of materials: it is of that one, and in what changed", async () => {
        const boss = await open("admin");
        const attach = async (bom, name) => {
            await boss.go(`odoo/action-mrp.mrp_bom_form_action/${bom}`);
            await boss.page.click(".o-mail-Chatter-attachFiles");
            const chooser = boss.page.waitForEvent("filechooser");
            await boss.page.click(".o-mail-AttachmentBox button:has-text('Attach files')");
            await (await chooser).setFiles(file(name, "jig"));
            await boss.page.waitForSelector(`.o-mail-AttachmentBox >> text=${name}`);
            await boss.settle(1000);
            const files = await boss.page.innerText(".o-mail-AttachmentBox");
            const documents = await boss.page.innerText("button[name=action_pan_plm_documents]");
            return files.includes(name) && /3/.test(documents) ? "" : `gone: ${files} ${documents}`;
        };
        const bom = await s.get("pan.plm.change", id, "new_bom_id");
        const gone = await attach(bom[0], "jig.txt");
        await shot(boss.page, "bom-files");
        const errors = gone || boss.errors.join(" | ");
        await boss.close();
        const made = await s.call("product.document", "search_read", [[["name", "=", "jig.txt"], ["pan_change_id", "=", id]], ["attached_on_mrp"]]);
        await go(e);
        await page.click(".nav-link[name=changed]");
        const text = await page.innerText(".o_field_widget[name=line_ids]");
        return errors || (text.includes("jig.txt") && made.length === 1 && made[0].attached_on_mrp === "bom") || `${text} ${JSON.stringify(made)}`;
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
    await check("E26", "rejected: on the card, the form and in the overview, and approved after all", async () => {
        const a = await open(approver.login);
        await go(a);
        await a.page.click("button[name=action_reject]");
        await a.page.waitForSelector(".o_field_widget[name=approval_state] >> text=Rejected");
        await shot(a.page, "rejected");
        await a.go("odoo/engineering-overview");
        const card = `.o_kanban_record:has-text("Improvement ${RUN}")`;
        const text = await a.page.innerText(card);
        await a.page.click(`${card} a:has-text("All Approvals")`);
        await a.page.waitForSelector(".o_kanban_record:has-text('Stronger table') >> text=Rejected");
        await shot(a.page, "rejected-card");
        await go(a);
        await a.page.click("button[name=action_approve]");
        await a.page.waitForSelector(".o_field_widget[name=approval_state] >> text=Approved");
        const errors = a.errors.join(" | ");
        await a.close();
        return errors || /All Approvals\s*1/.test(text) || text;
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
    await check("E20", "orders to the new version: the started one stays and is named", async () => {
        await go(e);
        await page.click("button[name=action_old_orders]");
        await page.waitForSelector(`.o_data_row:has-text("${started.name}"):has-text("Work order started")`);
        await shot(page, "old-orders");
        await page.click("thead .o_list_record_selector input");
        await page.click("button[name=action_pan_new_version]");
        await page.waitForSelector(`.o_notification:has-text("${started.name}")`);
        await shot(page, "orders-moved");
        const now = (await s.get("pan.plm.change", id, "new_bom_id"))[0];
        const boms = await Promise.all([waits, started].map((order) => s.get("mrp.production", order.id, "bom_id")));
        const moves = await s.call("stock.move", "search_read", [
            [["raw_material_production_id", "=", waits.id], ["state", "!=", "cancel"]],
            ["product_uom_qty"],
        ]);
        const needed = moves.map((move) => move.product_uom_qty).join();
        return (boms[0][0] === now && boms[1][0] === f.tableBom.id && needed === "12") || `${JSON.stringify(boms)} ${needed}`;
    });
    await check("E25", "the old and the new version show the history, with who applied it", async () => {
        const now = (await s.get("pan.plm.change", id, "new_bom_id"))[0];
        for (const bom of [f.tableBom.id, now]) {
            await e.go(`odoo/action-mrp.mrp_bom_form_action/${bom}`);
            const button = await page.innerText("button[name=action_pan_changes]");
            if (!/1/.test(button)) {
                return button;
            }
            await page.click("button[name=action_pan_changes]");
            await page.waitForSelector(".o_data_cell[name=applied_user_id]");
            const row = await page.innerText(".o_data_row");
            if (!row.includes("Applied") || !(await page.locator(".o_data_cell[name=applied_user_id]").innerText()).includes("Engineer")) {
                return row;
            }
        }
        await shot(page, "history");
    });
    await check("E16", "an operator suggests a new step and a change of one, without network", async () => {
        const order = await f.order(f.shelf, 2);
        const shelf = (await s.get("mrp.production", order.id, "bom_id"))[0];
        const cutting = await s.call("mrp.routing.workcenter", "search", [[["bom_id", "=", shelf]]]);
        await f.point("Look", {operation_id: cutting[0], test_type: "instructions", note: "<p>Straight?</p>"});
        const again = await f.order(f.shelf, 2);
        const u = await floor(f.operator.login);
        await u.order(again.workorders[0]);
        await u.away();
        await u.press("suggest");
        await u.page.fill(".o_pan_floor_sheet textarea[name=note]", "Hold it to the light");
        await u.picture();
        await u.page.waitForSelector(".o_pan_floor_sheet img");
        await shot(u.page, "suggest");
        await u.confirm();
        await u.press("suggest");
        await u.press("what_new", ".o_pan_floor_sheet");
        await shot(u.page, "suggest-new");
        await u.page.fill(".o_pan_floor_sheet input[name=title]", "Sand the edge");
        await u.confirm();
        const waiting = await u.waiting();
        await u.back();
        await u.booked();
        const errors = u.errors.filter((line) => !line.includes("ERR_INTERNET_DISCONNECTED"));
        await u.close();
        const made = await s.call("pan.plm.change", "search_read", [[["bom_id", "=", shelf]], ["suggestion_ids", "line_ids", "user_id"]]);
        if (!waiting || errors.length || made.length !== 1 || made[0].suggestion_ids.length !== 2 || made[0].line_ids.length !== 2) {
            return `${waiting} ${errors} ${JSON.stringify(made)}`;
        }
        await e.go(`odoo/engineering-changes/${made[0].id}`);
        await page.click(".nav-link[name=suggestions]");
        await shot(page, "suggestions");
        return (await page.innerText(".o_field_widget[name=suggestion_ids]")).includes("Hold it to the light");
    });
    await check("E19", "back to the old version", async () => {
        await e.go(`odoo/action-mrp.mrp_bom_form_action/${f.tableBom.id}`);
        await shot(page, "old-version");
        await page.click("button[name=action_pan_restore]");
        await page.waitForSelector(".o_field_widget[name=source_bom_id]");
        await page.click(".nav-link[name=changed]");
        await shot(page, "back-to");
        const text = await page.innerText(".o_field_widget[name=line_ids]");
        return (text.includes("Oak plank") && text.includes("photo.txt")) || text;
    });
    await check("E21", "the overview counts, and a number opens what it counts", async () => {
        const number = await s.create("pan.plm.change", {name: "Rounder", type_id: kind, product_tmpl_id: template[0], bom_id: (await s.get("pan.plm.change", id, "new_bom_id"))[0]});
        await s.call("pan.plm.change", "action_start", [[number]]);
        const review = await s.call("pan.plm.stage", "search", [[["type_ids", "=", kind], ["name", "=", "Review"]]]);
        await s.call("pan.plm.change", "write", [[number], {stage_id: review[0]}]);
        const a = await open(approver.login);
        await a.go("odoo/engineering-overview");
        const card = `.o_kanban_record:has-text("Improvement ${RUN}")`;
        await a.page.waitForSelector(card);
        await shot(a.page, "overview");
        const text = await a.page.innerText(card);
        await a.page.click(`${card} a:has-text("My Approvals")`);
        await a.page.waitForSelector(".o_kanban_record >> text=Rounder");
        const count = await a.page.locator(".o_kanban_record:not(.o_kanban_ghost)").count();
        const errors = a.errors.join(" | ");
        await a.close();
        return errors || (count === 1 && /My Approvals\s*1/.test(text)) || `${count} ${text}`;
    });
    await check("E48", "on a phone a type, a team and a work center can be chosen", async () => {
        const u = await open("admin", {on: "phone"});
        const team = `Inspectors ${RUN}`;
        await s.create("pan.quality.team", {name: team});
        const choose = async (action, field, name) => {
            await u.go(`odoo/action-${action}/new`);
            const value = u.page.locator(`.o_field_widget[name=${field}] input`).first();
            await value.click();
            const list = u.page.locator(".modal .o_kanban_view");
            // More than a few records: from the list under the field to the dialog.
            await list.or(u.page.locator(".o_m2o_dropdown_option_search_more")).first().waitFor();
            if (!(await list.count())) {
                await u.page.click(".o_m2o_dropdown_option_search_more");
                await list.waitFor();
            }
            await u.settle();
            await list.locator(`.o_kanban_record:has-text("${name}")`).click();
            await list.waitFor({state: "detached"});
            const chosen = await value.inputValue();
            return chosen === name ? "" : `${action} ${field}: ${chosen}. `;
        };
        const wrong =
            (await choose("pan_plm.action_change", "type_id", `Improvement ${RUN}`)) +
            (await choose("pan_quality.action_point", "team_id", team)) +
            (await choose("pan_quality.action_alert", "team_id", team)) +
            (await choose("pan_quality.action_alert", "workcenter_id", `Saw ${RUN}`));
        const errors = u.errors.join(" | ");
        await u.close();
        return wrong || errors || true;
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
