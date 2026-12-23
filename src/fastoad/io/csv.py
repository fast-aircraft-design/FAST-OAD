"""Tools for reading and writing FAST-OAD CSV files."""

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

import re
import warnings
from os import PathLike

import pandas as pd

from fastoad._utils.files import as_path, make_parent_dir

CSV_SEPARATOR = ";"
HEADER_ROW_COUNT = 3
HEADER_LEVELS = ["name", "type", "unit"]
VALID_TYPES = {"input", "output", "-"}
LEGACY_CSV_DOC_URL = (
    "https://fast-oad.readthedocs.io/en/latest/documentation/"
    "mission_module/mission_module.html#csv-migration"
)
_LEGACY_COLUMN_PATTERN = re.compile(r"^(?P<name>.*?)\s*\[(?P<unit>[^\]]*)\]$")


def _detect_separator(path: str | PathLike) -> str:
    """Detect the CSV separator from the first line (generated files use ';')."""
    path = as_path(path)
    with path.open(encoding="utf-8") as file:
        first_line = file.readline()
    if ";" in first_line and first_line.count(";") >= first_line.count(","):
        return ";"
    return ","


def _has_three_header_rows(path: str | PathLike, sep: str) -> bool:
    """Tell whether the CSV has the (name, type, unit) three-row header."""
    path = as_path(path)
    preview = pd.read_csv(path, sep=sep, header=None, nrows=HEADER_ROW_COUNT)
    if len(preview) < HEADER_ROW_COUNT:
        return False
    second_row = preview.iloc[1].dropna().astype(str).str.strip()
    return not second_row.empty and set(second_row).issubset(VALID_TYPES)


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
    return pd.MultiIndex.from_tuples(cleaned_columns, names=HEADER_LEVELS)


def _split_legacy_column(column: str) -> tuple[str, str]:
    """Split a legacy ``name [unit]`` column label into (name, unit)."""
    match = _LEGACY_COLUMN_PATTERN.match(column)
    if match:
        return match.group("name").strip(), match.group("unit")
    return column, ""


def _looks_like_legacy_fastoad_csv(data_frame: pd.DataFrame) -> bool:
    """Tell whether a one-header DataFrame has legacy ``name [unit]`` columns."""
    return any(_LEGACY_COLUMN_PATTERN.match(str(column)) for column in data_frame.columns)


def convert_legacy_columns(data_frame: pd.DataFrame, column_type: str = "output") -> pd.DataFrame:
    """Convert a legacy one-header DataFrame to MultiIndex columns ``(name, type, unit)``."""
    if isinstance(data_frame.columns, pd.MultiIndex):
        return data_frame.copy()

    data_frame = data_frame.copy()
    if len(data_frame.columns) > 0:
        first_column = str(data_frame.columns[0])
        if first_column.startswith("Unnamed:"):
            data_frame = data_frame.rename(columns={data_frame.columns[0]: "ID"})
        elif "ID" not in data_frame.columns:
            data_frame.insert(0, "ID", range(len(data_frame)))

    columns = []
    for column in data_frame.columns:
        if str(column) == "ID":
            columns.append(("ID", "-", ""))
        else:
            name, unit = _split_legacy_column(str(column))
            columns.append((name, column_type, unit))
    data_frame.columns = pd.MultiIndex.from_tuples(columns, names=HEADER_LEVELS)
    return data_frame


def read_csv(
    path: str | PathLike,
    sep: str | None = None,
    *,
    convert_legacy: bool = False,
    legacy_type: str = "output",
) -> pd.DataFrame:
    """
    Read a FAST-OAD CSV file, auto-detecting the header format.

    Files with the three-row ``(name, type, unit)`` header are returned with a named
    MultiIndex. Single-header files are returned as-is by default (convenient for
    user-provided input CSVs). With ``convert_legacy=True``, legacy single-header columns
    like ``altitude [m]`` are converted to ``("altitude", legacy_type, "m")`` and an
    ``ID`` column is ensured.

    :param path: path of the CSV file
    :param sep: separator; if None, detected from the first line
    :param convert_legacy: if True, convert legacy ``name [unit]`` columns to MultiIndex
    :param legacy_type: type to use for converted legacy columns
    :return: the DataFrame read from the file
    """
    path = as_path(path)
    if sep is None:
        sep = _detect_separator(path)

    if _has_three_header_rows(path, sep):
        data_frame = pd.read_csv(path, sep=sep, header=[0, 1, 2])
        data_frame.columns = _clean_multiindex_columns(data_frame.columns)
        return data_frame

    data_frame = pd.read_csv(path, sep=sep)
    if convert_legacy or _looks_like_legacy_fastoad_csv(data_frame):
        warnings.warn(
            "Legacy single-header FAST-OAD CSV format is deprecated and will not be "
            "supported anymore. See how to migrate to the multi-header format: "
            f"{LEGACY_CSV_DOC_URL}",
            DeprecationWarning,
            stacklevel=2,
        )
    if convert_legacy:
        return convert_legacy_columns(data_frame, legacy_type)
    return data_frame


def write_csv(data_frame: pd.DataFrame, path: str | PathLike, sep: str = CSV_SEPARATOR) -> None:
    """
    Write a FAST-OAD CSV file with the three-row ``(name, type, unit)`` header.

    :param data_frame: DataFrame with a 3-level MultiIndex column header
    :param path: destination path
    :param sep: separator (default ``;``)
    """
    if not isinstance(data_frame.columns, pd.MultiIndex) or (
        data_frame.columns.nlevels != len(HEADER_LEVELS)
    ):
        raise ValueError(f"CSV data must have a 3-level MultiIndex header named {HEADER_LEVELS}.")
    path = as_path(path)
    make_parent_dir(path)
    data_frame = data_frame.copy()
    data_frame.columns = data_frame.columns.set_names(HEADER_LEVELS)
    data_frame.to_csv(path, sep=sep, index=False)
