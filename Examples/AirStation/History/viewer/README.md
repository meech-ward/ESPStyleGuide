# Read a receiver's sample history

Start with the [failure and recovery run](../../../Control/Wifi/Recovery/Run2/history.html). The Pi stored all five sample IDs on the C6 sender's boot. Two deliberately failed batches also left four requests without readings. [Both trials](../../../Control/Wifi/Recovery/README.md) used a real SCD40 and injected read errors. The [simulated SCD4x](simulated.html) shows the same distinction after a different fault on a host.

Open the [SCD40 report](scd40.html) to see readings from a physical sensor. Sequences 19–22 are blank. The [paired experiment](../scd40/README.md) shows how all four still reached the display while the history queue was full. The [next 66 readings](scd40-followup.html) include a separate Wi-Fi disconnect. The Pi recovered all six readings in that final batch.

Open [the saved receiver recovery report](recovery.html) in a browser. The HTML contains only the selected boot and sequence window. The chart, table, keyboard controls and CSV export work offline with JavaScript enabled.

The 14 December 2026 capture uses **generated measurements** from the XIAO ESP32-C6. The Raspberry Pi saved the rows with the [Wi-Fi receiver](../../../Control/Wifi/exercise.py). The first 60 samples included a deliberate Wi-Fi interruption and an offline receiver. The Pi stored 15 samples from that batch. Sequences 271–315 are absent. The next batch started at 325 and the Pi stored all 150. Those boundaries come from the capture log. The database alone cannot establish why a reading is missing.

For a longer comparison, select [six slots](six-slots.html) or [sixteen slots](sixteen-slots.html). Each shows a separate 1,800-reading run on the S3 Plus under concurrent display polling. The [experiment](../../../Control/Wifi/README.md#sizing-the-history-queue) includes a controlled delay test. The two long runs saw different network conditions.

## Make a report

Use Python 3 with the standard library. Keep the receiver's SQLite file with `--db` and use a separate file per board. Save the boot token and the expected first sequence and count from the run. From the workspace root, substitute your SQLite path and boot token in these commands.

```sh
viewer=Examples/AirStation/History/viewer
python3 "$viewer/report.py" readings.sqlite --list
python3 "$viewer/report.py" readings.sqlite --boot f5bafa247005b4cd \
    --first 265 --last 474 --recovery-start 325 --source generated -o report.html
python3 -B "$viewer/test_report.py"
```

- `--list` reports the first and last **stored** sequence numbers per boot. For a missing prefix or tail, supply the **expected** bounds when rendering. The last number is inclusive. In this example `--count 210` is equivalent to `--last 474`. Use 1–10,000 positions per report.
- Omit `--recovery-start` for an ordinary capture. Set it only when a known second batch starts inside the window. The label marks that batch, independent of when connectivity returned.
- Use `--source scd4x` for confirmed sensor data or `--source simulated` for the host SCD4x fixture. The default is unspecified. The database contains no firmware source label.
- The command opens the database read-only and writes the chosen HTML file. The local [template](template.html) includes its own styles and script. The output embeds the boot token and data for the requested range. Keep them in mind before sharing.

## Read the batch table

The [receiver](../../../Control/Wifi/Recovery.md) keeps batch attempts alongside sample rows. Each report includes the selected boot’s complete attempt metadata, even when the chart shows a shorter sequence window. A repeated first ID can mark a new attempt that follows an earlier failure. The stored column counts durable rows. A completed sampler may still have pending data. An unknown outcome means the receiver did not observe the batch’s final status. Earlier databases with only sample rows still work and cannot reveal attempts that produced no measurements.

When no rows arrived, use `--list` to find the boot and `--attempts` to show its outcomes without inventing sequence numbers.

```sh
python3 "$viewer/report.py" readings.sqlite --boot "$BOOT" --attempts -o attempts.html
```

## Read the chart

Every sequence receives the same horizontal space. Chart coverage and CSV refer only to the selected sequence IDs. A failed measurement never receives an ID. Select a measurement and hover, tap or use arrow keys, Home and End on the chart. The strip beneath it shows the sample's values and recorded board uptime. Selecting a sequence number in the table also moves the marker. The table filter affects only the rows shown below the chart.

A gap is an absent sequence in the selected boot and range. The chart breaks the trace there. A stored zero and two successive equal values retain their own positions. A missing field in an existing row leaves that channel blank but counts toward stored rows. Each mean uses the available values of that channel. Uptime is the board's monotonic `time_ms` at acquisition. There is no wall-clock timestamp in this schema.

**Export CSV** writes the full requested range in sequence order with an explicit stored or missing status. Temperature and humidity retain the original receiver units of millidegrees Celsius and thousandths of one percent relative humidity. An absent row has blank data fields. The CSV contains one boot only.
