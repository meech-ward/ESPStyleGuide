# When the audio sender falls behind

Run `./check.sh` here with a C++26 host compiler. [AudioBuffer.cpp](AudioBuffer.cpp) sends a synthetic ramp through a four-slot FIFO. One thread advances two simulated schedules so every run encounters the same pauses. No microphone, network or SDK is involved.

At 16 kHz, 20 ms of mono signed 16-bit PCM takes 320 samples or 640 bytes. Four empty slots can absorb 80 ms of capture. The script reports the host size of those slots including sequence numbers and padding. The 2,560 bytes of PCM exclude bookkeeping and temporary blocks.

Each tick produces one block even while the sender stalls. When the sender resumes, it can take two blocks before each new arrival. A full queue drops the arriving block and counts the loss. After the final capture the sender drains every remaining block.

| Initial pause | Delivered samples | Lost samples | Where the loss shows up |
| --- | ---: | ---: | --- |
| 0 ms | 3,200 | 0 | Normal flow |
| 80 ms | 3,200 | 0 | Recovery at capacity |
| 140 ms | 2,240 | 960 | Sequence jumps from 3 to 7 |
| 200 ms | 1,280 | 1,920 | Last block is 3 and the exclusive end is 10 |

The check compares the exact block order and every sample. The producer assigns sequence numbers before enqueueing. Its final count travels outside the queue, so a full queue cannot hide the end. After draining, gaps plus trailing loss must equal the producer's drop count.

On a board, use a [task-safe handoff](../../ESP_IDF.md#handoff-between-contexts) between capture and sending. Measure DMA loss, actual send stalls, queue occupancy and task stack headroom under load. Compare captured samples with elapsed time at 16,000 samples per second. This model starts at the first offered block and stops at local delivery.
