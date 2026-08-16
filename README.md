# qmx-ssb-test

CLI that sequences a QRP Labs QMX through every band × sideband × amplitude-predistort × phase-predistort × symmetric-phase combination, keys the firmware’s built-in 700 + 1900 Hz two-tone generator (`SS1;`), optionally qualifies the RF spectrum on a tinySA Ultra/Ultra+ (tinySA4) or R&S FSW, and always writes a self-describing run archive plus diagrams.

With no spectrum analyzer attached the sweep still runs and still logs radio settings and telemetry; it records `measurement null` (`status: ok_no_sa`). `--sa none` is the supported no-instrument mode. `auto` with nothing connected is equivalent.

Requires QMX firmware **1_02_009** or newer (two-tone generator bug-fix). The radio interface is firmware **1_04_004** CAT + operating manuals.

## Install

Python 3.11+.

```text
pip install -e ".[dev]"
pip install -e ".[fsw]"    # optional: R&S FSW via VISA
```

Entry point: `qmx-ssb-test`.

## Wiring and attenuator

```text
QMX RF ──► dummy load
              │
              └── tap / coupler ──► fixed attenuator ──► SA (optional)
```

5 W is **+37 dBm**. A tinySA input is typically **≤ +10 dBm** (often less). You must set `rf.external_atten_db` in config (or the tool refuses to start TX when the backend is `tinysa` or `fsw`).

The `tinysa` backend requires a **tinySA Ultra / Ultra+ (tinySA4)**: the two-tone measurement needs the 200 Hz resolution bandwidth, which the classic tinySA cannot select. The configured `sa.rbw_hz` snaps to the nearest tinySA4 filter (200 Hz default; filters 0.2/1/3/10/30/100/300/600/850 kHz).

Example: 30 dB coupler + 10 dB pad → `external_atten_db: 10` and `coupler_coupling_db: 30`. DUT-referred power is SA reading + both offsets. Both the raw SA trace and the DUT-referred trace are stored.

Always use a dummy load during testing.

## CAT (never send CR)

QMX CAT is ASCII, **semicolon-terminated, no CRLF**. A carriage return drops the USB ACM port into the terminal UI. This tool never sends CR or LF on the CAT port.

Typical USB ACM / virtual COM: 38400 8N1 (baud is irrelevant on USB ACM; keep it configurable for a hardware UART). Windows example: `COM3`. Linux example: `/dev/ttyACM0`.

Session CAT (`VN`, `OM`, `UI`, `BN`, `FA`, `MD`, `SS`, `TX`/`RX`, `PC`, `SW`, `SR`) does not write EEPROM. Menu Manager `MM` **does** write EEPROM; the tool snapshots mutated items (predistortion, symmetric phase, CESSB, Band auto U/LSB, VOX) plus `SS`/`MD`/frequency and restores them on exit, SIGINT, or exception. It always keys `RX;` first.

`BN` is a Band Configuration **column index**, not a ham-band number. The tool discovers columns when possible and always sets `FA` to the preset test frequency.

## Examples

List the factorial matrix (no hardware):

```text
qmx-ssb-test list-matrix --bands qmx_med
qmx-ssb-test run --bands qmx_plus --dry-run
```

Identify a radio and optional analyzer (no TX):

```text
qmx-ssb-test doctor --port COM3 --sa auto
qmx-ssb-test doctor --port /dev/ttyACM0
```

Sweep without an analyzer (still archives telemetry):

```text
qmx-ssb-test run --config configs/default.yaml --bands qmx_low --sa none --port COM3 --out runs
```

Full sweep, auto-detect SA (FSW → tinySA → none):

```text
qmx-ssb-test run --bands qmx_plus --sa auto --port COM3 --tinysa-port COM4
```

Subset of axes:

```text
qmx-ssb-test run --bands 40,20 --sidebands USB --amp-pd ON --phase-pd OFF,ON --sym YES --port COM3 --sa none
```

Configure the radio but never key:

```text
qmx-ssb-test run --bands 20 --sidebands USB --no-tx --port COM3 --sa none
```

Resume a killed run (skips `point_id`s already `ok` / `ok_no_sa`):

```text
qmx-ssb-test run --resume runs/20260814T120000Z-abcd1234 --port COM3
```

Regenerate figures from an archive only:

```text
qmx-ssb-test plot runs/20260814T120000Z-abcd1234
```

Hardware smoke (manual): `doctor`, then `--bands 20 --sidebands USB`.

## Band presets

| Preset    | Bands (m)                                      |
|-----------|-------------------------------------------------|
| `qmx_low` | 80, 60, 40, 30, 20                              |
| `qmx_med` | 60, 40, 30, 20, 17, 15                          |
| `qmx_high`| 20, 17, 15, 12, 11, 10                          |
| `qmx_plus`| 160, 80, 60, 40, 30, 20, 17, 15, 12, 11, 10, 6 |

Frequencies default to the USB/LSB voice segment well inside each band (overridable in `frequencies_hz`).

Forced for a clean two-tone (restored afterward): CESSB `OFF`, Band auto U/LSB `NO`, VOX `OFF`. Drive, compression, EQ, and tone frequencies are not sweep axes.

## Safety

- Process-wide restore + SIGINT/SIGTERM: `RX;` then snapshot restore.
- Hard TX cap (`sweep.max_tx_s`, default 8 s). A watchdog thread keys RX if the main thread wedges.
- Per-point SWR abort at `safety.swr_threshold` (default 2.0); optional global stop after N aborts. This is the only SWR input — the `thresholds.swr` archive field is derived from it, so don't set it in config.
- Refuse `tinysa`/`fsw` if `external_atten_db` is missing.
- Refuse sweep if firmware is older than 1_02_009.
- Refuse TX if `SR;` reports protection locked, unless `--reset-swr`.

## Run archive

One directory per invocation: `runs/YYYYMMDDTHHMMSSZ-<shortid>/`

- `run.json` — manifest
- `points.jsonl` — append-only, each object stands alone
- `metrics.csv` — denormalized
- `traces/<point_id>.json` — `frequency_hz`, `power_dbm_sa`, `power_dbm_dut`
- `figures/` — PNG 150 dpi + SVG
- `SCHEMA.md` + `schema/*.json` — the analysis contract

You do not need this package to read a run. See [SCHEMA.md](SCHEMA.md).

## Tests

```text
pytest
```

No hardware required. Hardware-in-the-loop is manual via `doctor` and a short `--bands 20 --sidebands USB` smoke.
