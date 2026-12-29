# Did the sensor deliver two readings?

[Research](README.md) · [Storage outcomes](Storage.md) · [Reconnecting viewers](Connections.md)

Six implementations of a room monitor received the same change. Four blind comparisons examined the results. All six counted fresh conversions correctly. Following a result through a failed write or a slow page exposed disagreements that the sensor tests missed.

## Two readings

At a threshold of 1,000 ppm, record 1,120 once. Deliver the same snapshot twice. A page should still show one qualifying reading. A second conversion of 1,120 should raise the warning. Advance the count at acquisition, then publish the decision. A lower reading clears it. A fault breaks the streak. A different confirmed limit starts a new streak. Reapplying the same limit leaves it alone.

With zero disabling warnings, test the first boot and a sensor fault too. The reference shows the warning as unavailable until a usable reading exists. A working sensor with zero as the limit can explicitly show disabled. The [encoder cases](Warning/format.cpp) use fixed inputs so this is a protocol check independent of physical timing.

## One owner

The dial sets 30%. A page that opened earlier asks for 90%. [The revised decision](Architecture/after/brightness.hpp) rejects the old revision, even if the dial moved away and back. A valid repeat keeps its revision. This comparison spans one boot. A client spanning reset also needs a boot identity.

Run `./Research/Architecture/check.sh` to drive the same cases through a free function, an owner object and a queued service. In the [C6 objects](Architecture/c6.csv), the revised direct function and class used 8 B of static storage each, with 108 and 118 B of text. The three queued variants each used 48 B of static storage. Choose where outstanding edits wait before pricing the alternatives.

## Refused work

In two host replays the HTTP work queue refused a post. A subsequent conversion cleared the alert before the page could see it. [This owner](Latest/latest.cpp) schedules its own wakeup. In simulated time a refusal at 2 ms retries at 12 ms, even if the sampler goes quiet. While the worker sends revision 1, revisions 2 and 3 arrive. Both 1 and 3 say on, so comparing just the Boolean misses the change.

Run `./Research/Latest/check.sh`. Its controls remove the retry, skip the revision check, change expiry or accept a previous session’s failure. Each must fail the intended assertion. A display can skip revision 2. Keep a history if every transition matters.

## Counting losses

The [cross-core exercise](Board/main/delivery.cpp) sent 100 equal values numbered 17 through 116 through a four-item queue. An independent channel carried the exclusive end of 117.

| Forced pause | Delivered | What the local recorder saw |
| --- | ---: | --- |
| None | 100 | Finished |
| Twelve offers in the middle | 92 | Finished |
| Last ten offers | 94 | Still waiting because the finish was refused too |

A clean local finish can hide upstream loss. Count offers and admissions at the first queue that can refuse work. Deliver completion independently when a full queue is part of the test.
