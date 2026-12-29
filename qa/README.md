# Rule Refinement Assistant regression tests

Run from the repository root in a dedicated Python 3.11+ environment. To check the installed wheel, install it first and run the following commands. For a source checkout without a wheel, first run python -m pip install .

```sh
python -m pip install pytest httpx playwright
python -m playwright install chromium
python -I -m pytest -q tests qa
```

On Linux, Playwright may require system libraries. CI uses the --with-deps option. To use an existing compatible browser, set SWEETG2P_CHROMIUM to its absolute executable path.

The 15 regression cases in qa use small, temporary examples derived from the blank package template. Chromium runs the packaged interface with a FastAPI test client bridge, in-memory storage and an instrumented clipboard. This verifies the proposed text and UI state without touching a user's clipboard or projects. It does not exercise the native desktop clipboard or file chooser.
