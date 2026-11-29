# Calculon development rules

## Local checks

- Pass the paths of the tests that cover the change to `uv --no-cache run --offline --no-sync
  pytest`. For startup changes, include the relevant tests in `tests/test_entry.py` and
  `tests/test_ui.py`.
- Use the report when you need a before-and-after comparison. It compares local `HEAD` with the
  working tree and prints one Markdown table. Pass `--base REV` to compare with another local
  commit. Use `--suite-only` for test counts, suite time, and coverage, or `--startup-only` for
  launch timings. Run without either flag when you need all six rows.

  ```sh
  uv --no-cache run --offline --no-sync python -m scripts.dev_report
  ```

- The suite report uses the installed Coverage.py and measures line and branch coverage in the
  same test run. Suite time includes coverage collection. If Coverage.py is missing, run the
  relevant tests directly and mention that coverage was unavailable. Investigate coverage drops
  in the changed code.
- Time startup when a change can affect it. Run the report on a local Linux X11 desktop with
  `xprop` and `xwininfo`. It alternates fresh launches and times when the main window becomes
  visible. On first launch, it accepts a temporary sheets directory. Use `--suite-only` on a
  machine without an X11 desktop. Investigate repeatable slowdowns and include the table in
  your results.
- Regenerate the unit conversion table with `uv --no-cache run --offline --no-sync python -m
  scripts.make_unit_data` when Pint or the supported units change.

## Test speed

- Build on the existing fast tests and test logic without Qt when you can. For Qt tests, reuse
  `app`, `window_settings`, `window`, and `open_window` from `tests/conftest.py` as needed. Call
  `open_window(show=False)` if the test can run with the window hidden. Let the fixtures clean
  up the windows.
- Reuse an existing test if it already sets up the same case. Wait for the expected condition or
  signal. Avoid fixed sleeps, extra windows, repeated slow setup, and real network calls.
- Use `pytest --durations=15` on new or expanded tests when setup or teardown could be slow.
  Compare the affected tests with the base if they add noticeable time.
