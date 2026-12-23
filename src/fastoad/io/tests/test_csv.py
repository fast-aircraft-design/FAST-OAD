"""Tests for the shared CSV reader/writer helpers."""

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

import warnings

import pandas as pd
import pytest
from numpy.testing import assert_allclose

from ..csv import read_csv, write_csv

HEADER_LEVELS = ["name", "type", "unit"]
RTOL = 1e-12
ATOL = 1e-12


def test_write_and_read_multiheader_csv(tmp_path):
    """The writer produces three header rows and the reader returns a named MultiIndex."""
    columns = pd.MultiIndex.from_tuples(
        [
            ("ID", "-", ""),
            ("time", "output", "s"),
            ("altitude", "output", "m"),
            ("mach", "output", "-"),
            ("name", "output", ""),
        ],
        names=HEADER_LEVELS,
    )
    data_frame = pd.DataFrame([[0, 0.0, 0.0, 0.0, "sizing:taxi_out"]], columns=columns)
    path = tmp_path / "flight_points.csv"

    write_csv(data_frame, path)

    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "ID;time;altitude;mach;name"
    assert lines[1] == "-;output;output;output;output"
    assert lines[2] == ";s;m;-;"

    reloaded = read_csv(path)
    assert list(reloaded.columns.names) == HEADER_LEVELS
    assert list(reloaded.columns) == list(columns)
    assert_allclose(reloaded[("time", "output", "s")], [0.0], rtol=RTOL, atol=ATOL)


def test_read_csv_auto_detects_and_converts_legacy_single_header(tmp_path):
    """Legacy ``name [unit]`` files stay flat by default and convert to MultiIndex on request."""
    path = tmp_path / "legacy_flight_points.csv"
    path.write_text(
        ",time [s],altitude [m],mach [-],name\n"
        "0,0.0,0.0,0.0,sizing:taxi_out\n"
        "1,60.0,100.0,0.2,sizing:taxi_out\n",
        encoding="utf-8",
    )

    with pytest.warns(DeprecationWarning, match="csv-migration"):
        flat = read_csv(path)
    assert not isinstance(flat.columns, pd.MultiIndex)
    assert "time [s]" in flat.columns

    with pytest.warns(DeprecationWarning, match="csv-migration"):
        converted = read_csv(path, convert_legacy=True)
    assert list(converted.columns.names) == HEADER_LEVELS
    assert converted.columns[0] == ("ID", "-", "")
    assert ("time", "output", "s") in converted.columns
    assert ("altitude", "output", "m") in converted.columns
    assert ("mach", "output", "-") in converted.columns
    assert ("name", "output", "") in converted.columns
    assert_allclose(converted[("altitude", "output", "m")], [0.0, 100.0], rtol=RTOL, atol=ATOL)


def test_legacy_csv_can_be_migrated_to_multiheader_csv(tmp_path):
    """A legacy CSV can be read with conversion and written back in the new format."""
    old_path = tmp_path / "old.csv"
    old_path.write_text(",time [s],name\n0,0.0,mission:phase\n", encoding="utf-8")
    new_path = tmp_path / "new.csv"

    with pytest.warns(DeprecationWarning, match="csv-migration"):
        old_data = read_csv(old_path, convert_legacy=True)
    write_csv(old_data, new_path)
    reloaded = read_csv(new_path)

    assert list(reloaded.columns.names) == HEADER_LEVELS
    assert list(reloaded.columns) == [
        ("ID", "-", ""),
        ("time", "output", "s"),
        ("name", "output", ""),
    ]


def test_read_csv_plain_single_header_does_not_warn(tmp_path):
    """Plain one-header user input CSV files are not legacy mission files and do not warn."""
    path = tmp_path / "samples.csv"
    path.write_text("x,z\n0,5\n", encoding="utf-8")

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        data_frame = read_csv(path)

    assert list(data_frame.columns) == ["x", "z"]
