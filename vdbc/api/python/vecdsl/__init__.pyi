"""The vecdsl package (stub): the VDBC API lives in vecdsl.vdbc, the asynchronous facade in vecdsl.aio, the Driver SPI
in vecdsl.spi."""

from . import aio as aio
from . import spi as spi
from . import vdbc as vdbc
from .vdbc import JsonLinesRecorder as JsonLinesRecorder
