![SweetG2P](https://raw.githubusercontent.com/CarlosDanielMena/SweetG2P/main/sweetg2p/static/sweetg2p-logo.png)

# SweetG2P

**A Suite for Linguist-Guided Grapheme-to-Phoneme Development**

[![Package checks](https://github.com/CarlosDanielMena/SweetG2P/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/CarlosDanielMena/SweetG2P/actions/workflows/test.yml)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-1769aa)
[![Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-16705a)](https://github.com/CarlosDanielMena/SweetG2P/blob/main/LICENSE)

Write pronunciation rules in **Rulipop**, try them on individual words and measure their effect on a reference corpus. SweetG2P runs locally in your browser. You define the inventories, review the evidence and decide which changes to keep.

![Project_01 in SweetG2P. The Rulipop editor contains three rules and Quick G2P transcribes cacao as k a k a o.](https://raw.githubusercontent.com/CarlosDanielMena/SweetG2P/main/docs/images/quick-g2p.webp)

[Install](#install) · [Try cacao](#try-cacao) · [Evaluate rules](#evaluate-rules) · [Troubleshooting](#troubleshooting) · [Development](#development)

## Install

Use Python 3.11 or later and a browser with JavaScript enabled. A dedicated virtual environment is recommended. If you already have a compatible environment, skip the creation and activation steps.

### Linux and macOS

```bash
python3 -m venv sweetg2p-env
source sweetg2p-env/bin/activate
```

### Windows PowerShell

```powershell
py -3.12 -m venv sweetg2p-env
.\sweetg2p-env\Scripts\Activate.ps1
```

Replace `-3.12` with your installed Python version if needed. If activation is restricted, use `.\sweetg2p-env\Scripts\python.exe` and `.\sweetg2p-env\Scripts\sweetg2p.exe` directly.

### Choose one installation method

**GitHub** · Install the current main branch with Git available on your PATH.

```bash
python -m pip install "git+https://github.com/CarlosDanielMena/SweetG2P.git@main"
```

**PyPI** · Once the release candidate is published, install that exact version with the following command.

```bash
python -m pip install sweetg2p==0.1.0rc1
```

From a local checkout, use `python -m pip install .` in the repository root.

### Start SweetG2P

```bash
python -m pip check
sweetg2p
```

Keep the terminal open. The browser should open at [127.0.0.1:8765](http://127.0.0.1:8765/). The initial untitled workspace is temporary. Choose **File → Save Project As…** to keep your work before stopping the server with **Ctrl+C**. Closing a browser tab leaves the server running.

## Try cacao

This example uses three simple rules. Quick G2P works without a corpus or EM training.

1. Choose **File → New Project…**. Select a writable parent folder and name the project `Project_01`.
2. In **Project Files**, open each file below, enter the corresponding lines and click **Save File** after each edit. Use one symbol per line in both inventories.

**Graphemes.grp**

```text
a
c
o
```

**Phonemes.phn**

```text
a
k
o
```

**G2P_Rules.rlp**

```text
a -> a
c -> k
o -> o
```

3. Open **Corpus Words**, type `cacao` in **Quick G2P** and click **Transcribe**.

Expected result · **cacao → k a k a o** · **OK**

Both occurrences of `c` produce `k`. These rules cover this example only. To check that the project was saved, restart SweetG2P, choose **File → Open Project…** and open `Project_01.sgp`.

## Evaluate rules

Enter the following lines in `Corpus.cps`. Separate each word from its reference transcription with a single tab. Separate phonemes with spaces.

```text
ca	k a
cacao	k a k a o
co	k o
```

Save the file, click **Validate Corpus** and then **Evaluate Rules**. With the three rules above, all three words should match. This checks the setup on known examples. Use separate held-out data to measure generalization.

| Goal | Where to start |
| --- | --- |
| Inspect spelling and sound correspondences | Train EM, then inspect EM Mappings |
| Check which rules apply and where | Rule Evaluation and Rulipop Rule Evidence |
| Find candidate rules | Rule Discovery Assistant |
| Reduce transcription errors or generalize contexts | Rule Refinement Assistant |
| Resolve conflicts or simplify rules | Rule Set Maintenance Assistant |
| Review word-specific pronunciations | Lexical Exceptions Assistant |
| Use the resulting system outside the editor | Export G2P Transcriber |

The built-in Help Center explains the assistants and their evidence. Back up existing projects before trying a release candidate. Opening a project edits its files in place. Use separate projects for concurrent sessions.

## Troubleshooting

- **Empty inventory** · Save both inventories before transcribing. Blank lines and comments do not count as symbols.
- **Browser did not open** · Visit the local URL printed in the terminal. If the port is busy, run `sweetg2p --port 8766`.
- **Command not found** · Activate the installation environment or run `python -m sweetg2p` with its interpreter.
- **No native file dialog** · Enter the full local path. GTK on Linux and Tk on Windows and macOS are optional.

## Launch options

```bash
sweetg2p --help
sweetg2p --no-browser --port 8766
sweetg2p --project "/path/to/Project_01/Project_01.sgp"
sweetg2p --em-workers 2 --rda-workers 2 --rra-workers 2
```

On Linux, run `sweetg2p --create-shortcut` after installation to add a personal application menu entry. It opens a terminal and uses the installing environment. Remove the printed desktop entry before moving or deleting the environment.

The server binds to IPv4 loopback for local, single-user work. Open only trusted projects. Assistant performance logs use the per-user state directory on Linux, local application data on Windows or Library/Logs on macOS. Set `SWEETG2P_LOG_DIR` to choose another directory.

## Development

Run these commands in a fresh environment from the repository root.

```bash
python -m pip install ".[test]" build twine
python -m pytest -q tests
python -m build
python -m twine check --strict dist/*
```

See the [browser test instructions](https://github.com/CarlosDanielMena/SweetG2P/blob/main/qa/README.md) for additional checks. The CI matrix covers Python 3.11–3.13 on Ubuntu, Windows and macOS. Manual desktop validation has been performed on Ubuntu. Native dialogs on Windows and macOS still need manual verification.

## License

[Apache License 2.0](https://github.com/CarlosDanielMena/SweetG2P/blob/main/LICENSE) · Carlos Daniel Hernández Mena
