"""CLI: run, list-matrix, plot, doctor."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional

import typer

from qmx_ssb_test.bands import (
    AMP_PD,
    PHASE_PD,
    SIDEBANDS,
    SYM_PHASE,
    axes_from_lists,
    expand_matrix,
    frequencies_for,
    parse_bands_arg,
    parse_csv_choices,
)
from qmx_ssb_test.cat import CatClient
from qmx_ssb_test.config import apply_env, default_config_path, load_config, overlay
from qmx_ssb_test.plot import plot_run
from qmx_ssb_test.qmx import QmxRadio
from qmx_ssb_test.sa import open_analyzer
from qmx_ssb_test.sa.tinysa import list_serial_ports
from qmx_ssb_test.safety import (
    RadioSession,
    SafetyError,
    refuse_if_atten_missing,
    refuse_if_no_dummy_load,
    refuse_if_swr_locked,
)
from qmx_ssb_test.store import copy_contract_docs, new_manifest, new_run_dir, write_manifest
from qmx_ssb_test.sweep import SweepHooks, run_sweep

app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False)


def _load(config: Optional[Path]) -> AppConfig:
    return apply_env(load_config(config))


@app.command("list-matrix")
def list_matrix(
    bands: str = typer.Option("qmx_plus", "--bands", help="Preset name or comma-separated metres"),
    config: Optional[Path] = typer.Option(None, "--config", exists=True, dir_okay=False),
    sidebands: Optional[str] = typer.Option(None, "--sidebands"),
    amp_pd: Optional[str] = typer.Option(None, "--amp-pd"),
    phase_pd: Optional[str] = typer.Option(None, "--phase-pd"),
    sym: Optional[str] = typer.Option(None, "--sym"),
) -> None:
    cfg = _load(config)
    preset, band_list = parse_bands_arg(bands)
    freqs = frequencies_for(band_list, cfg.frequencies_hz or None)
    points = expand_matrix(
        band_list,
        freqs,
        parse_csv_choices(sidebands, SIDEBANDS, SIDEBANDS),
        parse_csv_choices(amp_pd, AMP_PD, AMP_PD),
        parse_csv_choices(phase_pd, PHASE_PD, PHASE_PD),
        parse_csv_choices(sym, SYM_PHASE, SYM_PHASE),
    )
    typer.echo(f"preset={preset or '-'}  points={len(points)}")
    for p in points:
        typer.echo(f"{p.point_id}\t{p.frequency_hz}")


@app.command("doctor")
def doctor(
    config: Optional[Path] = typer.Option(None, "--config", exists=True, dir_okay=False),
    port: Optional[str] = typer.Option(None, "--port", help="QMX CAT port, e.g. COM3 or /dev/ttyACM0"),
    sa: Optional[str] = typer.Option(None, "--sa", help="tinysa | fsw | none | auto"),
    tinysa_port: Optional[str] = typer.Option(None, "--tinysa-port"),
    fsw_resource: Optional[str] = typer.Option(None, "--fsw-resource"),
) -> None:
    cfg = overlay(_load(config), port=port, sa=sa, tinysa_port=tinysa_port, fsw_resource=fsw_resource)
    typer.echo("Serial ports:")
    for info in list_serial_ports():
        typer.echo(f"  {info.device}\t{info.description}")
    if not cfg.cat.port:
        typer.echo("No CAT --port; skipping radio identify.")
    else:
        radio = QmxRadio(CatClient.open(cfg.cat.port, cfg.cat.baud, cfg.cat.timeout_s))
        try:
            ident = radio.identify()
            typer.echo(f"OM={ident.om}  VN={ident.vn}  UI={ident.ui}  fw={ident.firmware_triple}")
            radio.require_firmware()
            typer.echo("Firmware gate: OK (>= 1_02_009)")
            try:
                radio.discover_menu_paths()
                typer.echo("Menu paths: OK")
            except Exception as exc:
                typer.echo(f"Menu paths: {exc}")
            radio.detect_mm_effect()
            typer.echo(f"MM Effect immediate={radio.mm_immediate}")
            cols = radio.discover_band_columns()
            typer.echo(f"Band columns: {cols or '(none discovered; FA-only)'}")
        finally:
            radio.close()
    analyzer = open_analyzer(cfg, cat_port=cfg.cat.port)
    try:
        info = analyzer.identify()
        typer.echo(f"SA backend={info.backend}  idn={info.idn}  resource={info.resource}")
    finally:
        analyzer.close()


@app.command("plot")
def plot_cmd(
    run_dir: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
) -> None:
    written = plot_run(run_dir)
    typer.echo(f"Wrote {len(written)} files under {run_dir / 'figures'}")


@app.command("run")
def run_cmd(
    config: Optional[Path] = typer.Option(None, "--config", help="YAML config path"),
    bands: str = typer.Option("qmx_plus", "--bands"),
    sa: Optional[str] = typer.Option(None, "--sa", help="tinysa | fsw | none | auto"),
    port: Optional[str] = typer.Option(None, "--port"),
    out: Path = typer.Option(Path("runs"), "--out"),
    tinysa_port: Optional[str] = typer.Option(None, "--tinysa-port"),
    fsw_resource: Optional[str] = typer.Option(None, "--fsw-resource"),
    sidebands: Optional[str] = typer.Option(None, "--sidebands"),
    amp_pd: Optional[str] = typer.Option(None, "--amp-pd"),
    phase_pd: Optional[str] = typer.Option(None, "--phase-pd"),
    sym: Optional[str] = typer.Option(None, "--sym"),
    dry_run: bool = typer.Option(False, "--dry-run"),
    no_tx: bool = typer.Option(False, "--no-tx"),
    resume: Optional[Path] = typer.Option(None, "--resume", exists=True, file_okay=False),
    i_am_on_a_dummy_load: bool = typer.Option(False, "--i-am-on-a-dummy-load"),
    reset_swr: bool = typer.Option(False, "--reset-swr"),
) -> None:
    cfg_path = config or default_config_path()
    cfg = overlay(
        _load(cfg_path if cfg_path.exists() else None),
        port=port,
        sa=sa,
        tinysa_port=tinysa_port,
        fsw_resource=fsw_resource,
        dummy_load_ack=i_am_on_a_dummy_load,
    )
    preset, band_list = parse_bands_arg(bands)
    sb = parse_csv_choices(sidebands, SIDEBANDS, SIDEBANDS)
    amp = parse_csv_choices(amp_pd, AMP_PD, AMP_PD)
    phase = parse_csv_choices(phase_pd, PHASE_PD, PHASE_PD)
    sym_vals = parse_csv_choices(sym, SYM_PHASE, SYM_PHASE)
    freqs = frequencies_for(band_list, cfg.frequencies_hz or None)
    points = expand_matrix(band_list, freqs, sb, amp, phase, sym_vals)
    axes = axes_from_lists(band_list, sb, amp, phase, sym_vals)

    if dry_run:
        typer.echo(f"dry-run  preset={preset or '-'}  points={len(points)}  sa={cfg.sa.backend}")
        for p in points:
            typer.echo(p.point_id)
        raise typer.Exit(0)

    try:
        refuse_if_no_dummy_load(cfg, i_am_on_a_dummy_load)
    except SafetyError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2) from exc

    if not cfg.cat.port:
        typer.echo("CAT port required (--port or cat.port in config)", err=True)
        raise typer.Exit(2)

    radio: QmxRadio | None = None
    analyzer = None
    run_dir = resume
    try:
        radio = QmxRadio(CatClient.open(cfg.cat.port, cfg.cat.baud, cfg.cat.timeout_s))
        ident = radio.identify()
        radio.require_firmware()
        radio.discover_menu_paths()
        radio.detect_mm_effect()
        radio.discover_band_columns()
        analyzer = open_analyzer(cfg, cat_port=cfg.cat.port)
        info = analyzer.identify()
        effective_backend = info.backend
        try:
            refuse_if_atten_missing(cfg, effective_backend)
        except SafetyError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(2) from exc
        if not no_tx:
            refuse_if_swr_locked(radio, reset_swr)

        if run_dir is None:
            run_dir = new_run_dir(out)
            copy_contract_docs(run_dir)
            manifest = new_manifest(
                argv=list(sys.argv),
                config=json.loads(cfg.model_dump_json()),
                axes=axes,
                forced={
                    "CESSB": cfg.forced.cessb,
                    "Band auto U/LSB": cfg.forced.band_auto_ulsb,
                    "VOX": cfg.forced.vox,
                },
                band_preset=preset,
                external_atten_db=cfg.rf.external_atten_db,
                coupler_coupling_db=cfg.rf.coupler_coupling_db,
            )
            manifest.dut = ident
            manifest.instrument = info
            write_manifest(run_dir, manifest)
        typer.echo(f"run directory: {run_dir}")

        from qmx_ssb_test.plot import _spectrum_figure
        from qmx_ssb_test.store import load_trace

        def on_point(rd, record):
            if record.trace:
                try:
                    tr = load_trace(rd, record.trace)
                    _spectrum_figure(rd / "figures", record, tr)
                except Exception as exc:
                    typer.echo(f"  figure skipped: {exc}", err=True)

        with RadioSession(radio, cfg):
            run_sweep(
                radio=radio,
                analyzer=analyzer,
                config=cfg,
                points=points,
                run_dir=run_dir,
                no_tx=no_tx,
                resume=resume is not None,
                hooks=SweepHooks(on_point=on_point, echo=typer.echo),
            )
        written = plot_run(run_dir)
        typer.echo(f"figures: {len(written)} files")
        typer.echo(str(run_dir))
    except SafetyError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2) from exc
    finally:
        if analyzer is not None:
            analyzer.close()
        if radio is not None:
            radio.close()


def main() -> None:
    app()


if __name__ == "__main__":
    main()
