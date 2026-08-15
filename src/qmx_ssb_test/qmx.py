"""High-level QMX façade: identity, band, mode, MM combos, two-tone, TX/RX."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from qmx_ssb_test.cat import (
    MIN_FIRMWARE,
    CatClient,
    CatError,
    firmware_at_least,
    format_firmware_triple,
    parse_firmware_triple,
    strip_prefix,
)
from qmx_ssb_test.schema import DutIdentity

MM_AMP_PD = "SSB|Predistortion|Ampl. predistort"
MM_PHASE_PD = "SSB|Predistortion|Phase predistort"
MM_SYM_PHASE = "SSB|Symmetric phase"
MM_CESSB = "SSB|CESSB"
MM_BAND_AUTO = "SSB|Band auto U/LSB"
MM_VOX = "SSB|VOX|VOX"
MM_EFFECT = "System config|CAT config|MM Effect"

SWEEP_MM_PATHS = (MM_AMP_PD, MM_PHASE_PD, MM_SYM_PHASE)
FORCED_MM_PATHS = (MM_CESSB, MM_BAND_AUTO, MM_VOX)
ALL_MUTATED_MM_PATHS = SWEEP_MM_PATHS + FORCED_MM_PATHS

_BAND_NUM_RE = re.compile(r"(\d+)")


class FirmwareTooOld(CatError):
    pass


class MenuPathError(CatError):
    pass


class ComboMismatch(CatError):
    pass


@dataclass
class RadioSnapshot:
    mm: dict[str, str]
    ss: int
    md: int
    fa_hz: int


@dataclass
class QmxRadio:
    cat: CatClient
    mm_immediate: bool = False
    band_columns: dict[int, int] = field(default_factory=dict)
    identity: DutIdentity | None = None

    def identify(self) -> DutIdentity:
        vn = self.cat.transact("VN")
        om = strip_prefix(self.cat.transact("OM"), "OM")
        ui = strip_prefix(self.cat.transact("UI"), "UI")
        triple = format_firmware_triple(parse_firmware_triple(vn))
        self.identity = DutIdentity(
            om=om,
            vn=vn.strip().rstrip(";"),
            ui=ui,
            firmware_triple=triple,
        )
        return self.identity

    def require_firmware(self, vn_reply: str | None = None) -> None:
        raw = vn_reply or (self.identity.vn if self.identity else self.cat.transact("VN"))
        if not firmware_at_least(raw, MIN_FIRMWARE):
            have = format_firmware_triple(parse_firmware_triple(raw))
            need = format_firmware_triple(MIN_FIRMWARE)
            raise FirmwareTooOld(
                f"Firmware {have} is older than {need}; the two-tone generator bug-fix landed in 1_02_009"
            )

    def discover_menu_paths(self, paths: tuple[str, ...] = ALL_MUTATED_MM_PATHS) -> None:
        missing: list[str] = []
        for path in paths:
            try:
                self.cat.mm_get(path)
            except CatError:
                missing.append(path)
        if missing:
            raise MenuPathError(
                "Menu path(s) not found (firmware rename?): " + ", ".join(missing)
            )

    def detect_mm_effect(self) -> bool:
        try:
            value = self.cat.mm_get(MM_EFFECT)
        except CatError:
            self.mm_immediate = False
            return False
        self.mm_immediate = "immediate" in value.lower()
        return self.mm_immediate

    def _mu_if_needed(self) -> None:
        if not self.mm_immediate:
            self.cat.send_noreply("MU")

    def mm_set_checked(self, path: str, value: str) -> str:
        self.cat.mm_set(path, value)
        self._mu_if_needed()
        readback = self.cat.mm_get(path)
        if not _mm_values_match(readback, value):
            raise ComboMismatch(
                f"MM readback mismatch for {path}: wanted {value!r}, got {readback!r}"
            )
        return readback

    def snapshot(self) -> RadioSnapshot:
        mm = {path: self.cat.mm_get(path) for path in ALL_MUTATED_MM_PATHS}
        ss = int(strip_prefix(self.cat.transact("SS"), "SS") or "0")
        md = int(strip_prefix(self.cat.transact("MD"), "MD") or "0")
        fa = _parse_fa(self.cat.transact("FA"))
        return RadioSnapshot(mm=mm, ss=ss, md=md, fa_hz=fa)

    def restore(self, snap: RadioSnapshot) -> None:
        self.rx()
        for path, value in snap.mm.items():
            try:
                self.cat.mm_set(path, value)
            except CatError:
                continue
        self._mu_if_needed()
        self.cat.send_noreply(f"SS{snap.ss}")
        self.cat.send_noreply(f"MD{snap.md}")
        self.fa(snap.fa_hz)

    def apply_forced(self, cessb: str, band_auto: str, vox: str) -> None:
        self.mm_set_checked(MM_CESSB, cessb)
        self.mm_set_checked(MM_BAND_AUTO, band_auto)
        self.mm_set_checked(MM_VOX, vox)

    def set_combo(self, amp_pd: str, phase_pd: str, symmetric_phase: str) -> None:
        self.mm_set_checked(MM_AMP_PD, amp_pd)
        self.mm_set_checked(MM_PHASE_PD, phase_pd)
        self.mm_set_checked(MM_SYM_PHASE, symmetric_phase)

    def discover_band_columns(self) -> dict[int, int]:
        mapping: dict[int, int] = {}
        for index in range(16):
            raw = None
            for row in ("Band", "Name", "band"):
                try:
                    raw = self.cat.mm_get(f"Band config.|{row}[{index}]")
                    break
                except CatError:
                    continue
            if raw is None:
                continue
            band_m = _parse_band_meters(raw)
            if band_m is not None:
                mapping[band_m] = index
        self.band_columns = mapping
        return mapping

    def select_band(self, band_m: int, frequency_hz: int) -> None:
        idx = self.band_columns.get(band_m)
        if idx is not None:
            self.cat.transact(f"BN{idx}")
        self.fa(frequency_hz)

    def fa(self, frequency_hz: int) -> None:
        self.cat.send_noreply(f"FA{frequency_hz:011d}", drain_s=0.4)

    def set_sideband(self, sideband: str) -> None:
        code = 1 if sideband.upper() == "LSB" else 2
        self.cat.send_noreply(f"MD{code}")

    def two_tone(self) -> None:
        self.cat.send_noreply("SS1")

    def set_ss(self, source: int) -> None:
        self.cat.send_noreply(f"SS{source}")

    def tx(self) -> None:
        self.cat.send_noreply("TX")

    def rx(self) -> None:
        try:
            self.cat.send_noreply("RX")
        except CatError:
            try:
                self.cat.send_noreply("TQ0")
            except CatError:
                pass

    def tq(self) -> int | None:
        try:
            raw = strip_prefix(self.cat.transact("TQ"), "TQ")
            return int(raw)
        except (CatError, ValueError):
            return None

    def power_w(self) -> float | None:
        try:
            raw = strip_prefix(self.cat.transact("PC"), "PC")
            if raw == "":
                return None
            return int(raw) / 10.0
        except (CatError, ValueError):
            return None

    def swr(self) -> float | None:
        try:
            raw = strip_prefix(self.cat.transact("SW"), "SW")
            if raw == "":
                return None
            return int(raw) / 100.0
        except (CatError, ValueError):
            return None

    def sr_locked(self) -> bool | None:
        try:
            raw = strip_prefix(self.cat.transact("SR"), "SR")
            if raw == "":
                return None
            return int(raw) != 0
        except (CatError, ValueError):
            return None

    def reset_swr_lock(self) -> None:
        self.cat.send_noreply("SR0")

    def close(self) -> None:
        self.cat.close()


def _mm_values_match(readback: str, wanted: str) -> bool:
    return readback.strip().upper() == wanted.strip().upper()


def _parse_fa(reply: str) -> int:
    digits = strip_prefix(reply, "FA")
    return int(digits)


def _parse_band_meters(raw: str) -> int | None:
    match = _BAND_NUM_RE.search(raw)
    if not match:
        return None
    return int(match.group(1))
