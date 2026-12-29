# What if the receiver saves a reading and the reply never arrives?

Run `python3 Examples/AirStation/History/check.py` from the workspace root. This host test uses Python's standard library, a temporary SQLite file and a local socket pair for replies.

The receiver commits a synthetic CO₂ reading, closes the database and drops the reply. A retry opens the database again. The same device, boot and sequence with the same value gets an acknowledgement. A conflicting value gets rejected. A new sequence, boot or device keeps its own row even at the same CO₂ level.

The host test opens no network port. The [SCD40 experiment](scd40/README.md) repeats the lost reply over Wi-Fi with an ESP sender, a second ESP polling the latest reading and a Pi saving the history. The Wi-Fi client uses one database per board and keys rows by boot and sequence. Replaying a retry cannot establish durability across power loss.
