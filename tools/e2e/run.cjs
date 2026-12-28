// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// The apps in a real browser. Makes a factory of its own; needs admin/admin on a database that may be written to.
// Numbers are those of docs/SCENARIOS.md.
//   BASE=http://127.0.0.1:8069 DB=manufacturing node tools/e2e/run.cjs [floor] [tablet] [orders] [trouble] [quality] [dialogs] [steps] [plm] [people] [analysis] [maintenance]
// SHOTS=folder: also screenshots, at 1440, 1024 and 390 wide. ONLY="F01 F02": just those.
const {check, done, quit, SIZES} = require("./lib.cjs");
const {Factory} = require("./data.cjs");
const PARTS = ["floor", "tablet", "orders", "trouble", "quality", "dialogs", "steps", "plm", "people", "analysis", "maintenance"];

async function shot(page, name) {
    if (!process.env.SHOTS) {
        return;
    }
    const before = page.viewportSize();
    for (const size of Object.values(SIZES)) {
        await page.setViewportSize(size);
        await page.waitForTimeout(250);
        await page.screenshot({path: `${process.env.SHOTS}/${name}-${size.width}.png`});
    }
    await page.setViewportSize(before);
    await page.waitForTimeout(100);
}

(async () => {
    const parts = process.argv.slice(2).length ? process.argv.slice(2) : PARTS;
    const f = await new Factory().setup();
    for (const part of parts) {
        await require(`./flows_${part}.cjs`)({f, shot, check});
    }
    await quit();
    done();
})().catch(async (error) => {
    console.error(error);
    await quit();
    process.exit(1);
});
