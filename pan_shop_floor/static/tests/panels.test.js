import { expect, test } from "@odoo/hoot";
import { click, queryOne } from "@odoo/hoot-dom";
import { advanceTime, animationFrame } from "@odoo/hoot-mock";
import { Component, xml } from "@odoo/owl";
import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import { mountWithCleanup } from "@web/../tests/web_test_helpers";
import { Panel } from "@pan_shop_floor/app/panels";

// What every screen of Odoo asks for.
defineMailModels();

test("the second tap of a finger is not one on the button of the panel", async () => {
    class Parent extends Component {
        static components = { Panel };
        static props = ["*"];
        static template = xml`<Panel title="'How many made?'" close="() => {}"><button name="confirm">Done</button></Panel>`;
    }
    await mountWithCleanup(Parent);
    const takesTaps = () => getComputedStyle(queryOne("button[name=confirm]")).pointerEvents !== "none";
    expect(takesTaps()).toBe(false);
    await advanceTime(400);
    await animationFrame();
    expect(takesTaps()).toBe(true);
    await click("button[name=confirm]");
});
