import {readFileSync} from "node:fs";

const frames = JSON.parse(readFileSync(new URL("frames.json", import.meta.url), "utf8"));
export function pauses() { return frames.pauses; }
export function overlap(name) { return frames.overlap[name]; }

// Decode only the polling frames included with this test.
export function decoder(frames) {
    const known = new Map(frames.map(({raw, reading_ms, co2, warning, limit}) =>
        [raw, {time: reading_ms, ppm: co2, warning, limit}]));
    return data => {
        if (!known.has(data)) throw new Error("Unknown frame");
        return known.get(data);
    };
}
