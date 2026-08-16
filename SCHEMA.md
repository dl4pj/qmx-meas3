# Run archive schema

Every run directory is a self-describing analysis contract. You do not need this package to read it. Units are SI only: Hz, dBm, seconds, dimensionless SWR. Never mix dBc into a dBm column. Timestamps are UTC with a trailing `Z`. `schema_version` is `1.0.0` on every JSON file.

## Files

| File | Role |
|------|------|
| `run.json` | Manifest for the whole invocation |
| `points.jsonl` | One complete `PointRecord` per line, append-only |
| `metrics.csv` | Denormalized table of the same points (Excel / pandas / R) |
| `traces/<point_id>.json` | Frequency and power arrays for one capture |
| `figures/` | PNG (150 dpi) + SVG |
| `SCHEMA.md` | This dictionary (copied into the run) |
| `schema/run.schema.json` | JSON Schema for `run.json` |
| `schema/point.schema.json` | JSON Schema for each JSONL object |

## `run.json`

| Field | Unit | Meaning |
|-------|------|---------|
| `schema_version` | — | `1.0.0` |
| `tool_version` | — | Package version |
| `git_describe` | — | `git describe --always --dirty` if a git tree is available, else null |
| `hostname` | — | Host that produced the run |
| `argv` | — | Process argv |
| `config` | — | Resolved config after YAML + CLI overlay |
| `dut` | — | `{om, vn, ui, firmware_triple}` from `OM;`, `VN;`, `UI;` |
| `instrument` | — | `{backend, idn, resource}` |
| `external_atten_db` | dB | Fixed attenuator after the coupler (null if unset) |
| `coupler_coupling_db` | dB | Coupler coupling factor, 0 if unused |
| `band_preset` | — | `qmx_low` / `qmx_med` / `qmx_high` / `qmx_plus`, or null for an ad-hoc list |
| `sweep_axes` | — | Lists of bands, sidebands, amp PD, phase PD, symmetric phase |
| `forced_menu_constants` | — | CESSB, Band auto U/LSB, VOX values forced for the run |
| `started_at` / `ended_at` | — | UTC instants |
| `status_counts` | — | Counts keyed by point status |

## `points.jsonl` (`PointRecord`)

Each object stands alone: DUT identity, settings, telemetry, instrument, thresholds, metrics, status, and a relative trace path (or `null`).

| Field | Unit | Meaning |
|-------|------|---------|
| `schema_version` | — | `1.0.0` |
| `point_id` | — | `{band}m_{LSB\|USB}_amp{ON\|OFF}_ph{ON\|OFF}_sym{YES\|NO}` |
| `timestamp` | — | UTC instant when the point finished |
| `dut` | — | Same shape as `run.json` |
| `settings.band_m` | m | Amateur band in metres |
| `settings.frequency_hz` | Hz | VFO test frequency |
| `settings.sideband` | — | `LSB` or `USB` |
| `settings.amp_pd` | — | `ON` or `OFF` |
| `settings.phase_pd` | — | `ON` or `OFF` (requested; v1 does not detect an all-zero calibration curve) |
| `settings.phase_pd_requested` | — | Same as `phase_pd` in v1 |
| `settings.symmetric_phase` | — | `YES` or `NO` |
| `settings.ss` | — | SSB source; always `1` (internal 700 + 1900 Hz) |
| `telemetry.pc_w` | W | Forward power from `PC;` (0.1 W resolution) |
| `telemetry.swr` | — | SWR from `SW;` |
| `telemetry.sr_locked` | — | SWR protection from `SR;` |
| `instrument` | — | Analyzer identity for this point |
| `thresholds` | mixed | Fail/abort limits used for this point |
| `metrics.*` | mixed | See metrics table; null if a peak was not found |
| `flags` | — | Reasons for null metrics or spec notes |
| `status` | — | `ok`, `ok_no_sa`, `fail_spec`, `aborted_swr`, `error` |
| `trace` | — | Relative path such as `traces/20m_USB_ampON_phON_symNO.json`, or null |
| `error` | — | Message when `status` is `error` |
| `external_atten_db` | dB | Copied onto the point so it stands alone |
| `coupler_coupling_db` | dB | Copied onto the point so it stands alone |

`--resume` skips `point_id`s whose latest record is `ok` or `ok_no_sa`.

## Metrics

Tones: USB `f0+700` and `f0+1900`; LSB `f0−1900` and `f0−700`. Peaks are searched in a window of a few RBW.

| Field | Unit | Definition |
|-------|------|------------|
| `tone_lo_hz`, `tone_hi_hz` | Hz | Peak frequency in the search window |
| `tone_lo_dbm`, `tone_hi_dbm` | dBm | DUT-referred peak power |
| `tone_imbalance_db` | dB | `P_hi − P_lo` |
| `imd3_low_dbc`, `imd3_high_dbc` | dBc | `2f1−f2` and `2f2−f1` relative to the nearer tone |
| `imd3_dbc` | dBc | Worse (less negative) of the two 3rd-order products |
| `imd5_dbc` | dBc | Worse 5th-order product if it falls inside the span |
| `carrier_dbc` | dBc | Residual at `f0` relative to the stronger tone |
| `opposite_sb_dbc` | dBc | Energy in the mirrored two-tone pair relative to the stronger tone |
| `noise_floor_dbm` | dBm | Median well outside the occupied region, DUT-referred |
| `pep_dbm` | dBm | Approximation: mean of the two tone powers + 6 dB |

Default pass/fail (config, not gospel): IMD3 ≤ −24 dBc; opposite SB and carrier ≥ 40 dB down; tone imbalance ≤ 1.5 dB; SWR abort at ≥ 2.0. The SWR abort limit is configured only via `safety.swr_threshold`; `thresholds.swr` in the archive is derived from it.

## `traces/<point_id>.json`

| Field | Unit | Meaning |
|-------|------|---------|
| `frequency_hz` | Hz | Bin centres |
| `power_dbm_sa` | dBm | Power at the spectrum analyzer input |
| `power_dbm_dut` | dBm | `power_dbm_sa + external_atten_db + coupler_coupling_db` |
| `center_hz`, `span_hz`, `rbw_hz` | Hz | Capture setup |
| `external_atten_db`, `coupler_coupling_db` | dB | Offsets applied |

DUT-referred power is used for qualification and figures. Both arrays are stored so a later tool can undo the offset.
