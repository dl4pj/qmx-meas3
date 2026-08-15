"""Band presets, default test frequencies, and sweep-matrix expansion."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import yaml

from qmx_ssb_test.schema import SweepAxes, make_point_id

DEFAULT_FREQUENCIES_HZ: dict[int, int] = {
    160: 1_900_000,
    80: 3_750_000,
    60: 5_357_000,
    40: 7_150_000,
    30: 10_125_000,
    20: 14_200_000,
    17: 18_130_000,
    15: 21_250_000,
    12: 24_950_000,
    11: 27_205_000,
    10: 28_400_000,
    6: 50_150_000,
}

PRESET_BANDS: dict[str, list[int]] = {
    "qmx_low": [80, 60, 40, 30, 20],
    "qmx_med": [60, 40, 30, 20, 17, 15],
    "qmx_high": [20, 17, 15, 12, 11, 10],
    "qmx_plus": [160, 80, 60, 40, 30, 20, 17, 15, 12, 11, 10, 6],
}

SIDEBANDS = ("LSB", "USB")
AMP_PD = ("OFF", "ON")
PHASE_PD = ("OFF", "ON")
SYM_PHASE = ("NO", "YES")


@dataclass(frozen=True)
class SweepPoint:
    band_m: int
    frequency_hz: int
    sideband: str
    amp_pd: str
    phase_pd: str
    symmetric_phase: str

    @property
    def point_id(self) -> str:
        return make_point_id(
            self.band_m,
            self.sideband,
            self.amp_pd,
            self.phase_pd,
            self.symmetric_phase,
        )


def _package_root() -> Path:
    return Path(__file__).resolve().parents[2]


def band_preset_path(name: str) -> Path:
    return _package_root() / "configs" / "bands" / f"{name}.yaml"


def load_preset_bands(name: str) -> list[int]:
    if name not in PRESET_BANDS:
        raise ValueError(f"Unknown band preset {name!r}. Known: {', '.join(PRESET_BANDS)}")
    path = band_preset_path(name)
    if path.is_file():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        bands = data.get("bands")
        if bands:
            return [int(b) for b in bands]
    return list(PRESET_BANDS[name])


def parse_bands_arg(value: str) -> tuple[str | None, list[int]]:
    """Return (preset_name_or_none, band list). Accepts a preset or comma-separated meters."""
    raw = value.strip()
    if raw in PRESET_BANDS:
        return raw, load_preset_bands(raw)
    bands: list[int] = []
    for part in raw.split(","):
        part = part.strip().rstrip("mM")
        if not part:
            continue
        bands.append(int(part))
    if not bands:
        raise ValueError(f"No bands parsed from {value!r}")
    unknown = [b for b in bands if b not in DEFAULT_FREQUENCIES_HZ]
    if unknown:
        raise ValueError(f"Unknown band(s) {unknown}; known: {sorted(DEFAULT_FREQUENCIES_HZ)}")
    return None, bands


def parse_csv_choices(value: str | None, allowed: Iterable[str], default: tuple[str, ...]) -> list[str]:
    if value is None or value.strip() == "":
        return list(default)
    allowed_map = {a.upper(): a for a in allowed}
    out: list[str] = []
    for part in value.split(","):
        key = part.strip().upper()
        if key not in allowed_map:
            raise ValueError(f"Invalid choice {part!r}; allowed: {', '.join(allowed)}")
        mapped = allowed_map[key]
        if mapped not in out:
            out.append(mapped)
    return out


def frequencies_for(bands: list[int], overrides: dict[int, int] | None = None) -> dict[int, int]:
    freqs = dict(DEFAULT_FREQUENCIES_HZ)
    if overrides:
        freqs.update(overrides)
    missing = [b for b in bands if b not in freqs]
    if missing:
        raise ValueError(f"No test frequency for band(s) {missing}")
    return {b: freqs[b] for b in bands}


def expand_matrix(
    bands_m: list[int],
    frequencies_hz: dict[int, int],
    sidebands: list[str],
    amp_pd: list[str],
    phase_pd: list[str],
    symmetric_phase: list[str],
) -> list[SweepPoint]:
    points: list[SweepPoint] = []
    for band in bands_m:
        freq = frequencies_hz[band]
        for sb in sidebands:
            for amp in amp_pd:
                for phase in phase_pd:
                    for sym in symmetric_phase:
                        points.append(
                            SweepPoint(
                                band_m=band,
                                frequency_hz=freq,
                                sideband=sb,
                                amp_pd=amp,
                                phase_pd=phase,
                                symmetric_phase=sym,
                            )
                        )
    return points


def axes_from_lists(
    bands_m: list[int],
    sidebands: list[str],
    amp_pd: list[str],
    phase_pd: list[str],
    symmetric_phase: list[str],
) -> SweepAxes:
    return SweepAxes(
        bands_m=bands_m,
        sidebands=sidebands,
        amp_pd=amp_pd,
        phase_pd=phase_pd,
        symmetric_phase=symmetric_phase,
    )
