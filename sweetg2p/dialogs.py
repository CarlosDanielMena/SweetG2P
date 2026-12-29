"""Desktop picker with a typed-path fallback in the web UI."""
from __future__ import annotations
import os
import sys
import subprocess
from pathlib import Path

def _native_file_dialog(mode: str, initial_path: str | None = None) -> str | None:
    """Launch a separate process so native dialogs own their GUI thread."""
    if mode not in ('open', 'legacy', 'import', 'directory'):
        raise ValueError('Unsupported file picker mode.')
    gtk = sys.platform.startswith('linux') and Path('/usr/bin/python3').is_file()
    if gtk and not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
        raise RuntimeError('No graphical desktop detected. Enter the full local path.')
    interpreter = '/usr/bin/python3' if gtk else sys.executable
    helper = Path(__file__).with_name('native_gtk_chooser.py' if gtk else 'native_tk_chooser.py')
    command = [interpreter, '-X', 'utf8', str(helper), '--mode', mode]
    if initial_path:
        command.extend(['--initial-path', str(Path(initial_path).expanduser())])
    try:
        result = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', errors='replace',
                                timeout=300, check=False)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError('The system file picker timed out.') from exc
    if gtk and result.returncode == 1 and not result.stderr.strip():
        return None  # GTK Cancel / window closed
    if result.returncode:
        raise RuntimeError('system file picker error: ' +
                           (result.stderr.strip()[:350] or 'unknown error'))
    selected = result.stdout.strip()
    if not selected:
        return None
    selected_path = Path(selected).expanduser().resolve()
    if mode == 'open' and (selected_path.suffix.casefold() != '.sgp' or not selected_path.is_file()):
        raise ValueError('Select a SweetG2P project file ending in .sgp.')
    if mode == 'import' and (not selected_path.is_file() or
                             (selected_path.name != 'Project.cfg' and selected_path.suffix.casefold() != '.zip')):
        raise ValueError('Select Project.cfg or a SweetG2P .zip package.')
    if mode == 'legacy' and (selected_path.name != 'Project.cfg' or not selected_path.is_file()):
        raise ValueError('Select the Project.cfg file of a SweetG2P project.')
    if mode == 'directory' and not selected_path.is_dir():
        raise ValueError('Select an existing parent directory.')
    return str(selected_path)
