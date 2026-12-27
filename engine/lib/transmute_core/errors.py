"""Error hierarchy shared by every TRANSMUTE engine and CLI.

Every error carries:

* ``code`` - a stable, machine-readable identifier (used in ``--json`` output
  and by the future QML front-end; never change an existing code).
* ``exit_code`` - the process exit status a CLI should use.
* ``hint`` - an optional human-oriented suggestion.

Engines raise these; CLIs and GUIs decide how to present them.
"""

from __future__ import annotations

from enum import IntEnum
from typing import Any


class ExitCode(IntEnum):
    OK = 0
    FAILURE = 1
    USAGE = 2
    INVALID_INPUT = 3
    INCOMPATIBLE = 4
    DEPENDENCY_MISSING = 5
    IO_ERROR = 6
    EXTERNAL_TOOL_FAILED = 7
    CANCELLED = 130


class TransmuteError(Exception):
    """Base class for all expected, user-facing errors."""

    code: str = "error"
    exit_code: ExitCode = ExitCode.FAILURE

    def __init__(self, message: str, *, hint: str | None = None, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        #: JSON-serialisable structured context (e.g. exit status, bounded stderr tail).
        self.details = dict(details) if details else {}

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.hint:
            data["hint"] = self.hint
        if self.details:
            data["details"] = self.details
        return data


class UsageError(TransmuteError):
    code = "usage"
    exit_code = ExitCode.USAGE


class InvalidInputError(TransmuteError):
    code = "invalid_input"
    exit_code = ExitCode.INVALID_INPUT


class InputTooLargeError(InvalidInputError):
    """Input exceeds a documented size bound (stable code: ``input_too_large``)."""

    code = "input_too_large"


class EncryptedDocumentError(InvalidInputError):
    """The document is password-protected (stable code: ``encrypted_document``)."""

    code = "encrypted_document"


class NoExtractableTextError(InvalidInputError):
    """A PDF has no text layer to extract, e.g. scanned pages (stable code:
    ``no_extractable_text``). OCR is not offered."""

    code = "no_extractable_text"


class EncryptedArchiveError(InvalidInputError):
    """The archive (or some of its entries) is password-protected; TRANSMUTE
    does not decrypt (stable code: ``encrypted_archive``)."""

    code = "encrypted_archive"


class PasswordRequiredError(InvalidInputError):
    """The archive is password-protected and no password was given (stable
    code: ``password_required``)."""

    code = "password_required"


class IncorrectPasswordError(InvalidInputError):
    """The password does not open the archive (stable code:
    ``incorrect_password``). The password is never included."""

    code = "incorrect_password"


class ConfirmationRequiredError(UsageError):
    """The request would weaken protection (e.g. write an encrypted archive's
    contents without encryption) and needs an explicit confirmation (stable
    code: ``confirmation_required``)."""

    code = "confirmation_required"


class UnsafeArchiveError(InvalidInputError):
    """An archive entry would land outside its folder (absolute path, ``..``,
    a link pointing outside) or is a device/FIFO/socket (stable code:
    ``unsafe_archive``). Nothing is extracted or converted."""

    code = "unsafe_archive"


class InsufficientSpaceError(TransmuteError):
    """Not enough free space (or above TRANSMUTE's size limit) for the
    unpacked result (stable code: ``insufficient_space``)."""

    code = "insufficient_space"
    exit_code = ExitCode.IO_ERROR


class InternalError(TransmuteError):
    """An unexpected bug, reported without a traceback (``TRANSMUTE_DEBUG=1`` shows it)."""

    code = "internal_error"
    exit_code = ExitCode.FAILURE


class IncompatibleError(TransmuteError):
    """Two things cannot be converted into one another (e.g. length -> mass)."""

    code = "incompatible"
    exit_code = ExitCode.INCOMPATIBLE


class StreamCopyIncompatibleError(IncompatibleError):
    """The target container cannot hold the source's encoded streams as they
    are, so copying them (remuxing) is impossible without re-encoding."""

    code = "stream_copy_incompatible"


class DependencyMissingError(TransmuteError):
    code = "dependency_missing"
    exit_code = ExitCode.DEPENDENCY_MISSING


class OutputExistsError(TransmuteError):
    code = "output_exists"
    exit_code = ExitCode.IO_ERROR


class FileAccessError(TransmuteError):
    code = "file_access"
    exit_code = ExitCode.IO_ERROR


class CommandConflictError(TransmuteError):
    """A file TRANSMUTE would create for the user (the ``transmute-files``
    terminal link) already exists and belongs to something else; it is
    left unchanged (M6A)."""

    code = "command_conflict"
    exit_code = ExitCode.IO_ERROR


class ExternalToolError(TransmuteError):
    code = "external_tool_failed"
    exit_code = ExitCode.EXTERNAL_TOOL_FAILED


class NotSupportedError(TransmuteError):
    code = "not_supported"
    exit_code = ExitCode.INCOMPATIBLE


# --- Execution (Milestone 1A) -------------------------------------------------


class CapabilityError(TransmuteError):
    """A required capability (tool, decoder, encoder, policy) could not be established."""

    code = "capability_unavailable"
    exit_code = ExitCode.DEPENDENCY_MISSING


class InputChangedError(TransmuteError):
    """The input no longer matches the file that was validated when the job was prepared."""

    code = "input_changed"
    exit_code = ExitCode.IO_ERROR


class ToolTimeoutError(TransmuteError):
    code = "timeout"
    exit_code = ExitCode.EXTERNAL_TOOL_FAILED


class JobCancelledError(TransmuteError):
    code = "cancelled"
    exit_code = ExitCode.CANCELLED


class VerificationError(TransmuteError):
    """The tool's output failed post-conversion verification."""

    code = "verification_failed"
    exit_code = ExitCode.EXTERNAL_TOOL_FAILED


class PublishError(TransmuteError):
    """The verified output could not be published without risking an overwrite."""

    code = "publish_failed"
    exit_code = ExitCode.IO_ERROR


class LaunchError(TransmuteError):
    """The trusted launcher could not start the tool; the tool was not executed
    (or, for an exec failure, did not start)."""

    code = "launch_failed"
    exit_code = ExitCode.FAILURE


class ResourceLimitError(LaunchError):
    """Required process limits could not be applied; the tool was not executed."""

    code = "resource_limit_failed"


class ExecutableChangedError(LaunchError):
    """The executable at launch time is not the one whose identity was verified."""

    code = "executable_changed"
    exit_code = ExitCode.DEPENDENCY_MISSING


class TerminationUncertainError(TransmuteError):
    """The tool's process tree could not be shown to have ended (e.g. a
    descendant escaped the process group and held its pipes open)."""

    code = "termination_uncertain"
    exit_code = ExitCode.EXTERNAL_TOOL_FAILED


class DestinationChangedError(TransmuteError):
    """The output directory no longer matches the verified directory."""

    code = "destination_changed"
    exit_code = ExitCode.IO_ERROR


class BatchIncompleteError(TransmuteError):
    """Some files of a multi-file command failed (each file reports its own error)."""

    code = "batch_incomplete"
    exit_code = ExitCode.FAILURE


def exit_code_for(code: str) -> ExitCode:
    """Exit status belonging to a stable error ``code`` (``FAILURE`` if unknown)."""
    stack: list[type[TransmuteError]] = [TransmuteError]
    while stack:
        cls = stack.pop()
        if cls.code == code:
            return cls.exit_code
        stack.extend(cls.__subclasses__())
    return ExitCode.FAILURE
