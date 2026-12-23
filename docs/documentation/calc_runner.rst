.. _calc-runner:

##########
CalcRunner
##########

The :class:`~fastoad.cmd.calc_runner.CalcRunner` class runs one or several FAST-OAD
computations for a given configuration file. It is available in the public API as
``oad.CalcRunner``. It is useful for parameter sweeps and batch studies, where the same
problem is evaluated for several input values.

In this page:

- **MDA** means Multi-Disciplinary Analysis: evaluating the model with the configured
  drivers and solvers.
- **MDO** means Multi-Disciplinary Optimization: running the configured optimization
  driver.
- **DOE** means Design of Experiments: a set of input samples to evaluate.

.. note::

    A Design of Experiments (DOE) functionality is under active development and uses
    ``CalcRunner`` as its backbone. See `issue #583
    <https://github.com/fast-aircraft-design/FAST-OAD/issues/583>`_ for the development
    discussion.

.. contents:: Contents
   :local:

*********************
What CalcRunner does
*********************

``CalcRunner`` works with a standard FAST-OAD configuration file (see
:ref:`configuration-file`). It provides two main methods:

- :meth:`~fastoad.cmd.calc_runner.CalcRunner.run` runs one computation, optionally with
  input values provided directly in Python and/or in a dedicated folder.
- :meth:`~fastoad.cmd.calc_runner.CalcRunner.run_cases` runs a list of computations
  concurrently, each with its own input values and its own folder.

With ``optimize=False`` (the default), each computation runs the model as an MDA.
With ``optimize=True``, each computation runs the optimization driver defined in the
configuration file, as an MDO. The variables used as inputs are FAST-OAD process
variables (see :ref:`variables`); their names can be listed with
:ref:`get-variable-list`.

*************************
Step-by-step instructions
*************************

Create a CalcRunner
===================

Import the public API and create a runner from a configuration file:

.. code:: python

    import fastoad.api as oad

    runner = oad.CalcRunner(configuration_file_path="my_conf.yml")

An alternative input file and the MDA/MDO mode can be set when creating the runner:

.. code:: python

    runner = oad.CalcRunner(
        configuration_file_path="my_conf.yml",
        input_file_path="my_custom_inputs.xml",  # optional, overrides the configuration
        optimize=False,  # set to True to run the configured optimization
    )

``input_file_path`` is optional. If it is not provided, the input file declared in the
configuration file is used. ``optimize=True`` requires a configuration file with a
driver and an ``optimization`` section; see :ref:`configuration-file` and
:ref:`run-problem-optim`.

Run a single computation
========================

Use :meth:`~fastoad.cmd.calc_runner.CalcRunner.run` to run one computation. Input
values can be provided on the fly, and the computation data can be isolated in a
dedicated folder:

.. code:: python

    output_data = runner.run(
        input_values=oad.VariableList(
            [oad.Variable("data:geometry:wing:aspect_ratio", val=12.0)]
        ),
        calculation_folder="./results/ar_12",
    )

The method returns a :class:`~fastoad.io.variable_io.DataFile` containing the outputs
of the computation. When ``calculation_folder`` is provided, the configuration and input
files are made local to this folder, and this is where the output file is written. When
it is omitted, the input and output files declared in the configuration file are used.

Run several computations in parallel
====================================

Use :meth:`~fastoad.cmd.calc_runner.CalcRunner.run_cases` to run several computations
concurrently. Provide a list of
:class:`~fastoad.openmdao.variables.variable_list.VariableList` objects, one per case,
and a destination folder:

.. code:: python

    import fastoad.api as oad

    runner = oad.CalcRunner(configuration_file_path="my_conf.yml")

    # One VariableList per case
    cases = [
        oad.VariableList([oad.Variable("data:geometry:wing:aspect_ratio", val=ar)])
        for ar in [9.0, 10.0, 11.0, 12.0, 13.0]
    ]

    results = runner.run_cases(
        input_list=cases,
        destination_folder="./results/ar_sweep",
    )

Each case is stored in a numbered subfolder such as ``calc_0``, ``calc_1``, and so on
(numbering is zero-padded when many cases are run). For example:

.. code:: text

    results/ar_sweep/
    ├── calc_0/
    │   ├── my_conf.yml
    │   ├── problem_inputs.xml
    │   └── problem_outputs.xml
    ├── calc_1/
    │   ├── ...
    ...

``run_cases`` returns a list with the output data of the cases that were run: a
:class:`~fastoad.io.variable_io.DataFile` for each successful case, or ``None`` for a
failed case. A failed case is logged and does not stop the other cases.

Controlling the number of workers
---------------------------------

By default, all available processors are used. Use ``max_workers`` to limit the number
of parallel workers:

.. code:: python

    # Use exactly 4 workers
    runner.run_cases(
        input_list=cases,
        destination_folder="./results/ar_sweep",
        max_workers=4,
    )

    # Use all available processors except one (useful for keeping your machine
    # responsive while working)
    runner.run_cases(
        input_list=cases,
        destination_folder="./results/ar_sweep",
        max_workers=-1,
    )

Choosing between multiprocessing and MPI
----------------------------------------

``CalcRunner`` uses MPI (through the optional ``mpi4py`` dependency) when it is
available, and Python multiprocessing otherwise. MPI support can be installed with the
``mpi`` extra of FAST-OAD-core. To force multiprocessing:

.. code:: python

    runner.run_cases(
        input_list=cases,
        destination_folder="./results/ar_sweep",
        use_MPI_if_available=False,
    )

Resuming an interrupted batch
-----------------------------

If a batch run is interrupted, running it again skips cases whose subfolder already
exists. This allows a batch to be continued without recomputing completed cases. Only
the cases that are actually run are included in the returned list:

.. code:: python

    # Cases with an existing calc_* subfolder are skipped
    runner.run_cases(
        input_list=cases,
        destination_folder="./results/ar_sweep",
    )

To recompute all cases, set ``overwrite_subfolders=True``:

.. code:: python

    runner.run_cases(
        input_list=cases,
        destination_folder="./results/ar_sweep",
        overwrite_subfolders=True,
    )


.. _calc-runner-example:

*****************
Complete examples
*****************

The examples below assume that the destination folders do not contain existing
``calc_*`` subfolders.

Example 1: one calculation with a modified input
=================================================

This example runs one calculation with a modified wing aspect ratio in a dedicated
folder and reads the resulting needed block fuel.

.. code:: python

    import fastoad.api as oad

    runner = oad.CalcRunner(configuration_file_path="my_conf.yml")

    result = runner.run(
        input_values=oad.VariableList(
            [oad.Variable("data:geometry:wing:aspect_ratio", val=12.0)]
        ),
        calculation_folder="./results/ar_12",
    )

    fuel = result["data:mission:sizing:needed_block_fuel"].get_val("kg")
    print(f"Needed block fuel: {fuel:.1f} kg")

Example 2: wing aspect ratio sweep
==================================

This example sweeps the wing aspect ratio from 9.0 to 18.0 (the bounds of the example
configuration in :ref:`configuration-file`) and collects the needed block fuel for each
case.

.. code:: python

    import fastoad.api as oad

    aspect_ratios = [
        9.0,
        10.0,
        11.0,
        12.0,
        13.0,
        14.0,
        15.0,
        16.0,
        17.0,
        18.0,
    ]

    # One case per aspect ratio
    cases = [
        oad.VariableList([oad.Variable("data:geometry:wing:aspect_ratio", val=ar)])
        for ar in aspect_ratios
    ]

    runner = oad.CalcRunner(configuration_file_path="my_conf.yml")

    results = runner.run_cases(
        input_list=cases,
        destination_folder="./results/ar_sweep",
        max_workers=4,
        use_MPI_if_available=False,
    )

    for ar, output_data in zip(aspect_ratios, results):
        if output_data is None:
            print(f"AR = {ar:.1f} -> calculation failed")
            continue
        fuel = output_data["data:mission:sizing:needed_block_fuel"].get_val("kg")
        print(f"AR = {ar:.1f} -> needed block fuel = {fuel:.1f} kg")

.. note::

    The variable names used above (for example
    ``data:geometry:wing:aspect_ratio`` and
    ``data:mission:sizing:needed_block_fuel``) depend on the modules declared in your
    configuration file. See :ref:`variables` and :ref:`get-variable-list` for variable
    names, and :ref:`mission-modules` for mission outputs.


Example 3: running an optimization from several starting points
===============================================================

When ``optimize=True`` is set, each case runs the optimization driver defined in the
configuration file. This example starts the same optimization from two different values
of the wing aspect ratio (the bounds of the example optimization settings in
:ref:`configuration-file`).

.. code:: python

    import fastoad.api as oad

    start_aspect_ratios = [9.0, 18.0]

    cases = [
        oad.VariableList([oad.Variable("data:geometry:wing:aspect_ratio", val=ar)])
        for ar in start_aspect_ratios
    ]

    runner = oad.CalcRunner(
        configuration_file_path="my_optimization_conf.yml",
        optimize=True,
    )

    results = runner.run_cases(
        input_list=cases,
        destination_folder="./results/ar_opt",
        max_workers=2,
        use_MPI_if_available=False,
    )

    for start_ar, output_data in zip(start_aspect_ratios, results):
        if output_data is None:
            print(f"Start AR = {start_ar:.1f} -> optimization failed")
            continue
        fuel = output_data["data:mission:sizing:needed_block_fuel"].get_val("kg")
        print(f"Start AR = {start_ar:.1f} -> optimized block fuel = {fuel:.1f} kg")

``my_optimization_conf.yml`` must contain a ``driver`` and an ``optimization`` section
with design variables, constraints, and objective. This is the same setup as the
``fastoad optim`` command; see :ref:`configuration-file` and :ref:`run-problem-optim`.
The collected outputs are the values after optimization.

.. note::

    Each case of an optimization DOE runs ``run_driver()`` instead of ``run_model()``,
    so it takes longer than a pure MDA evaluation.

*****************
Where to go next
*****************

- Configuration file and optimization settings: :ref:`configuration-file`
- FAST-OAD variables and XML files: :ref:`variables` and :ref:`get-variable-list`
- Mission outputs: :ref:`mission-modules`
- Command line equivalents: :ref:`run-problem-eval` and :ref:`run-problem-optim`
- Python notebooks: :ref:`python-usage`

