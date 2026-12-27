import { expect, getFixture, test } from "@odoo/hoot";
import { advanceTime } from "@odoo/hoot-mock";
import { holdButtons } from "@pan_quality/quality_dialog";

test("the buttons wait until a double click is over", async () => {
    const modal = getFixture();
    modal.innerHTML = `<div class="modal-footer"><button id="pass">Pass</button><button id="off" disabled="1">Off</button></div>`;
    const [pass, off] = modal.querySelectorAll("button");
    pass.addEventListener("click", () => expect.step("click"));
    pass.focus();
    holdButtons(modal);
    pass.click();
    await advanceTime(400);
    pass.click();
    expect.verifySteps([]);
    await advanceTime(200);
    pass.click();
    expect.verifySteps(["click"]);
    expect(off.disabled).toBe(true);
    expect(pass).toBeFocused();
});
