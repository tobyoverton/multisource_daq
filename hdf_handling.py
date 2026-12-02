'''
Handle scan data saving/reading
'''

from __future__ import annotations
from typing import Any, Dict, Iterable, List, Union
import numpy as np
import h5py, json


def _sanitize_name(name: str) -> str:
	"""Avoid illegal HDF5 path characters (at minimum, remove '/')."""
	return str(name).replace("/", "_")

def _to_dtype_and_ndarray(value: Any):
	"""
	Map a Python value to an HDF5 dtype + ndarray suitable for dataset writing.
	- Scalars become 0-D arrays (shape ()).
	- Strings use variable-length UTF-8.
	- Lists/tuples become arrays (attempting to infer numeric dtype; fallback to vlen strings).
	"""
	if isinstance(value, str):
		dt = h5py.string_dtype("utf-8")
		return dt, np.asarray(value, dtype=dt)	# 0-D scalar string
	if isinstance(value, bool):
		arr = np.asarray(value, dtype=np.bool_)
		return arr.dtype, arr
	if isinstance(value, int) and not isinstance(value, bool):
		arr = np.asarray(value, dtype=np.int64)
		return arr.dtype, arr
	if isinstance(value, float):
		arr = np.asarray(value, dtype=np.float64)
		return arr.dtype, arr
	if isinstance(value, np.ndarray):
		if value.dtype.kind in ("U", "S", "O"):
			dt = h5py.string_dtype("utf-8")
			return dt, value.astype(dt)
		return value.dtype, value
	if isinstance(value, (list, tuple)):
		arr = np.array(value)
		if arr.dtype == object:
			# Mixed types → store as UTF-8 strings
			arr = arr.astype(h5py.string_dtype("utf-8"))
		return arr.dtype, arr
	# Fallback: store stringified value
	dt = h5py.string_dtype("utf-8")
	return dt, np.asarray(str(value), dtype=dt)


def _set_attr(obj: h5py.Dataset | h5py.Group, key: str, val: Any):
	if val is None or isinstance(val, dict):
		obj.attrs.create(
			key,
			json.dumps(val),
			dtype=h5py.string_dtype("utf-8")
		)
	elif isinstance(val, str):
		obj.attrs.create(key, val, dtype=h5py.string_dtype("utf-8"))
	else:
		obj.attrs[key] = val

def _write_item(parent: h5py.Group, item: Dict[str, Any]):
	"""
	item: {"type": "...", "variable": "...", "value": ...}
	- If value is a dict -> subgroup named variable, recurse into its contents.
	- Else -> dataset named variable with data=value, other fields as attributes.
	"""
	
	var = item.get("variable")
	if var is None:
		var = item.get("label")
	if not var:
		raise ValueError("Each item must include a non-empty 'variable' key")
	var = _sanitize_name(var)

	val = item.get("value")
	typ = item.get("datatype", None)

	# Case 1: value is a list of child items (recurse)
	if isinstance(val, list):
		grp = parent.require_group(var)
		if typ is not None:
			_set_attr(grp, "datatype", typ)

		for child in val:
			if not isinstance(child, dict):
				raise TypeError(
					f"Expected child to be dict with keys ('variable','value',...), got {type(child)}"
				)
			_write_item(grp, child)
		return

	# Case 2: value is scalar/array/string → dataset
	dtype, arr = _to_dtype_and_ndarray(val)

	# If an object with the same name exists, ensure it's a compatible dataset
	if var in parent:
		obj = parent[var]
		# Replace if it's a group, or shape/dtype changed
		if isinstance(obj, h5py.Group) or obj.shape != arr.shape or obj.dtype != dtype:
			del parent[var]

	
	if var not in parent:
		if arr.dtype.kind == 'U':  # Unicode string dtype
			dt = h5py.string_dtype(encoding='utf-8')
			ds = parent.create_dataset(var, data=arr[0], dtype=dt)
		else:
			ds = parent.create_dataset(var, data=arr)

	else:
		ds = parent[var]
		ds[...] = arr

	# Attach attributes (other fields)
	for k, v in item.items():
		if k in ("variable", "value"):
			continue
		_set_attr(ds, k, v)





def _decode_str(x: Any) -> Any:
	"""Decode bytes -> str for scalars; leave arrays as-is (handled elsewhere)."""
	if isinstance(x, (bytes, np.bytes_)):
		return x.decode("utf-8")
	return x

def _read_dataset_value(ds: h5py.Dataset) -> Any:
	"""Return Python value from dataset, decoding UTF-8 strings where needed."""
	val = ds[()]  # scalar -> scalar; array -> np.ndarray
	# Scalar string comes as bytes sometimes
	if isinstance(val, (bytes, np.bytes_)):
		return val.decode("utf-8")
	# vlen-string arrays may be object arrays with bytes/str elements
	if isinstance(val, np.ndarray) and val.dtype.kind == "O":
		return np.array(
			[v.decode("utf-8") if isinstance(v, (bytes, np.bytes_)) else v for v in val],
			dtype=object
		)
	return val


def _attrs_dict(obj):
	out = {}
	for k, v in obj.attrs.items():
		if isinstance(v, (bytes, np.bytes_)):
			v = v.decode("utf-8")

		# Try JSON parsing
		if isinstance(v, str):
			try:
				out[k] = json.loads(v)
				continue
			except json.JSONDecodeError:
				pass

		out[k] = v
	return out


def _read_settings_group(grp: h5py.Group) -> List[Dict[str, Any]]:
	"""
	Read all children of an HDF5 group into a list of {'variable','value',...} items.
	If a child is a group -> value is a list of nested items.
	If a child is a dataset -> value is the dataset data (scalar/array).
	Attributes on the child are merged as extra keys (e.g., 'type', 'Unit').
	"""
	items: List[Dict[str, Any]] = []
	# Preserve a stable order (HDF5 is insertion-ordered; sort by name if you prefer)
	for name, obj in grp.items():
		entry: Dict[str, Any] = {"variable": name}
		# Merge attributes (type, Unit, etc.)
		entry.update(_attrs_dict(obj))

		if isinstance(obj, h5py.Group):
			# Nested structure: recurse
			entry["value"] = _read_settings_group(obj)
		elif isinstance(obj, h5py.Dataset):
			entry["value"] = _read_dataset_value(obj)
		else:
			# Shouldn't happen in normal files; store a marker
			entry["value"] = None
		items.append(entry)
	return items

def read_settings_from_file(filepath: str) -> List[Dict[str, Any]]:
	"""
	Open the HDF5 file and read /Settings into a list of items.
	Returns [] if /Settings doesn't exist.
	"""
	with h5py.File(filepath, "r") as f:
		if "Settings" not in f:
			return []
		return _read_settings_group(f["Settings"])
