# -*- coding: utf-8 -*-
"""Local GTK3 file and directory picker for SweetG2P.

This runs as /usr/bin/python3 (the system interpreter), separately from the
SweetG2P virtualenv. It intentionally does not use Zenity's filter combo:
when navigating folders some Ubuntu/GTK combinations may show 'None'.

The same Gtk.FileChooserDialog implements both file-selection and
folder-selection, so every SweetG2P project operation uses a consistent
native dialog. Only file-selection installs a locked extension filter.

Requires Ubuntu packages python3-gi and gir1.2-gtk-3.0. The entry point
prints one selected absolute pathname to stdout, exits 1 on Cancel, and exits
2 on a missing GTK dependency or unexpected error. It never touches project
files; path validation remains in the main FastAPI server.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

FILTERS = {
    'open': ('Open SweetG2P project (.sgp)', ('*.sgp',)),
    'legacy': ('Import SweetG2P Project.cfg', ('Project.cfg',)),
    'import': ('Import Project Configuration', ('Project.cfg', '*.zip')),
    'directory': ('Choose parent directory for SweetG2P project', None),
}


def select_file(mode: str, initial_path: str | None = None) -> str | None:
    """Select a local file or folder using one native GTK3 dialog.

    For files, a single set_filter (without add_filter) keeps the extension
    filter fixed across directory changes. For folders, SELECT_FOLDER uses
    the same dialog class and deliberately has no file-extension filter.
    """
    import gi
    gi.require_version('Gtk', '3.0')
    from gi.repository import Gtk

    title, patterns = FILTERS[mode]
    is_directory = mode == 'directory'
    dialog = Gtk.FileChooserDialog(
        title=title,
        action=(Gtk.FileChooserAction.SELECT_FOLDER if is_directory
                else Gtk.FileChooserAction.OPEN),
    )
    dialog.add_buttons(
        Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
        Gtk.STOCK_OPEN, Gtk.ResponseType.ACCEPT,
    )
    dialog.set_default_response(Gtk.ResponseType.ACCEPT)
    dialog.set_select_multiple(False)
    dialog.set_local_only(True)
    dialog.set_show_hidden(False)

    if not is_directory:
        fixed_filter = Gtk.FileFilter()
        fixed_filter.set_name(title)
        for pattern in patterns:
            fixed_filter.add_pattern(pattern)
        # Critical: do NOT call dialog.add_filter(). That would make the
        # filter user-selectable and could reset to 'None' after navigation.
        dialog.set_filter(fixed_filter)

    if initial_path:
        path = Path(initial_path).expanduser()
        folder = path if path.is_dir() else path.parent
        if folder.is_dir():
            dialog.set_current_folder(str(folder))
            if path.is_file() and not is_directory:
                dialog.select_filename(str(path))

    try:
        response = dialog.run()
        if response == Gtk.ResponseType.ACCEPT:
            return dialog.get_filename()
        return None
    finally:
        dialog.destroy()


def main() -> int:
    parser = argparse.ArgumentParser(description='SweetG2P native GTK project chooser')
    parser.add_argument('--mode', required=True, choices=FILTERS.keys())
    parser.add_argument('--initial-path', default=None)
    args = parser.parse_args()
    try:
        filename = select_file(args.mode, args.initial_path)
    except (ImportError, ValueError) as exc:
        print('GTK file chooser not available. On Ubuntu install '
              '`sudo apt install python3-gi gir1.2-gtk-3.0`. '
              f'Details: {exc}', file=sys.stderr)
        return 2
    except Exception as exc:
        print(f'GTK file chooser error: {exc}', file=sys.stderr)
        return 2
    if filename is None:
        return 1
    print(filename)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
