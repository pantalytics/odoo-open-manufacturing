// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// The shop floor on a bad day: no network, two tablets, somebody else's login.
const {BASE, Session, check} = require("./lib.cjs");
const {floor} = require("./floor.cjs");

module.exports = async ({f, shot}) => {
    const s = f.admin;
    const u = await floor(f.operator.login);
    const {page} = u;
    // An operator whose time runs is asked about it at the next start: every check begins with nobody at work.
    const stop = async () => {
        const open = await s.call("mrp.workcenter.productivity", "search", [[["date_end", "=", false]]]);
        const now = new Date().toISOString().slice(0, 19).replace("T", " ");
        await s.call("mrp.workcenter.productivity", "write", [open, {date_end: now}]);
    };
    const shelf = async () => {
        await stop();
        return f.order(f.shelf, 5);
    };
    const lines = (workorder) => s.count("mrp.workcenter.productivity", [["workorder_id", "=", workorder]]);

    await check("N01", "no network: all of it waits, nothing is green, booked in order after", async () => {
        await stop();
        const table = await f.order(f.table, 2);
        await u.order(table.workorders[0]);
        await u.away();
        await u.press("start");
        await u.step("confirm");
        await u.type("120");
        await u.step("confirm");
        await u.step("pass");
        await u.picture();
        await page.waitForSelector(".o_pan_floor_photo");
        await u.step("confirm");
        await u.press("done");
        await u.confirm();
        await page.waitForTimeout(600);
        await shot(page, "no-network");
        const green = await page.locator(".o_pan_floor .text-success, .o_pan_floor .alert-success, .o_pan_floor .text-bg-success").count();
        const foot = await u.foot();
        const before = await s.get("mrp.workorder", table.workorders[0], "state");
        await u.back();
        await page.waitForSelector(".o_pan_floor_foot .alert-success", {timeout: 30000});
        const after = await s.get("mrp.workorder", table.workorders[0], "state");
        return (green === 0 && foot.includes("Waiting") && before !== "done" && after === "done") || `${green} green, ${foot}, ${before}, ${after}`;
    });
    await check("N02", "the answer is lost after it was booked: booked once", async () => {
        const {workorders} = await shelf();
        await u.order(workorders[0]);
        let lost = 0;
        await page.route("**/pan.shop.floor/run", async (route) => {
            if (!lost++) {
                await route.fetch();
                return route.abort("connectionreset");
            }
            return route.continue();
        });
        await u.press("scrap");
        await page.click(".o_pan_floor_sheet .btn-light.btn-lg");
        await u.confirm();
        await u.booked();
        await page.unroute("**/pan.shop.floor/run");
        const scraps = await s.count("stock.scrap", [["workorder_id", "=", workorders[0]]]);
        return (lost > 1 && scraps === 1) || `${lost} sent, ${scraps} scraps`;
    });
    await check("N03", "the browser closes while offline: sent when it opens again", async () => {
        const {workorders} = await shelf();
        await u.order(workorders[0]);
        await u.away();
        await u.press("start");
        await page.waitForTimeout(200);
        await page.goto("about:blank");
        await u.back();
        if (await lines(workorders[0])) {
            return "sent before it was back";
        }
        await u.go("odoo");
        await page.waitForTimeout(1500);
        return (await lines(workorders[0])) === 1;
    });
    await check("N04 N05", "two tablets: the second is told, nothing is booked twice", async () => {
        const {workorders} = await shelf();
        const other = await floor(f.operator2.login);
        await u.order(workorders[0]);
        await other.order(workorders[0]);
        await u.press("done");
        await other.press("done");
        await u.type("4");
        await u.confirm();
        await u.booked();
        await other.type("5");
        await other.confirm();
        await other.booked();
        const said = (await other.refused()).join();
        await shot(other.page, "refused");
        await other.close();
        const made = await s.get("mrp.workorder", workorders[0], "qty_produced");
        return (made === 4 && said.includes("Operator")) || `${made}, ${said}`;
    });
    await check("N06", "cancelled in the office: refused and readable until dismissed", async () => {
        const {id, workorders} = await shelf();
        await u.order(workorders[0]);
        await s.call("mrp.production", "action_cancel", [[id]]);
        await u.press("start");
        await page.waitForSelector(".o_pan_floor_refused");
        await u.booked();
        await page.waitForTimeout(500);
        const told = (await u.refused()).length;
        await page.reload();
        await page.waitForSelector(".o_pan_floor_refused");
        await page.click(".o_pan_floor_refused button");
        await page.waitForTimeout(200);
        const left = await u.refused();
        return (told === 1 && !left.length) || `${told} told, left: ${left.join()}`;
    });
    await check("N07", "another login on the tablet: shown, not sent in the wrong name", async () => {
        const {workorders} = await shelf();
        await u.order(workorders[0]);
        await page.route("**/pan.shop.floor/run", (route) => route.abort());
        await u.press("start");
        await page.waitForTimeout(300);
        await page.goto("about:blank");
        await page.unroute("**/pan.shop.floor/run");
        const logIn = async (login) => {
            await u.context.clearCookies();
            const session = await new Session().login(login);
            const cookies = Object.entries(session.cookies).map(([name, value]) => ({name, value, url: BASE}));
            await u.context.addCookies(cookies);
            await u.go("odoo/shop-floor");
            await page.waitForTimeout(1000);
        };
        await logIn(f.operator2.login);
        const said = await page.innerText(".o_pan_floor_status");
        const wrong = await lines(workorders[0]);
        await logIn(f.operator.login);
        return (wrong === 0 && said.includes("Operator") && (await lines(workorders[0])) === 1) || `${wrong}, ${said}`;
    });
    await check("N08", "session ended: the tap stays and goes out after signing in", async () => {
        const {workorders} = await shelf();
        await u.order(workorders[0]);
        const cookies = await u.context.cookies();
        await u.context.clearCookies();
        await u.press("start");
        await page.waitForSelector(".o_pan_floor_status >> text=Session expired");
        await shot(page, "session");
        await u.context.addCookies(cookies);
        await u.booked();
        return (await lines(workorders[0])) === 1;
    });
    await check("N09", "ten taps on a slow line: once", async () => {
        const {workorders} = await shelf();
        await u.order(workorders[0]);
        await page.route("**/pan.shop.floor/run", async (route) => {
            await new Promise((resolve) => setTimeout(resolve, 800));
            await route.continue();
        });
        await u.press("scrap");
        await page.click(".o_pan_floor_sheet .btn-light.btn-lg");
        await page.waitForSelector(".o_pan_floor_sheet button[name=confirm]");
        await page.evaluate(() => {
            const button = document.querySelector(".o_pan_floor_sheet button[name=confirm]");
            for (let tap = 0; tap < 10; tap++) {
                button.click();
            }
        });
        await u.booked();
        await page.unroute("**/pan.shop.floor/run");
        const scraps = await s.count("stock.scrap", [["workorder_id", "=", workorders[0]]]);
        return scraps === 1 || `${scraps} scraps`;
    });
    await check("N20", "a double tap on Done of a phone: asked how many, nothing booked", async () => {
        const {workorders} = await shelf();
        const before = page.viewportSize();
        await page.setViewportSize({width: 390, height: 844});
        await u.order(workorders[0]);
        await page.locator(".o_pan_floor_foot button[name=done]").dblclick({delay: 20});
        await page.waitForTimeout(800);
        const asked = await page.locator(".o_pan_floor_sheet button[name=confirm]").count();
        const state = await s.get("mrp.workorder", workorders[0], "state");
        await page.setViewportSize(before);
        return (asked === 1 && state !== "done") || `${asked}, ${state}`;
    });
    await check("N00", "no error in the browser besides the network", () => {
        const real = u.errors.filter((text) => !/Failed to load resource|ERR_|\/pan.shop.floor\//.test(text));
        return real.join(" | ") || true;
    });
    await u.close();
};
