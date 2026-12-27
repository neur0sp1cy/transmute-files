"""The file-conversion backend contract.

A *backend* wraps one external tool family (FFmpeg, ImageMagick, ...). It is
responsible for three things, all of which are side-effect free:

1. **Declaring capabilities** - which (source format -> target format) pairs
   it can handle in principle (:meth:`Backend.capabilities`).
2. **Declaring requirements** - which executables it needs
   (:attr:`Backend.requirements`). Detection is delegated to a
   :class:`ToolEnvironment` so tests can inject a fake one.
3. **Planning** - turning a :class:`ConversionRequest` into a
   :class:`ConversionPlan`: an ordered list of argv vectors plus the output
   path. Plans are pure data, so they can be shown as a dry run, serialised
   to a worker process, and unit-tested without the tool installed.

Execution (spawning processes, progress parsing, cancellation, atomic
finalisation of the output) belongs to a separate job runner (Milestone 1+),
not to backends.
"""

from __future__ import annotations

import abc
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from transmute_core.errors import NotSupportedError, UsageError
from transmute_core.process import ToolInfo, find_tool
from transmute_files.formats import FileFormat


@dataclass(frozen=True)
class Requirement:
    """An executable a backend needs. ``package_hint`` is an *informational*
    Arch package name shown to the user; TRANSMUTE never installs it."""

    tool: str
    purpose: str
    package_hint: str | None = None
    optional: bool = False


@dataclass(frozen=True)
class Capability:
    source: str  # format id
    target: str  # format id
    backend: str  # backend id
    notes: str | None = None


@dataclass(frozen=True)
class ConversionRequest:
    """A validated request. ``source`` must be the canonical path returned by
    :func:`transmute_core.paths.resolve_input_file`; ``output`` must be built
    from a canonical directory. Backends pass these paths through unchanged."""

    source: Path
    source_format: FileFormat
    target_format: FileFormat
    output: Path
    options: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.source.is_absolute() or not self.output.is_absolute():
            raise UsageError("ConversionRequest paths must be canonical absolute paths")


@dataclass(frozen=True)
class CommandStep:
    argv: tuple[str, ...]
    description: str


@dataclass(frozen=True)
class ConversionPlan:
    """A dry-run description of what *would* run.

    ``execution_verified`` is always ``False`` in Milestone 0: a plan is not a
    statement that running it is safe. ``warnings`` lists known limitations
    that a future runner must address before executing.
    """

    backend: str
    request: ConversionRequest
    steps: tuple[CommandStep, ...]
    warnings: tuple[str, ...] = ()
    execution_verified: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "source": str(self.request.source),
            "source_format": self.request.source_format.id,
            "target_format": self.request.target_format.id,
            "output": str(self.request.output),
            "steps": [{"argv": list(s.argv), "description": s.description} for s in self.steps],
            "execution_verified": self.execution_verified,
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True)
class BackendStatus:
    """Result of *executable discovery* only.

    ``available`` means every required executable was found on ``PATH``. It
    does **not** mean any particular conversion works: codecs, coders,
    delegates and security policy are not probed (``capability_verified``).
    """

    backend: str
    available: bool
    tools: tuple[ToolInfo, ...]
    missing: tuple[Requirement, ...]
    capability_verified: bool = False

    @property
    def tools_found(self) -> bool:
        return self.available


class ToolEnvironment(Protocol):
    def find(self, tool: str) -> ToolInfo: ...


class SystemToolEnvironment:
    """Looks tools up on ``PATH``. Read-only; results are cached per instance."""

    def __init__(self) -> None:
        self._cache: dict[str, ToolInfo] = {}

    def find(self, tool: str) -> ToolInfo:
        if tool not in self._cache:
            self._cache[tool] = find_tool(tool)
        return self._cache[tool]


class StaticToolEnvironment:
    """Deterministic environment for tests and previews."""

    def __init__(self, available: Iterable[str] = ()) -> None:
        self._available = set(available)

    def find(self, tool: str) -> ToolInfo:
        return ToolInfo(tool, f"/usr/bin/{tool}" if tool in self._available else None)


class Backend(abc.ABC):
    id: str
    name: str
    requirements: tuple[Requirement, ...] = ()
    #: Whether :meth:`plan` is implemented (others are declared for discovery only).
    can_plan: bool = False

    @abc.abstractmethod
    def capabilities(self) -> Iterable[Capability]:
        """Every conversion pair this backend supports in principle."""

    def preference(self, source: FileFormat, target: FileFormat) -> int:
        """Rank of this backend for a route it supports (higher first; ties keep
        registry order). Default 0; a fallback-only route returns a negative value."""
        return 0

    def supports(self, source: FileFormat, target: FileFormat) -> bool:
        return any(c.source == source.id and c.target == target.id for c in self.capabilities())

    def probe(self, env: ToolEnvironment) -> BackendStatus:
        tools = tuple(env.find(r.tool) for r in self.requirements)
        missing = tuple(r for r, t in zip(self.requirements, tools) if not t.available and not r.optional)
        return BackendStatus(self.id, available=not missing, tools=tools, missing=missing)

    def plan(self, request: ConversionRequest) -> ConversionPlan:
        raise NotSupportedError(
            f"the {self.name} backend cannot plan conversions yet",
            hint="planned for a later milestone",
        )


def pairs(backend: str, sources: Iterable[str], targets: Iterable[str], notes: str | None = None) -> list[Capability]:
    """All source->target combinations except identity conversions."""
    targets = list(targets)
    return [Capability(s, t, backend, notes) for s in sources for t in targets if s != t]
