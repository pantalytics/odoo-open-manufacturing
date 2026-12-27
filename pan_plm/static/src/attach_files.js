import { AttachmentUploadService } from "@mail/core/common/attachment_upload_service";
import { patch } from "@web/core/utils/patch";

/**
 * A file that is attached to a new version belongs to its change, so the answer to the upload takes it away from the
 * bill of materials on the screen. After a reload it is there again; this keeps it there.
 */
patch(AttachmentUploadService.prototype, {
    _processLoaded(thread, composer, { data }) {
        super._processLoaded(...arguments);
        if (thread?.model === "mrp.bom" && !composer) {
            thread.attachments.add(this.store["ir.attachment"].get(data.attachment_id));
        }
    },
});
