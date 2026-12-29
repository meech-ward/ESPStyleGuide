import assert from "node:assert/strict";
import {test} from "node:test";
import {decoder, overlap, pauses} from "./captures.mjs";
import {decodePush, label, mount} from "./panel.mjs";
import {roomViewer} from "./viewer.mjs";

// Keep the callbacks callable after close and cancellation. A queued callback
// can run after the owner has selected a new socket or made a new request.
function setup(app, frames, failedStarts = 0) {
    const screens = [];
    const sockets = [];
    let timer;
    const clock = {
        setTimeout(fire, ms) {
            assert.equal(timer, undefined, "second timer scheduled");
            timer = {fire, ms};
            return timer;
        },
        clearTimeout(id) {
            if (timer === id) timer = undefined;
        }
    };
    function advance(ms) {
        assert.equal(timer.ms, ms);
        const {fire} = timer;
        timer = undefined;
        fire();
    }
    function connect() {
        if (failedStarts > 0) {
            --failedStarts;
            throw new Error("connection failed");
        }
        const socket = {
            closed: false,
            queries: 0,
            send(text) { assert.equal(text, "?"); ++this.queries; },
            close() { this.closed = true; },
            deliver(frame) { this.onmessage({data: frame.raw}); }
        };
        sockets.push(socket);
        return socket;
    }
    const viewer = roomViewer({
        clock, connect, poll: app === "poll",
        decode: app === "poll" ? decoder(frames) : decodePush,
        display(status, value) { screens.push({status, value}); }
    });
    viewer.refresh();
    return {viewer, sockets, screens, advance, get timer() { return timer; },
            get screen() { return screens.at(-1); }};
}

test("resuming the same socket can deliver an older state", () => {
    let runs = 0;
    for (const {app, initial, fresh, resumed, seconds} of pauses()) {
        const run = setup(app, [initial, ...resumed]);
        const socket = run.sockets[0];
        socket.onopen();
        socket.deliver(initial);
        const alerts = [];
        for (const row of resumed) {
            if (app === "poll") run.advance(1000);
            socket.deliver(row);
            const state = run.screen.value;
            assert.equal(state.warning, row.warning);
            assert.equal(state.time, row.reading_ms);
            alerts.push(state.warning);
        }
        const lag = fresh.reading_ms - resumed[0].reading_ms;
        assert.equal(fresh.warning, "on");
        if (app === "push") {
            assert.deepEqual(alerts.slice(0, 3), ["off", "off", "on"]);
            assert.equal(lag, seconds === 18 ? 9529 : 9530);
        } else {
            assert.equal(alerts[0], "on");
            assert.ok(lag < 0);
            assert.equal(socket.queries, resumed.length + 1);
        }
        console.log(`${app} ${seconds}s · first resumed ${alerts[0]} · second minus resumed ${lag} ms`);
        run.viewer.stop();
        ++runs;
    }
    assert.equal(runs, 6);
});

test("refresh ignores every old frame, including ones newer than the replacement", () => {
    for (const {app, initial, fresh, resumed} of pauses()) {
        const run = setup(app, [initial, fresh, ...resumed]);
        const [old] = run.sockets;
        old.onopen();
        old.deliver(initial);
        const pending = run.timer;
        run.viewer.pause();
        assert.equal(run.screen.status, "paused");
        assert.equal(old.closed, true);
        run.viewer.refresh();
        const replacement = run.sockets[1];
        replacement.onopen();
        old.deliver(resumed[0]);
        assert.equal(run.screen.status, "refreshing", "old frame ended refresh");
        replacement.deliver(fresh);
        assert.equal(run.screen.value.time, fresh.reading_ms);
        assert.equal(run.screen.value.warning, "on");
        const count = run.screens.length;
        const queries = old.queries;
        for (const frame of resumed) old.deliver(frame);
        pending.fire();
        old.onopen();
        old.onerror();
        old.onclose();
        assert.equal(run.screens.length, count, "old callback changed panel");
        assert.equal(old.queries, queries, "cancelled poll sent another request");
        assert.equal(replacement.closed, false);
        run.viewer.stop();
    }
});

test("old close during takeover and old retry after a manual refresh", () => {
    for (const app of ["poll", "push"]) {
        const frames = overlap(app);
        const [old, joined, disabled] = frames;
        const run = setup(app, frames);
        const [first] = run.sockets;
        first.onopen();
        first.deliver(old);
        first.close = () => first.onclose();  // Force synchronous completion.
        run.viewer.refresh();
        const second = run.sockets[1];
        second.onopen();
        second.deliver(joined);
        assert.equal(run.screen.value.warning, "on");
        second.onerror();
        const retry = run.timer;
        second.onclose();
        assert.equal(run.timer, retry);
        assert.equal(run.screen.status, "retrying");
        run.viewer.refresh();
        const third = run.sockets[2];
        third.onopen();
        third.deliver(disabled);
        retry.fire();
        second.deliver(joined);
        first.deliver(old);
        assert.equal(run.sockets.length, 3);
        assert.equal(run.screen.value.limit, 0);
        assert.equal(run.screen.value.warning, "off");
        run.viewer.stop();
    }
});

test("retry delay resets on valid data and stop cancels retries", () => {
    const frames = overlap("push");
    const run = setup("push", frames, 1);
    assert.equal(run.screen.status, "retrying");
    run.advance(1000);
    for (const delay of [2000, 4000, 8000, 8000]) {
        const socket = run.sockets.at(-1);
        socket.onopen();
        assert.equal(run.screen.status, "refreshing");
        run.advance(6000);
        assert.equal(socket.closed, true);
        run.advance(delay);
    }
    const current = run.sockets.at(-1);
    current.onopen();
    const openTimeout = run.timer;
    current.deliver(frames[1]);
    openTimeout.fire();
    assert.match(label(run.screen.status, run.screen.value), /warning on/);
    assert.throws(() => decodePush("{}"));
    const invalid = {...JSON.parse(frames[1].raw), reading_time_ms: null};
    current.deliver({raw: JSON.stringify(invalid)});
    assert.equal(run.timer.ms, 1000);
    assert.equal(run.screen.status, "retrying");
    assert.match(label(run.screen.status, run.screen.value), /last report/);
    assert.doesNotMatch(label(run.screen.status, run.screen.value), /warning/);
    const retry = run.timer;
    const count = run.sockets.length;
    run.viewer.stop();
    retry.fire();
    current.deliver(frames[0]);
    run.viewer.refresh();
    assert.equal(run.timer, undefined);
    assert.equal(run.sockets.length, count);
    assert.deepEqual(run.screen, {status: "stopped", value: null});
});

test("poll send failure, push silence and pause during backoff", () => {
    for (const app of ["poll", "push"]) {
        const frames = overlap(app);
        const run = setup(app, frames);
        const [socket] = run.sockets;
        socket.onopen();
        socket.deliver(frames[1]);
        socket.send = () => { throw new Error("send failed"); };
        run.advance(app === "poll" ? 1000 : 30000);
        assert.equal(run.screen.status, "retrying");
        const pending = run.timer;
        run.viewer.pause();
        pending.fire();
        assert.equal(run.sockets.length, 1);
        assert.equal(run.timer, undefined);
        run.viewer.stop();
    }
});

test("an application response can report a sensor fault or no reading on a new boot", () => {
    const frames = overlap("push");
    const run = setup("push", frames);
    const [socket] = run.sockets;
    socket.onopen();
    socket.deliver(frames[1]);
    const changed = JSON.parse(frames[1].raw);
    Object.assign(changed, {sensor: "fault", sensor_error: -7, warning: "unavailable"});
    socket.deliver({raw: JSON.stringify(changed)});
    assert.match(label(run.screen.status, run.screen.value), /ready · fault .*warning unavailable/);
    assert.equal(run.screen.value.time, frames[1].reading_ms);
    run.viewer.refresh();
    const replacement = run.sockets[1];
    replacement.onopen();
    Object.assign(changed, {sensor: "waiting", sensor_error: 0, seq: null, rev: 1,
                            co2_ppm: null, reading_time_ms: null});
    replacement.deliver({raw: JSON.stringify(changed)});
    assert.match(label(run.screen.status, run.screen.value), /ready · waiting · no reading/);
    assert.equal(run.screen.value.time, null);
    run.viewer.stop();
});

test("repeated page visibility changes keep one selected reader and end on unmount", () => {
    const frames = overlap("push");
    const sockets = [];
    const page = new EventTarget();
    const output = {};
    const previous = globalThis.WebSocket;
    globalThis.document = page;
    globalThis.WebSocket = class {
        constructor(path) {
            assert.equal(path, "/ws");
            sockets.push(this);
        }
        close() { this.closed = true; }
    };
    const unmount = mount(output);
    try {
        for (let i = 0; i < 100; ++i) {
            const old = sockets.at(-1);
            page.hidden = true;
            page.dispatchEvent(new Event("visibilitychange"));
            assert.equal(old.closed, true);
            page.hidden = false;
            page.dispatchEvent(new Event("visibilitychange"));
            const active = sockets.at(-1);
            active.onopen();
            assert.match(output.textContent, /^refreshing/);
            active.onmessage({data: frames[1].raw});
            old.onmessage({data: frames[0].raw});
            old.onclose();
            assert.match(output.textContent, /warning on$/);
        }
    } finally {
        unmount();
        page.dispatchEvent(new Event("visibilitychange"));
        globalThis.WebSocket = previous;
        delete globalThis.document;
    }
    assert.equal(output.textContent, "stopped");
    assert.equal(sockets.length, 101);
    assert.ok(sockets.every(socket => socket.closed));
});
