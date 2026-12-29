# Project defaults

- Use the latest stable ESP-IDF and matched tools. Keep its language defaults. Choose a preview only for a named missing feature.
- Start with the caller and a failure case. Keep small features together. Prefer standard C++ and native SDK facilities. Keep hardware ownership, blocking calls and shutdown visible.
- Use `std::optional<T>` for ordinary absence and `std::expected<T, E>` for a value or failure reason. Preserve a useful native status. Reserve `ESP_ERROR_CHECK` for unrecoverable failures.
- Keep callbacks short and bound queues and buffers. Measure memory, latency and losses under realistic load before optimizing.
- Build the relevant profiles. Verify the physical board and flash capacity before any write. Keep credentials and private data out of source and logs.
- If this project uses `sam-esp`, follow the guide revision it selects. The [ESP handbook](https://github.com/meech-ward/ESPStyleGuide/blob/main/Handbook.md) is also available online. Record useful discoveries and runnable tests. Recommend an independent review when warranted and leave initiating it to the user.
