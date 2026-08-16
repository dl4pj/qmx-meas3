from qmx_ssb_test.bands import (
    AMP_PD,
    PHASE_PD,
    PRESET_BANDS,
    SIDEBANDS,
    SYM_PHASE,
    band_preset_path,
    expand_matrix,
    frequencies_for,
    load_preset_bands,
    parse_bands_arg,
)


def test_preset_counts() -> None:
    expected = {
        "qmx_low": 80,
        "qmx_med": 96,
        "qmx_high": 96,
        "qmx_plus": 192,
    }
    for name, count in expected.items():
        bands = load_preset_bands(name)
        assert len(bands) * 2 * 2 * 2 * 2 == count
        freqs = frequencies_for(bands)
        points = expand_matrix(
            bands, freqs, list(SIDEBANDS), list(AMP_PD), list(PHASE_PD), list(SYM_PHASE)
        )
        assert len(points) == count
        ids = {p.point_id for p in points}
        assert len(ids) == count


def test_parse_preset_and_list() -> None:
    preset, bands = parse_bands_arg("qmx_low")
    assert preset == "qmx_low"
    assert bands == PRESET_BANDS["qmx_low"]
    preset2, bands2 = parse_bands_arg("40,20")
    assert preset2 is None
    assert bands2 == [40, 20]


def test_cli_axis_subset_count() -> None:
    bands = [20]
    freqs = frequencies_for(bands)
    points = expand_matrix(bands, freqs, ["USB"], ["ON"], ["OFF", "ON"], ["YES"])
    assert len(points) == 2
    assert points[0].point_id == "20m_USB_ampON_phOFF_symYES"


def test_preset_yaml_matches_builtin() -> None:
    import yaml

    for name, expected in PRESET_BANDS.items():
        path = band_preset_path(name)
        assert path.is_file(), f"missing preset yaml {path}"
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        assert data.get("preset") == name
        assert [int(b) for b in (data.get("bands") or [])] == expected
        assert load_preset_bands(name) == expected
