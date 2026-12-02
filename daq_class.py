"""Data-run model and HDF5 persistence for DAQ acquisitions."""

from __future__ import annotations

import importlib.util
import inspect
import math
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from itertools import product
from pathlib import Path
import time
from typing import TYPE_CHECKING, Any, Callable, Iterable, Mapping

if TYPE_CHECKING:
	import h5py


def validate_limits(
	minimum: Any = None,
	maximum: Any = None,
	source: str = "scan parameter",
) -> tuple[float | None, float | None]:
	"""Validate optional inclusive bounds."""
	try:
		minimum = float(minimum) if minimum is not None else None
		maximum = float(maximum) if maximum is not None else None
	except (TypeError, ValueError, OverflowError) as error:
		raise ValueError(f"Limits for '{source}' must be numeric") from error
	if minimum is not None and not math.isfinite(minimum):
		raise ValueError(f"Minimum limit for '{source}' must be finite")
	if maximum is not None and not math.isfinite(maximum):
		raise ValueError(f"Maximum limit for '{source}' must be finite")
	if minimum is not None and maximum is not None and minimum > maximum:
		raise ValueError(
			f"Minimum limit for '{source}' cannot exceed its maximum limit"
		)
	return minimum, maximum


def validate_setpoint(
	value: Any,
	minimum: float | None = None,
	maximum: float | None = None,
	source: str = "scan parameter",
) -> None:
	"""Validate a numeric setpoint against optional inclusive limits."""
	minimum, maximum = validate_limits(minimum, maximum, source)
	if minimum is None and maximum is None:
		return
	try:
		numeric_value = float(value)
	except (TypeError, ValueError) as error:
		raise ValueError(f"Setpoint for '{source}' must be numeric") from error
	if not math.isfinite(numeric_value):
		raise ValueError(f"Setpoint for '{source}' must be finite")
	if minimum is not None and numeric_value < minimum:
		raise ValueError(
			f"Setpoint {numeric_value:g} for '{source}' is below minimum {minimum:g}"
		)
	if maximum is not None and numeric_value > maximum:
		raise ValueError(
			f"Setpoint {numeric_value:g} for '{source}' is above maximum {maximum:g}"
		)


class DAQ_Object:
	"""Hold run settings and comments independently of the GUI."""

	def __init__(
		self,
		settings: Iterable[Mapping[str, Any]] | None = None,
		comment: str = "",
	):
		self.settings = [dict(item) for item in settings] if settings is not None else []
		self.comment = comment

	def update_settings(self, settings: Iterable[Mapping[str, Any]]) -> None:
		self.settings = [dict(item) for item in settings]


@dataclass(frozen=True)
class SourceSpec:
	"""A normalized source configuration independent of its acquisition result."""

	source_folder: str
	function_name: str
	datatype: str
	variable: str | None
	collect: bool
	set_enabled: bool
	arguments: Mapping[str, Any] = field(default_factory=dict)
	metadata: Mapping[str, Any] = field(default_factory=dict)

	@classmethod
	def from_mapping(cls, item: Mapping[str, Any]) -> SourceSpec:
		known_keys = {
			"SourceFolder",
			"functionname",
			"datatype",
			"variable",
			"Collect",
			"Set",
			"arguments",
		}
		return cls(
			source_folder=str(item["SourceFolder"]),
			function_name=str(item["functionname"]),
			datatype=str(item["datatype"]),
			variable=item.get("variable"),
			collect=bool(item.get("Collect", False)),
			set_enabled=bool(item.get("Set", False)),
			arguments=dict(item.get("arguments", {})),
			metadata={key: value for key, value in item.items() if key not in known_keys},
		)

	def to_item(self) -> dict[str, Any]:
		item = dict(self.metadata)
		item.update({
			"SourceFolder": self.source_folder,
			"functionname": self.function_name,
			"datatype": self.datatype,
			"variable": self.variable,
			"Collect": self.collect,
			"Set": self.set_enabled,
			"arguments": dict(self.arguments),
		})
		return item


@dataclass(frozen=True)
class ScanAxis:
	"""One scan source and the ordered values to set on it."""

	source: SourceSpec
	values: tuple[Any, ...]

	@classmethod
	def from_mapping(cls, source: Mapping[str, Any]) -> ScanAxis:
		return cls(
			source=SourceSpec.from_mapping(source),
			values=tuple(source["pointarray"]),
		)


@dataclass(frozen=True)
class ScanPlan:
	"""Source configuration and acquisition settings for a complete scan."""

	scan_axes: tuple[ScanAxis, ...]
	measurements: tuple[SourceSpec, ...]
	snapshots: tuple[SourceSpec, ...]
	rate_hz: float
	number: int
	scan_delay: float = 0.0
	snapshot_start: bool = False
	snapshot_step: bool = False
	snapshot_end: bool = False

	def __post_init__(self) -> None:
		if self.rate_hz <= 0:
			raise ValueError("Collection rate must be greater than zero")
		if self.number < 0:
			raise ValueError("Collection number cannot be negative")
		if self.scan_delay < 0:
			raise ValueError("Scan delay cannot be negative")
		if any(not axis.values for axis in self.scan_axes):
			raise ValueError("Each scan axis must contain at least one value")
		for axis in self.scan_axes:
			minimum = axis.source.metadata.get("minimum_limit")
			maximum = axis.source.metadata.get("maximum_limit")
			for value in axis.values:
				validate_setpoint(
					value,
					minimum,
					maximum,
					axis.source.variable or axis.source.function_name,
				)

	@property
	def step_count(self) -> int:
		step_count = 1
		for axis in self.scan_axes:
			step_count *= len(axis.values)
		return step_count


@dataclass(frozen=True)
class AcquisitionResult:
	"""One completed scan step or snapshot produced by a scan plan."""

	kind: str
	items: list[dict[str, Any]]
	step_number: int | None = None
	snapshot_name: str | None = None


@dataclass(frozen=True)
class ScanOutcome:
	"""Completion or cancellation state for a scan execution."""

	completed: bool
	step_count: int
	abort_phase: str | None = None
	abort_step: int | None = None


class AcquisitionError(RuntimeError):
	"""Identify a source operation that failed during an acquisition."""

	def __init__(self, source: str, operation: str, error: Exception):
		self.source = source
		self.operation = operation
		self.original_error = error
		super().__init__(
			f"{operation.capitalize()} failed for source '{source}': "
			f"{type(error).__name__}: {error}"
		)


class _ScanAbortRequested(Exception):
	"""Stop a scan before issuing another setpoint."""


class DAQAcquisitionService:
	"""Prepare and execute a complete scan independently of the GUI."""

	@staticmethod
	def _call_source(
		item: Mapping[str, Any],
		operation: str,
		callback: Callable[[], Any],
	) -> Any:
		source = item.get("variable") or item.get("label") or item.get("datatype", "unknown")
		try:
			return callback()
		except Exception as error:
			raise AcquisitionError(str(source), operation, error) from error

	@staticmethod
	def _create_handler(
		item: Mapping[str, Any],
		rate_hz: float,
		number: int,
	) -> Any:
		path = Path(item["SourceFolder"]).resolve()
		spec = importlib.util.spec_from_file_location(path.stem, path)
		if spec is None or spec.loader is None:
			raise ImportError(f"Unable to load data-source module: {path}")
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
		handler = getattr(module, item["functionname"])
		parameters = dict(item.get("arguments", {}))
		signature = inspect.signature(handler)
		if "rateHZ" in signature.parameters:
			parameters["rateHZ"] = rate_hz
		if "number" in signature.parameters:
			parameters["number"] = number
		if "minimum" in signature.parameters and item.get("minimum_limit") is not None:
			parameters["minimum"] = item["minimum_limit"]
		if "maximum" in signature.parameters and item.get("maximum_limit") is not None:
			parameters["maximum"] = item["maximum_limit"]
		return handler(**parameters)

	@staticmethod
	def _set_data_folder(item: dict[str, Any], handler: Any) -> None:
		folder = getattr(handler, "savefolder", None)
		if folder is None:
			return
		if item["datatype"] == "EXT":
			item["folder"] = datetime.now().strftime(
				"//fed.cclrc.ac.uk/Org/NLab/ASTeC/Projects/VELA/Work/%Y/%m/%d/"
			) + folder
		else:
			item["folder"] = folder

	def collect_snapshot(
		self,
		sources: Iterable[SourceSpec],
		rate_hz: float,
	) -> list[dict[str, Any]]:
		results = [source.to_item() for source in sources]
		for item in results:
			if not item["Collect"]:
				item["value"] = None
				continue
			def collect_snapshot_value() -> tuple[Any, Any]:
				handler = self._create_handler(item, rate_hz, 1)
				collect_single = getattr(handler, "collectSingle", None)
				value = collect_single() if callable(collect_single) else handler.collect()
				return value, handler

			item["value"], handler = self._call_source(
				item, "snapshot collection", collect_snapshot_value
			)
			self._set_data_folder(item, handler)
		return results

	def set_scan_parameter(
		self,
		source: SourceSpec,
		value: Any,
		rate_hz: float,
		should_abort: Callable[[], bool] | None = None,
	) -> Any:
		if not source.set_enabled:
			return value
		item = source.to_item()
		validate_setpoint(
			value,
			item.get("minimum_limit"),
			item.get("maximum_limit"),
			source.variable or source.function_name,
		)

		should_abort = should_abort or (lambda: False)
		if should_abort():
			raise _ScanAbortRequested
		handler = self._call_source(
			item,
			"handler initialization",
			lambda: self._create_handler(item, rate_hz, 0),
		)
		if should_abort():
			raise _ScanAbortRequested

		result = self._call_source(
			item,
			"scan parameter set",
			lambda: handler.set(value),
		)
		return result if result is not None else value

	def collect_items(
		self,
		sources: Iterable[SourceSpec],
		rate_hz: float,
		number: int,
	) -> list[dict[str, Any]]:
		results = [source.to_item() for source in sources]
		prepare_calls = []
		collect_calls = []

		for item in results:
			handler = self._call_source(
				item,
				"handler initialization",
				lambda: self._create_handler(item, rate_hz, number),
			) if item["Collect"] else None
			item["function"] = handler
			if handler is None:
				item["value"] = None
				continue
			prepare = getattr(handler, "_prepare", None)
			prepare_calls.append(
				(
					item,
					lambda item=item, prepare=prepare: self._call_source(
						item,
						"measurement preparation",
						(lambda: prepare()) if callable(prepare) else (lambda: None),
					),
				)
			)
			collect_calls.append(
				(
					item,
					lambda item=item, handler=handler: self._call_source(
						item, "measurement collection", handler.collect
					),
				)
			)

		try:
			with ThreadPoolExecutor() as pool:
				futures = {
					pool.submit(function): item
					for item, function in prepare_calls
				}
				for future in as_completed(futures):
					future.result()

			if collect_calls:
				barrier = threading.Barrier(len(collect_calls))

				def collect_at_barrier(function: Any) -> Any:
					barrier.wait()
					return function()

				with ThreadPoolExecutor(max_workers=len(collect_calls)) as pool:
					futures = {
						pool.submit(collect_at_barrier, function): item
						for item, function in collect_calls
					}
					for future in as_completed(futures):
						item = futures[future]
						item["value"] = future.result()
						item["Time Sync"] = getattr(item["function"], "timeSync", "N/A")
						self._set_data_folder(item, item["function"])
		finally:
			for item in results:
				item.pop("function", None)

		return results

	def run(
		self,
		plan: ScanPlan,
		result_sink: Callable[[AcquisitionResult], None],
		should_abort: Callable[[], bool] | None = None,
		on_progress: Callable[[int, int], None] | None = None,
		should_continue: Callable[[int, int], bool] | None = None,
		before_set: Callable[[int, int], bool] | None = None,
		before_collect: Callable[[int, int], bool] | None = None,
	) -> ScanOutcome:
		"""Execute a plan and send each completed result to ``result_sink``."""
		should_abort = should_abort or (lambda: False)
		on_progress = on_progress or (lambda *_: None)
		should_continue = should_continue or (lambda *_: True)
		before_set = before_set or (lambda *_: True)
		before_collect = before_collect or (lambda *_: True)
		step_count = plan.step_count

		if should_abort():
			return ScanOutcome(False, step_count, "start")
		if plan.snapshot_start:
			result_sink(AcquisitionResult(
				kind="snapshot",
				snapshot_name="START",
				items=self.collect_snapshot(plan.snapshots, plan.rate_hz),
			))

		point_lists = (axis.values for axis in plan.scan_axes)
		steps = product(*point_lists) if plan.scan_axes else [()]
		for step_index, point_values in enumerate(steps):
			step_number = step_index + 1
			if should_abort():
				return ScanOutcome(False, step_count, "step", step_number)
			if not before_set(step_number, step_count):
				return ScanOutcome(False, step_count, "step", step_number)
			if step_index > 0 and not should_continue(step_number, step_count):
				return ScanOutcome(False, step_count, "step", step_number)

			on_progress(step_number, step_count)
			if should_abort():
				return ScanOutcome(False, step_count, "step", step_number)
			scan_parameter_items = []
			for axis, requested_value in zip(plan.scan_axes, point_values):
				if should_abort():
					return ScanOutcome(False, step_count, "step", step_number)
				item = axis.source.to_item()
				if item.get("variable") is None:
					item["variable"] = item["label"]
				try:
					item["value"] = self.set_scan_parameter(
						axis.source,
						requested_value,
						plan.rate_hz,
						should_abort=should_abort,
					)
				except _ScanAbortRequested:
					return ScanOutcome(False, step_count, "step", step_number)
				scan_parameter_items.append(item)
				if plan.scan_delay:
					time.sleep(plan.scan_delay)

			if not before_collect(step_number, step_count):
				return ScanOutcome(False, step_count, "step", step_number)

			measurement_items = self.collect_items(
				plan.measurements,
				plan.rate_hz,
				plan.number,
			)
			measurement_items.append({
				"variable": "Scan Parameters",
				"value": scan_parameter_items,
			})
			result_sink(AcquisitionResult(
				kind="step",
				step_number=step_index,
				items=measurement_items,
			))

			if plan.snapshot_step:
				result_sink(AcquisitionResult(
					kind="snapshot",
					snapshot_name=f"STEP_{step_index:03d}",
					items=self.collect_snapshot(plan.snapshots, plan.rate_hz),
				))

		if plan.snapshot_end:
			if should_abort():
				return ScanOutcome(False, step_count, "end")
			result_sink(AcquisitionResult(
				kind="snapshot",
				snapshot_name="END",
				items=self.collect_snapshot(plan.snapshots, plan.rate_hz),
			))

		return ScanOutcome(True, step_count)


class HDF5DataStore:
	"""Write DAQ run settings, step data, and snapshots to the DAQ HDF5 layout."""

	def __init__(self, filepath: str | Path):
		self.filepath = Path(filepath)

	@staticmethod
	def _write_items(group: h5py.Group, items: Iterable[Mapping[str, Any]]) -> None:
		import hdf_handling

		for item in items:
			if not isinstance(item, Mapping):
				raise TypeError(f"Expected each data item to be a mapping, got {type(item)}")
			hdf_handling._write_item(group, dict(item))

	def write_settings(self, run: DAQ_Object) -> None:
		import h5py

		with h5py.File(self.filepath, "a") as file:
			settings_group = file.require_group("Settings")
			self._write_items(settings_group, run.settings)
			if "Comment" in file:
				del file["Comment"]
			file.create_dataset(
				"Comment",
				data=run.comment,
				dtype=h5py.string_dtype(encoding="utf-8"),
			)

	def write_step(self, step_number: int, items: Iterable[Mapping[str, Any]]) -> None:
		import h5py

		with h5py.File(self.filepath, "a") as file:
			step_group = file.require_group("Dataset").require_group(
				f"step_{step_number:03d}"
			)
			self._write_items(step_group, items)
			file.flush()

	def write_snapshot(self, name: str, items: Iterable[Mapping[str, Any]]) -> None:
		import h5py

		with h5py.File(self.filepath, "a") as file:
			snapshot_group = file.require_group("Snapshots").require_group(name)
			self._write_items(snapshot_group, items)
			file.flush()

	def write_comment_after(self, comment: str) -> None:
		import h5py

		with h5py.File(self.filepath, "a") as file:
			if "Comment After" in file:
				del file["Comment After"]
			file.create_dataset(
				"Comment After",
				data=comment,
				dtype=h5py.string_dtype(encoding="utf-8"),
			)
