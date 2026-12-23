#####################
Design of Experiments
#####################

FAST-OAD provides simple tools to run a **Design of Experiments (DOE)** on an existing
FAST-OAD process.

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
``design_of_experiments`` section. Nothing else changes in your configuration.

.. code:: yaml

    # ... existing FAST-OAD configuration (input_file, output_file, model, ...)

    design_of_experiments:
      # Folder where DOE_inputs.csv, calc_*/ and DOE_output.csv are written.
      # Relative paths are resolved from the configuration file folder.
      output_folder: ./DOE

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

      # Mission outputs aggregated on a mission/route/phase/segment scope.
      # Name format: <mission_name>[:<part>...]:<flight_point_field> (safe identifier:
      # no spaces, brackets or parentheses). The mission CSV column is found from the
      # field name (CL -> "CL [-]", sfc -> "sfc [kg/N/s]", ...).
      # `applies_to` uses the same colon-separated hierarchy as mission XML variable
      # names and flight-point `name` values. If omitted, the v1 default remains
      # main-route cruise (excluding diversion).
      mission_outputs:
        - name: sizing_mission:CL
          applies_to: sizing_mission                  # whole mission
          units: "-"
          aggregation: max
        - name: sizing_mission:main_route:CD
          applies_to: sizing_mission:main_route        # route only
          units: "-"
          aggregation: max
        - name: sizing_mission:main_route:cruise:sfc
          applies_to: sizing_mission:main_route:cruise # phase/segment only
          units: g/kN/s
          aggregation: mean_time   # mean_time (default) | mean | min | max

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

.. _doe-user-csv:

********************************************
Workflow 2: using your own CSV (no sampling)
********************************************

If you do not want to use the DOE sampling, you can provide your own CSV of input
samples. Only the **input columns** are used and passed to the model; the row order
defines the case index (row 0 -> ``calc_0``, row 1 -> ``calc_1``, ...). An ``ID``
column in your CSV is ignored: the ``ID`` written in ``DOE_output.csv`` is always the
``calc_xxx`` folder number.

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
    │   └── ...            # mission flight-point CSV(s) created by the mission module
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
cell with a warning, without stopping the collection.

*****************************************
Mission outputs (scoped aggregation)
*****************************************

Mission outputs are requested as ``<mission_name>[:<part>...]:<field>``, for example
``sizing_mission:CL`` or ``sizing_mission:main_route:cruise:CL``. The field is the last
colon-separated token of ``name``; the matching CSV column is looked up by name (``CL``
matches ``CL [-]``, ``sfc`` matches ``sfc [kg/N/s]``). The mission name and scope are
taken from ``applies_to`` when it is given; otherwise the first token of ``name`` is the
mission name and the v1 default scope is used.

``applies_to`` describes where the aggregation is computed, using the same
colon-separated hierarchy as mission XML variable names and the flight-point ``name``
column (for example ``sizing_mission:main_route:cruise``). The selected flight points
are all rows whose ``name`` is equal to the scope or starts with ``<scope>:``:

.. list-table::
   :header-rows: 1

   * - ``applies_to`` value
     - Aggregation scope
   * - ``sizing_mission``
     - whole mission (all flight points of that mission)
   * - ``sizing_mission:main_route``
     - only the ``main_route`` route
   * - ``sizing_mission:main_route:climb``
     - only the ``climb`` phase (all its segments)
   * - ``sizing_mission:main_route:climb:altitude_change``
     - only the ``altitude_change`` segment

For example, the same field ``CL`` can be aggregated on different scopes (the output
column names stay unique because the scope path is part of ``name``):

.. code:: yaml

    mission_outputs:
      - name: sizing_mission:CL
        applies_to: sizing_mission
        units: "-"
        aggregation: max
      - name: sizing_mission:main_route:CL
        applies_to: sizing_mission:main_route
        units: "-"
        aggregation: max
      - name: sizing_mission:main_route:cruise:CL
        applies_to: sizing_mission:main_route:cruise
        units: "-"
        aggregation: mean_time

If ``applies_to`` is omitted, the v1 default is kept: the value is computed on the
**main-route cruise** flight points of the mission (``name`` starts with
``<mission_name>:``, ends with ``:cruise``, and does not contain ``diversion``). The
available aggregations are:

.. list-table::
   :header-rows: 1

   * - ``aggregation``
     - Meaning
   * - ``mean_time`` (default)
     - time-weighted mean, using the ``time [s]`` column (trapezoidal rule)
   * - ``mean``
     - arithmetic mean
   * - ``min``
     - minimum on the selected flight points
   * - ``max``
     - maximum on the selected flight points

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

