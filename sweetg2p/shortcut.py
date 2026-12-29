"""Opt-in, user-local Linux launcher. Keep the terminal for Ctrl+C."""
import os
from pathlib import Path
import sys
from sweetg2p.paths import STATIC


def install():
	data = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share')
	if not data.is_absolute():
		raise ValueError('XDG_DATA_HOME must be absolute.')
	desktop = data / 'applications' / 'sweetg2p.desktop'
	python = sys.executable
	icon = str(STATIC / 'sweetg2p-icon.png')
	if any(c in python + icon for c in '\n\r\t\\`"$'):
		raise ValueError('Unsupported path for a menu entry. Use the sweetg2p command.')
	body = f'''[Desktop Entry]
Type=Application
Name=SweetG2P
Comment=Linguist-guided grapheme-to-phoneme development
Exec="{python.replace('%','%%')}" -I -m sweetg2p
Icon={icon}
Terminal=true
Categories=Education;
'''
	desktop.parent.mkdir(parents=True, exist_ok=True)
	if desktop.is_file() and not desktop.is_symlink() and desktop.read_text(encoding='utf8') == body:
		return desktop
	with desktop.open('x', encoding='utf8') as stream:
		stream.write(body)
	return desktop
