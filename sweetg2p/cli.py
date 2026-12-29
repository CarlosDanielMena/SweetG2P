"""Local-only entry point for pip, python -m and the Linux menu."""
import argparse
import multiprocessing
import os
from pathlib import Path
import sys
import webbrowser

from sweetg2p import __version__


def main(argv=None):
	multiprocessing.freeze_support()
	parser = argparse.ArgumentParser(description="SweetG2P local browser application")
	parser.add_argument('--version', action='version', version=f'SweetG2P {__version__}')
	parser.add_argument('--project', type=Path, help='Open an existing .sgp or Project.cfg in place.')
	parser.add_argument('--port', type=int, default=8765)
	parser.add_argument('--no-browser', action='store_true', help='Print the URL without opening a browser.')
	parser.add_argument('--create-shortcut', action='store_true', help='Install a Linux application menu entry and exit.')
	for key in ('em','rda','rra'):
		parser.add_argument(f'--{key}-workers', help='auto or a positive integer (1 for sequential).')
	args = parser.parse_args(argv)
	if args.create_shortcut:
		if not sys.platform.startswith('linux'):
			parser.error('Menu shortcuts are currently supported on Linux only.')
		from sweetg2p.shortcut import install
		try:
			print(install())
		except (OSError, ValueError) as exc:
			parser.error(str(exc))
		return 0
	for key in ('em','rda','rra'):
		value = getattr(args, key + '_workers')
		if value is not None:
			if value != 'auto' and (not value.isdecimal() or int(value) < 1):
				parser.error(f'--{key}-workers must be auto or a positive integer')
			os.environ[f'SWEETG2P_{key.upper()}_WORKERS'] = value
	if not 1024 <= args.port <= 65535:
		parser.error('--port must be between 1024 and 65535')
	import uvicorn
	from sweetg2p.server import create_app
	try:
		app = create_app(args.project)
	except (OSError, ValueError) as exc:
		parser.error(str(exc))
	url = f'http://127.0.0.1:{args.port}/'

	class LocalServer(uvicorn.Server):
		async def startup(self, sockets=None):
			await super().startup(sockets=sockets)
			if not self.started:
				return
			print(f'SweetG2P {__version__}  {url}', flush=True)
			if args.project is None:
				print('Temporary workspace. Use File > Save Project As before stopping.')
			print('Press Ctrl+C in this terminal to stop the server.', flush=True)
			if not args.no_browser:
				import threading
				threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()

	config = uvicorn.Config(app, host='127.0.0.1', port=args.port, access_log=False)
	server = LocalServer(config)
	try:
		server.run()
	except KeyboardInterrupt:
		return 0
	return 0 if server.started else 1
