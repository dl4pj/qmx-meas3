"""Figures: coverage heatmap, per-point spectra, overlays, summary bars."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from qmx_ssb_test.qualify import expected_markers
from qmx_ssb_test.schema import PointRecord, PointStatus, TraceFile
from qmx_ssb_test.store import load_points, load_trace

DPI = 150
STATUS_COLORS = {
    PointStatus.ok.value: "#2ca02c",
    PointStatus.ok_no_sa.value: "#7f7f7f",
    PointStatus.fail_spec.value: "#ff7f0e",
    PointStatus.aborted_swr.value: "#d62728",
    PointStatus.error.value: "#8b0000",
}


def combo_label(point: PointRecord, *, include_sideband: bool = True) -> str:
    s = point.settings
    settings = f"amp{s.amp_pd} ph{s.phase_pd} sym{s.symmetric_phase}"
    if include_sideband:
        return f"{s.sideband} {settings}"
    return settings


def plot_run(run_dir: Path) -> list[Path]:
    run_dir = Path(run_dir)
    fig_dir = run_dir / "figures"
    fig_dir.mkdir(exist_ok=True)
    points = load_points(run_dir)
    written: list[Path] = []
    written.extend(_coverage(fig_dir, points))
    written.extend(_per_point_spectra(run_dir, fig_dir, points))
    written.extend(_overlays(run_dir, fig_dir, points))
    written.extend(_summaries(fig_dir, points))
    return written


def _save(fig, fig_dir: Path, stem: str) -> list[Path]:
    png = fig_dir / f"{stem}.png"
    svg = fig_dir / f"{stem}.svg"
    fig.savefig(png, dpi=DPI, bbox_inches="tight")
    fig.savefig(svg, bbox_inches="tight")
    plt.close(fig)
    return [png, svg]


def _coverage(fig_dir: Path, points: list[PointRecord]) -> list[Path]:
    if not points:
        fig, ax = plt.subplots(figsize=(8, 4))
        ax.set_title("Coverage (no points)")
        ax.axis("off")
        return _save(fig, fig_dir, "coverage")

    latest = _latest_by_id(points)
    bands = sorted({p.settings.band_m for p in latest.values()}, reverse=True)
    combos = sorted({combo_label(p) for p in latest.values()})
    status_grid = np.full((len(bands), len(combos)), np.nan)
    imd3_grid = np.full((len(bands), len(combos)), np.nan)
    status_to_num = {
        PointStatus.ok.value: 0,
        PointStatus.ok_no_sa.value: 1,
        PointStatus.fail_spec.value: 2,
        PointStatus.aborted_swr.value: 3,
        PointStatus.error.value: 4,
    }
    cmap_status = matplotlib.colors.ListedColormap(
        [STATUS_COLORS[k] for k in status_to_num]
    )
    for p in latest.values():
        r = bands.index(p.settings.band_m)
        c = combos.index(combo_label(p))
        status_grid[r, c] = status_to_num[p.status.value]
        if p.metrics.imd3_dbc is not None:
            imd3_grid[r, c] = p.metrics.imd3_dbc

    noise_grid = np.full((len(bands), len(combos)), np.nan)
    for p in latest.values():
        r = bands.index(p.settings.band_m)
        c = combos.index(combo_label(p))
        if p.metrics.noise_dbc is not None:
            noise_grid[r, c] = p.metrics.noise_dbc

    has_imd3 = np.isfinite(imd3_grid).any()
    has_noise = np.isfinite(noise_grid).any()
    ncols = 1 + int(has_imd3) + int(has_noise)
    fig_w = max(8, 0.45 * len(combos) + 4) * ncols
    fig_h = max(4, 0.4 * len(bands) + 2)
    fig, axes = plt.subplots(1, ncols, figsize=(fig_w, fig_h))
    if ncols == 1:
        axes = [axes]
    col = 0
    im0 = axes[col].imshow(status_grid, aspect="auto", cmap=cmap_status, vmin=0, vmax=4)
    axes[col].set_title("Coverage by status")
    axes[col].set_xticks(range(len(combos)), combos, rotation=90, fontsize=7)
    axes[col].set_yticks(range(len(bands)), [f"{b} m" for b in bands])
    cbar = fig.colorbar(im0, ax=axes[col], fraction=0.046)
    cbar.set_ticks([0, 1, 2, 3, 4])
    cbar.set_ticklabels(list(status_to_num))
    if has_imd3:
        col += 1
        im1 = axes[col].imshow(imd3_grid, aspect="auto", cmap="viridis_r")
        axes[col].set_title("IMD3 (dBc, worse = less negative)")
        axes[col].set_xticks(range(len(combos)), combos, rotation=90, fontsize=7)
        axes[col].set_yticks(range(len(bands)), [f"{b} m" for b in bands])
        fig.colorbar(im1, ax=axes[col], fraction=0.046, label="dBc")
    if has_noise:
        col += 1
        im2 = axes[col].imshow(noise_grid, aspect="auto", cmap="viridis_r")
        axes[col].set_title("Out-of-channel noise (dBc, worse = less negative)")
        axes[col].set_xticks(range(len(combos)), combos, rotation=90, fontsize=7)
        axes[col].set_yticks(range(len(bands)), [f"{b} m" for b in bands])
        fig.colorbar(im2, ax=axes[col], fraction=0.046, label="dBc")
    fig.tight_layout()
    return _save(fig, fig_dir, "coverage")


def _per_point_spectra(run_dir: Path, fig_dir: Path, points: list[PointRecord]) -> list[Path]:
    written: list[Path] = []
    for point in _latest_by_id(points).values():
        if not point.trace:
            continue
        try:
            trace = load_trace(run_dir, point.trace)
        except FileNotFoundError:
            continue
        noise_trace: TraceFile | None = None
        if point.noise_trace:
            try:
                noise_trace = load_trace(run_dir, point.noise_trace)
            except FileNotFoundError:
                pass
        written.extend(_spectrum_figure(fig_dir, point, trace, noise_trace))
    return written


def _spectrum_figure(
    fig_dir: Path,
    point: PointRecord,
    trace: TraceFile,
    noise_trace: TraceFile | None = None,
) -> list[Path]:
    nrows = 2 if noise_trace is not None else 1
    fig, axes = plt.subplots(nrows, 1, figsize=(10, 5 * nrows))
    if nrows == 1:
        axes = [axes]
    ax = axes[0]
    freq = np.asarray(trace.frequency_hz)
    dut = np.asarray(trace.power_dbm_dut)
    ax.plot(freq / 1e6, dut, color="#1f77b4", lw=0.9)
    markers = expected_markers(point.settings.frequency_hz, point.settings.sideband)
    styles = {
        "tone_lo": ("T1", "C1"),
        "tone_hi": ("T2", "C1"),
        "imd3_low": ("IMD3", "C3"),
        "imd3_high": ("IMD3", "C3"),
        "imd5_low": ("IMD5", "C4"),
        "imd5_high": ("IMD5", "C4"),
        "carrier": ("C", "k"),
        "opposite_lo": ("OSB", "C2"),
        "opposite_hi": ("OSB", "C2"),
    }
    ymin, ymax = (float(dut.min()), float(dut.max())) if dut.size else (-120, 0)
    for key, hz in markers.items():
        if hz < freq.min() or hz > freq.max():
            continue
        label, color = styles[key]
        ax.axvline(hz / 1e6, color=color, ls="--", lw=0.7, alpha=0.8)
        ax.text(hz / 1e6, ymax, label, rotation=90, va="top", ha="right", fontsize=7, color=color)
    s = point.settings
    ax.set_title(
        f"{point.point_id}  {s.band_m}m {s.sideband} amp={s.amp_pd} "
        f"ph={s.phase_pd} sym={s.symmetric_phase}  status={point.status.value}"
    )
    ax.set_xlabel("Frequency (MHz)")
    ax.set_ylabel("Power at DUT (dBm)")
    ax.grid(True, alpha=0.3)
    ax.set_ylim(ymin - 5, ymax + 8)

    if noise_trace is not None:
        ax2 = axes[1]
        nfreq = np.asarray(noise_trace.frequency_hz)
        ndut = np.asarray(noise_trace.power_dbm_dut)
        ax2.plot(nfreq / 1e6, ndut, color="#9467bd", lw=0.8)
        f0_mhz = point.settings.frequency_hz / 1e6
        guard_mhz = 6_000 / 1e6
        ax2.axvspan(
            f0_mhz - guard_mhz, f0_mhz + guard_mhz,
            alpha=0.12, color="#ff7f0e", label="±6 kHz channel",
        )
        ax2.axvline(f0_mhz, color="k", ls="--", lw=0.7, alpha=0.6)
        ax2.text(f0_mhz, float(ndut.max()) if ndut.size else 0,
                 "f₀", rotation=90, va="top", ha="right", fontsize=7)
        noise_label = "Out-of-channel noise"
        m = point.metrics
        if m.noise_floor_dbm is not None and m.noise_dbc is not None:
            noise_label += f" — floor {m.noise_floor_dbm:.1f} dBm  ({m.noise_dbc:.1f} dBc)"
        ax2.set_title(noise_label)
        ax2.set_xlabel("Frequency (MHz)")
        ax2.set_ylabel("Power at DUT (dBm)")
        ax2.legend(fontsize=8)
        ax2.grid(True, alpha=0.3)
        if ndut.size:
            ax2.set_ylim(float(ndut.min()) - 5, float(ndut.max()) + 8)

    fig.tight_layout()
    return _save(fig, fig_dir, point.point_id)


def _overlays(run_dir: Path, fig_dir: Path, points: list[PointRecord]) -> list[Path]:
    written: list[Path] = []
    latest = _latest_by_id(points)
    groups: dict[tuple[int, str], list[PointRecord]] = defaultdict(list)
    for p in latest.values():
        groups[(p.settings.band_m, p.settings.sideband)].append(p)
    for (band, sb), group in sorted(groups.items()):
        written.extend(_amp_phase_overlay(run_dir, fig_dir, band, sb, group))
        written.extend(_sym_overlay(run_dir, fig_dir, band, sb, group))
    return written


def _amp_phase_overlay(
    run_dir: Path, fig_dir: Path, band: int, sb: str, group: list[PointRecord]
) -> list[Path]:
    wanted = [
        p
        for p in group
        if p.settings.symmetric_phase == "NO" and p.trace
    ]
    if len(wanted) < 2:
        wanted = [p for p in group if p.trace]
    if len(wanted) < 2:
        return []

    # Collect traces (and optional noise traces) in one pass so colours stay in sync
    series: list[tuple] = []  # (p, tr, noise_tr_or_None, label)
    for p in sorted(wanted, key=combo_label):
        if p.settings.amp_pd not in ("ON", "OFF") or p.settings.phase_pd not in ("ON", "OFF"):
            continue
        if p.settings.symmetric_phase == "YES" and any(x.settings.symmetric_phase == "NO" for x in wanted):
            continue
        try:
            tr = load_trace(run_dir, p.trace)  # type: ignore[arg-type]
        except FileNotFoundError:
            continue
        noise_tr = None
        if p.noise_trace:
            try:
                noise_tr = load_trace(run_dir, p.noise_trace)
            except FileNotFoundError:
                pass
        series.append((p, tr, noise_tr, f"amp {p.settings.amp_pd}  ph {p.settings.phase_pd}"))

    if len(series) < 2:
        return []

    has_noise = any(ntr is not None for _, _, ntr, _ in series)
    nrows = 2 if has_noise else 1
    fig, axes = plt.subplots(nrows, 1, figsize=(10, 5 * nrows))
    if nrows == 1:
        axes = [axes]
    ax = axes[0]

    colors = _distinct_colors(len(series))
    for (p, tr, noise_tr, label), color in zip(series, colors):
        ax.plot(
            np.asarray(tr.frequency_hz) / 1e6,
            np.asarray(tr.power_dbm_dut),
            lw=0.9,
            label=label,
            color=color,
        )

    ax.set_title(f"{band} m {sb} — amplitude × phase predistort")
    ax.set_xlabel("Frequency (MHz)")
    ax.set_ylabel("Power at DUT (dBm)")
    ax.legend(fontsize=8)
    ax.grid(True, alpha=0.3)

    if has_noise:
        ax2 = axes[1]
        f0_mhz = group[0].settings.frequency_hz / 1e6
        guard_mhz = 6_000 / 1e6
        ax2.axvspan(
            f0_mhz - guard_mhz, f0_mhz + guard_mhz,
            alpha=0.12, color="#ff7f0e",
        )
        ax2.axvline(f0_mhz, color="k", ls="--", lw=0.7, alpha=0.5)
        for (p, tr, noise_tr, label), color in zip(series, colors):
            if noise_tr is None:
                continue
            ndut = np.asarray(noise_tr.power_dbm_dut)
            n_dbc = p.metrics.noise_dbc
            noise_label = label
            if n_dbc is not None:
                noise_label += f"  ({n_dbc:.1f} dBc)"
            ax2.plot(
                np.asarray(noise_tr.frequency_hz) / 1e6,
                ndut,
                lw=0.8,
                label=noise_label,
                color=color,
            )
        ax2.set_title(f"{band} m {sb} — out-of-channel noise (±6 kHz guard shaded)")
        ax2.set_xlabel("Frequency (MHz)")
        ax2.set_ylabel("Power at DUT (dBm)")
        ax2.legend(fontsize=8)
        ax2.grid(True, alpha=0.3)

    fig.tight_layout()
    return _save(fig, fig_dir, f"overlay_{band}m_{sb}_amp_phase")


def _sym_overlay(
    run_dir: Path, fig_dir: Path, band: int, sb: str, group: list[PointRecord]
) -> list[Path]:
    recs = [
        p
        for p in group
        if p.settings.amp_pd == "ON" and p.settings.phase_pd == "ON" and p.trace
    ]
    by_sym = {p.settings.symmetric_phase: p for p in recs}
    if "YES" not in by_sym or "NO" not in by_sym:
        return []

    series: list[tuple] = []  # (p, tr, noise_tr_or_None, label)
    for key in ("NO", "YES"):
        p = by_sym[key]
        try:
            tr = load_trace(run_dir, p.trace)  # type: ignore[arg-type]
        except FileNotFoundError:
            continue
        noise_tr = None
        if p.noise_trace:
            try:
                noise_tr = load_trace(run_dir, p.noise_trace)
            except FileNotFoundError:
                pass
        series.append((p, tr, noise_tr, f"symmetric phase {key}"))

    if len(series) < 2:
        return []

    has_noise = any(ntr is not None for _, _, ntr, _ in series)
    nrows = 2 if has_noise else 1
    fig, axes = plt.subplots(nrows, 1, figsize=(10, 5 * nrows))
    if nrows == 1:
        axes = [axes]
    ax = axes[0]

    colors = _distinct_colors(len(series))
    for (p, tr, noise_tr, label), color in zip(series, colors):
        ax.plot(
            np.asarray(tr.frequency_hz) / 1e6,
            np.asarray(tr.power_dbm_dut),
            lw=0.9,
            label=label,
            color=color,
        )

    ax.set_title(f"{band} m {sb} — symmetric phase at amp ON, phase ON")
    ax.set_xlabel("Frequency (MHz)")
    ax.set_ylabel("Power at DUT (dBm)")
    ax.legend(fontsize=8)
    ax.grid(True, alpha=0.3)

    if has_noise:
        ax2 = axes[1]
        f0_mhz = group[0].settings.frequency_hz / 1e6
        guard_mhz = 6_000 / 1e6
        ax2.axvspan(
            f0_mhz - guard_mhz, f0_mhz + guard_mhz,
            alpha=0.12, color="#ff7f0e",
        )
        ax2.axvline(f0_mhz, color="k", ls="--", lw=0.7, alpha=0.5)
        for (p, tr, noise_tr, label), color in zip(series, colors):
            if noise_tr is None:
                continue
            ndut = np.asarray(noise_tr.power_dbm_dut)
            n_dbc = p.metrics.noise_dbc
            noise_label = label
            if n_dbc is not None:
                noise_label += f"  ({n_dbc:.1f} dBc)"
            ax2.plot(
                np.asarray(noise_tr.frequency_hz) / 1e6,
                ndut,
                lw=0.8,
                label=noise_label,
                color=color,
            )
        ax2.set_title(f"{band} m {sb} — out-of-channel noise (±6 kHz guard shaded)")
        ax2.set_xlabel("Frequency (MHz)")
        ax2.set_ylabel("Power at DUT (dBm)")
        ax2.legend(fontsize=8)
        ax2.grid(True, alpha=0.3)

    fig.tight_layout()
    return _save(fig, fig_dir, f"overlay_{band}m_{sb}_sym")


def _summaries(fig_dir: Path, points: list[PointRecord]) -> list[Path]:
    latest = list(_latest_by_id(points).values())
    if not latest:
        return []
    written: list[Path] = []
    sidebands = sorted({p.settings.sideband for p in latest})
    for sb in sidebands:
        sb_points = [p for p in latest if p.settings.sideband == sb]
        for metric, ylabel, stem in (
            ("imd3_dbc", "IMD3 (dBc)", "summary_imd3"),
            ("opposite_sb_dbc", "Opposite sideband (dBc)", "summary_opposite_sb"),
            ("carrier_dbc", "Carrier residual (dBc)", "summary_carrier"),
            ("noise_dbc", "Out-of-channel noise (dBc)", "summary_noise"),
        ):
            sb_stem = f"{stem}_{sb}"
            written.extend(_summary_bars(fig_dir, sb_points, metric, ylabel, sb_stem, sb))
            written.extend(
                _summary_ranked(fig_dir, sb_points, metric, ylabel, f"{sb_stem}_ranked", sb)
            )
    return written


def _distinct_colors(n: int) -> list:
    """Return *n* distinguishable colors for bar/legend series."""
    if n <= 0:
        return []
    if n <= 20:
        cmap = plt.get_cmap("tab20")
        return [cmap(i) for i in range(n)]
    cmap = plt.get_cmap("hsv")
    return [cmap(i / n) for i in range(n)]


def _combo_color_map(combos: list[str]) -> dict[str, tuple]:
    colors = _distinct_colors(len(combos))
    return {combo: colors[i] for i, combo in enumerate(combos)}


def _summary_bars(
    fig_dir: Path,
    points: list[PointRecord],
    metric: str,
    ylabel: str,
    stem: str,
    sideband: str,
) -> list[Path]:
    bands = sorted({p.settings.band_m for p in points})
    combos = sorted({combo_label(p, include_sideband=False) for p in points})
    if not bands or not combos:
        return []
    x = np.arange(len(bands))
    width = 0.8 / max(len(combos), 1)
    fig, ax = plt.subplots(figsize=(max(8, 0.5 * len(bands) + 4), 5))
    lookup = {
        (p.settings.band_m, combo_label(p, include_sideband=False)): getattr(p.metrics, metric)
        for p in points
    }
    colors = _combo_color_map(combos)
    any_val = False
    for i, combo in enumerate(combos):
        vals = []
        for b in bands:
            v = lookup.get((b, combo))
            vals.append(v if v is not None else np.nan)
            if v is not None:
                any_val = True
        ax.bar(x + i * width, vals, width=width, label=combo, color=colors[combo])
    if not any_val:
        plt.close(fig)
        return []
    ax.set_xticks(x + width * (len(combos) - 1) / 2, [f"{b} m" for b in bands])
    ax.set_ylabel(ylabel)
    ax.set_title(f"{ylabel} — {sideband}")
    ax.legend(fontsize=7, ncol=2)
    ax.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    return _save(fig, fig_dir, stem)


def _summary_ranked(
    fig_dir: Path,
    points: list[PointRecord],
    metric: str,
    ylabel: str,
    stem: str,
    sideband: str,
) -> list[Path]:
    """Horizontal bars per band, settings sorted best (most negative) to worst."""
    bands = sorted({p.settings.band_m for p in points})
    lookup = {
        (p.settings.band_m, combo_label(p, include_sideband=False)): getattr(p.metrics, metric)
        for p in points
    }
    combos = sorted({combo_label(p, include_sideband=False) for p in points})
    if not bands or not combos:
        return []

    n_bands = len(bands)
    fig_h = max(4, 0.35 * len(combos) + 1.5) * n_bands
    fig, axes = plt.subplots(n_bands, 1, figsize=(10, fig_h), squeeze=False)
    any_val = False
    for ax, band in zip(axes.ravel(), bands):
        items = [
            (combo, lookup[(band, combo)])
            for combo in combos
            if (band, combo) in lookup and lookup[(band, combo)] is not None
        ]
        if not items:
            ax.set_visible(False)
            continue
        any_val = True
        items.sort(key=lambda x: x[1])
        labels = [c for c, _ in items]
        vals = [v for _, v in items]
        vmin, vmax = min(vals), max(vals)
        norm = matplotlib.colors.Normalize(vmin=vmin, vmax=vmax)
        bar_colors = [plt.get_cmap("RdYlGn")(norm(v)) for v in vals]
        y_pos = np.arange(len(labels))
        ax.barh(y_pos, vals, color=bar_colors, edgecolor="#333333", linewidth=0.4)
        ax.set_yticks(y_pos, labels, fontsize=8)
        ax.invert_yaxis()
        ax.set_xlabel(ylabel)
        ax.set_title(f"{band} m {sideband} — {ylabel} (best at top)")
        ax.grid(True, axis="x", alpha=0.3)
        if vmin != vmax:
            sm = matplotlib.cm.ScalarMappable(cmap="RdYlGn", norm=norm)
            sm.set_array([])
            fig.colorbar(sm, ax=ax, fraction=0.02, pad=0.02, label="dBc")
    if not any_val:
        plt.close(fig)
        return []
    fig.tight_layout()
    return _save(fig, fig_dir, stem)


def _latest_by_id(points: list[PointRecord]) -> dict[str, PointRecord]:
    out: dict[str, PointRecord] = {}
    for p in points:
        out[p.point_id] = p
    return out
