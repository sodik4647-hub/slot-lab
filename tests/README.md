# Slot Lab — checks / проверка

These checks use a disposable loopback instance, temporary local files, and synthetic workshops. They never create bookings, read a real calendar, or contact anyone.

```sh
python3 -B -m unittest discover -s tests -p 'test_*.py' -v
```

Install Playwright only in the environment you use for browser tests, and select an existing Chromium executable. Tests do not install dependencies or browsers for the app.

```sh
SL_REQUIRE_BROWSER=1 SL_CHROMIUM=/path/to/chromium \
  python3 -B -m unittest discover -s tests -p 'test_*.py' -v
```

Without `SL_REQUIRE_BROWSER=1`, browser classes may be skipped if Chromium or Playwright is missing. A skip is not a pass. `SL_SERVER_PYTHON` can select an installed Python binary for tested server processes; `SL_SCREENSHOTS` can save synthetic browser screenshots. The timezone checks use system IANA data through `zoneinfo`; timezone behavior is derived using actual offsets, not a city abbreviation. Python versions and browsers that have not actually run the checks are not claimed verified.
