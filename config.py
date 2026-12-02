import os

def setup_epics_env(epics_address):
	"""Sets up EPICS environment variables for CLARA."""
	if epics_address is None:
		epics_address = os.environ.get("EPICS_CA_ADDR_LIST", "")
	epics_address = str(epics_address).strip()
	os.environ["EPICS_CA_ADDR_LIST"] = epics_address
	os.environ["EPICS_CA_AUTO_ADDR_LIST"] = "NO"
	global EPICS_IP_LIST
	EPICS_IP_LIST = epics_address


EPICS_IP_LIST = os.environ.get("EPICS_CA_ADDR_LIST")
setup_epics_env(EPICS_IP_LIST)


def apply_epics_address_list(epics_address):
	"""Apply an address list and recreate the PyEPICS Channel Access context."""
	epics_address = str(epics_address).strip()
	if not epics_address:
		raise ValueError("Enter at least one EPICS address.")

	previous_address = os.environ.get("EPICS_CA_ADDR_LIST")
	previous_auto_address = os.environ.get("EPICS_CA_AUTO_ADDR_LIST")
	setup_epics_env(epics_address)
	try:
		from epics import ca

		ca.clear_cache()
	except Exception:
		if previous_address is None:
			os.environ.pop("EPICS_CA_ADDR_LIST", None)
		else:
			os.environ["EPICS_CA_ADDR_LIST"] = previous_address
		if previous_auto_address is None:
			os.environ.pop("EPICS_CA_AUTO_ADDR_LIST", None)
		else:
			os.environ["EPICS_CA_AUTO_ADDR_LIST"] = previous_auto_address
		global EPICS_IP_LIST
		EPICS_IP_LIST = previous_address
		raise
MACHINE_REAL = True
SCAN_WAIT_TIME = 1
