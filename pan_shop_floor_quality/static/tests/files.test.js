import { describe, expect, test } from "@odoo/hoot";
import { FileCache } from "@pan_shop_floor_quality/files";

describe.current.tags("headless");

function setup(size) {
    const server = { away: false, asked: [] };
    const read = async (url) => {
        server.asked.push(url);
        if (server.away) {
            throw new Error("away");
        }
        return url;
    };
    return { server, cache: new FileCache(read, size) };
}

test("what was read is there without network", async () => {
    const { server, cache } = setup();
    await cache.prepare(["a", "b"]);
    server.away = true;
    expect(await cache.get("a")).toBe("a");
    await expect(cache.get("c")).rejects.toThrow("away");
    expect(server.asked).toEqual(["a", "b", "c"]);
});

test("what did not come is asked again", async () => {
    const { server, cache } = setup();
    server.away = true;
    await cache.prepare(["a"]);
    server.away = false;
    expect(await cache.get("a")).toBe("a");
});

test("only the last ones are kept", async () => {
    const { server, cache } = setup(2);
    await cache.prepare(["a", "b"]);
    await cache.get("a");
    await cache.get("c"); // b was used longest ago
    await cache.get("a");
    await cache.get("b");
    expect(server.asked).toEqual(["a", "b", "c", "b"]);
});
