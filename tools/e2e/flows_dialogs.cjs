// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// The dialogs of Quality: a hasty click, more than one failed check, and on a phone in Dutch.
const {check, open, RUN} = require("./lib.cjs");

module.exports = async ({f, shot}) => {
    const s = f.admin;
    const nl = await s.call("res.lang", "search", [[["code", "=", "nl_NL"]]], {context: {active_test: false}});
    const install = await s.create("base.language.install", {lang_ids: [[6, 0, nl]], overwrite: false});
    await s.call("base.language.install", "lang_install", [[install]]);
    const dutch = await f.person("ontvanger", "stock.group_stock_user");
    await s.call("res.users", "write", [[dutch.id], {lang: "nl_NL"}]);

    const point = (product, title, vals = {}) =>
        f.point(title, {picking_type_ids: [[4, f.receipts]], product_ids: [[4, product]], ...vals});
    const states = async (receipt) => {
        const domain = [["picking_id", "=", receipt]];
        const checks = await s.call("pan.quality.check", "search_read", [domain, ["state"]], {order: "id"});
        return checks.map((one) => one.state).join(" ");
    };
    const footer = ".modal footer:not(.d-none)";
    const person = async (who, on) => {
        const u = await open(who.login, {on});
        u.button = (name) => u.page.click(`${footer} button[name=${name}]:visible`);
        u.receipt = async (id) => {
            await u.go(`odoo/action-stock.action_picking_tree_all/${id}`);
            await u.page.waitForSelector(".o_form_view");
        };
        u.validate = async () => {
            await u.page.click("button[name=button_validate]:visible, .o_statusbar_buttons button:visible >> nth=0");
            await u.page.waitForSelector(".modal .o_form_view");
            await u.settle();
        };
        // What sticks out of the dialog, or can be scrolled sideways.
        u.outside = () =>
            u.page.evaluate(() => {
                const modal = [...document.querySelectorAll(".modal-content")].at(-1);
                const {left, right} = modal.getBoundingClientRect();
                const out = [];
                for (const el of modal.querySelectorAll("*:not(.oe-dropzone-hook)")) {
                    const box = el.getBoundingClientRect();
                    const seen = box.width && box.height && getComputedStyle(el).visibility !== "hidden";
                    if (seen && (box.left < left - 1 || box.right > right + 1)) {
                        out.push(`${el.tagName}.${el.className} ${Math.round(box.left)}-${Math.round(box.right)}`);
                    }
                    const scrolls = ["auto", "scroll"].includes(getComputedStyle(el).overflowX);
                    if (seen && scrolls && el.scrollWidth > el.clientWidth + 1) {
                        out.push(`${el.className} scrolls`);
                    }
                }
                return out.slice(0, 4).join(" | ");
            });
        return u;
    };

    const u = await person(f.worker, "desk");
    const {page} = u;
    // As a finger or an unsteady hand does it: the same place, a moment later.
    const twice = async (name) => {
        const box = await page.locator(`${footer} button[name=${name}]:visible`).boundingBox();
        const at = [box.x + box.width / 2, box.y + box.height / 2];
        await page.mouse.click(...at);
        await page.waitForTimeout(170);
        await page.mouse.click(...at);
        await u.settle(700);
    };

    await check("Q50", "a double click on Pass, Fail or Confirm Measure answers one check", async () => {
        const said = [];
        const sheet = await f.product("Sheet");
        const measure = {test_type: "measure", tolerance_min: 1, tolerance_max: 2, must_pass: false};
        await point(sheet, "First", {sequence: 1, must_pass: false});
        await point(sheet, "Second", {sequence: 2, must_pass: false});
        await point(sheet, "Third", {sequence: 3, ...measure});
        await point(sheet, "Fourth", {sequence: 4, ...measure});
        const receipt = await f.receipt(sheet, 10);
        await u.receipt(receipt);
        await u.validate();
        for (const name of ["action_pass", "action_fail"]) {
            await twice(name);
            said.push(await states(receipt));
        }
        await page.fill(".modal div[name=measure] input", "5");
        await u.button("action_pass");
        await page.waitForSelector(`${footer} button[name=action_confirm_measure]:not([disabled]):visible`);
        await twice("action_confirm_measure");
        said.push(await states(receipt), await page.locator(".o_error_dialog, .o_notification").count());
        await page.waitForSelector(".modal >> text=Fourth");
        const expected = ["pass none none none", "pass fail none none", "pass fail fail none", 0].join();
        return said.join() === expected || said.join();
    });
    await check("Q51", "Create Alert stays in the dialog, and after the last check all that failed is there", async () => {
        const [plank, beam] = [await f.product("Plank"), await f.product("Beam")];
        await point(plank, "Colour", {sequence: 1});
        await point(beam, "Straight", {sequence: 2});
        await point(beam, "Dry", {sequence: 3});
        const receipt = await f.receipt(plank, 10);
        const places = {location_id: f.supplier, location_dest_id: f.stock};
        await s.create("stock.move", {picking_id: receipt, product_id: beam, product_uom_qty: 5, ...places});
        await s.call("stock.picking", "action_confirm", [[receipt]]);
        await u.receipt(receipt);
        await u.validate();
        await u.button("action_fail");
        await page.waitForSelector(".modal .alert-danger:visible");
        await page.click(".modal .btn-close, .modal-header button[aria-label=Close]");
        await u.validate();
        await u.button("action_fail");
        await page.waitForSelector(".modal .alert-danger:visible");
        await u.button("action_create_alert");
        await page.waitForSelector(".modal [name=alert_ids] .o_tag:visible");
        await shot(page, "failed-with-alert");
        await u.button("action_next");
        await page.waitForSelector(".modal >> text=Dry");
        await u.button("action_pass");
        await page.waitForSelector(".modal [name=line_ids] .o_data_row");
        await u.settle(600);
        const rows = () => page.locator(".modal [name=line_ids] .o_data_row").count();
        const buttons = async () => (await page.locator(`${footer} button:visible`).allInnerTexts()).join();
        const before = [await rows(), await buttons()].join();
        await shot(page, "failed-one-alert");
        const outside = await u.outside();
        await u.button("action_create_alerts");
        await page.waitForSelector(`${footer} button[name=action_create_alerts]`, {state: "hidden"});
        const alerts = await s.count("pan.quality.alert", [["picking_id", "=", receipt]]);
        const expected = "2,Create Alert,View Alert,Close";
        return (before.replace("Process the Rest,", "") === expected && alerts === 2 && !outside) || `${before} ${alerts} ${outside}`;
    });
    await check("Q52", "a control point where nobody chose a team: its checks are on the overview", async () => {
        const team = await s.call("pan.quality.team", "search_read", [[["company_id", "in", [false, f.company]]], ["check_count"]], {order: "company_id, sequence, id", limit: 1});
        const nail = await f.product("Nail");
        await point(nail, "Rust");
        await f.receipt(nail, 10);
        const admin = await open("admin");
        await admin.go("odoo/quality");
        const card = await admin.page.innerText(`.o_kanban_record:not(.o_kanban_ghost) >> nth=0`);
        await admin.go("odoo/action-pan_quality.action_point/new");
        const chosen = await admin.page.inputValue(".o_form_view [name=team_id] input");
        await admin.close();
        return (card.includes(String(team[0].check_count + 1)) && chosen !== "") || `${card} ${chosen}`;
    });
    const byHand = async (who) => {
        await who.page.click(".o_control_panel .o_cp_action_menus button:visible >> nth=0");
        await who.settle();
        const item = who.page.locator('.dropdown-item, .o_menu_item').filter({hasText: /^\s*(Quality Check|Kwaliteitscontrole)\s*$/});
        await item.first().click();
        await who.page.waitForSelector(".modal [name=test_type]");
        const select = who.page.locator(".modal [name=test_type] select");
        if (await select.count()) {
            await select.selectOption({value: '"measure"'});
        } else {
            await who.page.click(".modal [name=test_type] input");
            await who.settle(800);
            await who.page.click('.o_select_menu_item:has-text("Measure"), .o_select_menu_item:has-text("Meting")');
        }
        await who.page.fill(".modal [name=norm] input", "1000.25");
        await who.page.waitForSelector(".modal [name=tolerance_max] input:visible");
        await who.settle();
        return who.outside();
    };
    await check("Q53", "a check by hand with a measure fits, wide and on a phone", async () => {
        const receipt = await f.receipt(await f.product("Tube"), 3);
        await u.receipt(receipt);
        const wide = await byHand(u);
        await shot(page, "by-hand-measure");
        const phone = await person(dutch, "phone");
        await phone.receipt(receipt);
        const narrow = await byHand(phone);
        await shot(phone.page, "nl-by-hand-measure");
        await phone.close();
        return !(wide + narrow) || `${wide} / ${narrow}`;
    });
    await check("Q54", "a worksheet on a phone, in Dutch: every question and its limits can be read, 10.5 and 10,5", async () => {
        const board = await f.product("Board");
        const depth = "Measure the depth at three places and write down the largest one";
        const questions = [
            {name: "Are all twelve screws there, and are they of the length on the drawing", answer_type: "pass_fail"},
            {name: depth, answer_type: "measure", minimum: 10.25, maximum: 1249.5, unit: "mm"},
            {name: "Colour", answer_type: "text", required: false},
        ];
        const template_id = await f.template(`Phone ${RUN}`, questions.map((one) => [0, 0, one]));
        await point(board, "Sheet", {test_type: "worksheet", template_id});
        const said = [];
        for (const [who, on, name, typed] of [[dutch, "phone", "nl-worksheet", "10.5"], [f.worker, "desk", "worksheet", "10,5"]]) {
            const receipt = await f.receipt(board, 3);
            const p = await person(who, on);
            await p.receipt(receipt);
            await p.validate();
            said.push(await p.outside());
            await shot(p.page, `${name}-empty`);
            const row = (text) => p.page.locator(`.modal [name=question_ids] .o_data_row:has-text("${text}")`);
            await row("screws").locator("td[name=result]").click();
            const select = row("screws").locator("td[name=result] select");
            await row("screws").locator("td[name=result] :is(select, input)").first().waitFor();
            if (await select.count()) {
                await select.selectOption({value: '"pass"'});
            } else {
                await row("screws").locator("td[name=result] input").click();
                await p.page.click(".o_select_menu_item >> nth=0");
            }
            await row("depth").locator("td[name=answer]").click();
            await row("depth").locator("td[name=answer] input").fill(typed);
            await shot(p.page, name);
            said.push(await p.outside());
            await p.button("action_pass");
            await p.page.waitForSelector(".modal", {state: "detached"});
            const checks = await s.call("pan.quality.check", "search_read", [[["picking_id", "=", receipt]], ["state", "answers"]]);
            said.push(checks[0].state === "pass" && checks[0].answers[1].value === 10.5 ? "" : JSON.stringify(checks[0]));
            said.push(p.errors.join());
            await p.close();
        }
        return !said.join("") || said.join(" / ");
    });
    await check("Q55", "failed checks on a phone, in Dutch: all of a line is there, and the good ones go on", async () => {
        const door = await f.product("Door with a long name, oak, 88 by 211.5");
        await point(door, "Damage at the edges and the hinges");
        const receipt = await f.receipt(door, 10);
        const p = await person(dutch, "phone");
        await p.receipt(receipt);
        await p.validate();
        await p.button("action_fail");
        await p.page.waitForSelector(".modal .alert-danger:visible");
        await shot(p.page, "nl-failed-check");
        const first = await p.outside();
        await p.button("action_next");
        await p.page.waitForSelector(".modal [name=line_ids] .o_data_row");
        await p.settle(600);
        await shot(p.page, "nl-failed-checks");
        await p.page.click(".modal td[name=good_qty]");
        await p.page.fill(".modal td[name=good_qty] input", "6");
        await shot(p.page, "nl-failed-checks-good");
        const second = await p.outside();
        const text = await p.page.innerText(".modal [name=line_ids]");
        await p.button("action_rest");
        await p.page.waitForSelector(".modal", {state: "detached"});
        const done = await f.state("stock.picking", receipt);
        const whole = ["Damage at the edges", "Door with a long name", "Open"].every((one) => text.includes(one));
        const errors = p.errors.join();
        await p.close();
        return (!(first + second + errors) && whole && done === "done") || `${first} / ${second} / ${text} / ${done} / ${errors}`;
    });
    await check("Q56", "no error in the browser", () => u.errors.join(" | ") || true);
    await u.close();
};
