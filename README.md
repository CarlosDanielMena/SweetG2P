# SweetG2P

A suite for linguist-guided grapheme-to-phoneme development.

Create pronunciation rules in Rulipop and check them against a reference corpus. Inspect alignments, discover candidate rules, refine contexts, review lexical exceptions and export a standalone transcriber. SweetG2P runs a local web application on your computer.

## Installation

Python 3.11 or later is required. A dedicated virtual environment is recommended. An existing compatible environment also works. The following instructions use the release candidate wheel from the distribution archive. Run them in the directory containing the wheel.

### Linux and macOS

```bash
python3 -m venv sweetg2p-env
source sweetg2p-env/bin/activate
python -m pip install ./sweetg2p-0.1.0rc1-py3-none-any.whl
sweetg2p
```

### Windows PowerShell

```powershell
py -m venv sweetg2p-env
.\sweetg2p-env\Scripts\Activate.ps1
python -m pip install .\sweetg2p-0.1.0rc1-py3-none-any.whl
sweetg2p
```

If activation is restricted, run the environment's executables directly.

```powershell
.\sweetg2p-env\Scripts\python.exe -m pip install .\sweetg2p-0.1.0rc1-py3-none-any.whl
.\sweetg2p-env\Scripts\sweetg2p.exe
```

From a source checkout, install with `python -m pip install .`. Once this version is published on PyPI, the equivalent installation command will be `python -m pip install sweetg2p==0.1.0rc1`.

## First session

1. Run `sweetg2p`. Your default browser opens a local page at http://127.0.0.1:8765/. Keep the terminal open.
2. Choose **File → New Project**. Select a writable parent folder and enter the project name and language. When a native picker is unavailable, enter the full local path. The default untitled session is temporary.
3. Enter graphemes and phonemes, one per line. For a small example, use graphemes a, c, o and phonemes a, k, o. Save the files.
4. Add these tab-separated rows to Corpus.cps.

```text
ca	k a
co	k o
```

5. Save the following instructions in G2P_Rules.rlp and click **Evaluate Rules**. Both examples should match.

```text
a -> a
c -> k
o -> o
```

Use the built-in Help Center to explore the assistants. Back up existing projects before trying a release candidate. Opening an existing project edits its files in place. Avoid editing the same project in two sessions.

To stop, save first and press Ctrl+C in the terminal. Closing the tab alone leaves the server running. The server binds only to IPv4 loopback. Keep it local and use trusted projects. This release is intended for one user.

## Launch options

```bash
sweetg2p --help
sweetg2p --no-browser --port 8766
sweetg2p --project "/path/to/Example/Example.sgp"
sweetg2p --em-workers 2 --rda-workers 2 --rra-workers 2
python -m sweetg2p
```

Use a different port and a separate project if a previous session is still busy. The GTK picker on Linux and Tk picker on Windows and macOS are optional. A browser with JavaScript enabled is required. Linux was tested locally. Native Windows and macOS installation and dialogs await verification.

On Linux, after a regular installation, run `sweetg2p --create-shortcut` to add a personal application menu entry. It opens a terminal for Ctrl+C and uses the installing environment. The command prints the file path. Delete that file before moving the environment or uninstalling. It does not replace a customized entry. No administrator privileges are needed.

Assistant performance logs go to the user's state directory on Linux, local application data on Windows or Library/Logs on macOS. Set SWEETG2P_LOG_DIR to choose a directory. Projects stay in the folders you select.

## Development

```bash
python -m pip install ".[test]" build twine
python -m pytest -q tests
python -m build
python -m twine check dist/*
```

The package contains a blank template and no experimental projects. The tests use temporary examples. The local API, desktop dialogs, jobs and metrics live in separate modules. The numbered engines are kept byte-for-byte for standalone export and evaluation provenance.

## License

Apache License 2.0. See LICENSE. Author Carlos Daniel Hernández Mena.
