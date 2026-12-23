"""Tests for the Design of Experiments (DOE) tools."""

#  This file is part of FAST-OAD : A framework for rapid Overall Aircraft Design
#  Copyright (C) 2026 ONERA & ISAE-SUPAERO
#  FAST is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#  You should have received a copy of the GNU General Public License
#  along with this program.  If not, see <https://www.gnu.org/licenses/>.

import os
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml
from numpy.testing import assert_allclose

import fastoad.api as oad
from fastoad.io import DataFile
from fastoad.io.configuration import FASTOADProblemConfigurator
from fastoad.openmdao.variables import Variable, VariableList

from ..doe import AGGREGATIONS

DATA_FOLDER_PATH = Path(__file__).parent / "data"
RESULTS_FOLDER_PATH = Path(__file__).parent / "results" / Path(__file__).stem

# Expected values are exact analytical results computed from the small fixture values
# (or OpenMDAO unit conversions), so only floating-point rounding remains.
RTOL = 1e-12
ATOL = 1e-12


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    shutil.rmtree(RESULTS_FOLDER_PATH, ignore_errors=True)
    yield
    shutil.rmtree(RESULTS_FOLDER_PATH, ignore_errors=True)


def _write_outputs_xml(calc_folder: Path, variables: dict[str, tuple[float, str]]) -> Path:
    """Write a minimal FAST-OAD output XML file in calc_folder."""
    calc_folder.mkdir(parents=True, exist_ok=True)
    variable_list = []
    for name, (value, unit) in variables.items():
        if unit:
            variable_list.append(Variable(name, val=value, units=unit, init_metadata=False))
        else:
            variable_list.append(Variable(name, val=value, init_metadata=False))
    output_path = calc_folder / "outputs.xml"
    DataFile(VariableList(variable_list)).save_as(output_path)
    return output_path


def _mission_row(name: str, time: float, cl: float, cd: float, sfc: float) -> dict:
    """Create one synthetic mission flight-point row with the columns used in DOE tests."""
    return {
        "name": name,
        "time [s]": time,
        "CL [-]": cl,
        "CD [-]": cd,
        "sfc [kg/N/s]": sfc,
    }


def _write_mission_csv(calc_folder: Path, rows: list[dict]) -> Path:
    """Write a synthetic mission flight-point CSV in a nested subfolder."""
    mission_path = calc_folder / "performance" / "out_file" / "flight_points.csv"
    mission_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(mission_path, index=False)
    return mission_path


def _sellar_config_dict(data_folder: Path, output_folder: Path, config_folder: Path) -> dict:
    """Build a Sellar DOE configuration using only paths relative to the config file."""
    # Sellar inputs and x bounds (0-10) come from the repository Sellar example (sellar2.yml).
    relative_data = Path(os.path.relpath(data_folder, config_folder)).as_posix()
    relative_output = Path(os.path.relpath(output_folder, config_folder)).as_posix()
    return {
        "title": "DOE Sellar example",
        "module_folders": [f"{relative_data}/cmd_sellar_example"],
        "input_file": f"{relative_data}/inputs.xml",
        "output_file": f"{relative_data}/outputs.xml",
        "model": {
            "group": {
                "nonlinear_solver": "om.NonlinearBlockGS(maxiter=100)",
                "disc1": {"id": "cmd_test.sellar.disc1"},
                "disc2": {"id": "cmd_test.sellar.disc2"},
            },
            "functions": {"id": "cmd_test.sellar.functions"},
        },
        "design_of_experiments": {
            "output_folder": relative_output,
            "sampling": {"method": "LHS", "n_samples": 3, "seed": 42},
            "variables": [{"name": "x", "lower": 0.0, "upper": 10.0}],
            "outputs": [{"name": "f"}, {"name": "g1"}],
        },
    }


@pytest.fixture
def sellar_doe_config(tmp_path):
    output_folder = tmp_path / "doe_output"
    config_path = tmp_path / "doe_sellar.yml"
    config_dict = _sellar_config_dict(DATA_FOLDER_PATH, output_folder, config_path.parent)
    config_path.write_text(yaml.safe_dump(config_dict), encoding="utf-8")
    return config_path, output_folder


@pytest.fixture
def mission_doe_folder(tmp_path):
    # Synthetic mission values chosen so that the expected cruise
    # aggregations (trapezoidal mean, max, unit conversion) are analytically verifiable.
    output_folder = tmp_path / "doe_mission"
    oad.generate_doe(
        variables=[{"name": "x", "lower": 0.0, "upper": 4.0}],
        sampling_method="FullFactorial",
        n_samples=5,
        output_folder=output_folder,
    )

    # Case 0: valid, with XML outputs and mission flight points.
    calc_0 = output_folder / "calc_0"
    _write_outputs_xml(
        calc_0,
        {
            "MTOW": (1500.0, "kg"),
            "f": (10.0, ""),
            "data:mission:sizing:all_targets_reached": (1.0, ""),
        },
    )
    _write_mission_csv(
        calc_0,
        [
            _mission_row("sizing_mission:main_route:cruise", 0.0, 0.5, 0.02, 1e-5),
            _mission_row("sizing_mission:main_route:cruise", 10.0, 0.6, 0.03, 2e-5),
            _mission_row("sizing_mission:main_route:cruise", 30.0, 0.7, 0.04, 3e-5),
            _mission_row("sizing_mission:main_route:climb:altitude_change", 5.0, 99.0, 99.0, 99.0),
            _mission_row("sizing_mission:diversion:cruise", 35.0, 9.0, 9.0, 9e-5),
            _mission_row("other_mission:main_route:cruise", 40.0, 8.0, 8.0, 8e-5),
        ],
    )

    # Case 1: mission did not converge -> must be skipped.
    calc_1 = output_folder / "calc_1"
    _write_outputs_xml(
        calc_1,
        {
            "MTOW": (999.0, "kg"),
            "f": (999.0, ""),
            "data:mission:sizing:all_targets_reached": (0.0, ""),
        },
    )
    _write_mission_csv(
        calc_1,
        [
            _mission_row("sizing_mission:main_route:cruise", 0.0, 0.1, 0.1, 1e-5),
            _mission_row("sizing_mission:main_route:cruise", 10.0, 0.1, 0.1, 1e-5),
        ],
    )

    # Case 2: missing output XML -> must be skipped.
    (output_folder / "calc_2").mkdir()

    # Case 3: converged but all requested outputs are missing -> must be skipped.
    calc_3 = output_folder / "calc_3"
    _write_outputs_xml(calc_3, {"data:mission:sizing:all_targets_reached": (1.0, "")})

    # Case 4: valid, with different values -> checks ID / input row mapping.
    calc_4 = output_folder / "calc_4"
    _write_outputs_xml(
        calc_4,
        {
            "MTOW": (2500.0, "kg"),
            "f": (40.0, ""),
            "data:mission:sizing:all_targets_reached": (1.0, ""),
        },
    )
    _write_mission_csv(
        calc_4,
        [
            _mission_row("sizing_mission:main_route:cruise", 0.0, 0.8, 0.05, 4e-5),
            _mission_row("sizing_mission:main_route:cruise", 20.0, 0.9, 0.06, 6e-5),
            _mission_row("sizing_mission:diversion:cruise", 25.0, 7.0, 7.0, 7e-5),
        ],
    )
    return output_folder


@pytest.fixture
def scoped_mission_doe_folder(tmp_path):
    # [TO VALIDATE] Synthetic values chosen so that mission/route/phase/segment maxima are distinct.
    output_folder = tmp_path / "doe_scoped_mission"
    oad.generate_doe(
        variables=[{"name": "x", "lower": 0.0, "upper": 1.0}],
        sampling_method="FullFactorial",
        n_samples=1,
        output_folder=output_folder,
    )
    calc_0 = output_folder / "calc_0"
    _write_outputs_xml(
        calc_0,
        {"f": (10.0, ""), "data:mission:sizing:all_targets_reached": (1.0, "")},
    )
    _write_mission_csv(
        calc_0,
        [
            _mission_row("sizing:main_route:climb:altitude_change", 0.0, 0.2, 0.02, 1e-5),
            _mission_row("sizing:main_route:climb:altitude_change", 10.0, 0.3, 0.03, 2e-5),
            _mission_row("sizing:main_route:climb:speed_change", 0.0, 0.9, 0.09, 9e-5),
            _mission_row("sizing:main_route:cruise", 0.0, 0.5, 0.04, 3e-5),
            _mission_row("sizing:main_route:cruise", 10.0, 0.7, 0.05, 4e-5),
            _mission_row("sizing:main_route:descent:altitude_change", 0.0, 0.6, 0.06, 5e-5),
            _mission_row("sizing:main_route:descent:altitude_change", 10.0, 0.8, 0.07, 6e-5),
            _mission_row("sizing:diversion:cruise", 0.0, 0.1, 0.01, 1e-5),
            _mission_row("sizing:global_reserve", 0.0, 0.95, 0.08, 8e-5),
        ],
    )
    return output_folder


def test_mean_aggregation_returns_arithmetic_mean():
    """Arithmetic mean equals the sum of values divided by their count (analytical definition)."""
    values = np.array([0.5, 0.6, 0.7])
    times = np.array([0.0, 10.0, 30.0])
    assert AGGREGATIONS["mean"](values, times) == pytest.approx(0.6)


def test_mean_time_aggregation_uses_trapezoidal_time_weighting():
    """Time-weighted mean follows the trapezoidal rule on CL(t) (analytical integral)."""
    values = np.array([0.5, 0.6, 0.7])
    times = np.array([0.0, 10.0, 30.0])
    expected = (0.5 * (0.5 + 0.6) * 10.0 + 0.5 * (0.6 + 0.7) * 20.0) / 30.0
    assert AGGREGATIONS["mean_time"](values, times) == pytest.approx(expected)


def test_mean_time_aggregation_falls_back_to_mean_without_valid_time():
    """Time-weighted mean falls back to arithmetic mean when time data is unusable (boundary)."""
    values = np.array([0.5, 0.6, 0.7])
    assert AGGREGATIONS["mean_time"](values, None) == pytest.approx(0.6)
    assert AGGREGATIONS["mean_time"](np.array([0.5]), np.array([1.0])) == pytest.approx(0.5)
    assert AGGREGATIONS["mean_time"](values, np.array([0.0, 0.0, 0.0])) == pytest.approx(0.6)


def test_min_aggregation_returns_smallest_sample_value():
    """Minimum aggregation returns the smallest value of the sample (analytical definition)."""
    values = np.array([0.5, 0.6, 0.7])
    assert AGGREGATIONS["min"](values, None) == pytest.approx(0.5)


def test_max_aggregation_returns_largest_sample_value():
    """Maximum aggregation returns the largest value of the sample (analytical definition)."""
    values = np.array([0.5, 0.6, 0.7])
    assert AGGREGATIONS["max"](values, None) == pytest.approx(0.7)


def _write_lhs_file(output_folder: Path, seed: int = 42):
    """Generate an LHS DOE CSV with two variables for sampling tests."""
    return oad.generate_doe(
        variables=[
            {"name": "alpha", "lower": 1.0, "upper": 3.0, "units": "deg"},
            {"name": "beta", "lower": -2.0, "upper": 2.0},
        ],
        sampling_method="LHS",
        n_samples=5,
        seed=seed,
        output_folder=output_folder,
    )


def test_generate_doe_lhs_writes_three_header_csv_with_ids_and_units(tmp_path):
    """LHS DOE CSV has three headers (name, type, unit), IDs 0..N-1 and declared units."""
    output_folder = tmp_path / "doe"
    doe_inputs = _write_lhs_file(output_folder)

    assert list(doe_inputs.columns.names) == ["name", "type", "unit"]
    assert list(doe_inputs[("ID", "-", "")]) == [0, 1, 2, 3, 4]
    assert set(doe_inputs.columns) == {
        ("ID", "-", ""),
        ("alpha", "input", "deg"),
        ("beta", "input", ""),
    }

    csv_path = output_folder / "DOE_inputs.csv"
    assert csv_path.is_file()
    reloaded = oad.read_doe_csv(csv_path)
    assert list(reloaded.columns.names) == ["name", "type", "unit"]
    # Exact CSV round-trip; tolerance only covers text serialization of floats.
    pd.testing.assert_frame_equal(doe_inputs, reloaded, rtol=RTOL, atol=ATOL)


def test_generate_doe_lhs_samples_stay_within_bounds(tmp_path):
    """LHS samples respect the [lower, upper] bounds of each variable (DOE bounds definition)."""
    doe_inputs = _write_lhs_file(tmp_path / "doe")
    assert doe_inputs[("alpha", "input", "deg")].between(1.0, 3.0).all()
    assert doe_inputs[("beta", "input", "")].between(-2.0, 2.0).all()


def test_generate_doe_lhs_is_reproducible_with_seed(tmp_path):
    """Same seed gives identical LHS samples (reproducibility property)."""
    first = _write_lhs_file(tmp_path / "doe", seed=42)
    second = _write_lhs_file(tmp_path / "doe", seed=42)
    pd.testing.assert_frame_equal(first, second, rtol=RTOL, atol=ATOL)


def test_generate_doe_uses_default_seed_42(tmp_path):
    """When no seed is given, LHS sampling uses the documented default seed 42."""
    variables = [{"name": "x", "lower": 0.0, "upper": 1.0}]
    default = oad.generate_doe(
        variables=variables,
        sampling_method="LHS",
        n_samples=3,
        output_folder=tmp_path / "default",
    )
    explicit = oad.generate_doe(
        variables=variables,
        sampling_method="LHS",
        n_samples=3,
        seed=42,
        output_folder=tmp_path / "explicit",
    )
    pd.testing.assert_frame_equal(default, explicit, rtol=RTOL, atol=ATOL)


def test_generate_doe_lhs_changes_when_seed_changes(tmp_path):
    """Changing the seed changes the LHS draw (non-degenerate random sampling property)."""
    first = _write_lhs_file(tmp_path / "doe", seed=42)
    other = _write_lhs_file(tmp_path / "doe", seed=43)
    assert not np.allclose(
        other[("alpha", "input", "deg")],
        first[("alpha", "input", "deg")],
        rtol=RTOL,
        atol=ATOL,
    )


def test_generate_doe_full_factorial_covers_all_level_combinations(tmp_path):
    """FullFactorial with N levels per variable produces N**d combinations (definition)."""
    doe_inputs = oad.generate_doe(
        variables=[
            {"name": "x", "lower": 0.0, "upper": 4.0},
            {"name": "y", "lower": 10.0, "upper": 20.0},
        ],
        sampling_method="FullFactorial",
        n_samples=3,
        output_folder=tmp_path / "ff",
    )

    assert len(doe_inputs) == 9
    assert list(doe_inputs[("ID", "-", "")]) == list(range(9))
    # Expected levels are the exact bound values; tolerance covers float comparison only.
    assert_allclose(
        sorted(set(doe_inputs[("x", "input", "")])), [0.0, 2.0, 4.0], rtol=RTOL, atol=ATOL
    )
    assert_allclose(
        sorted(set(doe_inputs[("y", "input", "")])),
        [10.0, 15.0, 20.0],
        rtol=RTOL,
        atol=ATOL,
    )


def test_generate_doe_random_is_reproducible_with_seed(tmp_path):
    """Same seed gives identical Random samples (reproducibility property)."""
    variables = [{"name": "x", "lower": 0.0, "upper": 1.0}]
    first = oad.generate_doe(
        variables=variables,
        sampling_method="Random",
        n_samples=4,
        seed=42,
        output_folder=tmp_path / "random",
    )
    second = oad.generate_doe(
        variables=variables,
        sampling_method="Random",
        n_samples=4,
        seed=42,
        output_folder=tmp_path / "random",
    )
    pd.testing.assert_frame_equal(first, second, rtol=RTOL, atol=ATOL)


def test_generate_doe_random_samples_stay_within_bounds(tmp_path):
    """Random samples respect the [lower, upper] bounds of each variable (DOE bounds definition)."""
    samples = oad.generate_doe(
        variables=[{"name": "x", "lower": 0.0, "upper": 1.0}],
        sampling_method="Random",
        n_samples=4,
        seed=42,
        output_folder=tmp_path / "random",
    )
    assert samples[("x", "input", "")].between(0.0, 1.0).all()


def test_generate_doe_requires_variables(tmp_path):
    """Missing DOE variables must raise a clear ValueError (input validation)."""
    with pytest.raises(ValueError, match="No DOE variables"):
        oad.generate_doe(output_folder=tmp_path / "bad")


def test_generate_doe_rejects_non_increasing_bounds(tmp_path):
    """Invalid bounds lower >= upper must raise ValueError (out-of-domain input)."""
    with pytest.raises(ValueError, match="Invalid bounds"):
        oad.generate_doe(
            variables=[{"name": "x", "lower": 2.0, "upper": 1.0}],
            n_samples=2,
            output_folder=tmp_path / "bad",
        )
    with pytest.raises(ValueError, match="Invalid bounds"):
        oad.generate_doe(
            variables=[{"name": "x", "lower": 1.0, "upper": 1.0}],
            n_samples=2,
            output_folder=tmp_path / "bad",
        )


def test_generate_doe_rejects_variable_without_bounds(tmp_path):
    """A DOE variable without lower/upper bounds must raise ValueError (input validation)."""
    with pytest.raises(ValueError, match="must define 'lower' and 'upper'"):
        oad.generate_doe(
            variables=[{"name": "x", "lower": 1.0}],
            n_samples=2,
            output_folder=tmp_path / "bad",
        )


def test_generate_doe_rejects_unknown_sampling_method(tmp_path):
    """Unknown sampling methods must raise ValueError (out-of-domain input)."""
    with pytest.raises(ValueError, match="Unknown sampling method"):
        oad.generate_doe(
            variables=[{"name": "x", "lower": 0.0, "upper": 1.0}],
            sampling_method="Sobol",
            n_samples=2,
            output_folder=tmp_path / "bad",
        )


def test_generate_doe_rejects_non_positive_sample_count(tmp_path):
    """Zero or negative sample counts must raise ValueError (out-of-domain input)."""
    with pytest.raises(ValueError, match="positive integer"):
        oad.generate_doe(
            variables=[{"name": "x", "lower": 0.0, "upper": 1.0}],
            n_samples=0,
            output_folder=tmp_path / "bad",
        )
    with pytest.raises(ValueError, match="positive integer"):
        oad.generate_doe(
            variables=[{"name": "x", "lower": 0.0, "upper": 1.0}],
            n_samples=-1,
            output_folder=tmp_path / "bad",
        )


def test_read_doe_csv_reads_three_header_file(tmp_path):
    """read_doe_csv returns a named MultiIndex for a three-header DOE CSV (format definition)."""
    path = tmp_path / "three_header.csv"
    path.write_text("ID;x;y\n-;input;output\n;m;kg\n0;1.5;2.0\n1;2.5;3.0\n", encoding="utf-8")
    data_frame = oad.read_doe_csv(path)

    assert list(data_frame.columns.names) == ["name", "type", "unit"]
    assert list(data_frame.columns) == [
        ("ID", "-", ""),
        ("x", "input", "m"),
        ("y", "output", "kg"),
    ]
    assert_allclose(data_frame[("x", "input", "m")], [1.5, 2.5], rtol=RTOL, atol=ATOL)
    assert_allclose(data_frame[("y", "output", "kg")], [2.0, 3.0], rtol=RTOL, atol=ATOL)


def test_read_doe_csv_reads_one_header_file(tmp_path):
    """read_doe_csv returns flat columns for a simple one-header input CSV (input format)."""
    path = tmp_path / "one_header.csv"
    pd.DataFrame({"x": [1.0, 2.0], "y": [3.0, 4.0]}).to_csv(path, index=False)
    data_frame = oad.read_doe_csv(path)
    assert list(data_frame.columns) == ["x", "y"]
    assert_allclose(data_frame["x"], [1.0, 2.0], rtol=RTOL, atol=ATOL)


def test_configuration_doe_definition_resolves_relative_paths(sellar_doe_config):
    """get_doe_definition returns DOE settings with paths resolved from the config folder."""
    config_path, output_folder = sellar_doe_config
    configuration = FASTOADProblemConfigurator(config_path)
    doe_definition = configuration.get_doe_definition()

    assert Path(doe_definition["output_folder"]).resolve() == output_folder.resolve()
    assert doe_definition["sampling"]["method"] == "LHS"
    assert len(doe_definition["variables"]) == 1


def test_configuration_doe_definition_is_none_without_section():
    """get_doe_definition returns None when the configuration has no DOE section."""
    configuration = FASTOADProblemConfigurator(DATA_FOLDER_PATH / "sellar2.yml")
    assert configuration.get_doe_definition() is None


def test_generate_run_and_collect_sellar_doe(sellar_doe_config):
    """DOE workflow on the repository Sellar model returns consistent IDs and collected outputs."""
    config_path, config_output_folder = sellar_doe_config
    output_folder = RESULTS_FOLDER_PATH / "sellar_end_to_end"
    shutil.rmtree(output_folder, ignore_errors=True)

    inputs = oad.generate_doe(config_path, output_folder=output_folder)
    assert (output_folder / "DOE_inputs.csv").is_file()
    assert len(inputs) == 3
    assert list(inputs[("ID", "-", "")]) == [0, 1, 2]

    results = oad.run_doe(
        config_path,
        output_folder=output_folder,
        max_workers=1,
        use_MPI_if_available=False,
    )
    assert len(results) == 3
    assert all(result is not None for result in results)
    assert sorted(path.name for path in output_folder.glob("calc_*")) == [
        "calc_0",
        "calc_1",
        "calc_2",
    ]
    assert not config_output_folder.exists()

    outputs = oad.collect_doe_data(config_path, output_folder=output_folder)
    assert list(outputs.columns.names) == ["name", "type", "unit"]
    assert list(outputs[("ID", "-", "")]) == [0, 1, 2]
    assert_allclose(
        outputs[("x", "input", "")],
        inputs[("x", "input", "")],
        rtol=RTOL,
        atol=ATOL,
    )
    assert np.isfinite(outputs[("f", "output", "unitless")]).all()
    assert np.isfinite(outputs[("g1", "output", "unitless")]).all()

    datafile = DataFile(output_folder / "calc_1" / "outputs.xml")
    assert outputs[("f", "output", "unitless")].iloc[1] == pytest.approx(datafile["f"].get_val())

    output_csv = output_folder / "DOE_output.csv"
    assert output_csv.is_file()
    reloaded = oad.read_doe_csv(output_csv)
    assert list(reloaded[("ID", "-", "")]) == [0, 1, 2]
    assert_allclose(
        reloaded[("f", "output", "unitless")],
        outputs[("f", "output", "unitless")],
        rtol=RTOL,
        atol=ATOL,
    )


def test_run_doe_with_one_header_csv_maps_rows_to_calc_folders(sellar_doe_config):
    """One-header CSV rows run in order with ID equal to calc folder number.

    An ID column in the user CSV is ignored: row order defines the calc ID.
    """
    config_path, _ = sellar_doe_config
    output_folder = RESULTS_FOLDER_PATH / "user_csv_run"
    shutil.rmtree(output_folder, ignore_errors=True)
    RESULTS_FOLDER_PATH.mkdir(parents=True, exist_ok=True)

    csv_path = RESULTS_FOLDER_PATH / "user_samples.csv"
    pd.DataFrame({"ID": [100, 200], "x": [1.0, 2.5]}).to_csv(csv_path, index=False)

    results = oad.run_doe(
        config_path,
        doe_csv_path=csv_path,
        output_folder=output_folder,
        max_workers=1,
        use_MPI_if_available=False,
    )
    assert len(results) == 2
    assert all(result is not None for result in results)
    assert (output_folder / "calc_0").is_dir()
    assert (output_folder / "calc_1").is_dir()

    collected = oad.collect_doe_data(
        config_path, output_folder=output_folder, doe_csv_path=csv_path
    )
    assert list(collected[("ID", "-", "")]) == [0, 1]
    assert_allclose(collected[("x", "input", "")], [1.0, 2.5], rtol=RTOL, atol=ATOL)
    assert np.isfinite(collected[("f", "output", "unitless")]).all()


def test_generate_doe_from_config_input_csv_normalises_samples(sellar_doe_config, tmp_path):
    """A configuration input_csv is converted into a three-header DOE CSV with IDs 0..N-1."""
    _, default_output = sellar_doe_config
    input_csv = tmp_path / "external_samples.csv"
    pd.DataFrame({"x": [1.5, 3.5, 7.5]}).to_csv(input_csv, index=False)

    config_dict = _sellar_config_dict(DATA_FOLDER_PATH, default_output, tmp_path)
    config_dict["design_of_experiments"]["input_csv"] = input_csv.name
    config_dict["design_of_experiments"].pop("variables")
    config_path = tmp_path / "doe_with_input_csv.yml"
    config_path.write_text(yaml.safe_dump(config_dict), encoding="utf-8")

    inputs = oad.generate_doe(config_path)
    assert list(inputs[("ID", "-", "")]) == [0, 1, 2]
    assert_allclose(inputs[("x", "input", "")], [1.5, 3.5, 7.5], rtol=RTOL, atol=ATOL)

    reloaded = oad.read_doe_csv(default_output / "DOE_inputs.csv")
    assert_allclose(reloaded[("x", "input", "")], [1.5, 3.5, 7.5], rtol=RTOL, atol=ATOL)


def test_collect_doe_data_skips_non_converged_missing_xml_and_all_nan_cases(mission_doe_folder):
    """Cases without readable/converged data or with all-NaN outputs are excluded.

    Convergence rules are applied as specified for the DOE collection.
    """
    result = oad.collect_doe_data(
        output_folder=mission_doe_folder,
        outputs=[{"name": "MTOW", "units": "t"}],
    )
    assert list(result[("ID", "-", "")]) == [0, 4]


def test_collect_doe_data_collects_xml_outputs_with_units_and_nan_for_missing(mission_doe_folder):
    """XML outputs are converted to requested units; missing variables become NaN.

    Unit conversion is handled by DataFile.get_val(new_units=...).
    """
    result = oad.collect_doe_data(
        output_folder=mission_doe_folder,
        outputs=[
            {"name": "MTOW", "units": "t"},
            {"name": "f"},
            {"name": "missing_var"},
        ],
    )

    assert list(result[("ID", "-", "")]) == [0, 4]
    # 1500 kg -> 1.5 t and 2500 kg -> 2.5 t (1 t = 1000 kg, analytical conversion).
    assert_allclose(result[("MTOW", "output", "t")], [1.5, 2.5], rtol=RTOL, atol=ATOL)
    assert_allclose(result[("f", "output", "")], [10.0, 40.0], rtol=RTOL, atol=ATOL)
    assert result[("missing_var", "output", "")].isna().all()
    # Inputs are matched by ID: calc_0 -> x=0, calc_4 -> x=4.
    assert_allclose(result[("x", "input", "")], [0.0, 4.0], rtol=RTOL, atol=ATOL)


def test_collect_doe_data_aggregates_mission_outputs_on_main_route_cruise(mission_doe_folder):
    """Mission outputs use main-route cruise only, chosen aggregation and unit conversion.

    Expected values are computed analytically from the synthetic fixture values.
    """
    mission_outputs = [
        {"name": "sizing_mission:CL", "units": "-"},
        {"name": "sizing_mission:CD", "units": "-", "aggregation": "max"},
        {"name": "sizing_mission:sfc", "units": "g/kN/s", "aggregation": "mean"},
    ]
    result = oad.collect_doe_data(
        output_folder=mission_doe_folder,
        outputs=[{"name": "f"}],
        mission_outputs=mission_outputs,
    )

    assert list(result[("ID", "-", "")]) == [0, 4]
    # Analytical trapezoidal means on the main-route cruise points of calc_0 and calc_4.
    expected_cl = [
        (0.5 * (0.5 + 0.6) * 10.0 + 0.5 * (0.6 + 0.7) * 20.0) / 30.0,
        0.5 * (0.8 + 0.9) * 20.0 / 20.0,
    ]
    assert_allclose(
        result[("sizing_mission:CL", "output", "-")],
        expected_cl,
        rtol=RTOL,
        atol=ATOL,
    )
    assert_allclose(
        result[("sizing_mission:CD", "output", "-")],
        [0.04, 0.06],
        rtol=RTOL,
        atol=ATOL,
    )
    # Mean sfc in kg/N/s is 2e-5 and 5e-5; 1 kg/N/s = 1e6 g/kN/s (analytical conversion).
    assert_allclose(
        result[("sizing_mission:sfc", "output", "g/kN/s")],
        [20.0, 50.0],
        rtol=RTOL,
        atol=ATOL,
    )

    reloaded = oad.read_doe_csv(mission_doe_folder / "DOE_output.csv")
    assert list(reloaded.columns.names) == ["name", "type", "unit"]
    assert_allclose(
        reloaded[("sizing_mission:CL", "output", "-")],
        expected_cl,
        rtol=RTOL,
        atol=ATOL,
    )


def test_collect_mission_output_applies_to_whole_mission(scoped_mission_doe_folder):
    """A mission-only applies_to scope aggregates all flight points of that mission."""
    result = oad.collect_doe_data(
        output_folder=scoped_mission_doe_folder,
        outputs=[{"name": "f"}],
        mission_outputs=[
            {
                "name": "sizing:CL",
                "applies_to": "sizing",
                "units": "-",
                "aggregation": "max",
            }
        ],
    )
    assert result[("sizing:CL", "output", "-")].iloc[0] == pytest.approx(0.95)


def test_collect_mission_output_applies_to_route(scoped_mission_doe_folder):
    """A route applies_to scope aggregates only that route's flight points (scope prefix)."""
    result = oad.collect_doe_data(
        output_folder=scoped_mission_doe_folder,
        outputs=[{"name": "f"}],
        mission_outputs=[
            {
                "name": "sizing:main_route:CL",
                "applies_to": "sizing:main_route",
                "units": "-",
                "aggregation": "max",
            }
        ],
    )
    assert result[("sizing:main_route:CL", "output", "-")].iloc[0] == pytest.approx(0.9)


def test_collect_mission_output_applies_to_phase(scoped_mission_doe_folder):
    """A phase applies_to scope aggregates only flight points below that phase (scope prefix)."""
    result = oad.collect_doe_data(
        output_folder=scoped_mission_doe_folder,
        outputs=[{"name": "f"}],
        mission_outputs=[
            {
                "name": "sizing:main_route:climb:CL",
                "applies_to": "sizing:main_route:climb",
                "units": "-",
                "aggregation": "max",
            }
        ],
    )
    assert result[("sizing:main_route:climb:CL", "output", "-")].iloc[0] == pytest.approx(0.9)


def test_collect_mission_output_applies_to_segment(scoped_mission_doe_folder):
    """A segment applies_to scope aggregates only that segment's flight points (scope prefix)."""
    result = oad.collect_doe_data(
        output_folder=scoped_mission_doe_folder,
        outputs=[{"name": "f"}],
        mission_outputs=[
            {
                "name": "sizing:main_route:climb:altitude_change:CL",
                "applies_to": "sizing:main_route:climb:altitude_change",
                "units": "-",
                "aggregation": "max",
            }
        ],
    )
    assert result[("sizing:main_route:climb:altitude_change:CL", "output", "-")].iloc[
        0
    ] == pytest.approx(0.3)


def test_collect_mission_output_applies_to_missing_scope_returns_nan(scoped_mission_doe_folder):
    """A missing applies_to scope gives NaN without skipping a valid calculation."""
    result = oad.collect_doe_data(
        output_folder=scoped_mission_doe_folder,
        outputs=[{"name": "f"}],
        mission_outputs=[
            {
                "name": "sizing:CL",
                "applies_to": "sizing:missing_route",
                "units": "-",
                "aggregation": "max",
            }
        ],
    )
    assert result[("f", "output", "")].iloc[0] == pytest.approx(10.0)
    assert result[("sizing:CL", "output", "-")].isna().all()


def test_collect_mission_output_rejects_invalid_applies_to(tmp_path):
    """An applies_to scope with an empty hierarchy component must raise ValueError."""
    folder = tmp_path / "doe"
    folder.mkdir()
    with pytest.raises(ValueError, match="Invalid 'applies_to'"):
        oad.collect_doe_data(
            output_folder=folder,
            mission_outputs=[
                {"name": "sizing:CL", "applies_to": "sizing::main_route", "units": "-"}
            ],
        )


def test_configuration_accepts_mission_output_applies_to(tmp_path):
    """The configuration schema accepts the applies_to keyword on mission outputs."""
    output_folder = tmp_path / "doe_output"
    config_dict = _sellar_config_dict(DATA_FOLDER_PATH, output_folder, tmp_path)
    config_dict["design_of_experiments"]["mission_outputs"] = [
        {
            "name": "sizing:CL",
            "applies_to": "sizing:main_route",
            "units": "-",
            "aggregation": "max",
        }
    ]
    config_path = tmp_path / "doe_scoped.yml"
    config_path.write_text(yaml.safe_dump(config_dict), encoding="utf-8")

    doe_definition = FASTOADProblemConfigurator(config_path).get_doe_definition()
    assert doe_definition["mission_outputs"][0]["applies_to"] == "sizing:main_route"


def test_collect_doe_data_keeps_row_with_nan_when_mission_csv_missing(tmp_path):
    """A converged case without mission CSV is kept with NaN mission output (missing data)."""
    output_folder = tmp_path / "doe_no_mission"
    oad.generate_doe(
        variables=[{"name": "x", "lower": 0.0, "upper": 1.0}],
        sampling_method="FullFactorial",
        n_samples=1,
        output_folder=output_folder,
    )
    calc_0 = output_folder / "calc_0"
    _write_outputs_xml(
        calc_0,
        {"f": (10.0, ""), "data:mission:sizing:all_targets_reached": (1.0, "")},
    )

    result = oad.collect_doe_data(
        output_folder=output_folder,
        outputs=[{"name": "f"}],
        mission_outputs=[{"name": "sizing_mission:CL", "units": "-"}],
    )

    assert list(result[("ID", "-", "")]) == [0]
    assert result[("f", "output", "")].iloc[0] == pytest.approx(10.0)
    assert result[("sizing_mission:CL", "output", "-")].isna().all()


def test_collect_doe_data_returns_nan_when_no_cruise_rows(tmp_path):
    """A mission CSV without cruise rows yields NaN mission outputs and keeps the case."""
    output_folder = tmp_path / "doe_no_cruise"
    oad.generate_doe(
        variables=[{"name": "x", "lower": 0.0, "upper": 1.0}],
        sampling_method="FullFactorial",
        n_samples=1,
        output_folder=output_folder,
    )
    calc_0 = output_folder / "calc_0"
    _write_outputs_xml(
        calc_0,
        {"f": (10.0, ""), "data:mission:sizing:all_targets_reached": (1.0, "")},
    )
    _write_mission_csv(
        calc_0,
        [_mission_row("sizing_mission:main_route:climb:altitude_change", 0.0, 0.5, 0.02, 1e-5)],
    )

    result = oad.collect_doe_data(
        output_folder=output_folder,
        outputs=[{"name": "f"}],
        mission_outputs=[{"name": "sizing_mission:CL", "units": "-"}],
    )

    assert list(result[("ID", "-", "")]) == [0]
    assert result[("sizing_mission:CL", "output", "-")].isna().all()


def test_collect_doe_data_rejects_mission_output_without_mission_name(tmp_path):
    """Mission output names without '<mission_name>:<field>' format must raise ValueError."""
    folder = tmp_path / "doe"
    folder.mkdir()
    with pytest.raises(ValueError, match="mission_name"):
        oad.collect_doe_data(output_folder=folder, mission_outputs=[{"name": "CL"}])


def test_collect_doe_data_rejects_unknown_aggregation(tmp_path):
    """Unknown mission aggregation names must raise ValueError (out-of-domain input)."""
    folder = tmp_path / "doe"
    folder.mkdir()
    with pytest.raises(ValueError, match="Unknown aggregation"):
        oad.collect_doe_data(
            output_folder=folder,
            mission_outputs=[{"name": "sizing:CL", "aggregation": "median"}],
        )


def test_collect_doe_data_raises_for_missing_output_folder(tmp_path):
    """Collecting from a non-existing output folder must raise FileNotFoundError."""
    with pytest.raises(FileNotFoundError, match="DOE output folder does not exist"):
        oad.collect_doe_data(output_folder=tmp_path / "missing")


def test_collect_doe_data_raises_for_missing_input_csv(tmp_path):
    """Collecting without the DOE input CSV must raise FileNotFoundError."""
    folder = tmp_path / "doe"
    folder.mkdir()
    with pytest.raises(FileNotFoundError, match="DOE input CSV file not found"):
        oad.collect_doe_data(output_folder=folder)


def test_run_doe_raises_for_missing_input_csv(sellar_doe_config, tmp_path):
    """Running a DOE without the input CSV must raise FileNotFoundError."""
    config_path, _ = sellar_doe_config
    with pytest.raises(FileNotFoundError, match="DOE input CSV file not found"):
        oad.run_doe(
            config_path,
            output_folder=tmp_path / "empty",
            max_workers=1,
            use_MPI_if_available=False,
        )


def test_run_doe_raises_without_doe_configuration_section():
    """Running a DOE on a configuration without design_of_experiments must raise ValueError."""
    with pytest.raises(ValueError, match="design_of_experiments"):
        oad.run_doe(DATA_FOLDER_PATH / "sellar2.yml")
