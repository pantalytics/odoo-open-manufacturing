import { Component, onMounted, onWillUnmount, onWillUpdateProps, useEffect, useRef, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { loadPDFJSAssets } from "@web/core/utils/pdfjs";
import { patch } from "@web/core/utils/patch";
import { Order, Step } from "@pan_shop_floor/app/order";
import { worksheets } from "./files";

/** A PDF, one page at a time, as wide as the step. Large buttons, and it goes on without network. */
export class Worksheet extends Component {
    static template = "pan_shop_floor_quality.Worksheet";
    static props = { url: String, page: Number };

    setup() {
        this.canvas = useRef("canvas");
        this.state = useState({ page: this.props.page, pages: 0, message: "", large: false });
        this.reload = () => this.state.message && this.load(this.props);
        onMounted(() => {
            browser.addEventListener("online", this.reload);
            this.load(this.props);
        });
        onWillUnmount(() => {
            browser.removeEventListener("online", this.reload);
            this.close();
        });
        onWillUpdateProps((next) => {
            if (next.url !== this.props.url) {
                this.load(next);
            }
        });
        useEffect(
            (page, pages, _large) => {
                if (pages) {
                    this.draw(page);
                }
            },
            () => [this.state.page, this.state.pages, this.state.large]
        );
    }

    close() {
        this.asked = null;
        this.file?.destroy();
        this.file = null;
    }

    async load({ url, page }) {
        this.close();
        const asked = (this.asked = {});
        Object.assign(this.state, { pages: 0, message: "" });
        let message = _t("No network");
        try {
            const [content] = await Promise.all([worksheets.get(url), loadPDFJSAssets()]);
            message = _t("This worksheet cannot be read.");
            // pdf.js takes what it gets: a copy, or the one in memory is empty the next time.
            const file = await globalThis.pdfjsLib.getDocument({ data: content.slice(0) }).promise;
            if (this.asked !== asked) {
                file.destroy();
                return;
            }
            this.file = file;
            Object.assign(this.state, { pages: file.numPages, page: Math.min(Math.max(page, 1), file.numPages) });
        } catch {
            if (this.asked === asked) {
                this.state.message = message;
            }
        }
    }

    async draw(number) {
        this.drawing?.cancel();
        const page = await this.file.getPage(number);
        const canvas = this.canvas.el;
        if (!canvas || number !== this.state.page) {
            return;
        }
        const width = canvas.clientWidth * (browser.devicePixelRatio || 1);
        const viewport = page.getViewport({ scale: width / page.getViewport({ scale: 1 }).width });
        Object.assign(canvas, { width: viewport.width, height: viewport.height });
        this.drawing = page.render({ canvasContext: canvas.getContext("2d"), viewport });
        await this.drawing.promise.catch(() => {}); // cancelled: another page was asked
    }

    turn(by) {
        this.state.page = Math.min(Math.max(this.state.page + by, 1), this.state.pages);
    }
}

Step.components = { ...Step.components, Worksheet };

patch(Order.prototype, {
    setup() {
        super.setup();
        useEffect(
            (urls) => {
                if (urls) {
                    loadPDFJSAssets().catch(() => {});
                    worksheets.prepare(urls.split(" "));
                }
            },
            () => [
                this.order.steps
                    .filter((step) => step.worksheet && step.blocks)
                    .map((step) => step.worksheet.url)
                    .join(" "),
            ]
        );
    },
});
