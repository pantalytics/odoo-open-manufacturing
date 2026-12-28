/**
 * The worksheets of the order that is open, in memory: a tablet that loses its network halfway still shows them. A
 * file that did not come is asked again the next time.
 */
export class FileCache {
    /**
     * @param {(url: string) => Promise<ArrayBuffer>} read
     * @param {number} size how many are kept; the one that was used longest ago goes first
     */
    constructor(read, size = 10) {
        Object.assign(this, { read, size, files: new Map() });
    }

    get(url) {
        const file = this.files.get(url) || this.read(url);
        this.files.delete(url);
        this.files.set(url, file);
        file.catch(() => this.files.get(url) === file && this.files.delete(url));
        for (const old of [...this.files.keys()].slice(0, Math.max(this.files.size - this.size, 0))) {
            this.files.delete(old);
        }
        return file;
    }

    /** Get these while there is network. */
    prepare(urls) {
        return Promise.allSettled(urls.map((url) => this.get(url)));
    }
}

export async function readFile(url) {
    const answer = await fetch(url);
    if (!answer.ok) {
        throw new Error(String(answer.status));
    }
    return answer.arrayBuffer();
}

export const worksheets = new FileCache(readFile);
