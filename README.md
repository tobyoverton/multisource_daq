# Multi-Source DAQ

Multi-Source DAQ is a Python/PyQt application for collecting data from
multiple sources, optionally while setting one or more scan parameters. The
acquisition service and HDF5 writer can also be used from a Python script
without starting the GUI. Built-in data sources use EPICS PVs and dummy
camera and scope sources; other sources can be added through the
external-handler interface.


## Acquisition controls

The collection tab has three source lists:

### Data Channels

Data Channels are measurements collected at every scan point. Examples are
PV readings, dummy scope and camera filenames, and custom measurements. The
dummy sources generate timestamped filenames only; neither acquires or saves
device data. The camera's `folder` metadata shows the expected full-version
destination under `CamServer/YYYY/M/D`. A channel can return one value or an
array of values. The selected collection rate and size are passed to handlers
that accept `rateHZ` and `number` constructor arguments.

### Machine Snapshot List

A machine snapshot is a separate, point-in-time collection of selected
sources. The GUI can request snapshots at scan start, after every scan point,
and at scan end. Snapshots are useful for recording machine state alongside
the main measurements; they are stored separately from the per-step Data
Channels.

### Scan Parameters

Scan Parameters are settable sources whose requested values change during
the scan. The GUI generates an ordered set of values from each selected
source's start, end, and number-of-points settings. With multiple axes, the
acquisition service visits the Cartesian product of their values. Each
completed step records the values actually returned by the set handlers.

Optional minimum and maximum source limits are specified in base units and
are checked before the scan starts. PV scan sources can also use a separate
readback PV and tolerance to confirm that a setpoint has been reached.

## Output HDF5 file

The GUI writes the run incrementally to an HDF5 file, normally named
`MultiSourceDAQ_YYYYMMDD_HHMMSS.hdf`. Its main structure is:

```text
run.hdf
├── Comment
├── Comment After                 # added if an after-run comment is saved
├── Settings
│   ├── Collection Rate
│   ├── Collection Size
│   ├── Data Collection List      # configured Data Channels and metadata
│   ├── Snapshot at Start
│   ├── Snapshot at End
│   ├── Snapshot at Step End
│   ├── Scan Parameters           # configured scan sources and ranges
│   └── Snapshot Datalist         # configured snapshot sources
├── Dataset
│   ├── step_000
│   │   ├── Scan Parameters
│   │   │   └── <scan source>
│   │   ├── <measurement source>
│   │   └── ...
│   ├── step_001
│   └── ...
└── Snapshots
    ├── START
    ├── STEP_000
    └── END
```

`Dataset/step_NNN` contains the values collected at that step. Read a scan
setpoint from
`Dataset/step_NNN/Scan Parameters/<scan source name>` and a measurement from
`Dataset/step_NNN/<measurement name>`. Dataset attributes such as `datatype`,
`subtype`, `folder`, and `Time Sync` describe the source or its result.

The `Settings` group records the run configuration, not the acquired
measurements. `Snapshots` contains the optional point-in-time data. HDF5 item
names are based on each item's `variable` (or `label`) and `/` characters are
replaced with `_`.

Custom handlers may store large data in separate facility files. The DAQ
HDF5 measurement then contains a filename/reference and usually a `folder`
attribute rather than the data itself. The built-in dummy camera and scope
sources only return generated names, not files.

## Custom data types

The GUI's source selector supports external Python modules. A source
configuration identifies a handler class by its Python file
(`SourceFolder`), class name (`functionname`), type (`datatype`), display /
HDF5 name (`variable`), role flags (`Collect` and `Set`), and constructor
`arguments`.

In the GUI, open the source selector's **External Function** tab, load the
Python file, choose the handler class, and select **Check Source Methods /
Load Arguments**. The GUI inspects the constructor and presents its arguments
for configuration. It reports whether the class can collect and/or scan; add
it to Data Channels, Machine Snapshot List, or Scan Parameters as appropriate.
External function sources are stored as `datatype="EXT"` with
`subtype="FUNCTION"`; the class name is the source name unless a separate
label is provided.

For a custom handler, implement a class with the following interface:

```python
from data_collection.daq_collect import dataBaseClass


class ExampleHandler(dataBaseClass):
    def __init__(self, source_name, rateHZ=10, number=1):
        super().__init__()
        self.source_name = source_name
        self.rate = rateHZ
        self.number = number
        self.timeSync = True
        self.savefolder = None

    def _prepare(self):
        """Optional: prepare a device before collection begins."""

    def collect(self):
        """Return the measurement for one scan step."""
        return [self.read_once() for _ in range(self.number)]

    def collectSingle(self):
        """Return one value; used for snapshots when available."""
        return self.read_once()

    def read_once(self):
        # Replace with device-specific code.
        raise NotImplementedError

    def _set(self, value, *args, **kwargs):
        """Optional: implement this to allow the handler to be scanned."""
        # Replace with device-specific set code.
        raise NotImplementedError
```

`collect` and `collectSingle` are abstract methods on `dataBaseClass`, so
both must be implemented for the class to be instantiated. `_prepare` is
optional and is called before `collect` for a scan measurement. For snapshots,
the service calls `collectSingle` if it exists; otherwise it falls back to
`collect`.

To use a handler as a scan parameter, implement `_set`. Keep the inherited
`set` method: it checks optional limits and then calls `_set`. Call
`super().__init__(minimum, maximum)` in the constructor when using these
bounds. The service automatically passes `rateHZ`, `number`, `minimum`, or
`maximum` only when the handler constructor declares those parameter names.

For external data files, set `self.savefolder` to their containing folder.
The acquisition service adds this folder to the HDF5 item metadata. Set
`self.timeSync` to indicate whether collection met the requested timing.
Returned values should be supported by the HDF5 writer: numeric or string
scalars, NumPy arrays, lists/tuples of compatible values, or nested lists of
`{"variable": ..., "value": ...}` items.

## Standalone scan script

The following example uses the same acquisition service and HDF5 writer as
the GUI. It scans a PV and samples another PV at each scan point. Replace the
placeholder PV names with valid ones.

```python
from pathlib import Path

from daq_class import (
    AcquisitionResult,
    DAQAcquisitionService,
    DAQ_Object,
    HDF5DataStore,
    ScanAxis,
    ScanPlan,
    SourceSpec,
)
source_file = Path("data_collection/daq_collect.py").resolve()
scan = SourceSpec(
    source_folder=str(source_file),
    function_name="handlePV",
    datatype="PV",
    variable="EXAMPLE:SCAN:PV",
    collect=False,
    set_enabled=True,
    arguments={"namePV": "EXAMPLE:SCAN:PV"},
)
monitor = SourceSpec(
    source_folder=str(source_file),
    function_name="handlePV",
    datatype="PV",
    variable="EXAMPLE:MONITOR:PV",
    collect=True,
    set_enabled=False,
    arguments={"namePV": "EXAMPLE:MONITOR:PV"},
)

axis = ScanAxis(source=scan, values=(0.0, 1.0, 2.0))
plan = ScanPlan(
    scan_axes=(axis,),
    measurements=(monitor,),
    snapshots=(),
    rate_hz=1,
    number=1,
)

run_file = Path("example_run.hdf")
# Use a new filename for each run so old steps are not mixed with this scan.
store = HDF5DataStore(run_file)
store.write_settings(DAQ_Object(
    settings=[
        {"variable": "Collection Rate", "value": plan.rate_hz},
        {"variable": "Collection Size", "value": plan.number, "Unit": "Points"},
        {"variable": "Snapshot at Start", "value": False},
        {"variable": "Snapshot at End", "value": False},
        {"variable": "Snapshot at Step End", "value": False},
        {"variable": "Snapshot Datalist", "value": []},
        {"variable": "Data Collection List", "value": [monitor.to_item()]},
        {"variable": "Scan Parameters", "value": [scan.to_item()]},
    ],
    comment="Example standalone scan",
))


def save_result(result: AcquisitionResult) -> None:
    if result.kind == "step":
        store.write_step(result.step_number, result.items)
    elif result.kind == "snapshot":
        store.write_snapshot(result.snapshot_name, result.items)
    else:
        raise ValueError(f"Unknown result kind: {result.kind}")


outcome = DAQAcquisitionService().run(plan, result_sink=save_result)
if not outcome.completed:
    raise RuntimeError(f"Scan aborted: {outcome}")
print(f"Saved {outcome.step_count} steps to {run_file}")
```

## Read and plot data outside the GUI

This example reads the monitor PV and scan coordinate from each step with
`h5py`, then plots the monitor average against the scan value with Matplotlib.
For measurements collected as arrays, it reduces each step to a mean here;
replace that reduction with the analysis appropriate to your measurement.

```python
from pathlib import Path

import h5py
import matplotlib.pyplot as plt
import numpy as np


run_file = Path("example_run.hdf")
scan_name = "EXAMPLE:SCAN:PV"
measurement_name = "EXAMPLE:MONITOR:PV"

with h5py.File(run_file, "r") as h5_file:
    step_names = sorted(
        name for name in h5_file["Dataset"]
        if name.startswith("step_")
    )
    scan_values = []
    measurement_values = []
    for step_name in step_names:
        step = h5_file[f"Dataset/{step_name}"]
        scan_value = np.asarray(
            step[f"Scan Parameters/{scan_name}"][()],
            dtype=float,
        ).reshape(-1)
        measurement = np.asarray(
            step[measurement_name][()],
            dtype=float,
        ).reshape(-1)
        scan_values.append(float(scan_value[0]))
        measurement_values.append(float(np.mean(measurement)))

plt.plot(scan_values, measurement_values, marker="o")
plt.xlabel(scan_name)
plt.ylabel(f"{measurement_name} (mean per step)")
plt.title(f"{measurement_name} vs {scan_name}")
plt.grid(True)
plt.tight_layout()
plt.show()
```

For camera files, read the measurement dataset to obtain the filename and its
`folder` attribute. A camera measurement written by the adapter above stores
the base filename as a string:

```python
from pathlib import Path

import h5py
import matplotlib.pyplot as plt
import numpy as np


step_name = "step_000"
camera_name = "Example Camera"
with h5py.File("example_run.hdf", "r") as h5_file:
    camera_dataset = h5_file[f"Dataset/{step_name}/{camera_name}"]
    filename = camera_dataset.asstr()[()]
    folder = camera_dataset.attrs["folder"]

image_file = Path(folder) / f"{filename}_mask.hdf"
if not image_file.is_file():
    image_file = Path(folder) / f"{filename}_full.hdf"

with h5py.File(image_file, "r") as camera_h5:
    frames = [camera_h5[name][()] for name in camera_h5]
    image = np.sum(np.stack(frames), axis=0)

plt.imshow(image, origin="lower")
plt.colorbar(label="Summed intensity")
plt.title(f"{camera_name}, {step_name}")
plt.tight_layout()
plt.show()
```

## Scan Analysis viewer

The Scan Analysis tab reads the DAQ HDF5 layout described above. It supports
scalar traces and reductions, camera projections and profiles, scope waveform
waterfalls, background subtraction, and selecting one scan step or the full
scan. Waterfalls use actual scan coordinates, including irregular or
out-of-order values. Use **Flip Axes** to put the scan parameter on the
vertical axis.

The viewer supports multiple independent plot panels. Add or remove panels
using their controls, choose the number of columns to reflow the grid, and
select a target panel before adding the next scan plot. When multiple panels
are present, each is labeled **Plot Panel N**, matching the target selector.
Each panel keeps its own plot table, toolbar, axis orientation, and
saved-data controls.
