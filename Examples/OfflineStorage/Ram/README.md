# A bounded history in RAM

Use [Ram](ram.hpp) for short backlogs that can disappear when the process restarts. The owner keeps a head index and a count in a fixed array. `oldest()` returns a copy. A matching acknowledgement advances the head in constant time. A full queue leaves existing entries alone.

The [comparison build](../Comparison/README.md) uses 128 slots. On the C6 that costs 5,128 bytes including indices. Each instance owns the entire array, so account for where you put it. A global object consumes static memory. A local array this size can exceed a task's stack.

Run `./Examples/OfflineStorage/check.sh` from the repository root for the [small wraparound test](check.cpp), including checks of the shared record encoding. On hardware the RAM build intentionally recovers zero pending entries after reset.
