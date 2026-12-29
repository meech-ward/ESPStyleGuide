# Why I use these defaults

[Ten-minute guide](../STYLE_GUIDE.md) · [Hardware](../Hardware/README.md) · [Firmware](../Examples/README.md)

I start with one concrete choice. A caller can handle a failed read with a status code or with `std::expected`. Do they return the same answer for a missing key? Does the cost change if I leave the storage handle open? [The S3 measurements](Performance.md#timed-on-s3) give different answers for different workloads.

| Question | Start here |
| --- | --- |
| Which C++ features work for a real caller? | [Modules, construction, formatting and SDK handles](Language.md) |
| How much does a clearer result cost? | [Linked image sizes, S3 timings and measured RAM](Performance.md) |
| Which of two writers wins? Which readings count? | [One owner and two readers](Delivery.md) |
| Can the device report a failed save and still restore it? | [Interrupted NVS writes and a lost confirmation](Storage.md) |
| Can a successful read contain mixed values? | [BLE fragments and WebSocket ownership](Connections.md) |
| Did the archive keep up? | [Sensor recovery, retries and full queues](Trials.md) |

## Repeat the checks

Run `./Research/check.sh` from the repository root with Bash, a C++26 host compiler, Node.js with its test runner and Python 3. This checks conversions, retries, BLE fragments, saved edits, frame sizing, browser state with simulated callbacks and three sets of recorded S3 results. It opens no serial ports. Individual chapters separate host tests, cross-compilation, emulation and physical measurements. Numbers identify specific builds and workloads.

For a new decision, write down one caller, its failure case and a result that would change the decision. Keep the inputs the same across variants. A passing replay checks recorded evidence. Repeat live tests after changing the device or workload before promising a deadline.

## Dedicated security review

Keep these experiments on an isolated test network with synthetic or non-sensitive data. Before using private media, real accounts, remote controls or externally accessible services, document who may read, change and confirm each value. Identify the owner of enrollment and revocation, including after restart. Verify the shipping adapters and their device configuration against that contract. A successful connection alone leaves application permissions untested.

Start with [the device security chapter](../Idf/Security.md). Record the tested image, peer roles, data classification and remaining assumptions separately for each transport. Keep operator details and private credentials out of shared results.
