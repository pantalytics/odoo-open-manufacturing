import { ConnectionAbortedError, ConnectionLostError } from "@web/core/network/rpc";

const WAITS = [1000, 2000, 5000, 10000];
const ATONCE = 10;
const DAY = 24 * 3600 * 1000;

let last = 0;

/** A number for a tap that no other tap has, and that sorts by the moment it was made. */
export function makeUid(now = Date.now()) {
    last = Math.max(last + 1, now);
    const noise = [...crypto.getRandomValues(new Uint8Array(9))];
    return `${last.toString(36)}-${noise.map((byte) => byte.toString(36).padStart(2, "0")).join("")}`;
}

// Two of these are two things that happened; only a finger that hits twice within this time is one.
const ADDS = ["scrap", "alert", "add_component", "add_byproduct", "add_workorder", "note"];
const TWICE = 2000;

/** Whether this tap is the one before it again: nothing else happened to the work order in between. */
function isSame(last, entry) {
    const what = ({ kind, operator, values }) => JSON.stringify([kind, operator, values]);
    return (
        Boolean(last) && what(last) === what(entry) && (!ADDS.includes(entry.kind) || entry.at - last.at < TWICE)
    );
}

/**
 * The taps that are not booked yet. Each is written on the device before anything else happens, is sent in the order
 * it was made, and goes away only when the server has answered for it. The server takes a number once, so sending
 * again after a lost answer is safe. A tap that was refused, or that needs an answer, stays until somebody read it.
 */
export class TapQueue {
    /**
     * @param {Object} options
     * @param {Storage} options.storage
     * @param {string} options.database
     * @param {number} options.userId
     * @param {string} options.userName
     * @param {(ops: Object[]) => Promise<Object>} options.send
     * @param {(answer: Object) => void} options.onAnswer
     * @param {() => void} options.onChange
     */
    constructor({ storage, database, userId, userName, send, onAnswer = () => {}, onChange = () => {} }) {
        Object.assign(this, { storage, userId, userName, send, onAnswer, onChange });
        this.root = `pan_shop_floor.${database}.tap.`;
        this.prefix = `${this.root}${userId}.`;
        this.entries = [];
        this.problems = [];
        this.others = []; // of somebody else who used this device: not ours to send
        this.offline = false;
        this.error = "";
        this.expired = false;
        this.unsafe = false;
        this.tries = 0;
        this.read();
    }

    read() {
        const found = [];
        for (let index = 0; index < this.storage.length; index++) {
            const key = this.storage.key(index);
            if (key?.startsWith(this.root)) {
                found.push(key);
            }
        }
        for (const key of found) {
            let entry;
            try {
                entry = JSON.parse(this.storage.getItem(key));
            } catch {
                continue;
            }
            if (!key.startsWith(this.prefix)) {
                this.others.push(entry);
            } else if (entry.problem) {
                this.problems.push(entry);
            } else {
                this.entries.push(entry);
            }
        }
        const order = (one, two) => one.at - two.at || (one.uid < two.uid ? -1 : 1);
        this.entries.sort(order);
        this.problems.sort(order);
    }

    keep(entry) {
        try {
            this.storage.setItem(this.prefix + entry.uid, JSON.stringify(entry));
        } catch {
            this.unsafe = true; // the device is full: it goes out from memory, and the screen says so
        }
    }

    drop(entry) {
        this.storage.removeItem(this.prefix + entry.uid);
    }

    of(workorder) {
        return this.entries.filter((entry) => entry.workorder === workorder);
    }

    /** One tap. The same tap again, right after it and while it waits, is one tap: a finger that hit twice. */
    push(kind, workorder, values = {}, { label = "", operator = null, at = Date.now() } = {}) {
        const uid = makeUid();
        const entry = { uid, kind, workorder, values, label, operator, at, user: this.userName };
        if (isSame(this.of(workorder).at(-1), entry)) {
            return Promise.resolve(false);
        }
        this.keep(entry);
        this.entries.push(entry);
        this.onChange();
        return this.flush();
    }

    /** Send what waits. Resolves when all of it was answered, or when that does not work now. */
    flush() {
        clearTimeout(this.timer);
        this.running ||= this.work().finally(() => {
            this.running = null;
            this.onChange();
        });
        return this.running;
    }

    batch() {
        const batch = [];
        for (const entry of this.entries.slice(0, ATONCE)) {
            batch.push(entry);
            if (entry.values.picture) {
                break; // large: one at a time
            }
        }
        return batch;
    }

    async work() {
        while (this.entries.length) {
            const batch = this.batch();
            const now = Date.now();
            const ops = batch.map((entry) => ({
                ...entry.values,
                uid: entry.uid,
                kind: entry.kind,
                workorder: entry.workorder,
                operator: entry.operator,
                age: Math.min(Math.max(now - entry.at, 0), DAY) / 1000,
            }));
            let answer;
            try {
                answer = await this.send(ops);
            } catch (error) {
                this.failed(error);
                return false;
            }
            Object.assign(this, { offline: false, error: "", expired: false, tries: 0 });
            this.settle(batch, answer);
            this.onChange();
        }
        return true;
    }

    failed(error) {
        const lost = error instanceof ConnectionLostError || error instanceof ConnectionAbortedError;
        this.offline = lost;
        this.expired = error.exceptionName === "odoo.http.SessionExpiredException";
        this.error = lost || this.expired ? "" : error.data?.message || error.message || String(error);
        clearTimeout(this.timer);
        this.timer = setTimeout(() => this.flush(), WAITS[Math.min(this.tries++, WAITS.length - 1)]);
    }

    settle(batch, answer) {
        const results = new Map(answer.results.map((result) => [result.uid, result]));
        for (const entry of batch) {
            const result = results.get(entry.uid);
            if (!result) {
                continue;
            }
            this.entries = this.entries.filter((other) => other !== entry);
            if (result.ok) {
                this.drop(entry);
            } else {
                delete entry.values.picture; // it was not taken; the text is what matters now
                entry.problem = { code: result.code, message: result.message, options: result.options };
                this.problems.push(entry);
                this.keep(entry);
            }
        }
        this.unsafe = this.unsafe && this.entries.length > 0;
        this.onAnswer(answer);
    }

    /** Somebody read it, or threw away a tap that waits. */
    dismiss(entry) {
        this.drop(entry);
        this.problems = this.problems.filter((other) => other !== entry);
        this.entries = this.entries.filter((other) => other !== entry);
        this.onChange();
    }

    /** Yes to a question of the server: the same tap again, of the same moment, with that yes. */
    answer(entry, key) {
        this.dismiss(entry);
        const { kind, workorder, values, label, operator, at } = entry;
        const yes = [...(values.yes || []), key];
        return this.push(kind, workorder, { ...values, yes }, { label, operator, at });
    }
}
