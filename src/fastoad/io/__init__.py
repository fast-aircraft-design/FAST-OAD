"""
Package for handling input/output streams
"""
#  This file is part of FAST-OAD : A framework for rapid Overall Aircraft Design
#  Copyright (C) 2024 ONERA & ISAE-SUPAERO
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

from .csv import CSV_SEPARATOR, read_csv, write_csv
from .formatter import IVariableIOFormatter
from .variable_io import DataFile, VariableIO

__all__ = [
    "CSV_SEPARATOR",
    "DataFile",
    "IVariableIOFormatter",
    "VariableIO",
    "read_csv",
    "write_csv",
]
