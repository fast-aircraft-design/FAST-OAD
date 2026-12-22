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

import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

import fastoad.api as oad
from fastoad.io import DataFile
from fastoad.io.configuration import FASTOADProblemConfigurator
from fastoad.openmdao.variables import Variable, VariableList

from ..doe import AGGREGATIONS

DATA_FOLDER_PATH = Path(__file__).parent / "data"
RESULTS_FOLDER_PATH = Path(__file__).parent / "results" / Path(__file__).stem


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    shutil.rmtree(RESULTS_FOLDER_PATH, ignore_errors=True)


def _write_outputs_xml(calc_folder: Path, variables: dict[str, tuple[float, str]]) -> Path:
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


def _write_mission_csv(calc_folder: Path, rows: list[dict]) -> Path:
    mission_path = calc_folder / "performance" / "out_file" / "flight_points.csv"
    mission_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(mission_path, index=False)
    return mission_path


def _sellar_config_dict(output_folder: Path) -> dict:
    return {
        "title": "DOE Sellar example",
        "module_folders": [(DATA_FOLDER_PATH / "cmd_sellar_example").as_posix()],
        "input_file": (DATA_FOLDER_PATH / "inputs.xml").as_posix(),
        "output_file": (DATA_FOLDER_PATH / "outputs.xml").as_posix(),
        "model": {
            "group": {
                "nonlinear_solver": "om.NonlinearBlockGS(maxiter=100)",
                "disc1": {"id": "cmd_test.sellar.disc1"},
                "disc2": {"id": "cmd_test.sellar.disc2"},
            },
            "functions": {"id": "cmd_test.sellar.functions"},
        },
        "design_of_experiments": {
            "output_folder": output_folder.as_posix(),
            "sampling": {"method": "LHS", "n_samples": 3, "seed": 42},
            "variables": [{"name": "x", "lower": 0.0, "upper": 10.0}],
            "outputs": [{"name": "f"}, {"name": "g1"}],
        },
    }


@pytest.fixture
def sellar_doe_config(tmp_path):
    output_folder = tmp_path / "doe_output"
    config_path = tmp_path / "doe_sellar.yml"
    config_path.write_text(yaml.safe_dump(_sellar_config_dict(output_folder)), encoding="utf-8")
    return config_path, output_folder


@pytest.fixture
def mission_doe_folder(tmp_path):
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
            {
                "name": "sizing_mission:main_route:cruise",
                "time [s]": 0.0,
                "CL [-]": 0.5,
                "CD [-]": 0.02,
                "sfc [kg/N/s]": 1e-5,
            },
            {
                "name": "sizing_mission:main_route:cruise",
                "time [s]": 10.0,
                "CL [-]": 0.6,
                "CD [-]": 0.03,
                "sfc [kg/N/s]": 2e-5,
            },
            {
                "name": "sizing_mission:main_route:cruise",
                "time [s]": 30.0,
                "CL [-]": 0.7,
                "CD [-]": 0.04,
                "sfc [kg/N/s]": 3e-5,
            },
            {
                "name": "sizing_mission:main_route:climb:altitude_change",
                "time [s]": 5.0,
                "CL [-]": 99.0,
                "CD [-]": 99.0,
                "sfc [kg/N/s]": 99.0,
            },
            {
                "name": "sizing_mission:diversion:cruise",
                "time [s]": 35.0,
                "CL [-]": 9.0,
                "CD [-]": 9.0,
                "sfc [kg/N/s]": 9e-5,
            },
            {
                "name": "other_mission:main_route:cruise",
                "time [s]": 40.0,
                "CL [-]": 8.0,
                "CD [-]": 8.0,
                "sfc [kg/N/s]": 8e-5,
            },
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
            {
                "name": "sizing_mission:main_route:cruise",
                "time [s]": 0.0,
                "CL [-]": 0.1,
                "CD [-]": 0.1,
                "sfc [kg/N/s]": 1e-5,
            },
            {
                "name": "sizing_mission:main_route:cruise",
                "time [s]": 10.0,
                "CL [-]": 0.1,
                "CD [-]": 0.1,
                "sfc [kg/N/s]": 1e-5,
            },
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
            {
                "name": "sizing_mission:main_route:cruise",
                "time [s]": 0.0,
                "CL [-]": 0.8,
                "CD [-]": 0.05,
                "sfc [kg/N/s]": 4e-5,
            },
            {
                "name": "sizing_mission:main_route:cruise",
                "time [s]": 20.0,
                "CL [-]": 0.9,
                "CD [-]": 0.06,
                "sfc [kg/N/s]": 6e-5,
            },
            {
                "name": "sizing_mission:diversion:cruise",
                "time [s]": 25.0,
                "CL [-]": 7.0,
                "CD [-]": 7.0,
                "sfc [kg/N/s]": 7e-5,
            },
        ],
    )
    return output_folder


def test_aggregations():
    values = np.array([0.5, 0.6, 0.7])
    times = np.array([0.0, 10.0, 30.0])

    assert AGGREGATIONS["mean"](values, times) == pytest.approx(0.6)
    assert AGGREGATIONS["mean_time"](values, times) == pytest.approx(18.5 / 30.0)
    assert AGGREGATIONS["min"](values, times) == pytest.approx(0.5)
    assert AGGREGATIONS["max"](values, times) == pytest.approx(0.7)

    # Fallbacks of the time-weighted mean
    assert AGGREGATIONS["mean_time"](values, None) == pytest.approx(0.6)
    assert AGGREGATIONS["mean_time"](np.array([0.5]), np.array([1.0])) == pytest.approx(0.5)
    assert AGGREGATIONS["mean_time"](values, np.array([0.0, 0.0, 0.0])) == pytest.approx(0.6)


def test_generate_doe_lhs(tmp_path):
    output_folder = tmp_path / "doe"
    variables = [
        {"name": "alpha", "lower": 1.0, "upper": 3.0, "units": "deg"},
        {"name": "beta", "lower": -2.0, "upper": 2.0},
    ]

    doe_inputs = oad.generate_doe(
        variables=variables,
        sampling_method="LHS",
        n_samples=5,
        seed=12,
        output_folder=output_folder,
    )

    assert list(doe_inputs.columns.names) == ["name", "type", "unit"]
    assert list(doe_inputs[("ID", "-", "")]) == [0, 1, 2, 3, 4]
    assert set(doe_inputs.columns) == {
        ("ID", "-", ""),
        ("alpha", "input", "deg"),
        ("beta", "input", ""),
    }
    assert doe_inputs[("alpha", "input", "deg")].between(1.0, 3.0).all()
    assert doe_inputs[("beta", "input", "")].between(-2.0, 2.0).all()

    csv_path = output_folder / "DOE_inputs.csv"
    assert csv_path.is_file()
    reloaded = oad.read_doe_csv(csv_path)
    assert list(reloaded.columns.names) == ["name", "type", "unit"]
    pd.testing.assert_frame_equal(doe_inputs, reloaded)

    same_seed = oad.generate_doe(
        variables=variables,
        sampling_method="LHS",
        n_samples=5,
        seed=12,
        output_folder=output_folder,
    )
    pd.testing.assert_frame_equal(doe_inputs, same_seed)

    other_seed = oad.generate_doe(
        variables=variables,
        sampling_method="LHS",
        n_samples=5,
        seed=13,
        output_folder=output_folder,
    )
    assert not np.allclose(
        other_seed[("alpha", "input", "deg")], doe_inputs[("alpha", "input", "deg")]
    )


def test_generate_doe_full_factorial(tmp_path):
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
    np.testing.assert_allclose(sorted(set(doe_inputs[("x", "input", "")])), [0.0, 2.0, 4.0])
    np.testing.assert_allclose(sorted(set(doe_inputs[("y", "input", "")])), [10.0, 15.0, 20.0])


def test_generate_doe_random_reproducible(tmp_path):
    variables = [{"name": "x", "lower": 0.0, "upper": 1.0}]
    first = oad.generate_doe(
        variables=variables,
        sampling_method="Random",
        n_samples=4,
        seed=7,
        output_folder=tmp_path / "random",
    )
    second = oad.generate_doe(
        variables=variables,
        sampling_method="Random",
        n_samples=4,
        seed=7,
        output_folder=tmp_path / "random",
    )
    pd.testing.assert_frame_equal(first, second)
    assert first[("x", "input", "")].between(0.0, 1.0).all()


def test_generate_doe_invalid_arguments(tmp_path):
    output_folder = tmp_path / "bad"
    with pytest.raises(ValueError, match="No DOE variables"):
        oad.generate_doe(output_folder=output_folder)
    with pytest.raises(ValueError, match="Invalid bounds"):
        oad.generate_doe(
            variables=[{"name": "x", "lower": 2.0, "upper": 1.0}],
            n_samples=2,
            output_folder=output_folder,
        )
    with pytest.raises(ValueError, match="must define 'lower' and 'upper'"):
        oad.generate_doe(
            variables=[{"name": "x", "lower": 1.0}],
            n_samples=2,
            output_folder=output_folder,
        )
    with pytest.raises(ValueError, match="Unknown sampling method"):
        oad.generate_doe(
            variables=[{"name": "x", "lower": 0.0, "upper": 1.0}],
            sampling_method="Sobol",
            n_samples=2,
            output_folder=output_folder,
        )
    with pytest.raises(ValueError, match="positive integer"):
        oad.generate_doe(
            variables=[{"name": "x", "lower": 0.0, "upper": 1.0}],
            n_samples=0,
            output_folder=output_folder,
        )


def test_read_doe_csv_formats(tmp_path):
    three_header_path = tmp_path / "three_header.csv"
    three_header_path.write_text(
        "ID;x;y\n-;input;output\n;m;kg\n0;1.5;2.0\n1;2.5;3.0\n", encoding="utf-8"
    )
    three_header = oad.read_doe_csv(three_header_path)
    assert list(three_header.columns.names) == ["name", "type", "unit"]
    assert list(three_header.columns) == [
        ("ID", "-", ""),
        ("x", "input", "m"),
        ("y", "output", "kg"),
    ]
    assert three_header[("x", "input", "m")].tolist() == [1.5, 2.5]
    assert three_header[("y", "output", "kg")].tolist() == [2.0, 3.0]

    one_header_path = tmp_path / "one_header.csv"
    pd.DataFrame({"x": [1.0, 2.0], "y": [3.0, 4.0]}).to_csv(one_header_path, index=False)
    one_header = oad.read_doe_csv(one_header_path)
    assert list(one_header.columns) == ["x", "y"]
    assert one_header["x"].tolist() == [1.0, 2.0]


def test_configuration_doe_definition(sellar_doe_config):
    config_path, output_folder = sellar_doe_config
    configuration = FASTOADProblemConfigurator(config_path)
    doe_definition = configuration.get_doe_definition()

    assert Path(doe_definition["output_folder"]).resolve() == output_folder.resolve()
    assert doe_definition["sampling"]["method"] == "LHS"
    assert len(doe_definition["variables"]) == 1
    assert FASTOADProblemConfigurator(DATA_FOLDER_PATH / "sellar2.yml").get_doe_definition() is None


def test_generate_run_collect_sellar_end_to_end(sellar_doe_config):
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
    assert list(outputs[("x", "input", "")]) == pytest.approx(inputs[("x", "input", "")].tolist())
    assert np.isfinite(outputs[("f", "output", "unitless")]).all()
    assert np.isfinite(outputs[("g1", "output", "unitless")]).all()

    datafile = DataFile(output_folder / "calc_1" / "outputs.xml")
    assert outputs[("f", "output", "unitless")].iloc[1] == pytest.approx(datafile["f"].get_val())

    output_csv = output_folder / "DOE_output.csv"
    assert output_csv.is_file()
    reloaded = oad.read_doe_csv(output_csv)
    assert list(reloaded[("ID", "-", "")]) == [0, 1, 2]
    assert reloaded[("f", "output", "unitless")].tolist() == pytest.approx(
        outputs[("f", "output", "unitless")].tolist()
    )


def test_run_doe_and_collect_from_user_csv(sellar_doe_config):
    config_path, _ = sellar_doe_config
    output_folder = RESULTS_FOLDER_PATH / "user_csv_run"
    shutil.rmtree(output_folder, ignore_errors=True)
    RESULTS_FOLDER_PATH.mkdir(parents=True, exist_ok=True)

    csv_path = RESULTS_FOLDER_PATH / "user_samples.csv"
    # One-header CSV, standard comma separator, with an ID column that must be ignored.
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
    assert list(collected[("x", "input", "")]) == pytest.approx([1.0, 2.5])
    assert np.isfinite(collected[("f", "output", "unitless")]).all()


def test_generate_doe_from_config_input_csv(sellar_doe_config, tmp_path):
    _, default_output = sellar_doe_config
    input_csv = tmp_path / "external_samples.csv"
    pd.DataFrame({"x": [1.5, 3.5, 7.5]}).to_csv(input_csv, index=False)

    config_dict = _sellar_config_dict(default_output)
    config_dict["design_of_experiments"]["input_csv"] = input_csv.as_posix()
    config_dict["design_of_experiments"].pop("variables")
    config_path = tmp_path / "doe_with_input_csv.yml"
    config_path.write_text(yaml.safe_dump(config_dict), encoding="utf-8")

    inputs = oad.generate_doe(config_path)
    assert list(inputs[("ID", "-", "")]) == [0, 1, 2]
    assert list(inputs[("x", "input", "")]) == pytest.approx([1.5, 3.5, 7.5])

    reloaded = oad.read_doe_csv(default_output / "DOE_inputs.csv")
    assert list(reloaded[("x", "input", "")]) == pytest.approx([1.5, 3.5, 7.5])


def test_collect_doe_data_xml_mission_and_skipping(mission_doe_folder):
    outputs = [
        {"name": "MTOW", "units": "t"},
        {"name": "f"},
        {"name": "missing_var"},
    ]
    mission_outputs = [
        {"name": "sizing_mission:CL", "units": "-"},
        {"name": "sizing_mission:CD", "units": "-", "aggregation": "max"},
        {"name": "sizing_mission:sfc", "units": "g/kN/s", "aggregation": "mean"},
    ]

    result = oad.collect_doe_data(
        output_folder=mission_doe_folder,
        outputs=outputs,
        mission_outputs=mission_outputs,
    )

    # calc_1 (mission not converged), calc_2 (missing XML) and calc_3 (all outputs missing)
    # are skipped. Only calc_0 and calc_4 remain, with IDs equal to the folder numbers.
    assert list(result[("ID", "-", "")]) == [0, 4]
    assert list(result[("x", "input", "")]) == pytest.approx([0.0, 4.0])
    assert result[("MTOW", "output", "t")].tolist() == pytest.approx([1.5, 2.5])
    assert result[("f", "output", "")].tolist() == pytest.approx([10.0, 40.0])
    assert result[("missing_var", "output", "")].isna().all()
    assert result[("sizing_mission:CL", "output", "-")].tolist() == pytest.approx(
        [18.5 / 30.0, 0.85]
    )
    assert result[("sizing_mission:CD", "output", "-")].tolist() == pytest.approx([0.04, 0.06])
    assert result[("sizing_mission:sfc", "output", "g/kN/s")].tolist() == pytest.approx(
        [20.0, 50.0]
    )
    assert list(result.columns.names) == ["name", "type", "unit"]

    output_csv = mission_doe_folder / "DOE_output.csv"
    assert output_csv.is_file()
    reloaded = oad.read_doe_csv(output_csv)
    assert list(reloaded.columns.names) == ["name", "type", "unit"]
    assert list(reloaded[("ID", "-", "")]) == [0, 4]
    assert reloaded[("MTOW", "output", "t")].tolist() == pytest.approx([1.5, 2.5])
    assert reloaded[("sizing_mission:CL", "output", "-")].tolist() == pytest.approx(
        [18.5 / 30.0, 0.85]
    )


def test_collect_doe_data_validation_errors(tmp_path):
    folder = tmp_path / "doe"
    folder.mkdir()

    with pytest.raises(ValueError, match="mission_name"):
        oad.collect_doe_data(output_folder=folder, mission_outputs=[{"name": "CL"}])
    with pytest.raises(ValueError, match="Unknown aggregation"):
        oad.collect_doe_data(
            output_folder=folder,
            mission_outputs=[{"name": "sizing:CL", "aggregation": "median"}],
        )
    with pytest.raises(FileNotFoundError, match="DOE output folder does not exist"):
        oad.collect_doe_data(output_folder=tmp_path / "missing")
    with pytest.raises(FileNotFoundError, match="DOE input CSV file not found"):
        oad.collect_doe_data(output_folder=folder)


def test_run_doe_missing_input_csv_and_config_section(sellar_doe_config, tmp_path):
    config_path, _ = sellar_doe_config
    with pytest.raises(FileNotFoundError, match="DOE input CSV file not found"):
        oad.run_doe(
            config_path,
            output_folder=tmp_path / "empty",
            max_workers=1,
            use_MPI_if_available=False,
        )
    with pytest.raises(ValueError, match="design_of_experiments"):
        oad.run_doe(DATA_FOLDER_PATH / "sellar2.yml")
