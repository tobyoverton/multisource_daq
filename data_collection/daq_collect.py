'''
DAQ Data Collect
'''
from abc import ABC, abstractmethod
import math
from epics import caget, caput
import time
from datetime import datetime
import numpy as np
from daq_class import validate_limits, validate_setpoint
	
class dataBaseClass(ABC):
	_is_daq_data_base = True
	savefolder = None

	def __init__(
		self,
		minimum: float | None = None,
		maximum: float | None = None,
	):
		self.minimum, self.maximum = validate_limits(
			minimum, maximum, self.__class__.__name__
		)

	def set(self, value, *args, **kwargs):
		validate_setpoint(value, self.minimum, self.maximum, self.__class__.__name__)
		return self._set(value, *args, **kwargs)

	def _set(self, value, *args, **kwargs):
		raise NotImplementedError(
			f"{self.__class__.__name__} does not implement scan parameter setting"
		)

	#@abstractmethod
	def _prepare(self):
		"""Collect raw data from the source."""
		pass
	#@abstractmethod
	def _reset(self):
		"""Convert raw data into structured output."""
		pass
	@abstractmethod
	def collect(self):
		"""Convert raw data into structured output."""
		pass
	@abstractmethod
	def collectSingle(self):
		"""Convert raw data into structured output."""
		pass


#SIMPLIFIED FOR NOW
class handlePV(dataBaseClass):
	def __init__(
		self,
		namePV,
		rateHZ:float = 10,
		number:float = 1,
		checkPV = None,
		readbackPV: str | None = None,
		readbackTolerance: float = 0.01,
		minimum: float | None = None,
		maximum: float | None = None,
	):
		super().__init__(minimum=minimum, maximum=maximum)
		self.pv = namePV
		self.check = checkPV
		self.readback_pv = readbackPV.strip() if readbackPV else None
		try:
			self.readback_tolerance = float(readbackTolerance)
		except (TypeError, ValueError, OverflowError) as error:
			raise ValueError("Readback tolerance must be a finite non-negative number") from error
		if not math.isfinite(self.readback_tolerance) or self.readback_tolerance < 0:
			raise ValueError("Readback tolerance must be a finite non-negative number")
		if self.readback_pv == str(self.pv).strip():
			raise ValueError("Readback PV must differ from the set PV")
		self.rate = rateHZ
		self.number = number
		self.timeSync = True
		self.float = True
	def _prepare(self):
		testvalue = caget(self.pv)
		if isinstance(testvalue, float):
			self.float = True
			self.values = np.empty(self.number)
		else:
			self.float = False
			self.values = []
	
	def collect(self):
		dt = 1/self.rate
		for i in range(self.number):
			start = time.time()
			value = caget(self.pv)
			if self.float:
				self.values[i] = value
			else:
				self.values.append(value)
			elapsed = time.time() - start
			sleep_left = dt - elapsed
			if sleep_left > 0:
				time.sleep(sleep_left)
			else:
				self.timeSync = False
		return np.asarray(self.values)
	def collectSingle(self):
		return caget(self.pv)
	def _set(self, value, timeout = 1):
		referencedif = (
			caget(self.pv) - caget(self.check)
			if self.check is not None
			else None
		)
		output = caput(self.pv, value, wait=True, timeout=timeout)
		if not output:
			raise TimeoutError(f"Timed out setting PV '{self.pv}'")

		if self.readback_pv is not None:
			try:
				target = float(value)
			except (TypeError, ValueError, OverflowError) as error:
				raise ValueError("Setpoint must be numeric when using readback") from error
			deadline = time.monotonic() + timeout
			last_value = None
			while time.monotonic() < deadline:
				remaining = deadline - time.monotonic()
				read_timeout = min(0.2, max(remaining, 0.01))
				last_value = caget(
					self.readback_pv,
					timeout=read_timeout,
					connection_timeout=read_timeout,
				)
				if last_value is not None:
					try:
						readback_value = float(last_value)
					except (TypeError, ValueError, OverflowError) as error:
						raise RuntimeError(
							f"Readback PV '{self.readback_pv}' returned a non-numeric value"
						) from error
					if abs(readback_value - target) <= self.readback_tolerance:
						return value
				time.sleep(min(0.02, max(deadline - time.monotonic(), 0)))
			raise TimeoutError(
				f"Readback PV '{self.readback_pv}' did not reach {target:g} "
				f"within {timeout:g} s (last value: {last_value!r}, "
				f"tolerance: {self.readback_tolerance:g})"
			)

		if self.check is not None:
			difference = caget(self.pv) - caget(self.check)
			starttime = time.time()
			elapsed = 0
			while difference > referencedif and elapsed < timeout:
				print(f"elapsed - {elapsed}, {self.pv}: {value}")
				difference = caget(self.pv) - caget(self.check)
				elapsed = time.time() - starttime
				time.sleep(0.02)
			if elapsed > timeout:
				return None
			else:
				return value#caget(self.pv)
		else:
			return value#caget(self.pv)
		

class saveCamera(dataBaseClass):
	def __init__(self, camera, rateHZ=10, number=1):
		super().__init__()
		self.camera = camera
		self.rate = rateHZ
		self.number = number
		self.timeSync = True
		now = datetime.now()
		self.savefolder = (
			f"CamServer/"
			f"{now.year}/{now.month}/{now.day}/"
		)

	def collect(self):
		timestamp = datetime.now().strftime("%Y-%m-%d_%H%M")
		return f"{self.camera}_{timestamp}"

	def collectSingle(self):
		return self.collect()


class saveScope(dataBaseClass):
	def __init__(self, scope_name, scope_channels, rateHZ: float = 10, number: int = 1, savefolder: str = ""):
		super().__init__()
		self.scope_pv = scope_name
		self.scope_channels = scope_channels
		self.rate = rateHZ
		self.number = number
		self.timeSync = True
		self.savefolder = savefolder
		self.filename = None
	
	def collect(self):
		timestamp = datetime.now().strftime("%Y-%m-%d_%H%M")
		self.filename = f"{self.scope_pv}_{timestamp}"
		return self.filename
			
	def collectSingle(self):
		return self.collect()