"""Optional desktop dialog, isolated so Tk runs on the main thread."""
import argparse
from pathlib import Path
import tkinter as tk
from tkinter import filedialog


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument('--mode', required=True)
	parser.add_argument('--initial-path', type=Path)
	args = parser.parse_args()
	root = tk.Tk()
	root.withdraw()
	options = {'parent': root}
	if path := args.initial_path:
		options['initialdir'] = str(path if path.is_dir() else path.parent)
	try:
		if args.mode == 'directory':
			result = filedialog.askdirectory(mustexist=True, **options)
		else:
			patterns = {'legacy': ('*.cfg',), 'open': ('*.sgp',), 'import': ('*.cfg', '*.zip')}
			result = filedialog.askopenfilename(filetypes=[('SweetG2P', patterns[args.mode]), ('All files', '*')], **options)
	finally:
		root.destroy()
	if result:
		print(result)
	return 0


if __name__ == '__main__':
	raise SystemExit(main())
