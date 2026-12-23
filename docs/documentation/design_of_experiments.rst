#####################
Design of Experiments
#####################

FAST-OAD provides simple tools to run a **Design of Experiments (DOE)** on an existing
FAST-OAD process. Variables used by the DOE are regular FAST-OAD process variables
(see :ref:`variables`).

The DOE workflow has three independent steps:

1. **Generate** the input samples (or provide your own CSV).
2. **Run** every sample with :class:`~fastoad.cmd.calc_runner.CalcRunner`.
3. **Collect** the requested variables in one CSV file.

Each step reads or writes simple CSV files, so it can be run separately. No plots or
surrogate models are included in this first version.

.. note::

    You do **not** have to use the DOE sampling. You can provide your own CSV of input
    samples and feed it directly to ``oad.run_doe`` (or set ``input_csv`` in the
    configuration). See :ref:`doe-user-csv` below.

.. contents:: Contents
   :local:

********************************
Configuration of the DOE section
********************************

The DOE is configured in the same YAML configuration file as your FAST-OAD process, in a
``design_of_experiments`` section. Nothing else changes in your configuration. Variable
names are FAST-OAD process variable names (see :ref:`variables`); the available names for
a given configuration can be listed with :ref:`get-variable-list`.

.. code:: yaml

    # ... existing FAST-OAD configuration (input_file, output_file, model, ...)

    design_of_experiments:
      # Folder where DOE_inputs.csv, calc_*/ and DOE_output.csv are written.
      # Relative paths are resolved from the configuration file folder.
      output_folder: ./DOE

      # Run the optimization driver of each sample instead of only evaluating the model.
      # See "DOE of optimization" below.
      optimize: false

      # Number of workers shared by run_doe (calculations) and collect_doe_data (collection).
      # Omit or set null to use all available processors; -1 uses all but one.
      max_workers: null

      # Clear existing calc_* folders and DOE_output.csv before a run.
      overwrite: false

      # Sampling of the input variables (not used if input_csv is provided).
      sampling:
        method: LHS          # LHS | FullFactorial | Random
        n_samples: 20        # For FullFactorial: number of levels per variable
        seed: 42             # random seed for reproducibility (default: 42)

      # Input variables to vary (absolute bounds).
      # If `units` is given, bounds and samples are in that unit; otherwise they are
      # in the unit of the model input file.
      variables:
        - name: data:geometry:wing:aspect_ratio
          lower: 9.0
          upper: 12.0
        - name: data:geometry:wing:sweep_25
          lower: 20.0
          upper: 30.0
          units: deg

      # Optional: use an existing CSV of input samples instead of sampling.
      # Only input columns are used (see "Using your own CSV" below).
      input_csv: null

      # Outputs collected from each calculation output XML.
      outputs:
        - name: data:weight:aircraft:MTOW
          units: t
        - name: data:mission:sizing:needed_block_fuel
          units: kg

      # Mission outputs aggregated over the cruise flight points.
      # Name format: <mission_name>:<flight_point_field> (safe identifier: no spaces,
      # brackets or parentheses). The mission CSV column is found from the field name
      # (CL -> "CL [-]", sfc -> "sfc [kg/N/s]", ...).
      mission_outputs:
        - name: sizing_mission:CL
          units: "-"
          aggregation: mean_time   # mean_time (default) | mean | min | max
        - name: sizing_mission:CD
          units: "-"
          aggregation: max
        - name: sizing_mission:sfc
          units: g/kN/s
          aggregation: mean

The ``output_folder`` can always be overridden in the Python calls below.

**********************************
Workflow 1: config-driven example
**********************************

.. code:: python

    import fastoad.api as oad

    conf = "my_oad_process.yml"

    # 1. Sample the inputs -> ./DOE/DOE_inputs.csv
    doe_inputs = oad.generate_doe(conf)

    # 2. Run all samples with CalcRunner -> ./DOE/calc_0/, calc_1/, ...
    results = oad.run_doe(conf)

    # 3. Collect the requested outputs -> ./DOE/DOE_output.csv
    doe_outputs = oad.collect_doe_data(conf)

    # 4. Read the collected CSV easily as a pandas DataFrame
    df = oad.read_doe_csv("./DOE/DOE_output.csv")
    mtow_in_tons = df[("data:weight:aircraft:MTOW", "output", "t")]

.. important::

    **ID = calculation number.** In the input and output CSV files, the ``ID`` column
    is the row index (0-based) and **equals the number in the ``calc_xxx`` folder name**:
    ``calc_3`` corresponds to ``ID = 3``. This makes it easy to find the calculation
    folder of any collected point.

.. note::

    ``collect_doe_data`` processes ``calc_*`` folders in parallel with multiprocessing,
    or with MPI when it is available. The number of workers is shared by ``run_doe`` and
    ``collect_doe_data`` through ``design_of_experiments.max_workers`` in the
    configuration file (``null`` or omitted means all available processors, ``-1`` means
    all but one). ``max_workers`` and ``use_MPI_if_available`` can also be passed
    explicitly in the API to override the configuration.

.. warning::

    Reusing an output folder for a DOE with a different number of samples changes the
    zero-padding of ``calc_*`` folder names. ``run_doe`` rejects existing folders that do
    not match the current batch naming, and ``collect_doe_data`` rejects duplicate
    calculation IDs, to avoid mixing results from different runs. Set
    ``design_of_experiments.overwrite: true`` (or pass ``overwrite=True`` to ``run_doe``)
    to clear previous ``calc_*`` folders and ``DOE_output.csv`` before running.

.. _doe-user-csv:

********************************************
Workflow 2: using your own CSV (no sampling)
********************************************

If you do not want to use the DOE sampling, you can provide your own CSV of input
samples. Only the **input columns** are used and passed to the model; the row order
defines the case index (row 0 -> ``calc_0``, row 1 -> ``calc_1``, ...). An ``ID``
column in your CSV is ignored: the ``ID`` written in ``DOE_output.csv`` is always the
``calc_xxx`` folder number. Column names are FAST-OAD process variable names (see
:ref:`variables`; list them with :ref:`get-variable-list`).

Two CSV formats are accepted:

- a **simple one-header CSV** (standard comma separator) with one column per input
  variable, for example:

  .. code:: text

      x,z
      0.0,5.0
      5.0,5.0
      10.0,5.0

- the **three-header DOE CSV** produced by FAST-OAD (or by ``oad.generate_doe``), which
  also carries the type and the unit of each variable:

  .. code:: text

      ID;x;z
      -;input;input
      ;;m**2
      0;0.0;5.0
      1;5.0;5.0
      2;10.0;5.0

There are two ways to use it:

1. **From the configuration file:** set ``input_csv: ./my_samples.csv`` in the
   ``design_of_experiments`` section, then call:

   .. code:: python

       import fastoad.api as oad

       oad.generate_doe("my_oad_process.yml")   # optional: normalises the CSV
       oad.run_doe("my_oad_process.yml")         # uses input_csv automatically
       oad.collect_doe_data("my_oad_process.yml")

2. **From Python:** pass the CSV path explicitly:

   .. code:: python

       import fastoad.api as oad

       oad.run_doe("my_oad_process.yml", doe_csv_path="my_samples.csv", output_folder="./DOE")
       oad.collect_doe_data(
           "my_oad_process.yml",
           doe_csv_path="my_samples.csv",
           output_folder="./DOE",
       )

.. note::

    Units of the input values: if a variable has a unit cell in the three-header CSV,
    it is passed to the model as ``Variable(..., units=...)`` and converted by OpenMDAO
    to the model unit. If the unit cell is blank (or with a one-header CSV), values are
    assumed to be in the unit of the model input file.

Creating your own CSV (e.g. for UQ)
===================================

The DOE tools only need a CSV whose columns are the input variables to vary. This makes it
easy to create samples with any method or tool (Monte Carlo, Latin Hypercube, sensitivity
study, external optimizer, ...). In particular, this is useful for **uncertainty
quantification (UQ)**: generate realisations of your uncertain inputs yourself, run them
through FAST-OAD, then post-process ``DOE_output.csv`` (mean, standard deviation,
quantiles, sensitivity indices, ...).

Column names must be FAST-OAD variable names (see :ref:`variables`; list them with
:ref:`get-variable-list`). For example, the following script creates a simple one-header
CSV with normally distributed samples around reference values:

.. code:: python

    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(42)
    n_samples = 6

    samples = pd.DataFrame(
        {
            "data:geometry:wing:aspect_ratio": rng.normal(10.0, 0.5, n_samples),
            "data:geometry:wing:sweep_25": rng.normal(25.0, 1.0, n_samples),
        }
    )
    samples.to_csv("my_uq_samples.csv", index=False)  # model input-file units

The CSV can then be used directly with the same workflow (or set
``input_csv: ./my_uq_samples.csv`` in the configuration and omit ``doe_csv_path``):

.. code:: python

    import fastoad.api as oad

    conf = "my_oad_process.yml"
    output_folder = "./DOE_UQ"
    oad.run_doe(conf, doe_csv_path="my_uq_samples.csv", output_folder=output_folder)
    oad.collect_doe_data(
        conf, doe_csv_path="my_uq_samples.csv", output_folder=output_folder
    )

    df = oad.read_doe_csv("./DOE_UQ/DOE_output.csv")
    # Post-process df for UQ, sensitivity analysis, etc.

The one-header format does not carry units, so values are assumed to be in the units of
the model input file. Use the three-header format shown above if you need to specify units
in the CSV.

*******************************
Workflow 3: Python-only example
*******************************

The same steps can be used with explicit arguments, without a ``design_of_experiments``
section (the configuration file is still needed to run the FAST-OAD model):

.. code:: python

    import fastoad.api as oad

    doe_inputs = oad.generate_doe(
        variables=[
            {"name": "data:geometry:wing:aspect_ratio", "lower": 9.0, "upper": 12.0},
            {"name": "data:geometry:wing:sweep_25", "lower": 20.0, "upper": 30.0, "units": "deg"},
        ],
        sampling_method="LHS",
        n_samples=20,
        seed=42,
        output_folder="./DOE",
    )

    results = oad.run_doe(
        "my_oad_process.yml",
        doe_csv_path="./DOE/DOE_inputs.csv",
        output_folder="./DOE",
    )

    doe_outputs = oad.collect_doe_data(
        "my_oad_process.yml",
        output_folder="./DOE",
        outputs=[{"name": "data:weight:aircraft:MTOW", "units": "t"}],
        mission_outputs=[
            {"name": "sizing_mission:CL", "units": "-", "aggregation": "mean_time"}
        ],
    )

Available sampling methods (``pydoe``): ``LHS``, ``FullFactorial`` (``n_samples`` is the
number of levels per variable), and ``Random``. The same ``seed`` gives identical samples.

.. _doe-configless:

*********************************************
Collecting without a configuration file
*********************************************

``collect_doe_data`` can be called without a configuration file by passing the outputs,
mission outputs and output folder explicitly. In that case, the XML file names can be
given directly in the API with ``output_file_name`` and ``input_file_name``:

.. code:: python

    import fastoad.api as oad

    oad.collect_doe_data(
        output_folder="./DOE",
        outputs=[{"name": "data:weight:aircraft:MTOW", "units": "t"}],
        output_file_name="problem_outputs.xml",
        input_file_name="problem_inputs.xml",
    )

These names are only API arguments; they are not configuration file keys. When a
configuration file is provided, the XML names are read directly from its
``output_file`` and ``input_file`` settings.

If ``output_file_name`` is not given (or the file is not found), the collector looks for
the single ``.xml`` file in each ``calc_*`` folder, ignoring ``input_file_name`` if it is
provided. If exactly one XML file is found, it is used as the output file; if several
XML files remain, the case is skipped.

.. _doe-optimization:

**********************
DOE of optimization
**********************

A DOE can also run an **optimization** for each sample instead of a simple model
evaluation (MDO instead of MDA). This is useful e.g. to study how the optimum changes with
a parameter, or to assess optimization robustness over different starting points.
:class:`~fastoad.cmd.calc_runner.CalcRunner` already supports this with its ``optimize``
flag, and :func:`~fastoad.cmd.doe.run_doe` exposes it as well.

Define the optimization in the usual ``optimization`` section of your configuration file
(see :ref:`optimization-settings` and :ref:`run-problem-optim`), and set
``design_of_experiments.optimize: true``:

.. code:: yaml

    optimization:
      design_variables:
        - name: data:geometry:wing:aspect_ratio
          lower: 9.0
          upper: 12.0
      constraints:
        - name: data:geometry:wing:span
          upper: 60.0
      objective:
        - name: data:mission:sizing:needed_block_fuel
          scaler: 1.e-4

    design_of_experiments:
      output_folder: ./DOE_opt
      optimize: true
      sampling:
        method: LHS
        n_samples: 10
        seed: 42
      variables:
        - name: data:geometry:wing:sweep_25
          lower: 20.0
          upper: 30.0
          units: deg
      outputs:
        - name: data:weight:aircraft:MTOW
          units: t
        - name: data:mission:sizing:needed_block_fuel
          units: kg

Here the samples vary the wing sweep; for each sweep value, the optimizer adjusts the wing
aspect ratio to minimize block fuel while respecting the span constraint. The collected
outputs are the values **after** optimization.

The workflow is unchanged:

.. code:: python

    import fastoad.api as oad

    conf = "my_optimization_process.yml"
    oad.generate_doe(conf)
    oad.run_doe(conf)                 # uses optimize: true from the configuration
    oad.collect_doe_data(conf)

``optimize`` can also be overridden in Python, for example ``oad.run_doe(conf,
optimize=True)`` to enable optimization without changing the configuration, or
``oad.run_doe(conf, optimize=False)`` to force a pure model evaluation. For custom batch
workflows, ``CalcRunner(configuration_file_path=conf, optimize=True)`` can also be used
directly.

.. note::

    Each sample runs OpenMDAO's ``run_driver()`` instead of ``run_model()``, so an
    optimization DOE takes longer than a pure evaluation DOE. The convergence rules
    described in :ref:`doe-convergence` still apply when collecting the results.

**************
Output folder
**************

.. code:: text

    DOE/
    ├── DOE_inputs.csv     # generated input samples (ID, inputs, units)
    ├── DOE_output.csv     # collected results (ID, inputs, requested outputs)
    ├── calc_0/            # ID 0
    │   ├── inputs.xml     # local copy updated with this sample
    │   ├── outputs.xml    # FAST-OAD outputs of this calculation
    │   └── ...            # mission flight-point CSV(s) (see :ref:`mission-modules`)
    ├── calc_1/            # ID 1
    └── ...

***************
Output CSV file
***************

``DOE_output.csv`` is written with ``pandas.to_csv`` using three header rows:

1. variable name,
2. type (``input`` or ``output``),
3. unit of measure.

The separator is ``;``. The ``ID`` column comes first (type ``-``, empty unit). Example:

.. code:: text

    ID;data:geometry:wing:aspect_ratio;data:geometry:wing:sweep_25;data:weight:aircraft:MTOW;sizing_mission:CL
    -;input;input;output;output
    ;;deg;t;-
    0;9.12;22.4;65.2;0.58
    1;11.7;28.9;67.1;0.61

Reading the file is done with the public helper ``oad.read_doe_csv``, which
removes the pandas ``Unnamed: ...`` labels and names the column levels:

.. code:: python

    import fastoad.api as oad

    df = oad.read_doe_csv("./DOE/DOE_output.csv")

    print(df.columns.names)                # ['name', 'type', 'unit']
    mtow = df[("data:weight:aircraft:MTOW", "output", "t")]
    inputs = df.loc[:, df.columns.get_level_values("type") == "input"]
    outputs = df.loc[:, df.columns.get_level_values("type") == "output"]

``read_doe_csv`` also reads simple one-header CSV files (returned with flat columns), and
automatically detects the separator (``;`` or ``,``).

.. _doe-convergence:

********************************
Convergence and skipped points
********************************

``DOE_output.csv`` contains **only good points**. A calculation is skipped when:

- its output XML is missing or unreadable;
- a mission convergence flag ``data:mission:<mission_name>:all_targets_reached`` is present
  and false (``0.0``);
- all requested outputs are ``NaN`` or infinite.

There are no other filters in this version (no outlier filtering, no validity-domain
checks). A requested variable that is missing in one calculation simply gives a ``NaN``
cell with a warning, without stopping the collection. Skipped cases are omitted, but the
remaining rows keep their original ``calc_*`` folder number as ``ID``; IDs are never
renumbered.

************************************
Mission outputs (cruise aggregation)
************************************

Mission outputs are requested as ``<mission_name>:<field>``, for example
``sizing_mission:CL``. The mission name is the one used in the mission model and in the
flight-point ``name`` column (``sizing_mission:main_route:cruise``); see
:ref:`mission-modules` and :ref:`mission-definition`. The field is a flight-point field
(see :ref:`flight-point`); the matching CSV column is looked up by name (``CL`` matches
``CL [-]``, ``sfc`` matches ``sfc [kg/N/s]``).

The value is computed on the **main-route cruise** flight points of that mission: the
cruise points (``name`` ending with ``:cruise``) of the first route of the mission that
has cruise points. The available aggregations are:

.. list-table::
   :header-rows: 1

   * - ``aggregation``
     - Meaning
   * - ``mean_time`` (default)
     - time-weighted mean, using the ``time [s]`` column (trapezoidal rule)
   * - ``mean``
     - arithmetic mean
   * - ``min``
     - minimum on the cruise flight points
   * - ``max``
     - maximum on the cruise flight points

The time-weighted mean uses the trapezoidal rule:

.. math::

    \bar{x}_t = \frac{\sum_{i=0}^{n-2} \frac{x_i + x_{i+1}}{2}(t_{i+1} - t_i)}
                      {t_{n-1} - t_0}

where :math:`x_i` is the flight-point value (in the unit requested by ``units``) and
:math:`t_i` is its time in seconds (column ``time [s]``).

The source unit is read from the mission CSV column name (e.g. ``sfc [kg/N/s]``). If
``units`` is given, the value is converted with OpenMDAO unit conversion (e.g. to
``g/kN/s``); otherwise the source unit is kept and written in the output header.

New aggregations can be added easily in the code by adding one function to the
``AGGREGATIONS`` dictionary in ``fastoad.cmd.doe``.

***********
Limitations
***********

This first version does not include: plots, surrogate models, expressions in
post-processing, discrete/categorical variables, nested LHS, percentage bounds around a
reference value, or CLI commands. All of these can be added later without changing the
workflow above.

