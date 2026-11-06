.. _polar:

################
Polar
################

The :class:`~fastoad.models.performances.mission.polar.Polar` class manages aerodynamic polar data,
providing an linear interpolation relation between lift coefficient (CL) and drag coefficient (CD),
or lift coefficient (CL) and angle of attack (alpha).

It is used in segments that rely on aerodynamic polar data (e.g. :class:`~fastoad.models.performances.mission.segments.time_step_base.AbstractTimeStepFlightSegment`)
and is referenced in the mission definition file through the ``polar`` parameter.


************
Polar class
************

.. autoclass:: fastoad.models.performances.mission.polar.Polar
   :members:
   :inherited-members:
   :undoc-members:
   :show-inheritance:

**Example:**

.. code-block:: python

    AR = 10
    oswald = 0.9
    a = 2*np.pi/(1+2/(AR)) # High aspect ratio straight wing 3d CL_alpha
    alpha = np.linspace(0,15,151) # Generate Angle of attack in degree
    cl = a * np.deg2rad(alpha)
    cd = 0.0100 + cl**2/(np.pi*oswald*AR)
    # Build Polar instance
    polar = Polar(cl,cd,alpha)
    # Get the drag associated to a particular CL
    CD = polar(0.25)