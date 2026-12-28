"""vecdsl: the VDBC core for Python. The API is vecdsl.vdbc, the asynchronous facade vecdsl.aio, the Driver SPI
vecdsl.spi. The opt-in event recorder is vecdsl.JsonLinesRecorder (SPEC 13, item 5)."""

import sys

if sys.version_info < (3, 11):
    raise ImportError(
        "vecdsl requires Python 3.11 or later (VDBC 0.1 minimum host version); this is Python "
        + ".".join(str(part) for part in sys.version_info[:3])
    )

from . import aio as aio  # noqa: E402
from . import spi as spi  # noqa: E402
from . import vdbc as vdbc  # noqa: E402
from .vdbc import JsonLinesRecorder as JsonLinesRecorder  # noqa: E402  (SPEC 13, item 5)
