"""Convenience utilities for testing."""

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
from __future__ import annotations

import numpy as np
from openmdao import api as om
from openmdao.core.system import System

from fastoad.model_base.openmdao.group import BaseCycleGroup
from fastoad.openmdao.problem import FASTOADProblem
from fastoad.openmdao.variables import VariableList

# Name of the subsystem that contains the tested component in problems made by
# run_system() and setup_component().
# It allows to retrieve the component with getattr(problem.model, COMPONENT_TEST_NAME)
COMPONENT_TEST_NAME = "component"


def run_system(
    component: System, input_vars: om.IndepVarComp | VariableList, **kwargs
) -> FASTOADProblem:
    """
    Runs and returns an OpenMDAO problem with provided component and data.

    An error is raised if at least one variable has NaN value despite provided values in
    input_vars. The raised error lists the identified variables.

    In the returned problem, the tested component is the subsystem named
    :const:`COMPONENT_TEST_NAME` of the model, i.e. it is available with
    ``getattr(problem.model, COMPONENT_TEST_NAME)``.

    :param component: OpenMDAO component to be run
    :param input_vars: input data for the component
    :param kwargs: options of :class:`fastoad.api.BaseCycleGroup`, to add control solvers
                   in the problem
    :return: a FASTOADProblem instance
    """

    problem = FASTOADProblem()
    model = problem.model = BaseCycleGroup(**_get_solver_kwargs(component, kwargs))

    if isinstance(input_vars, VariableList):
        input_vars = input_vars.to_ivc()

    model.add_subsystem("inputs", input_vars, promotes=["*"])
    model.add_subsystem(COMPONENT_TEST_NAME, component, promotes=["*"])

    problem.setup()
    problem.final_setup()
    variable_names = [
        var.name
        for var in VariableList.from_problem(problem, io_status="inputs")
        if np.any(np.isnan(var.val))
    ]

    assert not variable_names, f"These inputs are not provided: {variable_names}"

    problem.run_model()

    return problem


def setup_component(component: System, **kwargs) -> FASTOADProblem:
    """
    Returns a problem containing provided component, after `setup()` only.

    No input data is provided and no computation is done, which is enough when one only
    needs to check model wiring, e.g. solvers that have been added during `setup()`.

    :param component: OpenMDAO component to be set up
    :param kwargs: options of :class:`fastoad.api.BaseCycleGroup`, to add control solvers
                   in the problem
    :return: a FASTOADProblem instance
    """
    problem = FASTOADProblem()
    model = problem.model = BaseCycleGroup(**_get_solver_kwargs(component, kwargs))
    model.add_subsystem(COMPONENT_TEST_NAME, component, promotes=["*"])
    problem.setup()

    return problem


def _get_solver_kwargs(component: System, kwargs: dict) -> dict:
    """Provides arguments for :class:`BaseCycleGroup`."""
    if "nonlinear_solver" not in kwargs:
        if isinstance(component, om.ImplicitComponent):
            kwargs["nonlinear_solver"] = "om.NewtonSolver"
            kwargs["linear_solver"] = "om.DirectSolver"

            if kwargs.get("nonlinear_solver_options", {}).get("solve_subsystems") is None:
                kwargs["nonlinear_solver_options"]["solve_subsystems"] = False

        else:
            kwargs["nonlinear_solver"] = "om.NonlinearRunOnce"

    return kwargs
