// Example consumer of the pushed JSON profile. Limit this page to the test network.
import {roomViewer} from "./viewer.mjs";

const warnings = new Map([["active", "on"], ["ok", "off"], ["disabled", "off"],
                          ["unavailable", "unavailable"]]);

export function decodePush(raw) {
    const s = JSON.parse(raw);
    const absent = s.co2_ppm === null && s.reading_time_ms === null;
    const reading = Number.isInteger(s.co2_ppm) && s.co2_ppm >= 0 && s.co2_ppm <= 65535 &&
                    Number.isSafeInteger(s.reading_time_ms) && s.reading_time_ms >= 0;
    const limit = s.threshold_ppm;
    const enabled = Number.isInteger(limit) && limit >= 400 && limit <= 5000;
    const warning = warnings.get(s.warning);
    if ((!absent && !reading) || !warning || (s.sensor === "ok" && !reading) ||
        !["waiting", "ok", "fault", "retrying"].includes(s.sensor) ||
        !["saved", "default", "error"].includes(s.threshold_source) ||
        !Number.isSafeInteger(s.storage_error) || typeof s.save_uncertain !== "boolean" ||
        (limit !== null && limit !== 0 && !enabled) ||
        ((s.sensor !== "ok" || limit === null) && warning !== "unavailable") ||
        (warning === "on" && !enabled)) {
        throw new Error("Invalid snapshot");
    }
    return {time: s.reading_time_ms, ppm: s.co2_ppm, limit: s.threshold_ppm,
            warning, sensor: s.sensor, source: s.threshold_source,
            storage: s.save_uncertain ? "uncertain" : s.storage_error ? "error" : "ok"};
}

export function label(status, snapshot) {
    if (!snapshot) return status;
    const reading = snapshot.ppm === null ? "no reading" :
        `${snapshot.ppm} ppm at ${snapshot.time} ms since boot`;
    if (status !== "ready") return `${status} · last report · ${reading}`;
    const limit = snapshot.limit === null ? "unknown" : `${snapshot.limit} ppm`;
    return `ready · ${snapshot.sensor} · ${reading} · limit ${limit} (${snapshot.source}) · ` +
           `storage ${snapshot.storage} · warning ${snapshot.warning}`;
}

export function mount(output) {
    const viewer = roomViewer({
        connect: () => new WebSocket("/ws"),
        decode: decodePush,
        display(status, snapshot) {
            output.textContent = label(status, snapshot);
        }
    });
    function visibility() {
        if (document.hidden) viewer.pause();
        else viewer.refresh();
    }
    document.addEventListener("visibilitychange", visibility);
    visibility();
    return () => {
        document.removeEventListener("visibilitychange", visibility);
        viewer.stop();
    };
}
