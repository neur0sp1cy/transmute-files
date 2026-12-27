"""Passwords for archive jobs (M5A), kept out of everything that is printed,
logged, serialised or passed as arguments.

A :class:`Secret` wraps one password. Its ``repr``/``str`` are redacted, it
cannot be pickled or turned into JSON (``json.dumps`` raises), and the only
way out is :meth:`Secret.stdin_line`: the bytes a tool reads from its
password prompt on stdin (see ``ProcessSpec.stdin_data``). Passwords never go
into argv, environment variables, files, events, results or error messages.

Limitation: Python strings are immutable and garbage-collected, so a password
stays in the process's memory until the interpreter reuses that memory; the
CLI process ends right after its jobs. TRANSMUTE does not lock memory pages
(a password can reach swap).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from transmute_core.errors import UsageError

MAX_LENGTH = 1024


class Secret:
    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        if not isinstance(value, str) or value == "":
            raise UsageError("the password is empty")
        if "\n" in value or "\r" in value or "\x00" in value:
            raise UsageError("the password cannot contain line breaks or NUL characters")
        if len(value.encode("utf-8")) > MAX_LENGTH:
            raise UsageError(f"the password is longer than {MAX_LENGTH} bytes")
        self._value = value

    def stdin_line(self) -> bytes:
        """The password followed by a newline, for a tool's stdin prompt."""
        return self._value.encode("utf-8") + b"\n"

    def is_ascii(self) -> bool:
        return self._value.isascii()

    def matches(self, other: Secret) -> bool:
        import hmac
        return hmac.compare_digest(self._value.encode("utf-8"), other._value.encode("utf-8"))

    def __repr__(self) -> str:
        return "Secret(***)"

    __str__ = __repr__

    def __reduce__(self) -> Any:
        raise TypeError("a Secret cannot be pickled")

    def __eq__(self, other: object) -> bool:  # never compare by value implicitly
        return self is other

    __hash__ = object.__hash__


@dataclass(frozen=True)
class ArchiveSecrets:
    """The passwords of one archive job. ``password`` opens inputs (unless
    ``per_input`` has one for that path); ``new_password`` encrypts the output."""

    password: Secret | None = field(default=None, repr=False)
    per_input: dict[str, Secret] = field(default_factory=dict, repr=False)
    new_password: Secret | None = field(default=None, repr=False)
    encrypt_names: bool = True
    allow_unencrypted: bool = False

    def for_input(self, path: str) -> Secret | None:
        return self.per_input.get(path, self.password)

    def __repr__(self) -> str:
        return (f"ArchiveSecrets(password={'set' if self.password else 'none'}, per_input={len(self.per_input)}, "
                f"new_password={'set' if self.new_password else 'none'}, encrypt_names={self.encrypt_names}, "
                f"allow_unencrypted={self.allow_unencrypted})")


def parse_secrets_json(text: str) -> dict[str, Any]:
    """``--secrets-stdin``: one JSON object, ``{"password": "...",
    "passwords": {"<input as given>": "..."}, "new_password": "..."}``. Keys
    are optional; unknown keys are refused. Errors never echo the input."""
    import json
    try:
        data = json.loads(text)
    except ValueError:
        raise UsageError("--secrets-stdin expects one JSON object on stdin") from None
    if not isinstance(data, dict) or set(data) - {"password", "passwords", "new_password"}:
        raise UsageError("--secrets-stdin accepts only the keys password, passwords and new_password")
    out: dict[str, Any] = {}
    if data.get("password") not in (None, ""):
        out["password"] = Secret(str(data["password"]))
    if data.get("new_password") not in (None, ""):
        out["new_password"] = Secret(str(data["new_password"]))
    passwords = data.get("passwords") or {}
    if not isinstance(passwords, dict):
        raise UsageError("passwords must map input paths to passwords")
    out["per_input"] = {str(k): Secret(str(v)) for k, v in passwords.items() if v not in (None, "")}
    return out
