"""Read-only package resources and per-user diagnostic storage."""
import os
from pathlib import Path
import sys

PACKAGE_ROOT = Path(__file__).resolve().parent
CORE_ROOT = PACKAGE_ROOT / 'core'
STATIC = PACKAGE_ROOT / 'static'


def prepare_engine_imports():
	"""The standalone exporter and frozen-system stamps depend on exact engine bytes."""
	for stage in ('001_Corpus_Validation', '002_EM_Algorithm', '003_G2P_Rule_Format', '004_G2P_Rule_Engine'):
		path = str(CORE_ROOT / stage)
		if path not in sys.path:
			sys.path.insert(0, path)


def log_directory():
	if explicit := os.getenv('SWEETG2P_LOG_DIR'):
		return Path(explicit).expanduser().resolve()
	if sys.platform == 'win32':
		base = Path(os.getenv('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
	elif sys.platform == 'darwin':
		base = Path.home() / 'Library' / 'Logs'
	else:
		base = Path(os.getenv('XDG_STATE_HOME') or Path.home() / '.local' / 'state')
	return base / 'sweetg2p' / 'logs'
