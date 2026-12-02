'''
Scan Parameter Read

'''
from PyQt5.QtWidgets import QWidget, QGroupBox, QMessageBox, QDialog
import PyQt5.QtWidgets as pyqt
from PyQt5 import QtCore
from PyQt5.QtCore import Qt
from dataclasses import dataclass
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg, NavigationToolbar2QT as NavigationToolbar
from matplotlib.figure import Figure
import h5py, re, math
import numpy as np
from matplotlib.collections import PathCollection, LineCollection, QuadMesh
import scipy.stats as stats
from scipy.optimize import curve_fit
from scipy.special import erf
from scan_analysis.CLARADataset import CLARADataset


@dataclass(frozen=True)
class NormalizedPlotData:
	kind: str
	x_values: np.ndarray
	values: tuple[np.ndarray, ...]
	step_indices: tuple[int, ...]
	scan_label: str
	measurement_label: str


@dataclass(frozen=True)
class PreparedPlot:
	kind: str
	x_values: np.ndarray
	y_values: np.ndarray | None = None
	y_errors: np.ndarray | None = None
	traces: tuple[np.ndarray, ...] = ()
	x_label: str = ""
	y_label: str = ""

def _decode_hdf5_text(value):
	if isinstance(value, bytes):
		return value.decode("utf-8")
	if isinstance(value, np.bytes_):
		return value.tobytes().decode("utf-8")
	return str(value)

def _scan_step_indices(steps_group):
	return sorted(
		int(match.group(1))
		for name in steps_group
		if (match := re.fullmatch(r"step_(\d+)", name))
	)


def _numeric_array(value, label):
	array = np.asarray(value)
	if array.dtype.kind not in "biuf":
		raise ValueError(f"{label} contains non-numeric data")
	if array.ndim > 2:
		raise ValueError(
			f"{label} has {array.ndim} dimensions; only scalar, vector, "
			"or 2D data can be plotted"
		)
	return array.astype(float, copy=False)


def _finite_trace(values, label):
	trace = _numeric_array(values, label).reshape(-1)
	trace = trace[np.isfinite(trace)]
	if trace.size == 0:
		raise ValueError(f"{label} contains no finite samples")
	return trace

def _scan_coordinate_edges(values):
	coordinates = np.asarray(values, dtype=float)
	if not np.all(np.isfinite(coordinates)):
		raise ValueError("Scan coordinates must contain only finite values")
	order = np.argsort(coordinates)
	sorted_coordinates = coordinates[order]
	if np.any(np.diff(sorted_coordinates) == 0):
		raise ValueError(
			"Waterfall plots require unique scan coordinates to map profiles "
			"to the scan axis"
		)
	if sorted_coordinates.size == 1:
		edges = np.array([
			sorted_coordinates[0] - 0.5,
			sorted_coordinates[0] + 0.5,
		])
	else:
		midpoints = (
			sorted_coordinates[:-1] + sorted_coordinates[1:]
		) / 2
		edges = np.concatenate((
			[sorted_coordinates[0] - (midpoints[0] - sorted_coordinates[0])],
			midpoints,
			[sorted_coordinates[-1] + (
				sorted_coordinates[-1] - midpoints[-1]
			)],
		))
	return order, edges

def _centered_profile_offsets(scan_values, traces):
	coordinates = np.asarray(scan_values, dtype=float)
	if not np.all(np.isfinite(coordinates)):
		raise ValueError("Scan coordinates must contain only finite values")
	unique_coordinates = np.unique(coordinates)
	if unique_coordinates.size == 1:
		spacings = np.ones(unique_coordinates.shape)
	else:
		differences = np.diff(unique_coordinates)
		spacings = np.array([
			min(
				differences[index - 1] if index > 0 else np.inf,
				differences[index] if index < differences.size else np.inf,
			)
			for index in range(unique_coordinates.size)
		])
	spacing_by_coordinate = dict(zip(unique_coordinates, spacings))
	offsets = []
	for coordinate, trace in zip(coordinates, traces):
		centered = trace - (np.max(trace) + np.min(trace)) / 2
		amplitude = np.max(np.abs(centered))
		if amplitude > 0:
			centered = (
				centered / amplitude
				* spacing_by_coordinate[coordinate]
				* 0.4
			)
		else:
			centered = np.zeros_like(trace)
		offsets.append(centered)
	return offsets


def _fwhm_approximation(values):
	profile = _finite_trace(values, "Profile")
	profile = profile - np.min(profile)
	maximum = np.max(profile)
	if maximum <= 0:
		return 0.0
	above_half_maximum = np.flatnonzero(profile >= maximum / 2)
	if above_half_maximum.size == 0:
		return 0.0
	return float((above_half_maximum[-1] - above_half_maximum[0]) / 2.355)

class MplCanvas(FigureCanvasQTAgg):

	def __init__(self, parent=None, width=5, height=4, dpi=100):
		fig = Figure(
			figsize=(width, height),
			dpi=dpi,
			facecolor="#ffffff",
		)
		super().__init__(fig)
		
		self.figure = fig
		self.axes = self.figure.add_subplot(111)
		self.apply_plot_style()
		self.setMinimumHeight(350)

	def apply_plot_style(self, *, show_grid=True):
		self.figure.set_facecolor("#ffffff")
		self.axes.set_facecolor("#ffffff")
		self.axes.set_axisbelow(True)
		self.axes.grid(show_grid)
		if show_grid:
			for grid_line in (
				self.axes.get_xgridlines() + self.axes.get_ygridlines()
			):
				grid_line.set_color("#dceaf2")
				grid_line.set_linewidth(0.8)
				grid_line.set_linestyle("-")
		self.axes.tick_params(
			axis="both",
			colors="#45677d",
			labelsize=9,
			direction="out",
			length=4,
			width=0.8,
		)
		for spine in self.axes.spines.values():
			spine.set_color("#9fc4da")
			spine.set_linewidth(0.9)
		self.axes.xaxis.label.set_color("#17324d")
		self.axes.yaxis.label.set_color("#17324d")
		self.axes.title.set_color("#124b69")
		self.axes.title.set_fontweight("semibold")
		for axis in self.figure.axes:
			if axis is self.axes:
				continue
			axis.tick_params(colors="#45677d", labelsize=8)
			for spine in axis.spines.values():
				spine.set_color("#9fc4da")

	def setprojection(self, projection = 2):
		
		# If the axes came from add_subplot, keep the same subplot spec
		ss = self.axes.get_subplotspec()
		self.axes.remove()
		if projection == 3:
			self.axes = self.figure.add_subplot(ss, projection='3d')
		else:
			self.axes = self.figure.add_subplot(ss)
		self.apply_plot_style()

	


class ScanDataSet(QGroupBox):

	def __init__(self):
		super().__init__()
		self.setTitle('Scan Read')
		self.backgroundDataset = None
		self.datafile = None
		
		loadFileButton = pyqt.QPushButton('Load Scan File')
		self.loadFileButton = loadFileButton
		loadFileButton.setProperty("role", "load")
		loadFileButton.clicked.connect(self.loadFile)
		
		
		loadBackgroundButton = pyqt.QPushButton('Load Background Scan')
		self.loadBackgroundButton = loadBackgroundButton
		loadBackgroundButton.setProperty("role", "load")
		loadBackgroundButton.clicked.connect(lambda: self.loadFile(background = True))
		self.clearBackgroundButton = pyqt.QPushButton('Clear Background')
		self.clearBackgroundButton.setProperty("role", "remove")
		self.clearBackgroundButton.setEnabled(False)
		self.clearBackgroundButton.clicked.connect(self.clearBackground)
		self.FileNameBackground = pyqt.QLabel('No Background')
		self.FileNameBackground.setProperty("role", "file")
		
		self.FileName = pyqt.QLabel('')
		self.FileName.setProperty("role", "file")
		
		self.ScanValue = pyqt.QComboBox()
		self.MeasurementValue = pyqt.QComboBox()
		self.ScanValue.addItem('')
		self.MeasurementValue.addItem('')
		
		self.plotOptions = pyqt.QComboBox()
		self.plotOptionsImages = [
			("waterfall_x", "Waterfall X Projection"),
			("waterfall_y", "Waterfall Y Projection"),
			("profile_x", "Profile X Stack"),
			("profile_y", "Profile Y Stack"),
			("peak_x", "Peak Pixel X"),
			("peak_y", "Peak Pixel Y"),
			("intensity_sum", "Intensity Sum"),
			("rms_x", "RMS Approx X"),
			("rms_y", "RMS Approx Y"),
		]
		self.plotOptionsScope = [
			("waterfall", "Waterfall Projection"),
			("peak_index", "Peak Index"),
			("rms", "RMS Approx"),
			("value_sum", "Value Sum"),
		]
		self.plotOptionsScalar = [
			("full_trace", "Full Trace"),
			("maximum", "Maximum"),
			("average_error", "Average with Error"),
			("column_0", "Full Trace - 0th Column"),
			("column_1", "Full Trace - 1st Column"),
		]
		self.MeasurementValue.currentIndexChanged.connect(
			self.changeMeasurementType
		)
				
		self.plotStep = pyqt.QComboBox()
		self.plotStep.addItem('Full Scan')


		self.ScopeChannel = pyqt.QComboBox()
		self.ScopeChannel.addItems(['Channel1', 'Channel2', 'Channel3', 'Channel4'])
		
		self.plotColor = pyqt.QComboBox()
		self.plotColor.addItems(['Black', 'Red', 'Blue', 'Green', 'Orange', 'Purple'])
		
		self.cmap = pyqt.QComboBox()
		self.cmap.addItems(['viridis', 'turbo', 'Reds', 'plasma', 'Greys', 'hot', 'coolwarm', 'gist_rainbow', 'prism'])
		
		
		self.plotButton = pyqt.QPushButton('Plot')
		self.plotButton.setProperty("role", "start")
		
		layout = pyqt.QGridLayout()
		layout.addWidget(loadFileButton, 0, 0, 1, 1)
		layout.addWidget(self.FileName, 0, 1, 1, -1)
		layout.addWidget(loadBackgroundButton, 1, 0, 1, 1)
		layout.addWidget(self.clearBackgroundButton, 1, 1, 1, 1)
		layout.addWidget(self.FileNameBackground, 1, 2, 1, -1)
		layout.addWidget(pyqt.QLabel('Scan Parameter:'), 2, 0, 1, 1)
		layout.addWidget(self.ScanValue, 2, 1, 1, -1)
		layout.addWidget(pyqt.QLabel('Measurement Parameter:'), 3, 0, 1, 1)
		layout.addWidget(self.MeasurementValue, 3, 1, 1, -1)
		layout.addWidget(pyqt.QLabel('Dataset:'), 4, 0, 1, 1)
		layout.addWidget(self.plotStep, 4, 1, 1, 1)
		layout.addWidget(pyqt.QLabel('Scope Channel:'), 4, 2, 1, 1)
		layout.addWidget(self.ScopeChannel, 4, 3, 1, 1)
		layout.addWidget(pyqt.QLabel('Plot Option:'), 5, 0, 1, 1)
		layout.addWidget(self.plotOptions, 5, 1, 1, 1)
		layout.addWidget(pyqt.QLabel('Plot Colour:'), 5, 2, 1, 1)
		layout.addWidget(self.plotColor, 5, 3, 1, 1)
		layout.addWidget(pyqt.QLabel('Waterfall cmap:'), 5, 4, 1, 1)
		layout.addWidget(self.cmap, 5, 5, 1, 1)
		
		layout.addWidget(self.plotButton, 6, 0, 1, -1)
		self.setLayout(layout)

	@property
	def readyToPlot(self):
		if self.MeasurementValue.currentIndex() == 0:
			return False
		elif self.ScanValue.currentIndex() == 0:
			return False
		else:
			return True
	@property
	def filename(self):
		return self.FileName.text()

	def loadFile(self, background = False):
		filename, ok = pyqt.QFileDialog.getOpenFileName(None,"Select a File", "", "HDF Files (*h5 *hdf5 *hdf)")
		try:
			if filename:
				if background == False:
					self.datafile = CLARADataset(filename)
					self.FileName.setText(filename)
					self.plotStep.clear()
					self.plotStep.addItem('Full Scan')
					for step_index in _scan_step_indices(
						self.datafile.file["Dataset"]
					):
						self.plotStep.addItem(f"step_{step_index:03d}")
					self.ScanValue.clear()
					self.MeasurementValue.clear()
					self.ScanValue.addItem('')
					self.ScanValue.addItem('Scan Number')
					self.MeasurementValue.addItem('')
					with h5py.File(filename, "r") as f:
						groupscan = f["Settings/Scan Parameters"]
						scannames = list(groupscan.keys())
						groupmeas = f["Settings/Data Collection List"]
						measnames = list(groupmeas.keys())
						self.ScanValue.addItems(scannames)
						self.MeasurementValue.addItems(measnames)
				else:
					background_dataset = CLARADataset(filename)
					if self.backgroundDataset is not None:
						self.backgroundDataset.file.close()
					self.backgroundDataset = background_dataset
					self.FileNameBackground.setText(filename)
					self.clearBackgroundButton.setEnabled(True)
		except KeyError:
			self.FileName.setText('')
			message = QMessageBox.warning(self, "Error", "Missing Scan or Measurement List")

	def clearBackground(self):
		if self.backgroundDataset is not None:
			self.backgroundDataset.file.close()
			self.backgroundDataset = None
		self.FileNameBackground.setText("No Background")
		self.clearBackgroundButton.setEnabled(False)
	def changeMeasurementType(self):
		self.plotOptions.clear()
		if self.MeasurementValue.currentIndex() <= 0:
			return
		measurement_dataset = self.MeasurementValue.currentText()
		if self.datafile is None:
			return
		step_indices = _scan_step_indices(self.datafile.file["Dataset"])
		if not step_indices:
			return
		dataset = self.datafile.file[
			f"Dataset/step_{step_indices[0]:03d}/{measurement_dataset}"
		]
		datatype = _decode_hdf5_text(dataset.attrs.get("datatype", ""))
		subtype = _decode_hdf5_text(dataset.attrs.get("subtype", ""))
		if datatype == "CAM":
			options = self.plotOptionsImages
		elif datatype == "EXT" and subtype == "SCOPE":
			options = self.plotOptionsScope
		else:
			options = self.plotOptionsScalar
		for option_id, label in options:
			self.plotOptions.addItem(label, option_id)

class plotFitWidget(QDialog):
	def __init__(self, scatterplot, plotobject, colour = 'black'):
		super().__init__()
		self.plotobject = plotobject
		self.colour = colour
		self.currentLinePlot = None
		
		offsets = scatterplot.get_offsets()
		self.x = offsets[:, 0]
		self.y = offsets[:, 1]
		
		self.fitType = pyqt.QComboBox()
		self.fitType.addItems(['Linear (ax + b)', 'Quadratic (ax^2 + bx + c)', 'Gaussian', 'Gaussian - No Offset', 'ERF', 'Quad Scan (sqrt(y) = quadratic)'])

		self.fitSummary = pyqt.QLabel('Fit parameters:')
		self.fitSummary.setTextInteractionFlags(Qt.TextSelectableByMouse)
		self.fitSummary.setProperty("role", "file")
		
		addFit = pyqt.QPushButton('Fit')
		addFit.setProperty("role", "start")
		addFit.clicked.connect(self.fitPlot)
		
		closeButton = pyqt.QPushButton('Close')
		closeButton.setProperty("role", "utility")
		closeButton.clicked.connect(self.accept)

		layout = pyqt.QGridLayout()
		layout.addWidget(pyqt.QLabel('Fit:'), 0, 0, 1, 1)
		layout.addWidget(self.fitType, 0, 1, 1, 1)
		layout.addWidget(addFit, 1, 0, 1, 1)
		layout.addWidget(closeButton, 1, 1, 1, 1)
		layout.addWidget(self.fitSummary, 2, 0, -1, 1)
		self.setLayout(layout)
	
	def fitPlot(self):
		if self.currentLinePlot is not None:
			self.currentLinePlot[0].remove()
			self.plotobject.axes.figure.canvas.draw_idle()
		self.currentLinePlot = None
		
		if self.fitType.currentIndex() == 0:
			linfit = stats.linregress(self.x, self.y)
			self.fitSummary.setText(f"Fit Summary:\nLinear Fit: a = {linfit.slope}, b = {linfit.intercept}\nrvalue = {linfit.rvalue}, pvalue = {linfit.pvalue}")
			self.currentLinePlot = self.plotobject.axes.plot(self.x, linfit.intercept + linfit.slope*self.x, color = self.colour)
		elif self.fitType.currentIndex() == 1:
			coeffs = np.polyfit(self.x, self.y, deg=2)
			y_fit = coeffs[0]*(self.x**2) + coeffs[1]*self.x + coeffs[2]
			residuals = self.y - (y_fit)
			# Sum of squares
			ss_res = np.sum(residuals**2)
			ss_tot = np.sum((self.y - np.mean(self.y))**2)
			r_squared = 1 - (ss_res / ss_tot)
			self.fitSummary.setText(f"Fit Summary:\nQuadratic Fit: a = {coeffs[0]}, b = {coeffs[1]}, c = {coeffs[1]}\nr_squared = {r_squared}")
			xfull = np.linspace(np.min(self.x), np.max(self.x), num = 100)
			self.currentLinePlot = self.plotobject.axes.plot(xfull, coeffs[0]*(xfull**2) + coeffs[1]*xfull + coeffs[2], color = self.colour)
		elif self.fitType.currentIndex() ==2:
			def gaussian(x, A, x0, sigma, offset):
				return A * np.exp(-(x - x0)**2 / (2 * sigma**2)) + offset
			popt, pcov = curve_fit(gaussian, self.x, self.y, p0=[1, np.mean(self.x), np.std(self.x), 0])
			A, x0, sigma, offset = popt
		
			y_fit = gaussian(self.x, A, x0, sigma, offset)
			residuals = self.y - (y_fit)
			# Sum of squares
			ss_res = np.sum(residuals**2)
			ss_tot = np.sum((self.y - np.mean(self.y))**2)
			r_squared = 1 - (ss_res / ss_tot)
			self.fitSummary.setText(f"Fit Summary:\nGaussian Fit: Magnitude = {A}, Mean = {x0}, Sigma = {sigma}, Offset = {offset}\nr_squared = {r_squared}")
			xfull = np.linspace(np.min(self.x), np.max(self.x), num = 100)
			self.currentLinePlot = self.plotobject.axes.plot(xfull, gaussian(xfull, A, x0, sigma, offset), color = self.colour)
		elif self.fitType.currentIndex() ==3:
			def gaussian(x, A, x0, sigma):
				return A * np.exp(-(x - x0)**2 / (2 * sigma**2))
			popt, pcov = curve_fit(gaussian, self.x, self.y, p0=[1, np.mean(self.x), np.std(self.x)])
			A, x0, sigma = popt
			y_fit = gaussian(self.x, A, x0, sigma)
			residuals = self.y - (y_fit)
			# Sum of squares
			ss_res = np.sum(residuals**2)
			ss_tot = np.sum((self.y - np.mean(self.y))**2)
			r_squared = 1 - (ss_res / ss_tot)
			self.fitSummary.setText(f"Fit Summary:\nGaussian Fit: Magnitude = {A}, Mean = {x0}, Sigma = {sigma}\nr_squared = {r_squared}")
			xfull = np.linspace(np.min(self.x), np.max(self.x), num = 100)
			self.currentLinePlot = self.plotobject.axes.plot(xfull, gaussian(xfull, A, x0, sigma), color = self.colour)
		elif self.fitType.currentIndex() ==4:
			def step_model(x, baseline, height, centre1, centre2, width):
				leftside = (1+erf((x-centre1)/width))
				rightside = (1+erf((x-centre2)/width))
				
				return baseline + (height/2) * (leftside - rightside)
			
			firsthalf = round(len(self.x)*0.5)
			x1 = np.array(self.x[:firsthalf])
			x2 = np.array(self.x[firsthalf+1:])
			p1 = [self.y.min(), self.y.max() - self.y.min(), x1.mean(), x2.mean(), 1.0]
			popt1, pconv1 = curve_fit(step_model, self.x, self.y, p0 = p1)
			baseline, height, centre1, centre2, width = popt1
			npoints = 500
			x_fit = np.linspace(self.x.min(), self.x.max(), npoints)
			y_fit = step_model(x_fit, *popt1)
			
			size = abs(centre1 - centre2) * 1e3
			centre = 0.5*(centre1 + centre2)
			sigma1 = None
			sigma2 = None
			for i, xt in enumerate(x_fit[:np.argmax(y_fit)]):
				if step_model(xt, *popt1) < baseline + 0.1587 * y_fit.max() and step_model(x_fit[i+1], *popt1) > baseline + 0.1587 * y_fit.max():
					sigma1 = xt
				if step_model(xt, *popt1) < baseline + 0.0228 * y_fit.max() and step_model(x_fit[i+1], *popt1) > baseline + 0.0228 * y_fit.max():
					sigma2 = xt
			if sigma1 is not None and sigma2 is not None:
				beamsize = abs(sigma2 - sigma1)
			else:
				beamsize = 0
			self.fitSummary.setText(f"Fit Summary:\nERF Full Width: {int(size)}. Centre: {centre}. RMS Approx: {beamsize*1e3} micron")
			self.currentLinePlot = self.plotobject.axes.plot(x_fit, y_fit, color = self.colour)
		elif self.fitType.currentIndex() ==5:
			def quadScanFit(x, x0, A, B, C):
				return np.sqrt(A*(x-x0)**2 + B*(x-x0) + C)
			
			p1 = [self.x.mean(), 0, 0, self.y.min()]
			popt1, pconv1 = curve_fit(quadScanFit, self.x, self.y, p0 = p1)
			x0, A, B, C = popt1
			npoints = 500
			x_fit = np.linspace(self.x.min(), self.x.max(), npoints)
			y_fit = quadScanFit(x_fit, *popt1)
			
			emittance = math.sqrt(A*C - 0.25*B*B)
			self.fitSummary.setText(f" Fit Summary:\nA: {A}. B: {B}. C: {C}.\nQuasi Emittance = {emittance}.\nTo get in mm mrad multiply by ((m per pixel)/Length)^2")
			self.currentLinePlot = self.plotobject.axes.plot(x_fit, y_fit, color = self.colour)
		
		
		
		self.plotobject.axes.figure.canvas.draw_idle()
	

class PlotArtistGroup:
	def __init__(self, artists, fit_artist=None, scan_mesh=None):
		self.artists = tuple(artists)
		self.fit_artist = fit_artist
		self.scan_mesh = scan_mesh

	def remove(self):
		for artist in reversed(self.artists):
			artist.remove()

	def flip_scan_mesh(self, axes):
		if self.scan_mesh is None:
			return
		mesh = next(
			artist for artist in self.artists
			if isinstance(artist, QuadMesh)
		)
		matrix, scan_edges, sample_edges, cmap, flipped = self.scan_mesh
		mesh.remove()
		if flipped:
			replacement = axes.pcolormesh(
				scan_edges,
				sample_edges,
				matrix.T,
				shading="flat",
				cmap=cmap,
			)
		else:
			replacement = axes.pcolormesh(
				sample_edges,
				scan_edges,
				matrix,
				shading="flat",
				cmap=cmap,
			)
		self.artists = tuple(
			replacement if artist is mesh else artist
			for artist in self.artists
		)
		self.scan_mesh = (matrix, scan_edges, sample_edges, cmap, not flipped)


class plotWindow(QWidget):
	removeRequested = QtCore.pyqtSignal(object)

	def __init__(self):
		super().__init__()
		self.plotobject = MplCanvas(self, width=10, height=10, dpi=100)
		self.plotlist = []
		self.toolbar = NavigationToolbar(self.plotobject, self)
		self.panelLabel = pyqt.QLabel("Plot Panel")
		label_font = self.panelLabel.font()
		label_font.setBold(True)
		self.panelLabel.setFont(label_font)

		self.flipAxesButton = pyqt.QPushButton("Flip Axes")
		self.flipAxesButton.setProperty("role", "utility")
		self.flipAxesButton.setCheckable(True)
		self.flipAxesButton.setToolTip(
			"Show the scan parameter on the vertical axis"
		)
		self.flipAxesButton.toggled.connect(lambda _: self.flipAxes())
		
		autoScaleButton = pyqt.QPushButton('Auto Scale')
		autoScaleButton.setProperty("role", "utility")
		autoScaleButton.clicked.connect(self.autoScale)
		
		saveDataButton = pyqt.QPushButton('Save Plot Data')
		saveDataButton.setProperty("role", "save")
		saveDataButton.clicked.connect(self.saveData)
		
		resetButton = pyqt.QPushButton('Reset Plot')
		resetButton.setProperty("role", "utility")
		resetButton.clicked.connect(self.resetPlot)

		self.removePlotButton = pyqt.QPushButton("Remove Plot")
		self.removePlotButton.setProperty("role", "remove")
		self.removePlotButton.clicked.connect(
			lambda: self.removeRequested.emit(self)
		)
		
		self.plotTable = pyqt.QTableWidget()
		self.plotTable.setColumnCount(7)
		self.plotTable.setRowCount(0)
		self.plotTable.setHorizontalHeaderLabels(['Plot Type', 'Plot Option', 'Colour', 'Horizontal Axis', 'Vertical Axis', 'Add Fit', 'Remove'])
		header = self.plotTable.horizontalHeader()
		# Column 0: size to contents
		header.setSectionResizeMode(3, pyqt.QHeaderView.Stretch)
		header.setSectionResizeMode(4, pyqt.QHeaderView.Stretch)
		#header.setSectionResizeMode(3, pyqt.QHeaderView.Stretch)
		# Other columns: stretch
		for c in range(self.plotTable.columnCount()):
			if c not in (3, 4, 6):
				header.setSectionResizeMode(c, pyqt.QHeaderView.ResizeToContents)
		header.setSectionResizeMode(6, pyqt.QHeaderView.Fixed)
		header.resizeSection(6, 90)
		row_height = 48
		self.plotTable.verticalHeader().setDefaultSectionSize(row_height)
		self.plotTable.setMinimumHeight(
			self.plotTable.horizontalHeader().sizeHint().height()
			+ 2 * row_height
			+ 2 * self.plotTable.frameWidth()
		)
		
		self.layout = pyqt.QGridLayout()
		self.layout.addWidget(self.panelLabel, 0, 0, 1, 1)
		self.layout.addWidget(self.toolbar, 0, 1, 1, 1)
		self.layout.addWidget(self.flipAxesButton, 0, 2, 1, 1)
		self.layout.addWidget(resetButton, 0, 3, 1, 1)
		self.layout.addWidget(autoScaleButton, 0, 4, 1, 1)
		self.layout.addWidget(saveDataButton, 0, 5, 1, 1)
		self.layout.addWidget(self.removePlotButton, 0, 6, 1, 1)
		self.layout.addWidget(self.plotTable, 1, 0, 1, -1)
		self.layout.addWidget(self.plotobject, 2, 0, 1, -1)
		self.layout.setRowStretch(2, 1)
		self.setLayout(self.layout)

	def flipAxes(self):
		axes = self.plotobject.axes
		old_xlim = axes.get_xlim()
		old_ylim = axes.get_ylim()

		for image in axes.images:
			image.set_data(np.ma.asarray(image.get_array()).T)
			x_min, x_max, y_min, y_max = image.get_extent()
			image.set_extent((y_min, y_max, x_min, x_max))

		for collection in list(axes.collections):
			if isinstance(collection, PathCollection):
				offsets = collection.get_offsets()
				collection.set_offsets(offsets[:, [1, 0]])
			elif isinstance(collection, QuadMesh):
				continue
			else:
				collection.set_segments([
					segment[:, [1, 0]]
					for segment in collection.get_segments()
				])
		for plot_group in self.plotlist:
			if isinstance(plot_group, PlotArtistGroup):
				plot_group.flip_scan_mesh(axes)

		for line in axes.lines:
			x_values, y_values = line.get_data()
			line.set_data(y_values, x_values)

		x_label = axes.get_xlabel()
		y_label = axes.get_ylabel()
		axes.set_xlabel(y_label)
		axes.set_ylabel(x_label)
		axes.set_xlim(old_ylim)
		axes.set_ylim(old_xlim)
		title_parts = axes.get_title().split(" vs ", 1)
		if len(title_parts) == 2:
			axes.set_title(f"{title_parts[1]} vs {title_parts[0]}", pad=12)

		for row in range(self.plotTable.rowCount()):
			x_widget = self.plotTable.cellWidget(row, 3)
			y_widget = self.plotTable.cellWidget(row, 4)
			if x_widget is not None and y_widget is not None:
				x_text = x_widget.text()
				y_text = y_widget.text()
				x_widget.setText(y_text)
				y_widget.setText(x_text)

		self.plotobject.draw_idle()

	def addPlot(self, scatterOrLine, *, fit_enabled=True):
		
		row = self.plotTable.rowCount()
		self.plotTable.insertRow(row)
		deleteButton = pyqt.QPushButton('Remove')
		deleteButton.setProperty("role", "remove")
		deleteButton.clicked.connect(lambda _, w=scatterOrLine: self.deleteSource(w))
		fitButton = pyqt.QPushButton('Fit')
		fitButton.setProperty("role", "utility")
		fitButton.setEnabled(fit_enabled)
		fitButton.clicked.connect(lambda _, w=scatterOrLine: self.fitSource(w))
		self.plotTable.setCellWidget(row, 5, fitButton)
		self.plotTable.setCellWidget(row, 6, deleteButton)
		return row
	
	
	def resetPlot(self):
		self.layout.removeWidget(self.plotobject)
		self.plotobject.setParent(None)
		self.layout.removeWidget(self.toolbar)
		self.toolbar.setParent(None)
		self.plotobject = MplCanvas(self, width=10, height=10, dpi=100)
		self.plotlist = []
		self.plotTable.setRowCount(0)
		self.toolbar = NavigationToolbar(self.plotobject, self)
		self.layout.addWidget(self.toolbar, 0, 1, 1, 1)
		self.layout.addWidget(self.plotobject, 2, 0, 1, -1)
		
	
	def deleteSource(self, scatter):
		try:
			row = self.plotlist.index(scatter)
			del self.plotlist[row]
			self.plotTable.removeRow(row)
			if isinstance(scatter, PlotArtistGroup):
				scatter.remove()
			else:
				scatter.remove()
			self.plotobject.axes.figure.canvas.draw_idle()
		except Exception as e:
			print(f"Failed to remove plot: {e}")
			self.resetPlot()
			#self.plotobject.axes.figure.canvas.draw_idle()
	
	
	def fitSource(self, scatter):
		#EXECUTE FIT POPUP
		record = scatter
		fit_artist = (
			record.fit_artist
			if isinstance(record, PlotArtistGroup)
			else record
		)
		if fit_artist is None or not hasattr(fit_artist, "get_offsets"):
			return
		index = self.plotlist.index(record)
		fit_dialog = plotFitWidget(fit_artist, self.plotobject, colour = self.plotTable.cellWidget(index,2).text())
		fit_dialog.exec()
		
		if fit_dialog.currentLinePlot is not None:
			self.plotlist.append(fit_dialog.currentLinePlot[0])
			row = self.addPlot(fit_dialog.currentLinePlot[0])
			button = self.plotTable.cellWidget(row, 5)
			button.setEnabled(False)
			self.plotTable.setCellWidget(row, 0, pyqt.QLabel("FIT"))
			self.plotTable.setCellWidget(row, 1, pyqt.QLabel(fit_dialog.fitType.currentText()))
			self.plotTable.setCellWidget(row, 2, pyqt.QLabel(fit_dialog.colour))
		
	
	def autoScale(self):
		axes = self.plotobject.axes
		axes.relim(visible_only=True)

		def update_limits(points):
			points = np.ma.asarray(points, dtype=float).reshape(-1, 2)
			values = np.asarray(np.ma.getdata(points))
			valid = ~np.any(np.ma.getmaskarray(points), axis=1)
			valid &= np.all(np.isfinite(values), axis=1)
			if np.any(valid):
				axes.update_datalim(values[valid])

		for image in axes.images:
			x_min, x_max, y_min, y_max = image.get_extent()
			update_limits([
				[x_min, y_min],
				[x_max, y_max],
			])

		for collection in axes.collections:
			if isinstance(collection, PathCollection):
				update_limits(collection.get_offsets())
			elif isinstance(collection, QuadMesh):
				update_limits(collection.get_coordinates())
			else:
				for segment in collection.get_segments():
					update_limits(segment)

		axes.autoscale(enable=True, axis="both", tight=False)
		axes.autoscale_view()
		self.plotobject.axes.figure.canvas.draw_idle()
	
	def saveData(self):
		filename, _ = pyqt.QFileDialog.getSaveFileName(parent = None, caption="Save File As...",filter="HDF5 Files (*.h5);;All Files (*)")
		if filename:
			ax = self.plotobject.axes
			def sanitize(name, fallback):
				name = (name or "").strip()
				if not name:
					name = fallback
				# Replace non-alnum with underscores and condense
				name = re.sub(r"\W+", "_", name)
				# HDF5: dataset names cannot be empty
				return name or fallback
			
			x_label = sanitize(ax.get_xlabel(), "x")
			y_label = sanitize(ax.get_ylabel(), "y")
			series = []
			# 1) Lines (plot, errorbar lines, etc.)
			for line in ax.get_lines():
				x = line.get_xdata()
				y = line.get_ydata()
				label = line.get_label()
				series.append(("line", label, np.asarray(x), np.asarray(y)))
			for col in ax.collections:
				if isinstance(col, PathCollection):
					offs = col.get_offsets()
					if offs is not None and len(offs):
						x = np.asarray(offs[:, 0])
						y = np.asarray(offs[:, 1])
						label = col.get_label()
						series.append(("scatter", label, x, y))
			
			
			def series_name(kind, lbl, idx):
				base = sanitize(lbl, f"{kind}_{idx}")
				return base

			group="/"
			with h5py.File(filename, "a") as h5:
				grp = h5.require_group(group)
				
				ax_title = sanitize(ax.get_title(), "axes")
				axes_grp = grp.require_group(ax_title)

				for i, (kind, lbl, x, y) in enumerate(series, start=1):
					sname = series_name(kind, lbl, i)
					sgrp = axes_grp.require_group(sname)
					x_conv, is_str = (np.asarray(x), False)

					# Write datasets (overwrite if exist)
					for ds_name, arr in ((x_label, x_conv), (y_label, np.asarray(y))):
						if ds_name in sgrp:
							del sgrp[ds_name]
						sgrp.create_dataset(ds_name, data=arr)

					# Store some metadata/attrs
					sgrp.attrs["artist_kind"] = kind
					if lbl:
						sgrp.attrs["artist_label"] = lbl
					sgrp.attrs["x_label"] = x_label
					sgrp.attrs["y_label"] = y_label



class ScanDataViewer(QWidget):
	def __init__(self):
		super().__init__()
		
		self.scanData = ScanDataSet()
		self.scanData.plotButton.clicked.connect(self.plot)

		self.addPlotButton = pyqt.QPushButton("Add Plot")
		self.addPlotButton.setProperty("role", "add")
		self.addPlotButton.clicked.connect(self.add_plot_panel)
		self.plotColumns = pyqt.QComboBox()
		self.plotColumns.addItem("1 column", 1)
		self.plotColumns.addItem("2 columns", 2)
		self.plotColumns.addItem("3 columns", 3)
		self.plotColumns.addItem("4 columns", 4)
		self.plotColumns.currentIndexChanged.connect(self._reflow_plot_panels)
		self.plotTargetLabel = pyqt.QLabel("Add plot to panel:")
		self.plotTarget = pyqt.QComboBox()
		self.plotTarget.currentIndexChanged.connect(
			self._update_plot_target_visibility
		)
		self.plotPanels = []
		self.plotGridWidget = QWidget()
		self.plotGrid = pyqt.QGridLayout(self.plotGridWidget)
		self.plotGrid.setContentsMargins(0, 0, 0, 0)

		layout = pyqt.QVBoxLayout()
		layout.addWidget(self.scanData)
		plotControls = pyqt.QHBoxLayout()
		plotControls.addWidget(self.addPlotButton)
		plotControls.addWidget(pyqt.QLabel("Columns:"))
		plotControls.addWidget(self.plotColumns)
		plotControls.addWidget(self.plotTargetLabel)
		plotControls.addWidget(self.plotTarget)
		plotControls.addStretch(1)
		layout.addLayout(plotControls)
		layout.addWidget(self.plotGridWidget)
		
		self.setLayout(layout)
		self.add_plot_panel()

	def add_plot_panel(self):
		panel = plotWindow()
		panel.removeRequested.connect(self.remove_plot_panel)
		self.plotPanels.append(panel)
		self.plotTarget.addItem(f"Plot {len(self.plotPanels)}")
		self._update_plot_panel_controls()
		self._reflow_plot_panels()
		self.plotTarget.setCurrentIndex(len(self.plotPanels) - 1)

	def remove_plot_panel(self, panel):
		if len(self.plotPanels) <= 1 or panel not in self.plotPanels:
			return
		row = self.plotPanels.index(panel)
		current_target = self.plotTarget.currentIndex()
		self.plotPanels.pop(row)
		self.plotTarget.removeItem(row)
		panel.setParent(None)
		panel.deleteLater()
		if current_target == row:
			current_target = min(row, len(self.plotPanels) - 1)
		elif current_target > row:
			current_target -= 1
		self._update_plot_panel_controls()
		self._reflow_plot_panels()
		self.plotTarget.setCurrentIndex(current_target)

	def _update_plot_panel_controls(self):
		multiple_panels = len(self.plotPanels) > 1
		self.plotTargetLabel.setVisible(multiple_panels)
		self.plotTarget.setVisible(multiple_panels)
		for index, panel in enumerate(self.plotPanels, start=1):
			panel.removePlotButton.setEnabled(multiple_panels)
			panel.panelLabel.setText(f"Plot Panel {index}")
			panel.panelLabel.setVisible(multiple_panels)
			self.plotTarget.setItemText(index - 1, f"Plot Panel {index}")

	def _update_plot_target_visibility(self, _index):
		multiple_panels = len(self.plotPanels) > 1
		self.plotTargetLabel.setVisible(multiple_panels)
		self.plotTarget.setVisible(multiple_panels)

	def _reflow_plot_panels(self, _index=None):
		columns = self.plotColumns.currentData()
		if not isinstance(columns, int) or columns < 1:
			columns = 1
		old_rows = self.plotGrid.rowCount()
		old_columns = self.plotGrid.columnCount()
		while self.plotGrid.count():
			self.plotGrid.takeAt(0)
		for row in range(max(old_rows, len(self.plotPanels))):
			self.plotGrid.setRowStretch(row, 0)
		for column in range(max(old_columns, 4)):
			self.plotGrid.setColumnStretch(column, 0)
		for index, panel in enumerate(self.plotPanels):
			row, column = divmod(index, columns)
			self.plotGrid.addWidget(panel, row, column)
			self.plotGrid.setColumnStretch(column, 1)
			self.plotGrid.setRowStretch(row, 1)

	def _selected_plot_panel(self):
		if len(self.plotPanels) == 1:
			return self.plotPanels[0]
		index = self.plotTarget.currentIndex()
		if index < 0 or index >= len(self.plotPanels):
			raise ValueError("Choose a plot panel")
		return self.plotPanels[index]

	def _load_plot_data(self, dataset, measurement, scan_label):
		h5_file = dataset.file
		steps_group = h5_file.get("Dataset")
		if steps_group is None:
			raise ValueError("The selected file has no Dataset group")
		step_indices = _scan_step_indices(steps_group)
		if not step_indices:
			raise ValueError("The selected file contains no scan steps")

		metadata = h5_file[f"Dataset/step_{step_indices[0]:03d}/{measurement}"].attrs
		datatype = _decode_hdf5_text(metadata.get("datatype", ""))
		subtype = _decode_hdf5_text(metadata.get("subtype", ""))
		if datatype == "CAM":
			kind = "image"
		elif datatype == "EXT" and subtype == "SCOPE":
			kind = "scope"
		else:
			kind = "scalar"

		selection = self.scanData.plotStep.currentIndex()
		if selection > 0:
			selected_index = selection - 1
			if selected_index >= len(step_indices):
				raise ValueError("The selected scan step is not present in the file")
			step_indices = [step_indices[selected_index]]

		x_values = []
		values = []
		for step_index in step_indices:
			step_name = f"step_{step_index:03d}"
			if scan_label == "Scan Number":
				x_values.append(float(step_index))
			else:
				scan_value = h5_file[
					f"Dataset/{step_name}/Scan Parameters/{scan_label}"
				][()]
				scan_value = _numeric_array(scan_value, f"Scan parameter '{scan_label}'")
				if scan_value.size != 1:
					raise ValueError(
						f"Scan parameter '{scan_label}' is not a single value per step"
					)
				x_values.append(float(scan_value.reshape(-1)[0]))

			if kind == "image":
				frame = dataset.load_data_for_step(
					cameras=[measurement],
					step_no=step_index,
					flatten=True,
				)
				value = frame[measurement].iloc[0]
				value = _numeric_array(value, f"Image '{measurement}'")
				if value.ndim != 2:
					raise ValueError(
						f"Image '{measurement}' at {step_name} must be a 2D array"
					)
			elif kind == "scope":
				frame = dataset.load_data_for_step(
					scopes=[measurement],
					scope_channels=[self.scanData.ScopeChannel.currentText()],
					step_no=step_index,
					flatten=True,
				)
				value = frame[measurement].iloc[0]
				value = _numeric_array(value, f"Scope '{measurement}'")
				if value.ndim != 1:
					raise ValueError(
						f"Scope '{measurement}' at {step_name} must be a 1D trace"
					)
			else:
				value = _numeric_array(
					dataset.load_scalars_for_step(measurement, step_index),
					f"Measurement '{measurement}' at {step_name}",
				)
			values.append(value)

		return NormalizedPlotData(
			kind=kind,
			x_values=np.asarray(x_values, dtype=float),
			values=tuple(values),
			step_indices=tuple(step_indices),
			scan_label=scan_label,
			measurement_label=measurement,
		)

	def _load_normalized_data(self):
		normalized = self._load_plot_data(
			self.scanData.datafile,
			self.scanData.MeasurementValue.currentText(),
			self.scanData.ScanValue.currentText(),
		)
		background = self.scanData.backgroundDataset
		if background is None:
			return normalized

		background_data = self._load_plot_data(
			background,
			normalized.measurement_label,
			normalized.scan_label,
		)
		if background_data.kind != normalized.kind:
			raise ValueError("Background and scan data have different data types")
		if background_data.step_indices != normalized.step_indices:
			raise ValueError("Background does not contain the selected scan steps")
		if not np.array_equal(background_data.x_values, normalized.x_values):
			raise ValueError(
				"Background scan coordinates do not match the selected scan"
			)
		corrected_values = []
		for step_index, scan_value, background_value in zip(
			normalized.step_indices,
			normalized.values,
			background_data.values,
		):
			if scan_value.shape != background_value.shape:
				raise ValueError(
					f"Background shape at step {step_index} does not match "
					"the scan data"
				)
			corrected_values.append(scan_value - background_value)
		return NormalizedPlotData(
			kind=normalized.kind,
			x_values=normalized.x_values,
			values=tuple(corrected_values),
			step_indices=normalized.step_indices,
			scan_label=normalized.scan_label,
			measurement_label=normalized.measurement_label,
		)

	def _prepare_plot(self, data, option=None):
		option = option or self.scanData.plotOptions.currentData()
		if not option:
			raise ValueError("Choose a plot option")
		x_values = data.x_values
		if x_values.size != len(data.values):
			raise ValueError("Scan coordinate count does not match measurement count")

		if data.kind == "image":
			if any(not np.all(np.isfinite(value)) for value in data.values):
				raise ValueError("Image data contains non-finite pixels")
			profiles = []
			if option in ("waterfall_x", "profile_x"):
				profiles = [np.sum(value, axis=0) for value in data.values]
			elif option in ("waterfall_y", "profile_y"):
				profiles = [np.sum(value, axis=1) for value in data.values]
			elif option in ("peak_x", "peak_y"):
				axis = 0 if option == "peak_x" else 1
				profiles = [
					np.sum(value - np.min(value), axis=axis)
					for value in data.values
				]
				y_values = np.asarray([np.argmax(profile) for profile in profiles])
				return PreparedPlot(
					"series", x_values, y_values,
					x_label=data.scan_label,
					y_label=f"{data.measurement_label} peak pixel "
					+ ("X" if option == "peak_x" else "Y"),
				)
			elif option == "intensity_sum":
				y_values = np.asarray([np.sum(value) for value in data.values])
				return PreparedPlot(
					"series", x_values, y_values,
					x_label=data.scan_label,
					y_label=f"{data.measurement_label} intensity sum",
				)
			elif option in ("rms_x", "rms_y"):
				axis = 0 if option == "rms_x" else 1
				profiles = [np.sum(value, axis=axis) for value in data.values]
				y_values = np.asarray(
					[_fwhm_approximation(profile) for profile in profiles]
				)
				return PreparedPlot(
					"series", x_values, y_values,
					x_label=data.scan_label,
					y_label=f"{data.measurement_label} approximate width [pixels]",
				)
			else:
				raise ValueError("This plot option is not supported for image data")
			kind = "waterfall" if option.startswith("waterfall") else "stack"
			return PreparedPlot(
				kind,
				x_values,
				traces=tuple(
					_finite_trace(profile, data.measurement_label)
					for profile in profiles
				),
				x_label=data.scan_label,
				y_label="Pixel index",
			)

		if data.kind == "scope":
			traces = tuple(
				_finite_trace(value, data.measurement_label)
				for value in data.values
			)
			if option == "waterfall":
				return PreparedPlot(
					"waterfall", x_values, traces=traces,
					x_label=data.scan_label, y_label="Sample index",
				)
			if option == "peak_index":
				y_values = np.asarray([np.argmax(trace) for trace in traces])
				y_label = f"{data.measurement_label} peak sample"
			elif option == "rms":
				y_values = np.asarray(
					[_fwhm_approximation(trace) for trace in traces]
				)
				y_label = f"{data.measurement_label} approximate width [samples]"
			elif option == "value_sum":
				y_values = np.asarray([np.sum(trace) for trace in traces])
				y_label = f"{data.measurement_label} value sum"
			else:
				raise ValueError("This plot option is not supported for scope data")
			return PreparedPlot(
				"series", x_values, y_values,
				x_label=data.scan_label, y_label=y_label,
			)

		if option in ("column_0", "column_1"):
			column = 0 if option == "column_0" else 1
			selected_values = []
			for value in data.values:
				if value.ndim != 2:
					raise ValueError(
						f"'{self.scanData.plotOptions.currentText()}' requires "
						"2D measurement data"
					)
				if value.shape[1] <= column:
					raise ValueError(
						f"Measurement data has no column {column}"
					)
				selected_values.append(value[:, column])
		else:
			selected_values = [value.reshape(-1) for value in data.values]

		if option == "full_trace" or option in ("column_0", "column_1"):
			trace_x = []
			trace_y = []
			for scan_value, value in zip(x_values, selected_values):
				finite_values = value[np.isfinite(value)]
				trace_x.extend([scan_value] * len(finite_values))
				trace_y.extend(finite_values)
			if not trace_y:
				raise ValueError("Measurement data contains no finite samples")
			return PreparedPlot(
				"series",
				np.asarray(trace_x),
				np.asarray(trace_y),
				x_label=data.scan_label,
				y_label=data.measurement_label,
			)

		reduced_values = []
		errors = []
		for value in selected_values:
			finite_values = value[np.isfinite(value)]
			if finite_values.size == 0:
				raise ValueError(
					f"Measurement '{data.measurement_label}' contains no finite samples"
				)
			if option == "maximum":
				reduced_values.append(np.max(finite_values))
			elif option == "average_error":
				reduced_values.append(np.mean(finite_values))
				errors.append(np.std(finite_values))
			else:
				raise ValueError("This plot option is not supported for scalar data")
		return PreparedPlot(
			"series",
			x_values,
			np.asarray(reduced_values),
			np.asarray(errors) if errors else None,
			x_label=data.scan_label,
			y_label=data.measurement_label,
		)

	def _render_plot(self, prepared, option_label):
		plot_widget = self._selected_plot_panel()
		axes = plot_widget.plotobject.axes
		artists = []
		fit_artist = None
		scan_mesh = None
		color = self.scanData.plotColor.currentText()
		cmap = self.scanData.cmap.currentText()
		flipped = plot_widget.flipAxesButton.isChecked()
		x_label = prepared.y_label if flipped else prepared.x_label
		y_label = prepared.x_label if flipped else prepared.y_label
		if prepared.kind == "series":
			if prepared.y_values is None:
				raise ValueError("Plot has no series values")
			x_values = prepared.y_values if flipped else prepared.x_values
			y_values = prepared.x_values if flipped else prepared.y_values
			fit_artist = axes.scatter(
				x_values,
				y_values,
				color=color,
			)
			artists.append(fit_artist)
			if prepared.y_errors is not None:
				if prepared.y_errors.shape != prepared.y_values.shape:
					raise ValueError("Error values do not match the plotted data")
				if flipped:
					errorbar = axes.errorbar(
						x_values,
						y_values,
						xerr=prepared.y_errors,
						color=color,
						fmt="none",
						capsize=3,
					)
				else:
					errorbar = axes.errorbar(
						x_values,
						y_values,
						yerr=prepared.y_errors,
						color=color,
						fmt="none",
						capsize=3,
					)
				artists.extend(errorbar.lines[1])
				artists.extend(errorbar.lines[2])
		else:
			lengths = {len(trace) for trace in prepared.traces}
			if not prepared.traces:
				raise ValueError("No traces are available to plot")
			if len(lengths) != 1:
				raise ValueError(
					"Traces have different lengths; select a compatible dataset "
					"or step"
				)
			matrix = np.vstack(prepared.traces)
			if not np.all(np.isfinite(matrix)):
				raise ValueError("Trace data contains non-finite samples")
			if prepared.kind == "waterfall":
				if len(prepared.x_values) != matrix.shape[0]:
					raise ValueError(
						"Scan coordinate count does not match the waterfall rows"
					)
				order, scan_edges = _scan_coordinate_edges(prepared.x_values)
				matrix = matrix[order]
				sample_edges = np.arange(matrix.shape[1] + 1) - 0.5
				cmap = self.scanData.cmap.currentText()
				if flipped:
					artist = axes.pcolormesh(
						sample_edges,
						scan_edges,
						matrix,
						shading="flat",
						cmap=cmap,
					)
				else:
					artist = axes.pcolormesh(
						scan_edges,
						sample_edges,
						matrix.T,
						shading="flat",
						cmap=cmap,
					)
				scan_mesh = (
					matrix,
					scan_edges,
					sample_edges,
					cmap,
					flipped,
				)
				artists.append(artist)
			else:
				segments = []
				if len(prepared.x_values) != matrix.shape[0]:
					raise ValueError(
						"Scan coordinate count does not match the profile rows"
					)
				offsets = _centered_profile_offsets(
					prepared.x_values,
					matrix,
				)
				for scan_value, trace, offset in zip(
					prepared.x_values, matrix, offsets
				):
					if flipped:
						segments.append(
							np.column_stack((
								np.arange(trace.size),
								scan_value + offset,
							))
						)
					else:
						segments.append(
							np.column_stack((
								scan_value + offset,
								np.arange(trace.size),
							))
						)
				artist = LineCollection(segments, colors=color, linewidths=1.2)
				axes.add_collection(artist)
				artists.append(artist)

		artist_group = PlotArtistGroup(
			artists,
			fit_artist=fit_artist,
			scan_mesh=scan_mesh,
		)
		row = plot_widget.addPlot(
			artist_group,
			fit_enabled=fit_artist is not None,
		)
		plot_widget.plotlist.append(artist_group)
		plot_widget.plotTable.setCellWidget(row, 0, pyqt.QLabel("DATA"))
		plot_widget.plotTable.setCellWidget(row, 1, pyqt.QLabel(option_label))
		plot_widget.plotTable.setCellWidget(
			row, 2,
			pyqt.QLabel(
				cmap
				if prepared.kind == "waterfall"
				else color
			),
		)
		plot_widget.plotTable.setCellWidget(
			row, 3, pyqt.QLabel(x_label)
		)
		plot_widget.plotTable.setCellWidget(
			row, 4, pyqt.QLabel(y_label)
		)
		axes.set_xlabel(x_label)
		axes.set_ylabel(y_label)
		axes.set_title(
			f"{prepared.y_label} vs {prepared.x_label}",
			pad=12,
		)
		plot_widget.plotobject.apply_plot_style(
			show_grid=prepared.kind == "series"
		)
		axes.autoscale()
		plot_widget.plotobject.draw_idle()

	def plot(self):
		if not self.scanData.readyToPlot:
			QMessageBox.warning(self, "Unable to Plot", "Choose a scan and measurement parameter")
			return
		try:
			data = self._load_normalized_data()
			prepared = self._prepare_plot(data)
			self._render_plot(
				prepared,
				self.scanData.plotOptions.currentText(),
			)
		except (KeyError, IndexError, TypeError, ValueError, OSError) as error:
			QMessageBox.warning(self, "Unable to Plot", str(error))