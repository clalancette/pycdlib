import ctypes
import os
import re
import time

import pytest


def uses_deprecated(*api_names):
    """Mark a test as a caller of one or more deprecated APIs.

    Silences the DeprecationWarning that those APIs emit, and leaves
    the API name(s) as a literal grep target in the test source.  When
    a deprecated API is finally removed, grep tests/ for its name to
    find every test still on the old code path.
    """
    pattern = '|'.join(re.escape(name) for name in api_names)
    return pytest.mark.filterwarnings(
        rf'ignore:.*({pattern}) is deprecated:DeprecationWarning'
    )


def _tzset():
    """Make the C library re-read the TZ environment variable.

    time.tzset() only exists on Unix.  On Windows, time.localtime() goes
    through the Universal C Runtime, which has the same thing as _tzset().
    """
    if hasattr(time, 'tzset'):
        time.tzset()
    else:
        ctypes.CDLL('ucrtbase')._tzset()


# The timezones that tests can ask for, as the number of hours each one is
# ahead of UTC.  Abbreviations are used rather than region names like
# 'Asia/Tokyo' because an abbreviation always means the same offset, whereas a
# region changes its offset with daylight saving time.
_TZ_UTC_OFFSET_HOURS = {
    'UTC': 0,
    'EST': -5,   # Eastern Standard Time; America/New_York in the winter
    'JST': 9,    # Japan Standard Time; Asia/Tokyo
    'AEDT': 11,  # Australian Eastern Daylight Time; Australia/Sydney in the summer
}


@pytest.fixture
def set_tz():
    """Return a function that sets the process timezone for this test.

    pycdlib records local time, so any test that asserts on specific
    date fields has to pin the timezone to get the same answer everywhere.
    The function takes one of the abbreviations in _TZ_UTC_OFFSET_HOURS.
    The timezone is always set as a fixed offset from UTC, since that needs
    no timezone database and is the only form that both Unix and Windows
    understand.
    The original timezone is restored when the test finishes, pass or fail.
    """
    oldtz = os.environ.get('TZ')

    def _set(abbreviation):
        # A POSIX TZ string counts hours west of UTC, so the sign is flipped.
        # The name in it is arbitrary, but Windows insists on exactly three
        # letters, so the abbreviation itself cannot be used.
        os.environ['TZ'] = 'TST%+d' % (-_TZ_UTC_OFFSET_HOURS[abbreviation])
        _tzset()

    yield _set

    if oldtz is None:
        os.environ.pop('TZ', None)
    else:
        os.environ['TZ'] = oldtz
    _tzset()


def pytest_addoption(parser):
    parser.addoption('--runslow', action='store_true',
                     default=False, help='run slow tests')

def pytest_collection_modifyitems(config, items):
    if config.getoption('--runslow'):
        # --runslow given in cli: do not skip slow tests
        return
    skip_slow = pytest.mark.skip(reason='need --runslow option to run')
    for item in items:
        if 'slow' in item.keywords:
            item.add_marker(skip_slow)

def pytest_runtest_teardown(item):
    if 'tmpdir' in item.funcargs:
        tmpdir = item.funcargs['tmpdir']
        if tmpdir.check():
            tmpdir.remove()
