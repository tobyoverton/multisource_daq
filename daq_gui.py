'''
CLARA DAQ
'''
import config
from config import SCAN_WAIT_TIME, EPICS_IP_LIST
from PyQt5.QtWidgets import (
	QWidget,
	QMainWindow,
	QApplication,
	QFrame,
	QGroupBox,
	QMessageBox,
	QScrollArea,
)
from PyQt5.QtGui import QPalette, QColor, QKeySequence
import PyQt5.QtWidgets as pyqt
from PyQt5 import QtCore, QtWidgets
from PyQt5.QtCore import Qt

try:
	from qtwidgets import Toggle as _QtWidgetsToggle

	if not issubclass(_QtWidgetsToggle, pyqt.QCheckBox):
		raise ImportError("qtwidgets.Toggle uses a different Qt binding")
	SettingsToggle = _QtWidgetsToggle
except ImportError:
	SettingsToggle = pyqt.QCheckBox

import sys
import threading
sys.path.append("./data_collection")
import numpy as np
from datetime import datetime
from pathlib import Path
import math
import data_collection.daq_collect
from data_collection.findDataSource import findDataSource
import scan_analysis.scan_analysis_gui as scananalysis
import hdf_handling
from daq_class import (
	AcquisitionResult,
	DAQAcquisitionService,
	DAQ_Object,
	HDF5DataStore,
	ScanAxis,
	ScanPlan,
	SourceSpec,
)

class DataChange(pyqt.QPushButton):
	def __init__(self, dataset, fulllist, add = True, exclude = []):
		super().__init__()
		self.fulllist = fulllist
		self.dataset = dataset
		self.exclude = exclude
		self.dataset.setSelectionBehavior(pyqt.QTableWidget.SelectRows)
		self.dataset.setSelectionMode(pyqt.QTableWidget.SingleSelection)
		if add:
			self.setText('Add Data Source')
			self.setProperty("role", "add")
			self.clicked.connect(self.addDataset)
		else:
			self.setText('Remove Data Source')
			self.setProperty("role", "remove")
			self.clicked.connect(self.removeDataset)
		
	@property
	def numData(self):
		return self.dataset.rowCount()
	def addDataset(self):
		datasource = findDataSource(requested_role="collect")
		if datasource.get("datatype") is not None:
			if datasource.get("datatype") not in self.exclude:
				self.fulllist.append(datasource)
				rowindex = self.numData
				self.dataset.insertRow(rowindex)
				self.dataset.setCellWidget(rowindex, 0, pyqt.QLabel(datasource["datatype"]))
				self.dataset.setCellWidget(rowindex, 1, pyqt.QLabel(datasource["variable"]))
			else:
				message = QMessageBox.warning(self, "Error", "Data type in excluded list")
		
	def removeDataset(self):
		indexes = self.dataset.selectionModel().selectedRows()
		if indexes:
			row = indexes[0].row()
			del self.fulllist[row]
			self.dataset.removeRow(row)
		else:
			message = QMessageBox.warning(self, "Error", "No Parameter Selected")
		
	


class ScanSettings(QGroupBox):

	def __init__(self, menu):
		super().__init__()
		self.menu = menu
		self.setTitle('Data Acquisition Settings')
		self.setObjectName("scanSettings")
		
		self.loadScan = pyqt.QPushButton("Load Scan Settings")
		self.loadScan.setProperty("role", "load")

		self.lockSettings = SettingsToggle()
		self.lockSettings.setText("")
		self.lockSettings.setChecked(True)
		self.lockSettings.toggled.connect(self._set_settings_locked)
		self.lockSettingsLabel = pyqt.QLabel("Lock all settings")
		self.lockSettingsLabel.setBuddy(self.lockSettings)
		
		self.collectionRate = pyqt.QDoubleSpinBox()
		self.collectionRate.setDecimals(3)
		self.collectionRate.setRange(0.001, 10)
		self.collectionRate.setValue(10)
		
		self.collectionNumber = pyqt.QSpinBox()
		self.collectionNumber.setRange(1, 10000)
		self.collectionNumber.setValue(100)
		
		self.collectionNumberType = pyqt.QComboBox()
		self.collectionNumberType.addItems(['Shots', 'Time [ms]'])

		self.scanDelay = pyqt.QDoubleSpinBox()
		self.scanDelay.setRange(0.1, 60)
		self.scanDelay.setValue(SCAN_WAIT_TIME)

		self.defaultFolder = pyqt.QLineEdit("./")
		
		self.EPICS_IP_LIST = pyqt.QLineEdit(EPICS_IP_LIST or "")
		self.EPICS_IP_LIST.setPlaceholderText("Space-separated IP addresses or hostnames")
		self.allowEpicsAddressEdit = pyqt.QCheckBox("Allow editing EPICS address list")
		self.allowEpicsAddressEdit.setChecked(False)
		self.EPICS_IP_LIST.setEnabled(False)
		self.applyEpicsAddress = pyqt.QPushButton("Apply")
		self.applyEpicsAddress.setProperty("role", "utility")
		self.applyEpicsAddress.setEnabled(False)
		self.allowEpicsAddressEdit.toggled.connect(
			self._set_epics_address_editing_enabled
		)
		self.applyEpicsAddress.clicked.connect(
			lambda: self.menu.apply_epics_address_list(self.EPICS_IP_LIST.text())
		)
		self.epicsAddressStatus = pyqt.QLabel("")

		layout = pyqt.QGridLayout()
		
		layout.addWidget(self.lockSettingsLabel, 0, 0, 1, 1)
		layout.addWidget(self.lockSettings, 0, 1, 1, 1)
		layout.addWidget(pyqt.QLabel('Collection Rate [Hz]:'), 1, 0, 1, 1)
		layout.addWidget(self.collectionRate, 1, 1, 1, 1)
		layout.addWidget(pyqt.QLabel('Collection Size:'), 2, 0, 1, 1)
		layout.addWidget(self.collectionNumber, 2, 1, 1, 1)
		layout.addWidget(self.collectionNumberType, 2, 2, 1, 1)
		layout.addWidget(pyqt.QLabel('Scan Parameter Settle Time [s]:'), 3, 0, 1, 1)
		layout.addWidget(self.scanDelay, 3, 1, 1, 1)
		layout.addWidget(pyqt.QLabel('Default Folder:'), 4, 0, 1, 1)
		layout.addWidget(self.defaultFolder, 4, 1, 1, 3)
		layout.addWidget(self.allowEpicsAddressEdit, 5, 0, 1, -1)
		layout.addWidget(pyqt.QLabel('EPICS_CA_ADDR_LIST'), 6, 0, 1, 1)
		layout.addWidget(self.EPICS_IP_LIST, 6, 1, 1, 2)
		layout.addWidget(self.applyEpicsAddress, 6, 3, 1, 1)
		layout.addWidget(self.epicsAddressStatus, 7, 1, 1, -1)
		self.setLayout(layout)
		self._set_settings_locked(True)

	def _set_settings_locked(self, locked):
		for widget in self.findChildren(QWidget):
			if widget is self.lockSettings:
				continue
			widget.setEnabled(not locked)
		self.lockSettings.setEnabled(True)
		self.EPICS_IP_LIST.setEnabled(
			not locked and self.allowEpicsAddressEdit.isChecked()
		)
		self.applyEpicsAddress.setEnabled(
			not locked and self.allowEpicsAddressEdit.isChecked()
		)

	def _set_epics_address_editing_enabled(self, enabled):
		unlocked = not self.lockSettings.isChecked()
		self.EPICS_IP_LIST.setEnabled(enabled and unlocked)
		self.applyEpicsAddress.setEnabled(enabled and unlocked)
			 
	#Property to return either the time of collection
	@property
	def collectionTime(self):
		if self.collectionNumberType.currentIndex() == 1:
			return self.collectionNumber.value()
		else:
			return self.collectionNumber.value() * 1/self.collectionRate.value()
	@property
	def collectionDataPoints(self):
		if self.collectionNumberType.currentIndex() == 0:
			return self.collectionNumber.value()
		else:
			return round(self.collectionNumber.value() * self.collectionRate.value() * 1e-3) #Time is ms

class SnapshotDataset(QGroupBox):
	
	def __init__(self, mainmenu):
		super().__init__()
		
		self.menu = mainmenu
		self.setTitle('Machine Snapshot List')
		self.setObjectName("snapshotSources")
		
		self.dataset = []
		self.dataList = pyqt.QTableWidget(0, 2)
		self.dataList.setAlternatingRowColors(True)
		self.dataList.verticalHeader().setVisible(False)
		self.dataList.verticalHeader().setDefaultSectionSize(40)
		self.dataList.setWordWrap(False)
		self.dataList.setMinimumHeight(166)
		self.dataList.setHorizontalHeaderLabels(["Data Type", "Label"])
		self.dataList.horizontalHeader().setSectionResizeMode(0, pyqt.QHeaderView.ResizeToContents)
		self.dataList.horizontalHeader().setSectionResizeMode(1, pyqt.QHeaderView.Stretch)
		self.addDataset = DataChange(self.dataList, self.dataset)
		self.removeDataset = DataChange(self.dataList, self.dataset, add = False)
		
		self.snapshotStart = pyqt.QCheckBox()
		self.snapshotEnd = pyqt.QCheckBox()
		self.snapshotStep = pyqt.QCheckBox()
		self.snapshotStart.setChecked(True)
		self.snapshotEnd.setChecked(True)
		self.snapshotStep.setChecked(False)
		
		layout = pyqt.QGridLayout()
		layout.addWidget(self.dataList, 0, 0, 1, -1)
		layout.addWidget(self.addDataset, 1, 0, 1, 3)
		layout.addWidget(self.removeDataset, 1, 3, 1, 3)
		layout.addWidget(pyqt.QLabel('Snapshot at start:'), 2, 0, 1, 1)
		layout.addWidget(self.snapshotStart, 2, 1, 1, 1)
		layout.addWidget(pyqt.QLabel('Snapshot at end:'), 2, 2, 1, 1)
		layout.addWidget(self.snapshotEnd, 2, 3, 1, 1)
		layout.addWidget(pyqt.QLabel('Snapshot after each step:'), 2, 4, 1, 1)
		layout.addWidget(self.snapshotStep, 2, 5, 1, 1)
		
		self.setLayout(layout)
		
	def setFromList(self, dictionarylist):
		self.dataset.clear()
		self.dataset.extend(dictionarylist)

		self.dataList.setRowCount(0)
		for i, item in enumerate(dictionarylist):
			label = item.get('variable')
			self.dataList.insertRow(i)
			self.dataList.setCellWidget(i, 0, pyqt.QLabel(item["datatype"]))
			self.dataList.setCellWidget(i, 1, pyqt.QLabel(label if label is not None else item['label']))	


			
class ShotShotDataset(QGroupBox):
	
	def __init__(self, mainmenu):
		super().__init__()
		self.setTitle('Data Channels')
		self.setObjectName("measurementSources")
		self.menu = mainmenu
		self.dataset = []
		
		self.dataList = pyqt.QTableWidget(0, 2)
		self.dataList.setAlternatingRowColors(True)
		self.dataList.verticalHeader().setVisible(False)
		self.dataList.verticalHeader().setDefaultSectionSize(40)
		self.dataList.setWordWrap(False)
		self.dataList.setMinimumHeight(166)
		self.dataList.setHorizontalHeaderLabels(["Data Type", "Label"])
		self.dataList.horizontalHeader().setSectionResizeMode(0, pyqt.QHeaderView.ResizeToContents)
		self.dataList.horizontalHeader().setSectionResizeMode(1, pyqt.QHeaderView.Stretch)
		
		self.addDataset = DataChange(self.dataList, self.dataset)
		self.removeDataset = DataChange(self.dataList, self.dataset, add = False)
		
		layout = pyqt.QGridLayout()
		layout.addWidget(self.dataList, 0, 0, 1, -1)
		layout.addWidget(self.addDataset, 1, 0, 1, 2)
		layout.addWidget(self.removeDataset, 1, 2, 1, 2)
		
		self.setLayout(layout)
		
	def setFromList(self, dictionarylist):
		self.dataset.clear()
		self.dataset.extend(dictionarylist)
		self.dataList.setRowCount(0)
		for i, item in enumerate(dictionarylist):
			label = item.get('variable')
			self.dataList.insertRow(i)
			self.dataList.setCellWidget(i, 0, pyqt.QLabel(item["datatype"]))
			self.dataList.setCellWidget(i, 1, pyqt.QLabel(label if label is not None else item['label']))
	
class ScanParameters(QGroupBox):
	def __init__(self, menu):
		super().__init__()
		self.menu = menu
		self.setTitle("Scan Parameters")
		self.setObjectName("scanParameters")
		self.nParameters = 0
		self.prefixlist = ['Unit', 'Milli', 'Micro', 'Nano', 'Pico', 'Kilo', 'Mega']
		self.prefixFactor = np.array([0, -3, -6, -9, -12, 3, 6])
		self.dataset = []
		self.scanList = pyqt.QTableWidget(5, 6)
		self.scanList.setAlternatingRowColors(True)
		self.scanList.verticalHeader().setVisible(False)
		self.scanList.verticalHeader().setDefaultSectionSize(48)
		self.scanList.setWordWrap(False)
		visible_rows = 3
		table_height = (
			self.scanList.horizontalHeader().height()
			+ visible_rows * self.scanList.verticalHeader().defaultSectionSize()
			+ 2 * self.scanList.frameWidth()
		)
		self.scanList.setFixedHeight(table_height)
		self.scanList.setHorizontalHeaderLabels(["Include", "Variable", "Start Point", "End Point", "Prefix", "No. Points"])
		
		#Add checkbox (we can add but not scan variable) and spinboxes (range and number points)
		for row in range(self.scanList.rowCount()):
			self.createRow(row)


		
		header = self.scanList.horizontalHeader()
		# Column 0: size to contents
		header.setSectionResizeMode(1, pyqt.QHeaderView.Stretch)
		# Other columns: stretch
		for c in range(self.scanList.columnCount()):
			if c != 1:
				header.setSectionResizeMode(c, pyqt.QHeaderView.ResizeToContents)
		
		self.scanList.setSelectionBehavior(pyqt.QTableWidget.SelectRows)
		self.scanList.setSelectionMode(pyqt.QTableWidget.SingleSelection)

		self.addScanParameter = pyqt.QPushButton("Add Scan Parameter")
		self.addScanParameter.clicked.connect(self.addParameter)
		self.addScanParameter.setProperty("role", "add")
		
		self.removeScanParameter = pyqt.QPushButton("Remove Scan Parameter")
		self.removeScanParameter.clicked.connect(self.removeParameter)
		self.removeScanParameter.setProperty("role", "remove")
		
		self.pauseBeforeSet = pyqt.QCheckBox(
			"Pause Before Setting Scan Point"
		)
		self.pauseBeforeCollect = pyqt.QCheckBox(
			"Pause Between Setting Scan and Collecting Data"
		)
		
		layout = pyqt.QGridLayout()
		layout.addWidget(self.scanList, 0, 0, 1, -1)
		layout.addWidget(self.addScanParameter, 1, 0, 1, 2)
		layout.addWidget(self.removeScanParameter, 1, 2, 1, 2)
		layout.addWidget(
			pyqt.QLabel("Manual Scan Options:"),
			2, 0, 1, 1,
		)
		layout.addWidget(self.pauseBeforeSet, 2, 1, 1, 1)
		layout.addWidget(self.pauseBeforeCollect, 2, 2, 1, 1)
		
		self.setLayout(layout)
		self.setMinimumHeight(320)
		
	def createRow(self, rownumber):
		checkbox = pyqt.QCheckBox()
		checkbox.setChecked(False)
		startPoint = pyqt.QDoubleSpinBox()
		startPoint.setRange(float("-inf"), float("inf"))
		startPoint.setValue(0)
		startPoint.setDecimals(3)
		startPoint.setSingleStep(0.01)
		endPoint = pyqt.QDoubleSpinBox()
		endPoint.setRange(float("-inf"), float("inf"))
		endPoint.setValue(0)
		endPoint.setDecimals(3)
		endPoint.setSingleStep(0.01)
		prefix = pyqt.QComboBox()
		prefix.addItems(self.prefixlist)
		nPoints = pyqt.QSpinBox()
		nPoints.setRange(2, 10000)
		nPoints.setValue(5)
		container = QWidget()
		layout = pyqt.QHBoxLayout(container)
		layout.addWidget(checkbox)
		layout.setAlignment(Qt.AlignCenter)
		layout.setContentsMargins(0, 0, 0, 0)
		self.scanList.setCellWidget(rownumber, 0, container)
		self.scanList.setCellWidget(rownumber, 1, pyqt.QLabel(''))
		self.scanList.setCellWidget(rownumber, 2, startPoint)
		self.scanList.setCellWidget(rownumber, 3, endPoint)
		self.scanList.setCellWidget(rownumber, 4, prefix)
		self.scanList.setCellWidget(rownumber, 5, nPoints)
		prefix.currentIndexChanged.connect(
			lambda _index, row=rownumber: self.updateRowLimits(row)
		)

	def updateRowLimits(self, rownumber):
		if rownumber >= len(self.dataset):
			return
		source = self.dataset[rownumber]
		prefix_factor = self.prefixFactor[
			self.scanList.cellWidget(rownumber, 4).currentIndex()
		]
		scale = math.pow(10, prefix_factor)
		minimum = source.get("minimum_limit")
		maximum = source.get("maximum_limit")
		label = self.scanList.cellWidget(rownumber, 1)
		minimum_text = f"{minimum:g}" if minimum is not None else "-inf"
		maximum_text = f"{maximum:g}" if maximum is not None else "inf"
		label.setToolTip(
			f"Allowed setpoint limits: {minimum_text} to {maximum_text} "
			"in base units"
		)
		start_point = self.scanList.cellWidget(rownumber, 2)
		end_point = self.scanList.cellWidget(rownumber, 3)
		start_point.setRange(
			minimum / scale if minimum is not None else -1e100,
			maximum / scale if maximum is not None else 1e100,
		)
		end_point.setRange(
			minimum / scale if minimum is not None else -1e100,
			maximum / scale if maximum is not None else 1e100,
		)

	@property
	def scanDictionary(self):
		dictionary = []
		for i, source in enumerate(self.dataset):
			checkbox = self.scanList.cellWidget(i, 0).findChild(pyqt.QCheckBox)
			if checkbox.isChecked():
				subdict = {}
				for key, val in source.items():
					subdict[key] = val
				subdict['minimum'] = self.scanList.cellWidget(i, 2).value() * math.pow(10, self.prefixFactor[self.scanList.cellWidget(i,4).currentIndex()])
				subdict['maximum'] = self.scanList.cellWidget(i, 3).value()	 * math.pow(10,self.prefixFactor[self.scanList.cellWidget(i,4).currentIndex()])
				subdict['npoints'] = self.scanList.cellWidget(i, 5).value()
				subdict['pointarray'] = np.linspace(subdict['minimum'], subdict['maximum'], num = subdict['npoints'], endpoint = True)
				dictionary.append(subdict)
		return dictionary
	
	def addParameter(self):
		if self.nParameters < 5:
			datasource = findDataSource(requested_role="set")
			if datasource.get('datatype') is None:
				return
			if datasource.get('Set', False):
				self.dataset.append(datasource)
				self.scanList.setCellWidget(self.nParameters, 1, pyqt.QLabel(datasource['variable']))
				self.updateRowLimits(self.nParameters)
				self.nParameters += 1
			else:
				QMessageBox.information(
					self,
					"Not a Scan Parameter",
					"Select 'Use as a scan parameter' for a settable source.",
				)
		else:
			message = QMessageBox.warning(self, "Error", "Maximum scan parameters = 5")
	def removeParameter(self):
		indexes = self.scanList.selectionModel().selectedRows()
		if indexes:
			row = indexes[0].row()
			if row < self.nParameters:
				del self.dataset[row]
				self.scanList.removeRow(row)
				self.scanList.insertRow(4)
				self.createRow(4)
				self.nParameters -= 1
		else:
			message = QMessageBox.warning(self, "Error", "No Parameter Selected")
			
	def setFromList(self, dictionarylist):
		for item in self.dataset:
			del self.dataset[0]
			self.scanList.removeRow(0)
			self.scanList.insertRow(4)
			self.createRow(4)
			self.nParameters -= 1
		self.dataset.clear()
		self.dataset.extend(dictionarylist)
		for i, item in enumerate(dictionarylist):
			label = item.get('label')
			self.scanList.cellWidget(i, 1).setText(label if label is not None else item['variable'])
			value = max([abs(item['minimum']), abs(item['maximum'])])
			if value == 0:
				order_eng = 0
			else:
				order_eng = 3 * math.floor(math.log10(value) / 3)
			prefix_index = int(np.argmin(np.abs(self.prefixFactor - order_eng)))
			self.scanList.cellWidget(i, 4).setCurrentIndex(prefix_index)
			self.scanList.cellWidget(i, 2).setValue(item['minimum'] * math.pow(10, -1 * self.prefixFactor[self.scanList.cellWidget(i,4).currentIndex()]))
			self.scanList.cellWidget(i, 3).setValue(item['maximum'] * math.pow(10, -1 * self.prefixFactor[self.scanList.cellWidget(i,4).currentIndex()]))
			self.scanList.cellWidget(i, 5).setValue(item['npoints'])
			self.updateRowLimits(i)
			self.nParameters += 1

class DAQCollect(QGroupBox):
	
	def __init__(self, menu):
		super().__init__()
		self.menu = menu
		self.setTitle('Acquire Data')
		self.setObjectName("acquisitionControls")
		
		self.saveSettingsButton = pyqt.QPushButton('Save Settings Only')
		self.saveSettingsButton.setProperty("role", "save")
		self.previewScanButton = pyqt.QPushButton("Preview Scan Parameters")
		self.previewScanButton.setProperty("role", "utility")
		self.collectData = pyqt.QPushButton('Start Data Collection')
		self.collectData.setProperty("role", "start")
		self.stopCollecting = pyqt.QPushButton('Abort')
		self.stopCollecting.setProperty("role", "abort")
		self.stopCollecting.setEnabled(False)
		self.progressBar = pyqt.QProgressBar()
		self.progressBar.setValue(0)
		
		self.saveFolder = pyqt.QLineEdit(
			self.menu.scanSettings.defaultFolder.text().strip() or "./"
		)
		self.selectFolderButton = pyqt.QPushButton("Select Folder")
		self.selectFolderButton.setProperty("role", "utility")
		self.selectFolderButton.clicked.connect(self.selectFolder)
		self.workFolderButton = pyqt.QPushButton("Init Default Folder")
		self.workFolderButton.setProperty("role", "utility")
		self.workFolderButton.clicked.connect(self.initWorkFolder)
		
		self.ScanStatus = pyqt.QLabel("")
		self.ScanStatus.setProperty("role", "status")
		
		self.lastFile = pyqt.QLabel("")
		self.lastFile.setProperty("role", "file")
		
		self.UserComment = pyqt.QLineEdit("")
		self.UserCommentAfter = pyqt.QLineEdit("")
		self.UserCommentAfterButton = pyqt.QPushButton("Add Comment")
		self.UserCommentAfterButton.setProperty("role", "save")
		self.UserCommentAfterButton.setEnabled(False)
		self.UserCommentAfterButton.clicked.connect(self.addUserAfterComment)
		
		self.postToLogButton = pyqt.QPushButton("Create Post-Scan Summary")
		self.postToLogButton.setProperty("role", "summary")
		self.postToLogButton.clicked.connect(self.postToLog)
		self.postToLogButton.setEnabled(False)
		
		layout = pyqt.QGridLayout()
		layout.addWidget(pyqt.QLabel("Save Folder:"), 0, 0, 1, 1)
		layout.addWidget(self.saveFolder, 0, 1, 1, -1)
		layout.addWidget(self.selectFolderButton, 1, 0, 1, 3)
		layout.addWidget(self.workFolderButton, 1, 3, 1, 3)
		
		layout.addWidget(pyqt.QLabel("Add Comment to File:"), 2, 0, 1, 1)
		layout.addWidget(self.UserComment, 2, 1, 1, -1)
		
		layout.addWidget(self.saveSettingsButton, 3, 0, 1, -1)
		layout.addWidget(self.previewScanButton, 4, 0, 1, -1)
		layout.addWidget(self.collectData, 5, 0, 1, 3)
		layout.addWidget(self.stopCollecting, 5, 3, 1, 3)
		layout.addWidget(self.progressBar, 6, 0, 1, -1)
		layout.addWidget(pyqt.QLabel("Scan Status:"), 7, 0, 1, 1)
		layout.addWidget(self.ScanStatus, 7, 1, 1, -1)
		layout.addWidget(pyqt.QLabel("Last File Saved:"), 8, 0, 1, 1)
		layout.addWidget(self.lastFile, 8, 1, 1, -1)
		layout.addWidget(pyqt.QLabel("Add Comment to Last File:"), 9, 0, 1, 1)
		layout.addWidget(self.UserCommentAfter, 9, 2, 1, -1)
		layout.addWidget(self.UserCommentAfterButton, 9, 1, 1, 1)
		layout.addWidget(self.postToLogButton, 10, 0, 1, -1)
		self.setLayout(layout)
		self.setMinimumHeight(520)
	def selectFolder(self):	
		folder_path = pyqt.QFileDialog.getExistingDirectory(self, "Select Folder", self.saveFolder.text())
		if folder_path:
			self.saveFolder.setText(folder_path+"/")

	def initWorkFolder(self):
		default_folder = self.menu.scanSettings.defaultFolder.text().strip()
		if not default_folder:
			pyqt.QMessageBox.warning(
				self, "Default Folder Required",
				"Enter a default folder before initializing it.",
			)
			return
		try:
			Path(default_folder).mkdir(parents=True, exist_ok=True)
		except OSError as error:
			pyqt.QMessageBox.warning(
				self, "Error", f"Unable to initialize default folder:\n{error}"
			)
			return
		self.saveFolder.setText(default_folder)
		
	def addUserAfterComment(self):
		filepath = Path(self.saveFolder.text()) / self.lastFile.text()
		HDF5DataStore(filepath).write_comment_after(self.UserCommentAfter.text())
	
	def postToLog(self):
		#Write information about the scan to the eLog
		filepath = Path(self.saveFolder.text()) / self.lastFile.text()
		msg = QtWidgets.QMessageBox()
		msg.setWindowTitle("Scan Summary Message")
		msg.setTextFormat(QtCore.Qt.PlainText)
		msg.setText(f"Data Collection Complete: MultiSource_DAQ\nFile Name: {filepath}\nStatus: {self.ScanStatus.text()}\nAction: Saved\nPre-Scan Comments: {self.UserComment.text()}\nPost-Scan Comments: {self.UserCommentAfter.text()}")

		label = msg.findChild(QtWidgets.QLabel)
		label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)

		msg.exec_()

		
		

class CopyableTableView(pyqt.QTableView):
	def keyPressEvent(self, event):
		if event.matches(QKeySequence.Copy):
			indexes = self.selectionModel().selectedIndexes()
			if indexes:
				indexes.sort(key=lambda index: (index.row(), index.column()))
				top = min(index.row() for index in indexes)
				bottom = max(index.row() for index in indexes)
				left = min(index.column() for index in indexes)
				right = max(index.column() for index in indexes)
				selected = {(index.row(), index.column()) for index in indexes}
				rows = []
				for row in range(top, bottom + 1):
					rows.append("\t".join(
						str(self.model().data(
							self.model().index(row, column),
							Qt.DisplayRole,
						)) if (row, column) in selected else ""
						for column in range(left, right + 1)
					))
				QApplication.clipboard().setText("\n".join(rows))
			return
		super().keyPressEvent(event)


class ScanParameterTableModel(QtCore.QAbstractTableModel):
	def __init__(self, plan: ScanPlan, parent=None):
		super().__init__(parent)
		self.set_plan(plan)

	def set_plan(self, plan: ScanPlan):
		self.beginResetModel()
		self.plan = plan
		self.axes = plan.scan_axes
		self.step_count = plan.step_count
		self.strides = []
		stride = 1
		for axis in reversed(self.axes):
			self.strides.insert(0, stride)
			stride *= len(axis.values)
		self.endResetModel()

	def rowCount(self, parent=QtCore.QModelIndex()):
		return 0 if parent.isValid() else len(self.axes)

	def columnCount(self, parent=QtCore.QModelIndex()):
		return 0 if parent.isValid() else self.step_count

	def data(self, index, role=Qt.DisplayRole):
		if not index.isValid() or role not in (Qt.DisplayRole, Qt.ToolTipRole):
			return None
		axis = self.axes[index.row()]
		if role == Qt.ToolTipRole:
			return "Setpoint in base units"
		value_index = (
			index.column() // self.strides[index.row()]
		) % len(axis.values)
		return str(axis.values[value_index])

	def headerData(self, section, orientation, role=Qt.DisplayRole):
		if role != Qt.DisplayRole:
			return None
		if orientation == Qt.Horizontal:
			return f"Step {section + 1}"
		return self.axes[section].source.variable or self.axes[section].source.function_name

	def flags(self, index):
		if not index.isValid():
			return Qt.NoItemFlags
		return Qt.ItemIsEnabled | Qt.ItemIsSelectable


class ScanParameterPreviewDialog(QtWidgets.QDialog):
	def __init__(self, plan: ScanPlan, parent=None):
		super().__init__(parent)
		self.setWindowTitle("Scan Parameter Preview")
		self.resize(1000, 500)
		self.setAttribute(Qt.WA_DeleteOnClose)
		layout = pyqt.QVBoxLayout(self)
		self.table = CopyableTableView()
		self.table.setModel(ScanParameterTableModel(plan, self.table))
		self.table.setSelectionBehavior(pyqt.QAbstractItemView.SelectItems)
		self.table.setSelectionMode(pyqt.QAbstractItemView.ExtendedSelection)
		self.table.setEditTriggers(pyqt.QAbstractItemView.NoEditTriggers)
		self.table.setHorizontalScrollMode(pyqt.QAbstractItemView.ScrollPerPixel)
		self.table.setVerticalScrollMode(pyqt.QAbstractItemView.ScrollPerPixel)
		self.table.horizontalHeader().setSectionResizeMode(
			pyqt.QHeaderView.Fixed
		)
		self.table.horizontalHeader().setDefaultSectionSize(100)
		self.table.verticalHeader().setSectionResizeMode(
			pyqt.QHeaderView.ResizeToContents
		)
		layout.addWidget(self.table)
		layout.addWidget(pyqt.QLabel("Select cells and press Ctrl+C to copy."))

	def set_plan(self, plan: ScanPlan):
		self.table.model().set_plan(plan)


class ScanWorker(QtCore.QObject):
	progress = QtCore.pyqtSignal(int, int)
	result_saved = QtCore.pyqtSignal(object)
	result_requested = QtCore.pyqtSignal(object, object)
	continue_requested = QtCore.pyqtSignal(str, int, int, object)
	completed = QtCore.pyqtSignal(object)
	failed = QtCore.pyqtSignal(object)
	finished = QtCore.pyqtSignal()

	def __init__(
		self,
		acquisition: DAQAcquisitionService,
		plan: ScanPlan,
		abort_event: threading.Event,
		pause_before_set: bool,
		pause_before_collect: bool,
	):
		super().__init__()
		self.acquisition = acquisition
		self.plan = plan
		self.abort_event = abort_event
		self.pause_before_set = pause_before_set
		self.pause_before_collect = pause_before_collect

	@QtCore.pyqtSlot()
	def run(self):
		try:
			outcome = self.acquisition.run(
				self.plan,
				result_sink=self._deliver_result,
				should_abort=self._should_abort,
				on_progress=self.progress.emit,
				before_set=lambda step, total: self._should_continue(
					"set", step, total
				),
				before_collect=lambda step, total: self._should_continue(
					"collect", step, total
				),
			)
			final_snapshot_collected = False
			if not outcome.completed and self.plan.snapshot_end:
				if self._request_decision(
					"final_snapshot",
					outcome.abort_step or 0,
					outcome.step_count,
				):
					self._deliver_result(AcquisitionResult(
						kind="snapshot",
						snapshot_name="END",
						items=self.acquisition.collect_snapshot(
							self.plan.snapshots,
							self.plan.rate_hz,
						),
					))
					final_snapshot_collected = True
			self.completed.emit((
				outcome,
				final_snapshot_collected,
			))
		except Exception as error:
			self.failed.emit(error)
		finally:
			self.finished.emit()

	def _deliver_result(self, result):
		response = {"event": threading.Event(), "error": None}
		self.result_requested.emit(result, response)
		response["event"].wait()
		if response["error"] is not None:
			raise response["error"]
		self.result_saved.emit(result)

	def _should_abort(self):
		return self.abort_event.is_set()

	def _should_continue(self, stage, step_number, total_steps):
		if stage == "set" and not self.pause_before_set:
			return True
		if stage == "collect" and not self.pause_before_collect:
			return True
		return self._request_decision(stage, step_number, total_steps)

	def _request_decision(self, stage, step_number, total_steps):
		if self.abort_event.is_set():
			if stage != "final_snapshot":
				return False
		response = {"event": threading.Event(), "continue": False}
		self.continue_requested.emit(stage, step_number, total_steps, response)
		while not response["event"].wait(0.1):
			if self.abort_event.is_set() and stage != "final_snapshot":
				return False
		return response["continue"]


class DAQLayout(QWidget):
	'''
	Putting together the individual widgets into the app window
	'''

	def __init__(self):
		super().__init__()
		
		self.snapshotData = None
		self.shotData = None
		self.filename = None
		self.data_object = None
		self.data_store = None
		self.acquisition = DAQAcquisitionService()
		self._scan_thread = None
		self._scan_worker = None
		self._scan_abort_event = None
		self._scan_continue_dialog = None
		self._scan_outcome_handled = True
		self._scan_preview_dialog = None
		self.scanSettings = ScanSettings(self)
		self.snapshotDataList = SnapshotDataset(self)
		self.liveDataList = ShotShotDataset(self)
		self.scanList = ScanParameters(self)
		self.collectData = DAQCollect(self)
		self.collectData.stopCollecting.clicked.connect(self.abort_pressed)
		
		self.collectData.collectData.clicked.connect(self.collect)
		self.collectData.previewScanButton.clicked.connect(
			self.show_scan_parameter_preview
		)
		self.collectData.saveSettingsButton.clicked.connect(lambda:self.saveFile(newFile = True))
		self.scanSettings.loadScan.clicked.connect(self.readFile)
		
		scan_page = QWidget()
		scan_layout = pyqt.QGridLayout(scan_page)
		scan_layout.addWidget(self.scanSettings.loadScan, 0, 0, 1, -1)
		scan_layout.addWidget(self.snapshotDataList, 1, 0, 1, 1)
		scan_layout.addWidget(self.liveDataList, 1, 1, 1, 1)
		scan_layout.addWidget(self.scanList, 2, 0, 1, -1)
		scan_layout.addWidget(self.collectData, 3, 0, 1, -1)

		settings_page = QWidget()
		settings_layout = pyqt.QVBoxLayout(settings_page)
		settings_layout.addWidget(self.scanSettings, alignment=Qt.AlignTop)
		settings_layout.addStretch()

		scan_tabs = pyqt.QTabWidget()
		scan_tabs.addTab(self._scrollable_page(scan_page), "Scan")
		scan_tabs.addTab(self._scrollable_page(settings_page), "Settings")
		layout = pyqt.QVBoxLayout(self)
		layout.addWidget(scan_tabs)

	@staticmethod
	def _scrollable_page(widget):
		scroll_area = QScrollArea()
		scroll_area.setWidgetResizable(True)
		scroll_area.setFrameShape(QFrame.NoFrame)
		scroll_area.setWidget(widget)
		return scroll_area
		
	def abort_pressed(self):
		if self._scan_abort_event is not None:
			self._scan_abort_event.set()
		if self._scan_continue_dialog is not None:
			self._scan_continue_dialog.close()

	def show_scan_parameter_preview(self):
		try:
			plan = self._build_scan_plan()
		except ValueError as error:
			QMessageBox.warning(self, "Invalid Scan Settings", str(error))
			return

		if not plan.scan_axes:
			QMessageBox.information(
				self,
				"Scan Parameter Preview",
				"Empty scan parameter list",
			)
			return

		if self._scan_preview_dialog is None:
			self._scan_preview_dialog = ScanParameterPreviewDialog(plan, self)
			self._scan_preview_dialog.destroyed.connect(
				lambda: setattr(self, "_scan_preview_dialog", None)
			)
		else:
			self._scan_preview_dialog.set_plan(plan)
		self._scan_preview_dialog.show()
		self._scan_preview_dialog.raise_()
		self._scan_preview_dialog.activateWindow()

	def apply_epics_address_list(self, address_list):
		if self._scan_thread is not None:
			QMessageBox.warning(
				self,
				"Scan in Progress",
				"Wait for the scan to finish before changing the EPICS address list.",
			)
			return
		try:
			config.apply_epics_address_list(address_list)
		except ValueError as error:
			QMessageBox.warning(self, "Invalid EPICS Address List", str(error))
		except Exception as error:
			QMessageBox.critical(
				self,
				"EPICS Configuration Failed",
				f"Unable to apply the EPICS address list: {error}",
			)
		else:
			self.scanSettings.EPICS_IP_LIST.setText(config.EPICS_IP_LIST)
			self.scanSettings.epicsAddressStatus.setText(
				"Applied. Existing Channel Access connections were reset."
			)

	def _update_scan_progress(self, step_number, total_steps):
		self.collectData.progressBar.setValue(step_number)
		self.collectData.ScanStatus.setText(
			f"Collecting step {step_number} of {total_steps}"
		)

	def _handle_scan_saved(self, _result):
		self.collectData.postToLogButton.setEnabled(True)

	def _request_scan_continue(self, stage, step_number, total_steps, response):
		if (
			stage != "final_snapshot"
			and self._scan_abort_event is not None
			and self._scan_abort_event.is_set()
		):
			response["event"].set()
			return

		dialog = QMessageBox(self)
		dialog.setIcon(QMessageBox.Question)
		if stage == "set":
			dialog.setWindowTitle("Manual Scan: Set Scan Point")
			dialog.setText(
				f"Continue and set scan point {step_number} of {total_steps}?"
			)
		elif stage == "collect":
			dialog.setWindowTitle("Manual Scan: Collect Data")
			dialog.setText(
				f"Begin data collection at scan point {step_number} of {total_steps}?"
			)
		else:
			dialog.setWindowTitle("Scan Aborted")
			dialog.setText(
				"Scan aborted. Do you still want to collect the final snapshot?"
			)
		dialog.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
		dialog.setWindowModality(Qt.NonModal)
		self._scan_continue_dialog = dialog

		def finish_continue_dialog(answer):
			response["continue"] = answer == QMessageBox.Yes
			response["event"].set()
			if self._scan_continue_dialog is dialog:
				self._scan_continue_dialog = None

		dialog.finished.connect(finish_continue_dialog)
		dialog.open()
	   
	def _build_scan_plan(self):
		scan_axes = tuple(
			ScanAxis.from_mapping(item)
			for item in self.scanList.scanDictionary
		)
		return ScanPlan(
			scan_axes=scan_axes,
			measurements=tuple(
				SourceSpec.from_mapping(item) for item in self.liveDataList.dataset
			),
			snapshots=tuple(
				SourceSpec.from_mapping(item) for item in self.snapshotDataList.dataset
			),
			rate_hz=self.scanSettings.collectionRate.value(),
			number=self.scanSettings.collectionDataPoints,
			scan_delay=self.scanSettings.scanDelay.value(),
			snapshot_start=self.snapshotDataList.snapshotStart.isChecked(),
			snapshot_step=self.snapshotDataList.snapshotStep.isChecked(),
			snapshot_end=self.snapshotDataList.snapshotEnd.isChecked(),
		)

	def _save_acquisition_result(self, result, response) -> None:
		try:
			if result.kind == "step":
				self.saveFile(step=result.step_number, savedata=result.items)
			elif result.kind == "snapshot":
				self.saveFile(snapshot=result.snapshot_name, savedata=result.items)
			else:
				raise ValueError(
					f"Unknown acquisition result kind: {result.kind}"
				)
		except Exception as error:
			response["error"] = error
		finally:
			response["event"].set()
	
	
	def collect(self):
		"""Start a run and connect its results to the GUI's HDF5 store."""
		if self._scan_thread is not None:
			return
		try:
			plan = self._build_scan_plan()
		except ValueError as error:
			self.collectData.ScanStatus.setText(f"Invalid scan settings: {error}")
			QMessageBox.warning(self, "Invalid Scan Settings", str(error))
			return
		if not self._confirm_scan(plan):
			return

		self._scan_abort_event = threading.Event()
		self._scan_outcome_handled = False
		self.collectData.stopCollecting.setEnabled(True)
		self.collectData.collectData.setEnabled(False)
		self.collectData.saveSettingsButton.setEnabled(False)
		self.collectData.selectFolderButton.setEnabled(False)
		self.collectData.workFolderButton.setEnabled(False)
		self.collectData.saveFolder.setEnabled(False)
		now = datetime.now()
		self.filename = now.strftime("MultiSourceDAQ_%Y%m%d_%H%M%S.hdf")
		try:
			self.saveFile(newFile=True)
		except Exception as error:
			self._scan_outcome_handled = True
			self._set_scan_controls_enabled(True)
			self._scan_abort_event = None
			self.collectData.ScanStatus.setText(f"Unable to start scan: {error}")
			QMessageBox.critical(self, "Data Collection Failed", str(error))
			return
		self.collectData.progressBar.setRange(0, plan.step_count + 1)
		self.collectData.progressBar.setValue(0)
		self.collectData.ScanStatus.setText("Starting scan...")
		self._scan_thread = QtCore.QThread(self)
		self._scan_worker = ScanWorker(
			self.acquisition,
			plan,
			self._scan_abort_event,
			self.scanList.pauseBeforeSet.isChecked(),
			self.scanList.pauseBeforeCollect.isChecked(),
		)
		self._scan_worker.moveToThread(self._scan_thread)
		self._scan_thread.started.connect(self._scan_worker.run)
		self._scan_worker.progress.connect(self._update_scan_progress)
		self._scan_worker.result_requested.connect(
			self._save_acquisition_result
		)
		self._scan_worker.result_saved.connect(self._handle_scan_saved)
		self._scan_worker.continue_requested.connect(self._request_scan_continue)
		self._scan_worker.completed.connect(self._scan_completed)
		self._scan_worker.failed.connect(self._scan_failed)
		self._scan_worker.finished.connect(self._scan_thread.quit)
		self._scan_worker.finished.connect(self._scan_worker.deleteLater)
		self._scan_thread.finished.connect(self._scan_thread_finished)
		self._scan_thread.start()

	def _scan_failed(self, error):
		self._scan_outcome_handled = True
		self._set_scan_controls_enabled(True)
		self.collectData.ScanStatus.setText(f"Scan failed: {error}")
		filepath = Path(self.collectData.saveFolder.text()) / self.filename
		QMessageBox.critical(
			self,
			"Data Collection Failed",
			f"{error}\n\nRun settings and any data acquired before the failure "
			f"are retained in:\n{filepath}",
		)

	def _set_scan_controls_enabled(self, enabled):
		self.collectData.stopCollecting.setEnabled(not enabled)
		self.collectData.collectData.setEnabled(enabled and self._scan_thread is None)
		self.collectData.saveSettingsButton.setEnabled(enabled)
		self.collectData.selectFolderButton.setEnabled(enabled)
		self.collectData.workFolderButton.setEnabled(enabled)
		self.collectData.saveFolder.setEnabled(enabled)

	def _scan_completed(self, payload):
		outcome, final_snapshot_collected = payload
		self._scan_outcome_handled = True
		if not outcome.completed:
			self._set_scan_controls_enabled(True)
			if outcome.abort_phase == "start":
				status = "Scan Aborted before acquisition began."
			elif outcome.abort_phase == "end":
				status = "Scan Aborted before end snapshot."
			else:
				status = f"Scan Aborted. Step = {outcome.abort_step} of {outcome.step_count}"
			if final_snapshot_collected:
				status += ". Final snapshot collected."
			self.collectData.ScanStatus.setText(status)
			return

		self.collectData.progressBar.setValue(outcome.step_count + 1)
		self.collectData.ScanStatus.setText("Scan Finished Successfully")
		self._set_scan_controls_enabled(True)
		self.filename = None

	def _scan_thread_finished(self):
		self._scan_thread = None
		self._scan_worker = None
		self._scan_abort_event = None
		if self._scan_outcome_handled:
			self.collectData.collectData.setEnabled(True)

	def _confirm_scan(self, plan: ScanPlan) -> bool:
		snapshot_count = (
			int(plan.snapshot_start)
			+ int(plan.snapshot_end)
			+ (plan.step_count if plan.snapshot_step else 0)
		)
		collected_snapshot_sources = sum(
			source.collect for source in plan.snapshots
		)
		estimated_seconds = (
			plan.step_count * plan.number / plan.rate_hz
			+ plan.step_count * len(plan.scan_axes) * plan.scan_delay
			+ snapshot_count * collected_snapshot_sources / plan.rate_hz
		)
		if estimated_seconds >= 60:
			duration = f"{estimated_seconds / 60:.1f} min"
		else:
			duration = f"{estimated_seconds:.1f} s"
		message = (
			f"Scan points: {plan.step_count}\n"
			f"Samples per point: {plan.number}\n"
			f"Measurement channels: {len(plan.measurements)}\n"
			f"Snapshots: {snapshot_count}\n"
			f"Estimated duration: {duration} (approximate; excludes device overhead)\n\n"
			"Start data collection?"
		)
		return QMessageBox.question(
			self,
			"Confirm Data Collection",
			message,
			QMessageBox.Yes | QMessageBox.No,
			QMessageBox.No,
		) == QMessageBox.Yes
		
	@property	
	def DAQSettings(self):
		scan_dictionary = [{
			'variable': 'Collection Rate',
			'Unit': 'Hz',
			'value': self.scanSettings.collectionRate.value()
			},{
			'variable': 'Collection Size',
			'Unit': self.scanSettings.collectionNumberType.currentText(),
			'value': self.scanSettings.collectionNumber.value()
			},{
			'variable': 'Scan Parameter Settle Time',
			'Unit': 's',
			'value': self.scanSettings.scanDelay.value()
			},{
			'variable': 'Pause Before Setting Scan Point',
			'value': self.scanList.pauseBeforeSet.isChecked()
			},{
			'variable': 'Pause Before Data Collection',
			'value': self.scanList.pauseBeforeCollect.isChecked()
			},{
			'variable': 'Snapshot at Start',
			'value': self.snapshotDataList.snapshotStart.isChecked()
			},{
			'variable': 'Snapshot at End',
			'value': self.snapshotDataList.snapshotEnd.isChecked()
			},{
			'variable': 'Snapshot at Step End',
			'value': self.snapshotDataList.snapshotStep.isChecked()
			},{
			'variable': 'Snapshot Datalist',
			'value': self.snapshotDataList.dataset
			},{
			'variable': 'Data Collection List',
			'value': self.liveDataList.dataset
			},{
			'variable': 'Scan Parameters',
			'value': self.scanList.scanDictionary
			}
		]
		return scan_dictionary
	
	def saveFile(self, step = None, snapshot = None, savedata = None, newFile = False):
		start_new_file = newFile or self.filename is None
		if start_new_file:
			now = datetime.now()
			self.filename = now.strftime("MultiSourceDAQ_%Y%m%d_%H%M%S.hdf")
		self.collectData.lastFile.setText(self.filename)
		filepath = Path(self.collectData.saveFolder.text()) / self.filename
		self.collectData.UserCommentAfterButton.setEnabled(True)
		if start_new_file or self.data_store is None:
			self.data_object = DAQ_Object()
			self.data_store = HDF5DataStore(filepath)

		if step is None and snapshot is None:
			self.data_object.update_settings(self.DAQSettings)
			self.data_object.comment = self.collectData.UserComment.text()
			self.data_store.write_settings(self.data_object)
			return
		if step is not None and savedata is not None:
			self.data_store.write_step(step, savedata)
		if snapshot is not None and savedata is not None:
			self.data_store.write_snapshot(snapshot, savedata)

		self.collectData.postToLogButton.setEnabled(True)
		
	def readFile(self):
		filepath, _ = pyqt.QFileDialog.getOpenFileName(self," Select HDF5 File", "", "HDF5 Files (*.hdf *.hdf5 *.h5)")
		if filepath:
			settings_items = hdf_handling.read_settings_from_file(filepath)
			
			rep_rate_value = next((item["value"] for item in settings_items if item.get("variable") == "Collection Rate"),None)
			collect_size_value = next((item["value"] for item in settings_items if item.get("variable") == "Collection Size"),None)
			collect_size_unit = next((item["Unit"] for item in settings_items if item.get("variable") == "Collection Size"),None)
			scan_settle_time = next((item["value"] for item in settings_items if item.get("variable") == "Scan Parameter Settle Time"),None)
			pause_before_set = next((item["value"] for item in settings_items if item.get("variable") == "Pause Before Setting Scan Point"),False)
			pause_before_collect = next((item["value"] for item in settings_items if item.get("variable") == "Pause Before Data Collection"),False)
			snapshot_start = next((item["value"] for item in settings_items if item.get("variable") == "Snapshot at Start"),None)
			snapshot_end = next((item["value"] for item in settings_items if item.get("variable") == "Snapshot at End"),None)
			snapshot_step = next((item["value"] for item in settings_items if item.get("variable") == "Snapshot at Step End"),None)
			snapshot_list = next((item["value"] for item in settings_items if item.get("variable") == "Snapshot Datalist"),None)
			collection_list = next((item["value"] for item in settings_items if item.get("variable") == "Data Collection List"),None)
			scan_list = next((item["value"] for item in settings_items if item.get("variable") == "Scan Parameters"),None)

			if rep_rate_value is not None:
				self.scanSettings.collectionRate.setValue(rep_rate_value)
			if collect_size_value is not None:
				index = self.scanSettings.collectionNumberType.findText(collect_size_unit)
				if index != -1:
					self.scanSettings.collectionNumberType.setCurrentIndex(index),
				self.scanSettings.collectionNumber.setValue(collect_size_value)
			if scan_settle_time is not None:
				self.scanSettings.scanDelay.setValue(scan_settle_time)
			self.scanList.pauseBeforeSet.setChecked(bool(pause_before_set))
			self.scanList.pauseBeforeCollect.setChecked(bool(pause_before_collect))
			if snapshot_start is not None:
				self.snapshotDataList.snapshotStart.setChecked(bool(snapshot_start))
			if snapshot_end is not None:
				self.snapshotDataList.snapshotEnd.setChecked(bool(snapshot_end))
			if snapshot_step is not None:
				self.snapshotDataList.snapshotEnd.setChecked(bool(snapshot_step))
			if snapshot_list is not None:
				self.snapshotDataList.setFromList(snapshot_list)
			if collection_list is not None:
				self.liveDataList.setFromList(collection_list)
			if scan_list is not None:
				self.scanList.setFromList(scan_list)
				
			

class MenuLayout(QMainWindow):
	def __init__(self):
		super().__init__()
		self.setWindowTitle("Python/EPICS Multi-Source DAQ and Scan")
		self.setMinimumSize(900, 650)
		self.resize(1200, 1310)

		
		self.daqtab = DAQLayout()
		analysistab = scananalysis.ScanDataViewer()
		
		tabs = pyqt.QTabWidget()
		tabs.addTab(self.daqtab, "Data Collection")
		tabs.addTab(DAQLayout._scrollable_page(analysistab), "Scan Analysis")

		
		self.setCentralWidget(tabs)

	def closeEvent(self, event):
		thread = self.daqtab._scan_thread
		if thread is not None and thread.isRunning():
			self.daqtab.abort_pressed()
			if not getattr(self, "_close_after_scan", False):
				self._close_after_scan = True
				thread.finished.connect(self.close)
			event.ignore()
			return
		event.accept()


if __name__ == '__main__':
	
	app = QApplication(sys.argv)
	app.setStyle("Fusion")
	
	style_path = Path(__file__).parent / "assets" / "daq_app_style.qss"
	app.setStyleSheet(style_path.read_text(encoding="utf-8"))
	
	
	image_path = sys.argv[1] if len(sys.argv) > 1 else None
	w = MenuLayout()
	w.show()
	sys.exit(app.exec_())