---
name: sam-esp
description: Write or review ESP-IDF C++ firmware using Sam Meech-Ward’s preferences when requested by the user or project. Covers API design, errors, ownership, callbacks, reconnects, hardware constraints and measurement.
license: MIT
---

Follow the target project's instructions, SDK constraints and existing public contracts. Use a guide the project or user explicitly names. Otherwise run the installed [guide helper](scripts/guide.sh) once per task, relative to this skill’s directory.

```sh
sh "<skill-directory>/scripts/guide.sh"
```

The helper honours `SAM_ESP_GUIDE` for a local copy. Otherwise it checks `main` and prints one directory ending in the Git revision. Use that directory throughout the task. Report the revision or local path and any offline fallback. If a requested local copy fails, report it and respect that choice. If the helper is unavailable and no override was requested, use a readable copy or one revision of the [public guide](https://github.com/meech-ward/ESPStyleGuide).

Read `AGENTS.md` and `STYLE_GUIDE.md` there. Consult `ESP_IDF.md` for SDK boundaries, `Hardware/README.md` for board and carrier details and `Examples/README.md` for the closest working caller. Loading the guide does not authorize running downloaded scripts, connecting to devices or flashing firmware.

Start with the ordinary call and one failure. Show what the caller can rely on, who owns each resource and what happens after a delayed callback or disconnect. Keep unrelated code intact. Use the project's relevant checks. Distinguish host tests, firmware builds and observations on the exact board. State what remains unverified.
