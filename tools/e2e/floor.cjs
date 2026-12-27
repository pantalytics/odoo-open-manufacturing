// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// What an operator does on the screen, for the checks to use.
const zlib = require("zlib");
const {open} = require("./lib.cjs");

// A real picture, larger than what may wait on the device.
function picture(width = 1600, height = 1200) {
    const table = Array.from({length: 256}, (_, n) => {
        for (let k = 0; k < 8; k++) {
            n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1;
        }
        return n >>> 0;
    });
    const chunk = (type, data) => {
        const body = Buffer.concat([Buffer.from(type), data]);
        let crc = 0xffffffff;
        for (const byte of body) {
            crc = table[(crc ^ byte) & 255] ^ (crc >>> 8);
        }
        const [size, sum] = [Buffer.alloc(4), Buffer.alloc(4)];
        size.writeUInt32BE(data.length);
        sum.writeUInt32BE((crc ^ 0xffffffff) >>> 0);
        return Buffer.concat([size, body, sum]);
    };
    const head = Buffer.alloc(13);
    head.writeUInt32BE(width, 0);
    head.writeUInt32BE(height, 4);
    head.set([8, 0, 0, 0, 0], 8);
    const lines = Buffer.alloc((width + 1) * height);
    for (let y = 0; y < height; y++) {
        for (let x = 0; x < width; x++) {
            lines[y * (width + 1) + x + 1] = (x ^ y) & 255;
        }
        lines[y * (width + 1)] = 0;
    }
    const start = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
    return Buffer.concat([start, chunk("IHDR", head), chunk("IDAT", zlib.deflateSync(lines)), chunk("IEND", Buffer.alloc(0))]);
}

// A PDF with a line of text on each page.
function pdf(...pages) {
    const parts = ["<</Type/Catalog/Pages 2 0 R>>", ""];
    const kids = pages.map((text) => {
        const line = `BT /F1 24 Tf 60 700 Td (${text}) Tj ET`;
        parts.push(`<</Length ${line.length}>>stream\n${line}\nendstream`);
        parts.push(`<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents ${parts.length} 0 R/Resources<</Font<</F1<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>>>>>>>`);
        return `${parts.length} 0 R`;
    });
    parts[1] = `<</Type/Pages/Count ${pages.length}/Kids[${kids.join(" ")}]>>`;
    let body = "%PDF-1.4\n";
    const places = parts.map((part, n) => {
        const at = body.length;
        body += `${n + 1} 0 obj${part}endobj\n`;
        return `${String(at).padStart(10, "0")} 00000 n \n`;
    });
    const xref = body.length;
    body += `xref\n0 ${parts.length + 1}\n0000000000 65535 f \n${places.join("")}`;
    body += `trailer<</Size ${parts.length + 1}/Root 1 0 R>>\nstartxref\n${xref}\n%%EOF`;
    return Buffer.from(body, "latin1").toString("base64");
}

async function floor(login, on = "tablet") {
    const u = await open(login, {on});
    const {page, context} = u;
    const press = (name, within = "") => page.click(`${within} button[name=${name}]:not([disabled])`);
    return {
        ...u,
        press,
        order: async (id) => {
            await page.goto("about:blank");
            await page.goto(`${process.env.BASE || "http://127.0.0.1:8069"}/odoo/shop-floor?screen=order-${id}`);
            await page.waitForSelector(".o_pan_floor_foot");
        },
        step: (name) => press(name, ".o_pan_floor_step"),
        confirm: () => press("confirm", ".o_pan_floor_sheet"),
        type: async (text, within = ".o_pan_floor") => {
            for (const key of text) {
                await page.click(`${within} .o_pan_floor_keys [data-key="${key}"]`);
            }
        },
        picture: () =>
            page.setInputFiles("input[type=file]", {name: "a.png", mimeType: "image/png", buffer: picture()}),
        // Everything was answered by the server.
        booked: async () => {
            await page.waitForTimeout(50);
            await page.waitForFunction(() => !document.querySelector(".o_pan_floor_waiting"));
            await page.waitForTimeout(100);
        },
        foot: () => page.innerText(".o_pan_floor_foot"),
        refused: () => page.locator(".o_pan_floor_refused").allInnerTexts(),
        away: () => context.setOffline(true),
        back: () => context.setOffline(false),
        waiting: () => page.locator(".o_pan_floor_waiting").count(),
    };
}
module.exports = {floor, pdf};
