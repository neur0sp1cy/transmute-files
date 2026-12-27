"""Concrete backends. Each module wraps one external tool family."""

from transmute_files.backends.archive import ArchiveBackend
from transmute_files.backends.compress import CompressionBackend
from transmute_files.backends.ffmpeg import FFmpegBackend
from transmute_files.backends.imagemagick import ImageMagickBackend
from transmute_files.backends.libreoffice import LibreOfficeBackend
from transmute_files.backends.pandoc import PandocBackend
from transmute_files.backends.poppler import PopplerBackend
from transmute_files.backends.sevenzip import SevenZipBackend

__all__ = ["ArchiveBackend", "CompressionBackend", "FFmpegBackend", "ImageMagickBackend", "LibreOfficeBackend", "PandocBackend", "PopplerBackend", "SevenZipBackend"]
