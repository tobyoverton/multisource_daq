'''
Add or search data sources
'''

import PyQt5.QtWidgets as pyqt
from PyQt5.QtWidgets import QWidget, QDialog, QDialogButtonBox, QMessageBox, QGridLayout
from epics import PV
import importlib.util
from pathlib import Path
import inspect, ast
from daq_class import validate_limits
COLLECT_FUNCTION_FILE = "data_collection/daq_collect.py"

class PVSource(QWidget):
	def __init__(self):
		super().__init__()
		
		self.PVString = pyqt.QLineEdit()
		self.TestConnectButton = pyqt.QPushButton('Test PV Connection')
		self.TestConnectButton.setStyleSheet("background-color: orange;")
		self.TestConnectButton.clicked.connect(self.TestConnect)
		
		self.currentValue = pyqt.QLabel('')
		self.useReadback = pyqt.QCheckBox("Use separate readback PV")
		self.readbackPV = pyqt.QLineEdit()
		self.readbackPV.setPlaceholderText("Optional readback PV")
		self.readbackPV.setEnabled(False)
		self.readbackTolerance = pyqt.QDoubleSpinBox()
		self.readbackTolerance.setRange(0, 1e100)
		self.readbackTolerance.setDecimals(6)
		self.readbackTolerance.setValue(0.01)
		self.readbackTolerance.setEnabled(False)
		self.readbackPVLabel = pyqt.QLabel('Readback PV:')
		self.readbackToleranceLabel = pyqt.QLabel('Readback Tolerance [PV units]:')
		self.gettable = False
		self.settable = False
		self.testSucceeded = False
		self.readbackTestSucceeded = False
		self.PVString.textChanged.connect(self._invalidate_test)
		self.useReadback.toggled.connect(self._toggle_readback_controls)
		self.useReadback.toggled.connect(self._invalidate_readback_test)
		self.readbackPV.textChanged.connect(self._invalidate_readback_test)
		self.readbackTolerance.valueChanged.connect(self._invalidate_readback_test)
		
		layout = QGridLayout(self)
		layout.addWidget(pyqt.QLabel('PV String:'), 0, 0, 1, 1)
		layout.addWidget(self.PVString, 0, 1, 1, 1)
		layout.addWidget(self.TestConnectButton, 1, 0, 1, -1)
		layout.addWidget(pyqt.QLabel('Current Value:'), 2, 0, 1, 1)
		layout.addWidget(self.currentValue, 2, 1, 1, 1)
		layout.addWidget(self.useReadback, 3, 0, 1, -1)
		layout.addWidget(self.readbackPVLabel, 4, 0, 1, 1)
		layout.addWidget(self.readbackPV, 4, 1, 1, 1)
		layout.addWidget(self.readbackToleranceLabel, 5, 0, 1, 1)
		layout.addWidget(self.readbackTolerance, 5, 1, 1, 1)
		
		self.setLayout(layout)
		
	def _toggle_readback_controls(self, enabled):
		self.readbackPV.setEnabled(enabled)
		self.readbackTolerance.setEnabled(enabled)

	def _invalidate_test(self, *_):
		self.gettable = False
		self.settable = False
		self.testSucceeded = False
		self.readbackTestSucceeded = False
		self.currentValue.clear()

	def _invalidate_readback_test(self, *_):
		self.readbackTestSucceeded = False

	def TestConnect(self):
		self.gettable = False
		self.settable = False
		self.testSucceeded = False
		self.readbackTestSucceeded = False
		try:
			pv = PV(self.PVString.text(), connection_timeout=1.0)
			if not pv.wait_for_connection(timeout=1.0):
				self.currentValue.setText("PV CONNECTION FAIL")
				return
			value = pv.get(timeout=1.0)
			self.gettable = value is not None
			self.settable = bool(pv.write_access)
			self.testSucceeded = True
		except Exception as error:
			self.currentValue.setText(f"PV TEST FAIL: {error}")
			return

		readback_name = None
		readback_error = None
		if self.useReadback.isChecked():
			try:
				readback_name = self.readbackPV.text().strip()
				if not readback_name:
					raise ValueError("Enter a readback PV or disable readback.")
				if readback_name == self.PVString.text().strip():
					raise ValueError("The readback PV must differ from the set PV.")
				readback = PV(readback_name, connection_timeout=1.0)
				if not readback.wait_for_connection(timeout=1.0):
					raise ValueError("Readback PV connection failed.")
				if readback.get(timeout=1.0) is None:
					raise ValueError("Readback PV is not readable.")
				self.readbackTestSucceeded = True
			except Exception as error:
				readback_error = str(error)
				self.useReadback.setChecked(False)
				self.readbackPV.clear()
				readback_name = None

		self.currentValue.setText(
			f"Value: {value!s} | Read: {'Yes' if self.gettable else 'No'} | "
			f"Write: {'Yes' if self.settable else 'No'}"
			+ (f" | Readback: {readback_name}" if readback_name else "")
			+ (
				f" | Readback test failed; readback disabled (None): {readback_error}"
				if readback_error
				else ""
			)
		)

class CameraSource(QWidget):
	def __init__(self):
		super().__init__()
		self.CamSearch = pyqt.QLineEdit('')
		self.CamTestButton = pyqt.QPushButton('Check Camera Source')
		self.CamTestButton.setStyleSheet("background-color: orange;")
		self.currentStatus = pyqt.QLabel('')
		self.CamTestButton.clicked.connect(self.TestConnect)

		layout = QGridLayout(self)
		layout.addWidget(pyqt.QLabel('Camera Name:'), 0, 0)
		layout.addWidget(self.CamSearch, 0, 1)
		layout.addWidget(self.CamTestButton, 1, 0, 1, -1)
		layout.addWidget(pyqt.QLabel('Status:'), 2, 0)
		layout.addWidget(self.currentStatus, 2, 1)

	def TestConnect(self):
		self.currentStatus.setText(
			"Dummy function: collection succeeds, but no actual images are saved."
		)


class ScopeSource(QWidget):
	def __init__(self):
		super().__init__()
		
		self.typeSelect = pyqt.QComboBox()
		self.typeSelect.addItems(['SCOPE', 'FUNCTION'])
		
		self.sourceName = pyqt.QLineEdit('')
		
		self.channelNumber = pyqt.QLineEdit()
		self.channelNumber.setText('1, 2, 3, 4')
		
		self.testConnectButton = pyqt.QPushButton('Check Scope Source')
		self.testConnectButton.setStyleSheet("background-color: orange;")
		self.testConnectButton.clicked.connect(self.TestConnect)
		self.testStatus = pyqt.QLabel('')
		
		layout = QGridLayout()
		layout.addWidget(self.typeSelect, 0, 0, 1, -1)
		layout.addWidget(pyqt.QLabel('Name:'), 1, 0, 1, 1)
		layout.addWidget(self.sourceName, 1, 1, 1, 1)
		layout.addWidget(pyqt.QLabel('Channel:'), 2, 0, 1, 1)
		layout.addWidget(self.channelNumber, 2, 1, 1, 1)
		layout.addWidget(self.testConnectButton, 3, 0, 1, -1)
		layout.addWidget(pyqt.QLabel('Status:'), 4, 0, 1, 1)
		layout.addWidget(self.testStatus, 4, 1, 1, 1)
		
		self.setLayout(layout)
		
	def TestConnect(self):
		self.testStatus.setText(
			"Dummy function: collection succeeds, but no actual scope data are acquired."
		)

class ExternalSource(QWidget):
	def __init__(self, filename = None):
		super().__init__()
		
		self.functionSet = False
		self.functionCollect = False
		self.testSucceeded = False
		self.fileFail = False
		self.param_widgets = {}
		loadFile = pyqt.QPushButton('Load Source File')
		loadFile.clicked.connect(self.loadFile)
		self.filePath = pyqt.QLineEdit('')
		if filename is not None:
			self.filePath.setText(filename)
			
		self.sourceName = pyqt.QComboBox()
		if filename is not None:
			class_names = []
			try:
				with open(filename, "r") as f:
					tree = ast.parse(f.read())
				for node in ast.walk(tree):
					if isinstance(node, ast.ClassDef):
						class_names.append(node.name)

				self.sourceName.addItems(class_names)
			except Exception as e:
				self.fileFail = True
		
		self.testConnectButton = pyqt.QPushButton('Check Source Methods / Load Arguments')
		self.testConnectButton.setStyleSheet("background-color: orange;")
		self.testConnectButton.clicked.connect(self.TestConnect)
		self.testStatus = pyqt.QLabel('')
		
		self.layout = QGridLayout()
		if filename is None:
			self.layout.addWidget(pyqt.QLabel('Note: \'Name\' must the name of a class in \'File Path\'.'), 0, 0, 1, -1)
			self.layout.addWidget(pyqt.QLabel('Note: \'Name\' must have a function set(NUMBER) to scan and collect() to measure.'), 1, 0, 1, -1)
			self.layout.addWidget(loadFile, 2, 0, 1, 1)
			self.layout.addWidget(self.filePath, 2, 1, 1, 1)
		self.layout.addWidget(pyqt.QLabel('Name:'), 3, 0, 1, 1)
		self.layout.addWidget(self.sourceName, 3, 1, 1, 1)
		self.layout.addWidget(self.testConnectButton, 4, 0, 1, -1)
		self.layout.addWidget(pyqt.QLabel('Status:'), 5, 0, 1, 1)
		self.layout.addWidget(self.testStatus, 5, 1, 1, 1)
		
		self.setLayout(self.layout)
		self.filePath.textChanged.connect(self._invalidate_test)
		self.sourceName.currentTextChanged.connect(self._invalidate_test)

	def _invalidate_test(self, *_):
		self.functionSet = False
		self.functionCollect = False
		self.testSucceeded = False
		self.testStatus.clear()
		
	def loadFile(self):
		filename, ok = pyqt.QFileDialog.getOpenFileName(None,"Select a File", "", "Python Files (*.py)")
		if filename:
			self.filePath.setText(filename)
			class_names = []
			try:
				with open(filename, "r") as f:
					tree = ast.parse(f.read())
				for node in ast.walk(tree):
					if isinstance(node, ast.ClassDef):
						class_names.append(node.name)

				self.sourceName.addItems(class_names)
			except Exception as e:
				self.fileFail = True
	
	@property
	def externalArguments(self):
		arguments = {}
		for name,widget in self.param_widgets.items():
			if isinstance(widget, pyqt.QSpinBox) or isinstance(widget, pyqt.QDoubleSpinBox):
				arguments[name] = widget.value()
			else:
				arguments[name] = widget.text()
		return arguments
			
		
	def addConstructorInputs(self, cls):
		# Remove existing parameter widgets
		for i, w in enumerate(self.param_widgets.values()):
			textwidget = self.layout.itemAtPosition(6+i, 0).widget()
			textwidget.deleteLater()
			w.deleteLater()
		self.param_widgets.clear()
		sig = inspect.signature(cls.__init__)
		row = 6	 # start below "Status"
		for name, param in sig.parameters.items():
			if name in ("self", "rateHZ", "number", "minimum", "maximum"):
				continue
			label = pyqt.QLabel(name + ":")
			self.layout.addWidget(label, row, 0)
			annotation = param.annotation
			default = param.default
			if annotation is int:
				widget = pyqt.QSpinBox()
				widget.setRange(-10**9, 10**9)
				if default is not inspect._empty:
					widget.setValue(default)
			elif annotation is float:
				widget = pyqt.QDoubleSpinBox()
				widget.setRange(-1e12, 1e12)
				widget.setDecimals(6)
				if default is not inspect._empty:
					widget.setValue(default)
			else:
				widget = pyqt.QLineEdit()
				if default is not inspect._empty:
					widget.setText(str(default))

			self.layout.addWidget(widget, row, 1)
			self.param_widgets[name] = widget

			row += 1
	def TestConnect(self):
		self.functionSet = False
		self.functionCollect = False
		self.testSucceeded = False
		try:
			path = Path(self.filePath.text()).resolve()
			spec = importlib.util.spec_from_file_location(path.stem, path)
			if spec is None or spec.loader is None:
				raise ImportError(f"Unable to load source module: {path}")
			module = importlib.util.module_from_spec(spec)
			spec.loader.exec_module(module)
			#The source can be QLineEdit or QComboBox so need to get the text out in different ways
			if isinstance(self.sourceName, pyqt.QComboBox):
				cls = getattr(module, self.sourceName.currentText())
			else:
				cls = getattr(module, self.sourceName.text())
			#inputclass = cls()
			self.addConstructorInputs(cls)
			self.testStatus.setText('Class loaded.')
		except Exception as e:
			self.testStatus.setText(f"FAIL: {e}")
			return
			
		source_base = next(
			(
				base
				for base in cls.__mro__
				if base.__dict__.get("_is_daq_data_base", False)
			),
			None,
		)
		if source_base is not None:
			base_setter = getattr(source_base, "_set", None)
			self.functionSet = (
				callable(getattr(cls, "set", None))
				and callable(getattr(cls, "_set", None))
				and getattr(cls, "_set") is not base_setter
			)
			self.functionCollect = any(
				callable(getattr(cls, method, None))
				and getattr(cls, method) is not getattr(source_base, method, None)
				for method in ("collect", "collectSingle")
			)
		else:
			self.functionSet = callable(getattr(cls, "set", None))
			self.functionCollect = any(
				callable(getattr(cls, method, None))
				for method in ("collect", "collectSingle")
			)
		self.testSucceeded = True
		if self.functionSet:
			self.testStatus.setText(self.testStatus.text() + " Can Scan.")
		else:
			self.testStatus.setText(self.testStatus.text() + " Cannot Scan.")
		if self.functionCollect:
			self.testStatus.setText(self.testStatus.text() + " Can Collect/Measure.")
		else:
			self.testStatus.setText(self.testStatus.text() + " Cannot Collect/Measure.")
		has_prepare = callable(getattr(cls, "_prepare", None))
		if source_base is not None:
			has_prepare = has_prepare and (
				getattr(cls, "_prepare") is not getattr(source_base, "_prepare", None)
			)
		if not has_prepare:
			self.testStatus.setText(self.testStatus.text() + " No \'_prepare()\' function. Consider adding if collecting high-rep.")



class SourceSearcher(QDialog):
	
	def __init__(self, requested_role="collect"):
		super().__init__()
		self.setWindowTitle("Data Source Locator")
		self.setMinimumWidth(1400)
		if requested_role not in ("collect", "set"):
			raise ValueError(f"Unsupported source role: {requested_role}")
		self.requested_role = requested_role
		self.dictionary = {
			'datatype': None,
			'variable': ''
		}
		
		self.PVSearch = PVSource()
		self.Camera = CameraSource()
		self.Scope = ScopeSource()
		self.External = ExternalSource()
		
		layout = QGridLayout(self)
		
		self.tabs = pyqt.QTabWidget()
		self.tabs.addTab(self.PVSearch, "PV")
		self.tabs.addTab(self.Camera, "Camera")
		self.tabs.addTab(self.Scope, "Scope")
		self.tabs.addTab(self.External, "External Function")

		self.mode = pyqt.QLabel(f"Data Mode: {requested_role}")
		self.minimumEnabled = pyqt.QCheckBox("Minimum limit")
		self.minimumLimit = pyqt.QDoubleSpinBox()
		self.minimumLimit.setRange(-1e100, 1e100)
		self.minimumLimit.setDecimals(9)
		self.minimumLimit.setEnabled(False)
		self.minimumEnabled.toggled.connect(self.minimumLimit.setEnabled)
		self.maximumEnabled = pyqt.QCheckBox("Maximum limit")
		self.maximumLimit = pyqt.QDoubleSpinBox()
		self.maximumLimit.setRange(-1e100, 1e100)
		self.maximumLimit.setDecimals(9)
		self.maximumLimit.setEnabled(False)
		self.maximumEnabled.toggled.connect(self.maximumLimit.setEnabled)
		self.limitsDescription = pyqt.QLabel(
			"Limits are in the source's base units."
		)
		source_options = QGridLayout()
		source_options.addWidget(self.mode, 0, 0, 1, 2)
		source_options.addWidget(self.minimumEnabled, 2, 0)
		source_options.addWidget(self.minimumLimit, 2, 1)
		source_options.addWidget(self.maximumEnabled, 3, 0)
		source_options.addWidget(self.maximumLimit, 3, 1)
		source_options.addWidget(self.limitsDescription, 4, 0, 1, 3)

		buttons = QDialogButtonBox(
			QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
			parent=self
		)
		
		buttons.accepted.connect(self._on_accept)
		buttons.rejected.connect(self.reject)
		layout.addWidget(self.tabs, 0, 0)
		layout.addLayout(source_options, 1, 0)
		layout.addWidget(buttons, 2, 0)
		self.tabs.currentChanged.connect(self._refresh_source_options)
		self.PVSearch.TestConnectButton.clicked.connect(self._refresh_source_options)
		self.Camera.CamTestButton.clicked.connect(self._refresh_source_options)
		self.External.testConnectButton.clicked.connect(self._refresh_source_options)
		self._refresh_source_options()

	def _current_capabilities(self):
		tab_index = self.tabs.currentIndex()
		if tab_index == 0:
			return self.PVSearch.gettable, self.PVSearch.settable
		if tab_index == 1:
			return True, False
		if tab_index == 2:
			return True, False
		if tab_index == 3:
			return self.External.functionCollect, self.External.functionSet
		return False, False

	def _refresh_source_options(self, *_):
		can_collect, can_set = self._current_capabilities()
		self._update_limit_controls(
			settable=can_set and self.requested_role == "set"
		)
		show_readback = (
			self.requested_role == "set"
			and self.tabs.currentIndex() == 0
		)
		for widget in (
			self.PVSearch.useReadback,
			self.PVSearch.readbackPVLabel,
			self.PVSearch.readbackPV,
			self.PVSearch.readbackToleranceLabel,
			self.PVSearch.readbackTolerance,
		):
			widget.setVisible(show_readback)
		self.PVSearch.readbackPV.setEnabled(
			show_readback and self.PVSearch.useReadback.isChecked()
		)
		self.PVSearch.readbackTolerance.setEnabled(
			show_readback and self.PVSearch.useReadback.isChecked()
		)

	def _update_limit_controls(self, settable = False, *_):
		show_limits = settable and self.requested_role == "set"
		for widget in (
			self.minimumEnabled,
			self.minimumLimit,
			self.maximumEnabled,
			self.maximumLimit,
			self.limitsDescription,
		):
			widget.setVisible(show_limits)
		self.minimumEnabled.setEnabled(show_limits)
		self.maximumEnabled.setEnabled(show_limits)
		self.minimumLimit.setEnabled(
			show_limits and self.minimumEnabled.isChecked()
		)
		self.maximumLimit.setEnabled(
			show_limits and self.maximumEnabled.isChecked()
		)
	
	def _on_accept(self):
		self.dictionary['SourceFolder'] = COLLECT_FUNCTION_FILE
			
		if self.tabs.currentIndex() == 0:
			self.dictionary['datatype'] = 'PV'
			self.dictionary['variable'] = self.PVSearch.PVString.text()
			self.dictionary['functionname'] = 'handlePV'
			self.dictionary['arguments'] = {"namePV": self.PVSearch.PVString.text()}
		elif self.tabs.currentIndex() == 1:
			self.dictionary['datatype'] = 'CAM'
			self.dictionary['variable'] = self.Camera.CamSearch.text()
			self.dictionary['functionname'] = 'saveCamera'
			self.dictionary['arguments'] = {"camera": self.Camera.CamSearch.text()}
		elif self.tabs.currentIndex() == 2:
			self.dictionary['datatype'] = 'EXT'
			self.dictionary['subtype'] = self.Scope.typeSelect.currentText()
			self.dictionary['variable'] = self.Scope.sourceName.text()
			self.dictionary['functionname'] = 'saveScope'
			self.dictionary['arguments'] = {"scope_name": self.Scope.sourceName.text(), "scope_channels":self.Scope.channelNumber.text()}
		elif self.tabs.currentIndex() == 3:
			self.dictionary['datatype'] = 'EXT'
			self.dictionary['subtype'] = 'FUNCTION'
			self.dictionary['SourceFolder'] = self.External.filePath.text()
			self.dictionary['variable'] = self.External.sourceName.currentText()
			self.dictionary['functionname'] = self.External.sourceName.currentText()
			self.dictionary['arguments'] = self.External.externalArguments
		can_collect, can_set = self._current_capabilities()
		if self.requested_role == "collect" and not can_collect:
			QMessageBox.warning(
				self, "Source Not Tested",
				"Test the source and confirm it supports collection.",
			)
			return
		if self.requested_role == "set" and not can_set:
			QMessageBox.warning(
				self, "Source Not Tested",
				"Test the source and confirm it supports setting.",
			)
			return

		if self.requested_role == "set" and self.tabs.currentIndex() == 0:
			if self.PVSearch.useReadback.isChecked():
				if not self.PVSearch.readbackTestSucceeded:
					QMessageBox.warning(
						self, "Readback PV Not Tested",
						"Test the set PV and the configured readback PV before adding the source.",
					)
					return
				readback_name = self.PVSearch.readbackPV.text().strip()
				set_name = self.PVSearch.PVString.text().strip()
				if not readback_name:
					QMessageBox.warning(
						self, "Readback PV Required",
						"Enter a readback PV or disable the readback option.",
					)
					return
				if readback_name == set_name:
					QMessageBox.warning(
						self, "Invalid Readback PV",
						"The readback PV must differ from the set PV.",
					)
					return
				self.dictionary["arguments"]["readbackPV"] = readback_name
				self.dictionary["arguments"]["readbackTolerance"] = (
					self.PVSearch.readbackTolerance.value()
				)

		minimum = (
			self.minimumLimit.value()
			if self.requested_role == "set" and self.minimumEnabled.isChecked()
			else None
		)
		maximum = (
			self.maximumLimit.value()
			if self.requested_role == "set" and self.maximumEnabled.isChecked()
			else None
		)
		try:
			minimum, maximum = validate_limits(
				minimum,
				maximum,
				self.dictionary.get("variable", "scan parameter"),
			)
		except ValueError as error:
			QMessageBox.warning(self, "Invalid Source Limits", str(error))
			return

		self.dictionary["Collect"] = self.requested_role == "collect"
		self.dictionary["Set"] = self.requested_role == "set"
		self.dictionary["minimum_limit"] = minimum
		self.dictionary["maximum_limit"] = maximum
		self.accept()




def findDataSource(requested_role="collect"):
	
	dataSourceWindow = SourceSearcher(requested_role=requested_role)
	dataSourceWindow.show()
	dataSourceWindow.activateWindow()
	dataSourceWindow.exec()
	
	return dataSourceWindow.dictionary