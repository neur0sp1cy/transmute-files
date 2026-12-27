"""Shared CLI plumbing: argparse that raises instead of exiting, and a common
human/JSON emitter so both products present results and errors identically.

JSON contract (consumed by the future Quickshell front-end)::

    {"ok": true,  "command": "...", "result": {...}}
    {"ok": false, "command": "...", "error": {"code": "...", "message": "...", "hint": "..."}}

JSON is always written to stdout, even for errors, so a GUI only has to parse
one stream. Human-readable errors go to stderr.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Callable, Sequence
from typing import Any, NoReturn, TextIO

from transmute_core.errors import ExitCode, InternalError, TransmuteError, UsageError


class ArgumentParser(argparse.ArgumentParser):
    """``argparse`` variant that raises :class:`UsageError` instead of exiting."""

    def error(self, message: str) -> NoReturn:
        raise UsageError(message, hint=f"run '{self.prog} --help' for usage")


JSON_HELP = "emit machine-readable JSON on stdout"


def add_json_flag(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """Add ``--json`` to the top-level parser and return a parent parser that
    adds it to subcommands too, so both ``prog --json cmd`` and ``prog cmd --json``
    work. The subcommand copy uses ``SUPPRESS`` so it never resets the global value."""
    parser.add_argument("--json", action="store_true", help=JSON_HELP)
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help=JSON_HELP)
    return parent


def emit_json(payload: dict[str, Any], stream: TextIO | None = None) -> None:
    stream = stream or sys.stdout
    json.dump(payload, stream, ensure_ascii=False, sort_keys=False)
    stream.write("\n")


def report_error(error: TransmuteError, *, prog: str, as_json: bool, command: str | None) -> int:
    if as_json:
        emit_json({"ok": False, "command": command, "error": error.to_dict()})
    else:
        print(f"{prog}: error: {error.message}", file=sys.stderr)
        if error.hint:
            print(f"{prog}: hint: {error.hint}", file=sys.stderr)
    return int(error.exit_code)


# A token that looks like a negative value rather than an option: "-1e3",
# "-1_000", "-.5", "-FF", "-0x1F". Used only to improve the usage-error hint.
_NEGATIVE_VALUE_LIKE = re.compile(r"^-(?:[0-9.]|(?:0[xXbBoO])?[0-9A-Fa-f_]+$)")


def _subcommands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in parser._actions:  # noqa: SLF001 - stable in all supported versions
        if isinstance(action, argparse._SubParsersAction):  # noqa: SLF001
            return dict(action.choices)
    return {}


def _option_strings(parser: argparse.ArgumentParser) -> set[str]:
    found = {opt for action in parser._actions for opt in action.option_strings}  # noqa: SLF001
    for sub in _subcommands(parser).values():
        found |= _option_strings(sub)
    return found


def _guess_command(parser: argparse.ArgumentParser, args: Sequence[str]) -> str | None:
    names = _subcommands(parser)
    for token in args:
        if token == "--":
            return None
        if token in names:
            return token
    return None


def _negative_value_hint(parser: argparse.ArgumentParser, args: Sequence[str], command: str | None) -> str | None:
    known = _option_strings(parser)
    for token in args:
        if token == "--":
            return None
        if token not in known and _NEGATIVE_VALUE_LIKE.match(token):
            where = f"{parser.prog} {command} [options] -- {token} ..." if command else f"{parser.prog} COMMAND -- {token}"
            return f"{token!r} was read as an option; put '--' before values that start with '-': {where}"
    return None


def run_cli(
    prog: str,
    build_parser: Callable[[], ArgumentParser],
    argv: Sequence[str] | None,
) -> int:
    """Parse ``argv`` and dispatch to ``args.handler(args) -> int``.

    Error contract: every failure returns a non-zero exit code. With
    ``--json`` anywhere on the command line (before a ``--`` separator), the
    error is a JSON envelope on stdout - including usage errors and a missing
    command. Without it, errors are ``prog: error:`` lines on stderr.
    ``--help``/``--version`` always print human-readable text. Unexpected
    exceptions become ``internal_error`` without a traceback unless
    ``TRANSMUTE_DEBUG=1`` is set.
    """
    args_list = list(sys.argv[1:] if argv is None else argv)
    options_part = args_list[: args_list.index("--")] if "--" in args_list else args_list
    wants_json = "--json" in options_part
    parser = build_parser()
    command = _guess_command(parser, args_list)
    try:
        args = parser.parse_args(args_list)
        command = getattr(args, "command", None) or command
        wants_json = bool(getattr(args, "json", wants_json))
        handler = getattr(args, "handler", None)
        if handler is None:
            if not wants_json:
                parser.print_help(sys.stderr)
            raise UsageError("no command given", hint=f"run '{prog} --help' for usage")
        return int(handler(args))
    except UsageError as exc:
        hint = _negative_value_hint(parser, args_list, command)
        if hint:
            exc.hint = hint
        return report_error(exc, prog=prog, as_json=wants_json, command=command)
    except TransmuteError as exc:
        return report_error(exc, prog=prog, as_json=wants_json, command=command)
    except SystemExit as exc:  # --help / --version
        return int(exc.code or 0) if isinstance(exc.code, int) else 0
    except KeyboardInterrupt:
        return int(ExitCode.CANCELLED)
    except BrokenPipeError:
        return int(ExitCode.FAILURE)
    except Exception as exc:  # noqa: BLE001 - last-resort guard for front-ends
        if os.environ.get("TRANSMUTE_DEBUG") == "1":
            raise
        error = InternalError(
            f"internal error: {type(exc).__name__}",
            hint="this is a bug; re-run with TRANSMUTE_DEBUG=1 to see the traceback",
        )
        return report_error(error, prog=prog, as_json=wants_json, command=command)
