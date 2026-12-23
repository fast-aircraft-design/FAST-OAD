"""Design of Experiments (DOE) tools for FAST-OAD."""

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

from __future__ import annotations

import logging
import multiprocessing as mp
import re
import shutil
from collections.abc import Callable
from contextlib import contextmanager
from os import PathLike
from pathlib import Path

import numpy as np
import pandas as pd
import pydoe
from openmdao.utils.units import convert_units

from fastoad._utils.files import as_path, make_parent_dir
from fastoad.cmd.calc_runner import CalcRunner
from fastoad.constants import FlightPhase
from fastoad.io import DataFile
from fastoad.io.configuration import FASTOADProblemConfigurator
from fastoad.models.performances.mission.openmdao.mission_wrapper import (
    ALL_TARGETS_REACHED_SUFFIX,
)
from fastoad.openmdao.variables import Variable, VariableList

# Import MPI4Py at the module level to avoid repeated imports
try:
    from mpi4py import MPI
    from mpi4py.futures import MPIPoolExecutor
except ImportError:
    HAVE_MPI = False
else:
    HAVE_MPI = True

_LOGGER = logging.getLogger(__name__)

DOE_INPUTS_FILE_NAME = "DOE_inputs.csv"
DOE_OUTPUT_FILE_NAME = "DOE_output.csv"
CSV_SEPARATOR = ";"
SUPPORTED_SAMPLING_METHODS = ("LHS", "FullFactorial", "Random")
DEFAULT_SAMPLING_METHOD = "LHS"
# Default seed chosen for reproducible DOE sampling.
DEFAULT_SEED = 42
# Default aggregation chosen for the first version (time-weighted mean).
DEFAULT_AGGREGATION = "mean_time"
# Trapezoidal time integration needs at least two flight points.
MIN_TIME_POINTS = 2
# Three header rows in DOE CSV files: variable name, type (input/output), unit.
HEADER_ROW_COUNT = 3
_UNIT_PATTERN = re.compile(r"\[(.*?)\]")

AggregationFunction = Callable[[np.ndarray, np.ndarray | None], float]


# Aggregations for mission outputs --------------------------------------------------------------


def _aggregation_mean(values: np.ndarray, _time: np.ndarray | None) -> float:
    if len(values) == 0:
        return np.nan
    return float(np.mean(values))


def _aggregation_mean_time(values: np.ndarray, time: np.ndarray | None) -> float:
    """Time-weighted mean, using the trapezoidal rule on the flight point times."""
    if time is None:
        return _aggregation_mean(values, None)

    values = np.asarray(values, dtype=float)
    time = np.asarray(time, dtype=float)
    valid = np.isfinite(values) & np.isfinite(time)
    values = values[valid]
    time = time[valid]
    if len(values) < MIN_TIME_POINTS:
        return _aggregation_mean(values, None)

    if np.any(np.diff(time) < 0):
        order = np.argsort(time)
        time = time[order]
        values = values[order]

    duration = time[-1] - time[0]
    if duration <= 0:
        return _aggregation_mean(values, None)

    integral = np.sum(0.5 * (values[:-1] + values[1:]) * np.diff(time))
    return float(integral / duration)


def _aggregation_min(values: np.ndarray, _time: np.ndarray | None) -> float:
    if len(values) == 0:
        return np.nan
    return float(np.min(values))


def _aggregation_max(values: np.ndarray, _time: np.ndarray | None) -> float:
    if len(values) == 0:
        return np.nan
    return float(np.max(values))


AGGREGATIONS: dict[str, AggregationFunction] = {
    "mean": _aggregation_mean,
    "mean_time": _aggregation_mean_time,
    "min": _aggregation_min,
    "max": _aggregation_max,
}

# CSV and path helpers --------------------------------------------------------------------------


def _detect_separator(path: Path) -> str:
    """Detect the CSV separator from the first line (generated files use ';')."""
    with path.open(encoding="utf-8") as file:
        first_line = file.readline()
    if ";" in first_line and first_line.count(";") >= first_line.count(","):
        return ";"
    return ","


def _has_three_header_rows(path: Path, sep: str) -> bool:
    """Tell whether the CSV has the (name, type, unit) three-row header."""
    preview = pd.read_csv(path, sep=sep, header=None, nrows=HEADER_ROW_COUNT)
    if len(preview) < HEADER_ROW_COUNT:
        return False
    second_row = preview.iloc[1].dropna().astype(str).str.strip()
    return not second_row.empty and set(second_row).issubset({"input", "output", "-"})


def _clean_multiindex_columns(columns: pd.MultiIndex) -> pd.MultiIndex:
    """Replace empty/Unnamed labels by empty strings and name the header levels."""
    cleaned_columns = [
        tuple(
            ""
            if value is None or pd.isna(value) or str(value).startswith("Unnamed:")
            else str(value)
            for value in column
        )
        for column in columns
    ]
    return pd.MultiIndex.from_tuples(cleaned_columns, names=["name", "type", "unit"])


def read_doe_csv(path: str | PathLike, sep: str | None = None) -> pd.DataFrame:
    """
    Read a DOE CSV file into a pandas DataFrame.

    Generated DOE files have a three-row header: variable name, type (``input``/``output``),
    and unit. Such files are returned with a MultiIndex whose level names are
    ``["name", "type", "unit"]``. Simple one-header CSV files are returned as-is (flat columns),
    which is convenient for user-provided input samples.

    :param path: path of the CSV file
    :param sep: separator. If None, it is detected from the first line.
    :return: the DataFrame read from the file
    """
    path = as_path(path)
    if sep is None:
        sep = _detect_separator(path)

    if _has_three_header_rows(path, sep):
        data_frame = pd.read_csv(path, sep=sep, header=[0, 1, 2])
        data_frame.columns = _clean_multiindex_columns(data_frame.columns)
        return data_frame

    return pd.read_csv(path, sep=sep)


def _write_doe_csv(
    data_frame: pd.DataFrame, path: str | PathLike, sep: str = CSV_SEPARATOR
) -> None:
    path = as_path(path)
    make_parent_dir(path)
    data_frame.to_csv(path, sep=sep, index=False)


def _build_doe_dataframe(
    records: list[dict[tuple[str, str, str], float]],
    columns: list[tuple[str, str, str]],
) -> pd.DataFrame:
    multi_index = pd.MultiIndex.from_tuples(columns, names=["name", "type", "unit"])
    if not records:
        return pd.DataFrame(columns=multi_index)
    return pd.DataFrame(records).reindex(columns=multi_index)


# Configuration and input helpers ---------------------------------------------------------------


def _load_configuration_with_doe(
    configuration_file_path: str | PathLike,
) -> FASTOADProblemConfigurator:
    configuration = FASTOADProblemConfigurator(configuration_file_path)
    if configuration.get_doe_definition() is None:
        raise ValueError(
            'No "design_of_experiments" section found in configuration file '
            f'"{configuration_file_path}".'
        )
    return configuration


def _resolve_output_folder(output_folder: str | PathLike | None, doe_definition: dict) -> Path:
    if output_folder is not None:
        return as_path(output_folder)
    configured_folder = doe_definition.get("output_folder") if doe_definition else None
    if not configured_folder:
        raise ValueError(
            "No output folder provided. Set 'design_of_experiments.output_folder' "
            "in the configuration file or pass 'output_folder'."
        )
    return as_path(configured_folder)


def _extract_input_columns(data_frame: pd.DataFrame) -> tuple[list[str], list[str], pd.DataFrame]:
    """Keep only input columns from a DOE CSV DataFrame (MultiIndex or one-header)."""
    names: list[str] = []
    units: list[str] = []
    selected_columns = []

    if isinstance(data_frame.columns, pd.MultiIndex):
        for column in data_frame.columns:
            name, column_type, unit = column
            name = str(name)
            column_type = str(column_type)
            unit = "" if pd.isna(unit) else str(unit)
            if name == "ID" or column_type == "output":
                continue
            names.append(name)
            units.append(unit)
            selected_columns.append(column)
    else:
        for column in data_frame.columns:
            name = str(column)
            if name == "ID":
                continue
            names.append(name)
            units.append("")
            selected_columns.append(column)

    if not names:
        raise ValueError("No input columns found in the DOE CSV file.")
    if len(set(names)) != len(names):
        raise ValueError("Duplicate input variable names are not allowed in a DOE CSV file.")

    values = data_frame.loc[:, selected_columns].copy()
    values.columns = names
    try:
        values = values.apply(pd.to_numeric)
    except (TypeError, ValueError) as exc:
        raise ValueError("DOE input values must be numeric.") from exc

    return names, units, values.reset_index(drop=True)


def _inputs_from_csv(path: str | PathLike) -> tuple[list[str], list[str], pd.DataFrame]:
    data_frame = read_doe_csv(path)
    return _extract_input_columns(data_frame)


def _make_variable_list(names: list[str], units: list[str], row: dict) -> VariableList:
    variables = []
    for name, unit in zip(names, units, strict=True):
        value = float(row[name])
        if unit:
            variables.append(Variable(name, val=value, units=unit, init_metadata=False))
        else:
            variables.append(Variable(name, val=value, init_metadata=False))
    return VariableList(variables)


def _get_variables_and_bounds(
    variables: list[dict],
) -> tuple[list[str], list[str], list[tuple[float, float]]]:
    if not variables:
        raise ValueError("No DOE variables provided.")

    names: list[str] = []
    units: list[str] = []
    bounds: list[tuple[float, float]] = []

    for variable in variables:
        name = variable.get("name")
        if not name:
            raise ValueError("Each DOE variable must define a 'name'.")
        if "lower" not in variable or "upper" not in variable:
            raise ValueError(f"DOE variable '{name}' must define 'lower' and 'upper'.")

        lower = float(variable["lower"])
        upper = float(variable["upper"])
        if lower >= upper:
            raise ValueError(
                f"Invalid bounds for DOE variable '{name}': lower={lower}, upper={upper}."
            )

        names.append(str(name))
        units.append(str(variable.get("units") or ""))
        bounds.append((lower, upper))

    if len(set(names)) != len(names):
        raise ValueError("Duplicate DOE variable names are not allowed.")

    return names, units, bounds


def _sample_inputs(
    sampling_method: str,
    n_samples: int,
    seed: int,
    bounds: list[tuple[float, float]],
) -> np.ndarray:
    if sampling_method not in SUPPORTED_SAMPLING_METHODS:
        raise ValueError(
            f"Unknown sampling method '{sampling_method}'. "
            f"Supported methods: {SUPPORTED_SAMPLING_METHODS}."
        )
    if n_samples is None or int(n_samples) < 1:
        raise ValueError("'n_samples' must be a positive integer.")
    n_samples = int(n_samples)
    n_variables = len(bounds)

    if sampling_method == "LHS":
        samples = pydoe.lhs(n_variables, samples=n_samples, seed=seed)
        return pydoe.scale_samples(samples, bounds)

    if sampling_method == "Random":
        samples = pydoe.random_uniform(n_samples, n_variables, seed=seed)
        return pydoe.scale_samples(samples, bounds)

    # FullFactorial: n_samples is the number of levels per variable.
    coded_samples = pydoe.fullfact(np.full(n_variables, n_samples, dtype=int))
    scaled_samples = np.empty_like(coded_samples, dtype=float)
    for index, (lower, upper) in enumerate(bounds):
        if n_samples == 1:
            scaled_samples[:, index] = lower
        else:
            scaled_samples[:, index] = lower + coded_samples[:, index] * (upper - lower) / (
                n_samples - 1
            )
    return scaled_samples


def _build_inputs_dataframe(
    names: list[str],
    units: list[str],
    values: np.ndarray | pd.DataFrame,
) -> pd.DataFrame:
    if isinstance(values, pd.DataFrame):
        values_array = values.to_numpy(dtype=float)
    else:
        values_array = np.asarray(values, dtype=float)

    records = []
    for row_index, row_values in enumerate(values_array):
        record = {("ID", "-", ""): row_index}
        for name, unit, value in zip(names, units, row_values, strict=True):
            record[(name, "input", unit)] = float(value)
        records.append(record)

    columns = [("ID", "-", "")] + [
        (name, "input", unit) for name, unit in zip(names, units, strict=True)
    ]
    return _build_doe_dataframe(records, columns)


# Public API ------------------------------------------------------------------------------------


def generate_doe(
    configuration_file_path: str | PathLike | None = None,
    *,
    variables: list[dict] | None = None,
    sampling_method: str | None = None,
    n_samples: int | None = None,
    seed: int | None = None,
    output_folder: str | PathLike | None = None,
    output_csv_name: str = DOE_INPUTS_FILE_NAME,
) -> pd.DataFrame:
    """
    Generate the input samples of a Design of Experiments and write them in a CSV file.

    Samples can be generated from the ``design_of_experiments`` section of a configuration
    file or from explicit arguments. If the configuration defines ``input_csv``, the input
    columns of this CSV are used instead of sampling (no need to generate a DOE).

    The returned DataFrame (and the CSV file) has a three-level header
    ``(name, type, unit)`` and an ``ID`` column. ``ID`` is the row index (0..N-1) and
    matches the ``calc_xxx`` folder number created later by :func:`run_doe`.

    :param configuration_file_path: configuration file containing the DOE settings
    :param variables: list of dicts with ``name``, ``lower``, ``upper`` and optional ``units``
    :param sampling_method: "LHS", "FullFactorial" or "Random"
    :param n_samples: number of samples (number of levels per variable for FullFactorial)
    :param seed: random seed for reproducible sampling
    :param output_folder: folder where ``DOE_inputs.csv`` is written
    :param output_csv_name: name of the generated CSV file
    :return: the DOE input DataFrame
    """
    doe_definition = {}
    if configuration_file_path is not None:
        configuration = _load_configuration_with_doe(configuration_file_path)
        doe_definition = configuration.get_doe_definition()

    output_folder = _resolve_output_folder(output_folder, doe_definition)
    input_csv = doe_definition.get("input_csv")

    if variables is None and input_csv:
        names, units, values = _inputs_from_csv(input_csv)
        doe_inputs = _build_inputs_dataframe(names, units, values)
    else:
        if variables is None:
            variables = doe_definition.get("variables")
        if not variables:
            raise ValueError(
                "No DOE variables provided. Set 'design_of_experiments.variables' in the "
                "configuration file or pass 'variables'."
            )
        sampling = doe_definition.get("sampling") or {}
        resolved_method = sampling_method or sampling.get("method") or DEFAULT_SAMPLING_METHOD
        resolved_n_samples = n_samples if n_samples is not None else sampling.get("n_samples")
        resolved_seed = seed if seed is not None else sampling.get("seed", DEFAULT_SEED)
        names, units, bounds = _get_variables_and_bounds(variables)
        samples = _sample_inputs(resolved_method, resolved_n_samples, int(resolved_seed), bounds)
        doe_inputs = _build_inputs_dataframe(names, units, samples)

    output_path = output_folder / output_csv_name
    _write_doe_csv(doe_inputs, output_path)
    _LOGGER.info("DOE inputs written in %s (%d samples).", output_path, len(doe_inputs))
    return doe_inputs


def run_doe(
    configuration_file_path: str | PathLike,
    *,
    doe_csv_path: str | PathLike | None = None,
    output_folder: str | PathLike | None = None,
    optimize: bool | None = None,
    max_workers: int | None = None,
    use_MPI_if_available: bool = True,
    overwrite_subfolders: bool = False,
    overwrite: bool | None = None,
) -> list[DataFile | None]:
    """
    Run all samples of a DOE with :class:`fastoad.cmd.calc_runner.CalcRunner`.

    Samples are read from a CSV file (generated ``DOE_inputs.csv``, configuration
    ``input_csv``, or an explicit ``doe_csv_path``). Only ``input`` columns are passed to
    the model. Row order defines the case index: row 0 -> ``calc_0``, row 1 -> ``calc_1``...
    so that the output ``ID`` always matches the ``calc_xxx`` folder number.

    If existing ``calc_*`` folders do not match the current batch naming, the run is
    rejected to avoid mixing results. Set ``overwrite=True`` (or
    ``design_of_experiments.overwrite: true``) to clear existing calculation folders and
    the previous ``DOE_output.csv`` before running.

    :param configuration_file_path: FAST-OAD configuration file for the calculations
    :param doe_csv_path: CSV with input samples (3-header or simple 1-header)
    :param output_folder: destination folder for ``calc_*`` subfolders
    :param optimize: if True, run the optimization driver of each sample (MDO) instead of
                     only evaluating the model (MDA). If None, use
                     ``design_of_experiments.optimize`` from the configuration (default False).
    :param max_workers: number of parallel workers (None: use configuration ``max_workers``
                        or all available processors; -1: all but one)
    :param use_MPI_if_available: run with MPI if available, otherwise multiprocessing
    :param overwrite_subfolders: if False, existing matching ``calc_*`` folders are skipped
    :param overwrite: if True, clear existing ``calc_*`` folders and ``DOE_output.csv``
                      before running. If None, use ``design_of_experiments.overwrite``
                      (default False).
    :return: list of output DataFile for each case (None for failed cases)
    """
    configuration = _load_configuration_with_doe(configuration_file_path)
    doe_definition = configuration.get_doe_definition()
    output_folder = _resolve_output_folder(output_folder, doe_definition)
    if optimize is None:
        optimize = bool(doe_definition.get("optimize", False))
    if max_workers is None:
        max_workers = doe_definition.get("max_workers")
    if overwrite is None:
        overwrite = bool(doe_definition.get("overwrite", False))

    if doe_csv_path is not None:
        input_csv_path = as_path(doe_csv_path)
    elif doe_definition.get("input_csv"):
        input_csv_path = as_path(doe_definition["input_csv"])
    else:
        input_csv_path = output_folder / DOE_INPUTS_FILE_NAME

    if not input_csv_path.is_file():
        raise FileNotFoundError(
            f"DOE input CSV file not found: {input_csv_path}. "
            "Run generate_doe first or provide 'doe_csv_path'/'input_csv'."
        )

    names, units, values = _inputs_from_csv(input_csv_path)
    input_list = [
        _make_variable_list(names, units, row) for row in values.to_dict(orient="records")
    ]

    if output_folder.is_dir():
        if overwrite:
            _clear_doe_outputs(output_folder)
        else:
            _validate_existing_calc_folders(output_folder, len(input_list))

    return CalcRunner(configuration_file_path, optimize=optimize).run_cases(
        input_list,
        output_folder,
        max_workers=max_workers,
        use_MPI_if_available=use_MPI_if_available,
        overwrite_subfolders=overwrite_subfolders,
    )


def _clear_doe_outputs(output_folder: Path) -> None:
    """Remove previous calc folders and collected output before an overwrite run."""
    for path in output_folder.iterdir():
        if path.is_dir() and path.name.startswith("calc_"):
            shutil.rmtree(path)
    previous_output = output_folder / DOE_OUTPUT_FILE_NAME
    if previous_output.exists():
        previous_output.unlink()
    _LOGGER.info("Cleared previous DOE results in %s.", output_folder)


def _validate_existing_calc_folders(output_folder: Path, case_count: int) -> None:
    """Reject existing calc folders that do not match the current batch naming."""
    expected_names = {
        CalcRunner.calculation_folder_name(index, case_count) for index in range(case_count)
    }
    existing_names = set()
    for path in output_folder.iterdir():
        if not path.is_dir() or not path.name.startswith("calc_"):
            continue
        suffix = path.name.split("_", 1)[1]
        if suffix.isdigit():
            existing_names.add(path.name)

    unexpected = sorted(existing_names - expected_names)
    if unexpected:
        raise ValueError(
            f"Existing calculation folders in '{output_folder}' do not match this DOE run: "
            f"{unexpected}. Use overwrite=True to clear them or choose another output folder."
        )


# Output collection helpers ---------------------------------------------------------------------


def _find_calc_folders(output_folder: Path) -> list[tuple[int, Path]]:
    calc_folders = []
    seen_ids: dict[int, str] = {}
    for path in sorted(output_folder.iterdir()):
        if not path.is_dir() or not path.name.startswith("calc_"):
            continue
        try:
            case_id = int(path.name.split("_", 1)[1])
        except (IndexError, ValueError):
            _LOGGER.warning("Skipping malformed calculation folder name: '%s'", path.name)
            continue
        if case_id < 0:
            _LOGGER.warning("Skipping calculation folder with negative ID: '%s'", path.name)
            continue
        if case_id in seen_ids:
            raise ValueError(
                f"Multiple calculation folders map to ID {case_id} in '{output_folder}': "
                f"'{seen_ids[case_id]}' and '{path.name}'. Clean the folder or use overwrite=True."
            )
        seen_ids[case_id] = path.name
        calc_folders.append((case_id, path))
    return sorted(calc_folders, key=lambda item: item[0])


def _find_output_xml(
    calc_folder: Path,
    output_file_name: str | None,
    input_file_name: str | None,
) -> Path | None:
    if output_file_name:
        candidate = calc_folder / output_file_name
        if candidate.is_file():
            return candidate

    xml_candidates = [
        path
        for path in calc_folder.glob("*.xml")
        if input_file_name is None or path.name != input_file_name
    ]
    if len(xml_candidates) == 1:
        return xml_candidates[0]
    return None


def _as_scalar(value) -> float:
    array = np.asarray(value)
    if array.size != 1:
        _LOGGER.warning("Expected a scalar value, got shape %s; using NaN.", array.shape)
        return np.nan
    try:
        return float(array.reshape(-1)[0])
    except (TypeError, ValueError):
        _LOGGER.warning("Could not convert value %r to float; using NaN.", value)
        return np.nan


def _is_converged(datafile: DataFile) -> bool:
    """Minimal convergence check: all mission ``*:all_targets_reached`` flags must be true."""
    for name in datafile.names():
        if name.endswith(ALL_TARGETS_REACHED_SUFFIX):
            value = datafile[name].get_val()
            if not bool(np.all(value)):
                _LOGGER.info("Mission '%s' did not reach all targets; case skipped.", name)
                return False
    return True


def _collect_outputs_from_xml(
    datafile: DataFile,
    outputs: list[dict],
) -> dict[str, tuple[float, str]]:
    """Collect requested outputs from an output DataFile. Returns {name: (value, unit)}."""
    collected: dict[str, tuple[float, str]] = {}
    for output_definition in outputs:
        name = str(output_definition.get("name", ""))
        target_unit = str(output_definition.get("units") or "")
        if name not in datafile.names():
            _LOGGER.warning("Output variable '%s' not found in output file.", name)
            collected[name] = (np.nan, target_unit)
            continue

        variable = datafile[name]
        source_unit = str(variable.units or "")
        try:
            value = variable.get_val(new_units=target_unit) if target_unit else variable.get_val()
        except (TypeError, ValueError) as exc:
            _LOGGER.warning("Could not convert '%s' to units '%s': %s", name, target_unit, exc)
            value = np.nan
        collected[name] = (_as_scalar(value), target_unit or source_unit)
    return collected


# Mission output helpers ------------------------------------------------------------------------


def _validate_outputs(outputs: list[dict], section_name: str) -> None:
    for output_definition in outputs:
        if not output_definition.get("name"):
            raise ValueError(f"Each entry in '{section_name}' must define a 'name'.")


def _validate_mission_outputs(mission_outputs: list[dict]) -> None:
    _validate_outputs(mission_outputs, "mission_outputs")
    for mission_output in mission_outputs:
        name = str(mission_output["name"])
        if ":" not in name:
            raise ValueError(f"Mission output name must be '<mission_name>:<field>', got '{name}'.")
        aggregation = str(mission_output.get("aggregation") or DEFAULT_AGGREGATION)
        if aggregation not in AGGREGATIONS:
            raise ValueError(
                f"Unknown aggregation '{aggregation}' for mission output '{name}'. "
                f"Supported aggregations: {sorted(AGGREGATIONS)}."
            )


def _read_csv_auto(path: Path) -> pd.DataFrame | None:
    sep = _detect_separator(path)
    try:
        return pd.read_csv(path, sep=sep)
    except Exception:  # noqa: BLE001 Unreadable CSV files must not stop the DOE collection.
        _LOGGER.warning("Could not read CSV file '%s'.", path)
        return None


def _find_mission_csv(calc_folder: Path, mission_name: str) -> pd.DataFrame | None:
    """Find the mission flight-point CSV of a given mission in a calc folder."""
    prefix = f"{mission_name}:"
    for csv_path in sorted(calc_folder.rglob("*.csv")):
        mission_data = _read_csv_auto(csv_path)
        if mission_data is None or "name" not in mission_data.columns:
            continue
        if mission_data["name"].astype(str).str.startswith(prefix).any():
            return mission_data
    return None


def _find_time_column(mission_data: pd.DataFrame) -> str | None:
    for candidate in ("time [s]", "time"):
        if candidate in mission_data.columns:
            return candidate
    for column in mission_data.columns:
        if str(column).startswith("time ["):
            return str(column)
    return None


def _resolve_mission_column(mission_data: pd.DataFrame, field: str) -> str | None:
    if field in mission_data.columns:
        return field

    candidates = [
        str(column) for column in mission_data.columns if str(column).startswith(f"{field} [")
    ]
    if len(candidates) == 1:
        return candidates[0]

    if len(candidates) > 1:
        _LOGGER.warning("Mission variable '%s' is ambiguous: %s", field, candidates)
    return None


def _get_unit_from_column(column_name: str) -> str:
    match = _UNIT_PATTERN.search(column_name)
    return match.group(1) if match else ""


def _main_route_cruise_mask(names: pd.Series, mission_name: str) -> pd.Series:
    """Select cruise flight points of the first route that has cruise points."""
    cruise_suffix = f":{FlightPhase.CRUISE.value}"
    mission_mask = names.str.startswith(f"{mission_name}:")
    cruise_mask = mission_mask & names.str.endswith(cruise_suffix)
    if cruise_mask.any():
        first_route = names[cruise_mask].iloc[0].removesuffix(cruise_suffix)
        cruise_mask &= names.str.startswith(f"{first_route}:")
    return cruise_mask


def _compute_mission_output(
    mission_data: pd.DataFrame,
    mission_name: str,
    field: str,
    aggregation: str,
    target_unit: str,
) -> tuple[float, str]:
    """Compute one aggregated mission output on the main-route cruise flight points."""
    names = mission_data["name"].astype(str)
    cruise_mask = _main_route_cruise_mask(names, mission_name)
    cruise_data = mission_data.loc[cruise_mask]
    if cruise_data.empty:
        _LOGGER.warning("No cruise flight points found for mission '%s'.", mission_name)
        return np.nan, target_unit

    column = _resolve_mission_column(cruise_data, field)
    if column is None:
        _LOGGER.warning("Mission variable '%s' not found for mission '%s'.", field, mission_name)
        return np.nan, target_unit

    source_unit = _get_unit_from_column(column)
    values = pd.to_numeric(cruise_data[column], errors="coerce").to_numpy(dtype=float)

    time_values = None
    time_column = _find_time_column(cruise_data)
    if time_column is not None:
        time_values = pd.to_numeric(cruise_data[time_column], errors="coerce").to_numpy(dtype=float)

    value = AGGREGATIONS[aggregation](values, time_values)
    output_unit = target_unit or source_unit

    if target_unit and source_unit and target_unit != source_unit:
        try:
            value = float(convert_units(value, source_unit, target_unit))
        except (TypeError, ValueError) as exc:
            _LOGGER.warning(
                "Could not convert mission variable '%s' from '%s' to '%s': %s",
                field,
                source_unit,
                target_unit,
                exc,
            )
            value = np.nan

    return float(value), output_unit


def _collect_mission_outputs(
    calc_folder: Path,
    mission_outputs: list[dict],
) -> dict[str, tuple[float, str]]:
    """Collect all requested mission outputs of one case. Returns {name: (value, unit)}."""
    collected: dict[str, tuple[float, str]] = {}
    mission_cache: dict[str, pd.DataFrame | None] = {}

    for mission_output in mission_outputs:
        full_name = str(mission_output.get("name", ""))
        target_unit = str(mission_output.get("units") or "")
        aggregation = str(mission_output.get("aggregation") or DEFAULT_AGGREGATION)
        mission_name, field = full_name.split(":", 1)

        if mission_name not in mission_cache:
            mission_cache[mission_name] = _find_mission_csv(calc_folder, mission_name)
        mission_data = mission_cache[mission_name]

        if mission_data is None:
            _LOGGER.warning(
                "No mission CSV found for mission '%s' in %s.", mission_name, calc_folder
            )
            collected[full_name] = (np.nan, target_unit)
            continue

        collected[full_name] = _compute_mission_output(
            mission_data, mission_name, field, aggregation, target_unit
        )

    return collected


def _resolve_input_csv_path(
    doe_csv_path: str | PathLike | None,
    doe_definition: dict,
    output_folder: Path,
) -> Path:
    if doe_csv_path is not None:
        return as_path(doe_csv_path)
    if doe_definition.get("input_csv"):
        return as_path(doe_definition["input_csv"])
    return output_folder / DOE_INPUTS_FILE_NAME


def _get_input_values_for_case(
    input_values: pd.DataFrame,
    case_id: int,
    input_names: list[str],
) -> dict[str, float]:
    if case_id < 0 or case_id >= len(input_values):
        _LOGGER.warning(
            "No input row found for ID %d in DOE input CSV; inputs set to NaN.", case_id
        )
        return dict.fromkeys(input_names, np.nan)
    row = input_values.iloc[case_id]
    return {name: float(row[name]) for name in input_names}


def _load_converged_datafile(
    calc_folder: Path,
    output_file_name: str | None,
    input_file_name: str | None,
) -> DataFile | None:
    output_xml = _find_output_xml(calc_folder, output_file_name, input_file_name)
    if output_xml is None:
        _LOGGER.info("Skipping %s: no output XML found.", calc_folder.name)
        return None

    try:
        datafile = DataFile(output_xml)
    except Exception:  # noqa: BLE001 Unreadable XML files must not stop the DOE collection.
        _LOGGER.warning("Skipping %s: cannot read %s.", calc_folder.name, output_xml)
        return None

    if not _is_converged(datafile):
        return None
    return datafile


def _collect_case_outputs(
    datafile: DataFile,
    calc_folder: Path,
    outputs: list[dict],
    mission_outputs: list[dict],
) -> dict[str, tuple[float, str]]:
    case_outputs = _collect_outputs_from_xml(datafile, outputs)
    case_outputs.update(_collect_mission_outputs(calc_folder, mission_outputs))
    return case_outputs


def _has_finite_output(case_outputs: dict[str, tuple[float, str]]) -> bool:
    return any(np.isfinite(value) for value, _ in case_outputs.values())


def _collect_case(
    task: tuple[int, Path, str | None, str | None, list[dict], list[dict]],
) -> tuple[int, dict[str, tuple[float, str]] | None]:
    """Collect outputs of one calc folder; return (case_id, outputs) or (case_id, None)."""
    case_id, calc_folder, output_file_name, input_file_name, outputs, mission_outputs = task
    try:
        datafile = _load_converged_datafile(calc_folder, output_file_name, input_file_name)
        if datafile is None:
            return case_id, None

        case_outputs = _collect_case_outputs(datafile, calc_folder, outputs, mission_outputs)
        if case_outputs and not _has_finite_output(case_outputs):
            _LOGGER.info("Skipping %s: all requested outputs are NaN/inf.", calc_folder.name)
            return case_id, None
        return case_id, case_outputs
    except Exception as exc:  # noqa: BLE001 One failed case must not stop the collection.
        _LOGGER.warning("Skipping %s: collection failed: %s", calc_folder.name, exc)
        return case_id, None


def _collect_cases(
    tasks: list[tuple[int, Path, str | None, str | None, list[dict], list[dict]]],
    max_workers: int | None,
    *,
    use_MPI_if_available: bool,
) -> list[tuple[int, dict[str, tuple[float, str]] | None]]:
    """Collect all cases, using multiprocessing or MPI when several cases are provided."""
    if not tasks:
        return []

    use_MPI = use_MPI_if_available and HAVE_MPI
    if use_MPI_if_available and not HAVE_MPI:
        _LOGGER.warning("No MPI environment found. Using multiprocessing instead.")

    # One worker is consumed by the MPIPoolExecutor
    max_proc = (MPI.COMM_WORLD.Get_size() - 1) if use_MPI else mp.cpu_count()

    if max_workers == -1:
        max_workers = max_proc - 1
    elif max_workers is not None:
        if max_workers > max_proc:
            _LOGGER.warning(
                'Asked for "%d" workers, but only "%d" available. Setting "max_workers" to "%d".',
                max_workers,
                max_proc,
                max_proc,
            )
        max_workers = max(1, min(max_workers, max_proc))

    if max_workers == 1 or len(tasks) == 1:
        results = [_collect_case(task) for task in tasks]
    else:
        pool_cls = _MPIPool if use_MPI else mp.Pool
        with pool_cls(max_workers) as pool:
            results = pool.map(_collect_case, tasks)

    expected_ids = [task[0] for task in tasks]
    returned_ids = [case_id for case_id, _ in results]
    if sorted(returned_ids) != sorted(expected_ids):
        raise RuntimeError(
            "DOE collection returned IDs that do not match the calc folders: "
            f"expected {sorted(expected_ids)}, got {sorted(returned_ids)}."
        )
    return results


def _build_result_dataframe(
    records: list[dict],
    input_names: list[str],
    input_units: list[str],
    output_names: list[str],
    mission_output_names: list[str],
    output_units: dict[str, str],
) -> pd.DataFrame:
    all_output_names = [*output_names, *mission_output_names]
    columns = [("ID", "-", "")]
    columns.extend(
        (name, "input", unit) for name, unit in zip(input_names, input_units, strict=True)
    )
    columns.extend((name, "output", output_units.get(name, "")) for name in all_output_names)

    final_records = []
    for record in records:
        final_record = {("ID", "-", ""): record["id"]}
        for name, unit in zip(input_names, input_units, strict=True):
            final_record[(name, "input", unit)] = record["inputs"][name]
        for name in all_output_names:
            unit = output_units.get(name, "")
            final_record[(name, "output", unit)] = record["outputs"].get(name, np.nan)
        final_records.append(final_record)

    return _build_doe_dataframe(final_records, columns)


def collect_doe_data(  # noqa: PLR0913
    configuration_file_path: str | PathLike | None = None,
    *,
    output_folder: str | PathLike | None = None,
    doe_csv_path: str | PathLike | None = None,
    outputs: list[dict] | None = None,
    mission_outputs: list[dict] | None = None,
    max_workers: int | None = None,
    use_MPI_if_available: bool = True,
    output_file_name: str | None = None,
    input_file_name: str | None = None,
    output_csv_name: str = DOE_OUTPUT_FILE_NAME,
) -> pd.DataFrame:
    """
    Collect requested outputs from all ``calc_*`` folders and write ``DOE_output.csv``.

    Inputs come from the DOE input CSV (generated ``DOE_inputs.csv``, configuration
    ``input_csv``, or an explicit ``doe_csv_path``). Requested variables are collected from
    the output XML and, for mission outputs, aggregated on the cruise flight points of the
    mission flight-point CSV.

    Calc folders are processed in parallel with multiprocessing, or with MPI when it is
    available and ``use_MPI_if_available`` is True. ``max_workers`` controls the number of
    workers (None: use configuration ``max_workers`` or all available processors; -1: all
    but one).

    When a configuration file is provided, the output and input XML names are read from it.
    When collecting without a configuration file, ``output_file_name`` and
    ``input_file_name`` can be given explicitly through the API. If ``output_file_name`` is
    not given or not found, the single XML file in the ``calc_*`` folder is used (ignoring
    ``input_file_name`` if provided); if several XML files remain, the case is skipped.

    Cases that are not converged (unreadable output XML, mission ``all_targets_reached``
    equal to 0, or all requested outputs NaN/inf) are skipped: the output CSV contains only
    good points. The output ``ID`` is the number of the ``calc_xxx`` folder.

    The output DataFrame has a three-level header ``(name, type, unit)`` with level names
    ``["name", "type", "unit"]``. It can be read back easily with :func:`read_doe_csv`.

    :param configuration_file_path: configuration file containing the DOE settings
    :param output_folder: folder containing ``calc_*`` folders and where the output CSV is written
    :param doe_csv_path: CSV with input samples (3-header or one-header)
    :param outputs: list of dicts with ``name`` and optional ``units`` (from output XML)
    :param mission_outputs: list of dicts with ``name`` (``<mission>:<field>``), optional
                            ``units`` and ``aggregation``
    :param max_workers: number of parallel workers (None: use configuration ``max_workers``
                        or all available processors; -1: all but one)
    :param use_MPI_if_available: run with MPI if available, otherwise multiprocessing
    :param output_file_name: output XML file name in each calc folder, for config-less
                             collection (read from the configuration when provided)
    :param input_file_name: input XML file name in each calc folder, for config-less
                            collection (read from the configuration when provided)
    :param output_csv_name: name of the collected CSV file
    :return: the collected DataFrame
    """
    configuration = (
        _load_configuration_with_doe(configuration_file_path)
        if configuration_file_path is not None
        else None
    )
    doe_definition = configuration.get_doe_definition() if configuration is not None else {}

    if configuration is not None:
        output_file_name = Path(configuration.output_file_path).name
        input_file_name = Path(configuration.input_file_path).name

    if max_workers is None:
        max_workers = doe_definition.get("max_workers")

    if outputs is None:
        outputs = doe_definition.get("outputs") or []
    if mission_outputs is None:
        mission_outputs = doe_definition.get("mission_outputs") or []
    outputs = list(outputs)
    mission_outputs = list(mission_outputs)
    _validate_outputs(outputs, "outputs")
    _validate_mission_outputs(mission_outputs)

    output_folder = _resolve_output_folder(output_folder, doe_definition)
    if not output_folder.is_dir():
        raise FileNotFoundError(f"DOE output folder does not exist: {output_folder}")

    input_csv_path = _resolve_input_csv_path(doe_csv_path, doe_definition, output_folder)
    if not input_csv_path.is_file():
        raise FileNotFoundError(
            f"DOE input CSV file not found: {input_csv_path}. "
            "Run generate_doe first or provide 'doe_csv_path'/'input_csv'."
        )
    input_names, input_units, input_values = _inputs_from_csv(input_csv_path)

    output_names = [str(item["name"]) for item in outputs]
    mission_output_names = [str(item["name"]) for item in mission_outputs]
    output_units = {
        str(item["name"]): str(item.get("units") or "") for item in [*outputs, *mission_outputs]
    }

    tasks = [
        (case_id, calc_folder, output_file_name, input_file_name, outputs, mission_outputs)
        for case_id, calc_folder in _find_calc_folders(output_folder)
    ]
    results = _collect_cases(tasks, max_workers, use_MPI_if_available=use_MPI_if_available)

    records = []
    skipped_cases = 0
    for case_id, case_outputs in sorted(results, key=lambda item: item[0]):
        if case_outputs is None:
            skipped_cases += 1
            continue

        for name, (_, unit) in case_outputs.items():
            if not output_units.get(name) and unit:
                output_units[name] = unit

        records.append(
            {
                "id": case_id,
                "inputs": _get_input_values_for_case(input_values, case_id, input_names),
                "outputs": {name: value for name, (value, _) in case_outputs.items()},
            }
        )

    result = _build_result_dataframe(
        records, input_names, input_units, output_names, mission_output_names, output_units
    )
    output_path = output_folder / output_csv_name
    _write_doe_csv(result, output_path)
    _LOGGER.info(
        "DOE results written in %s: %d collected, %d skipped.",
        output_path,
        len(records),
        skipped_cases,
    )
    return result


@contextmanager
def _MPIPool(*args, **kwargs):
    """Assumes availability of MPI environment."""
    pool = MPIPoolExecutor(*args, main=False, **kwargs)
    try:
        yield pool
    finally:
        pool.shutdown()
