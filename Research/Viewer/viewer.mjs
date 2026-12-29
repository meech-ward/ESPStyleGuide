// One panel, one selected connection, one pending timer. All callbacks
// including decode and display run synchronously on the same event loop.
export function roomViewer({connect, decode, display, poll = false, clock = globalThis}) {
    let socket = null;
    let timer = null;
    let last = null;
    let retryMs = 1000;
    let stopped = false;

    function cancelTimer() {
        if (timer) clock.clearTimeout(timer.id);
        timer = null;
    }

    function after(ms, action) {
        cancelTimer();
        const ticket = {};
        timer = ticket;
        ticket.id = clock.setTimeout(() => {
            if (timer !== ticket) return;
            timer = null;
            action();
        }, ms);
    }

    function retire() {
        cancelTimer();
        const old = socket;
        socket = null;   // Drop ownership before close can deliver a callback.
        old?.close();
    }

    function retry() {
        retire();
        after(retryMs, refresh);
        retryMs = Math.min(8000, retryMs * 2);
        display("retrying", last);
    }

    function refresh() {
        if (stopped) return;
        retire();
        try {
            socket = connect();
        } catch {
            return retry();
        }
        const selected = socket;
        const owned = handle => event => {
            if (socket !== selected) return;
            handle(event);
        };
        function request() {
            after(6000, retry);
            try {
                selected.send("?");
            } catch {
                retry();
            }
        }
        selected.onopen = owned(() => {
            if (poll) request();
        });
        selected.onerror = selected.onclose = owned(retry);
        selected.onmessage = owned(({data}) => {
            try {
                last = decode(data);
            } catch {
                return retry();
            }
            retryMs = 1000;
            if (poll) after(1000, request);
            else after(30000, retry);
            display("ready", last);
        });
        after(6000, retry);
        display("refreshing", last);
    }

    function pause() {
        if (stopped) return;
        retire();
        display("paused", last);
    }

    function stop() {
        if (stopped) return;
        stopped = true;
        retire();
        last = null;
        display("stopped", last);
    }

    return {refresh, pause, stop};
}
