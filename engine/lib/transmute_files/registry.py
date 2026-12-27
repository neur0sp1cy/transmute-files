"""Backend registry, capability discovery and planning entry point."""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from transmute_core.errors import CapabilityError, DependencyMissingError, NotSupportedError
from transmute_core.paths import named_parent_dir, propose_output_path, resolve_input_file, resolve_output_dir
from transmute_files.backend import (
    Backend,
    BackendStatus,
    ConversionPlan,
    ConversionRequest,
    SystemToolEnvironment,
    ToolEnvironment,
)
from transmute_files.backends import (
    ArchiveBackend,
    CompressionBackend,
    SevenZipBackend,
    FFmpegBackend,
    ImageMagickBackend,
    LibreOfficeBackend,
    PandocBackend,
    PopplerBackend,
)
from transmute_core.publish import snapshot_dir, snapshot_file
from transmute_files.capabilities import CapabilityProbe, RouteVerification
from transmute_files.execution import ExecutableBackend
from transmute_files.formats import FileFormat, MediaKind, detect_format, resolve_format
from transmute_files.jobs import PreparedJob, new_job_id


@dataclass(frozen=True)
class Route:
    """One way to perform a conversion, with its availability on this machine."""

    backend: Backend
    status: BackendStatus

    @property
    def available(self) -> bool:
        return self.status.available


class BackendRegistry:
    """Ordered collection of backends. Earlier backends are preferred when
    several can handle the same conversion (see :meth:`routes`)."""

    def __init__(self, backends: Iterable[Backend], env: ToolEnvironment | None = None) -> None:
        self._backends: list[Backend] = []
        self.env: ToolEnvironment = env or SystemToolEnvironment()
        for backend in backends:
            self.register(backend)

    def register(self, backend: Backend) -> None:
        if any(b.id == backend.id for b in self._backends):
            raise ValueError(f"duplicate backend id: {backend.id}")
        self._backends.append(backend)

    @property
    def backends(self) -> tuple[Backend, ...]:
        return tuple(self._backends)

    def status(self) -> list[BackendStatus]:
        return [b.probe(self.env) for b in self._backends]

    def routes(self, source: FileFormat, target: FileFormat) -> list[Route]:
        """Backends declaring the route, best first: registry order, except
        that a backend may rank a route lower (``Backend.preference``) so it
        is used only as a fallback (Pandoc for office-to-office routes)."""
        found = [b for b in self._backends if b.supports(source, target)]
        found.sort(key=lambda b: -b.preference(source, target))  # stable: keeps registry order on ties
        return [Route(b, b.probe(self.env)) for b in found]

    def targets_for(self, source: FileFormat, *, available_only: bool = False) -> dict[str, list[str]]:
        """Map of target format id -> backend ids able to produce it."""
        result: dict[str, list[str]] = {}
        for backend in self._backends:
            if available_only and not backend.probe(self.env).available:
                continue
            for cap in backend.capabilities():
                if cap.source == source.id:
                    result.setdefault(cap.target, []).append(backend.id)
        return dict(sorted(result.items()))

    def plan(
        self,
        source: Path,
        target: str,
        *,
        output_dir: Path | None = None,
        options: Mapping[str, Any] | None = None,
    ) -> ConversionPlan:
        """Validate inputs and build a dry-run plan with the best available backend.

        The input file and output directory are canonicalised once
        (``realpath``, strict) and those canonical paths are what the backend
        receives. See :mod:`transmute_core.paths` for the policy and its limits.
        """
        src = resolve_input_file(source)
        source_format = detect_format(src)
        target_format = resolve_format(target)
        if source_format.id == target_format.id and source_format.kind is not MediaKind.VIDEO:
            # Video may be re-encoded to its own format (smaller, other size);
            # the output still gets a new, non-colliding name.
            raise NotSupportedError(f"input is already {target_format.name}")
        routes = self.routes(source_format, target_format)
        if not routes:
            raise NotSupportedError(f"no backend converts {source_format.name} to {target_format.name}")
        usable = [r for r in routes if r.available and r.backend.can_plan]
        if not usable:
            if not any(r.available for r in routes):
                missing = sorted({m.tool for r in routes for m in r.status.missing})
                hints = sorted({m.package_hint for r in routes for m in r.status.missing if m.package_hint})
                raise DependencyMissingError(
                    f"{source_format.name} -> {target_format.name} needs: {', '.join(missing)}",
                    hint=f"install a provider yourself, e.g. Arch package(s): {', '.join(hints)}" if hints else None,
                )
            raise NotSupportedError(
                f"{source_format.name} -> {target_format.name} is recognised but not implemented yet",
                hint="planning is implemented for the ffmpeg and imagemagick backends in Milestone 0",
            )
        out_dir = resolve_output_dir(output_dir) if output_dir is not None else named_parent_dir(source)
        stem = output_stem(Path(os.fspath(source)), source_format)
        output = propose_output_path(src, target_format.extension, out_dir, stem=stem)
        request = ConversionRequest(src, source_format, target_format, output, dict(options or {}))
        return usable[0].backend.plan(request)


    def verify_routes(self, source: FileFormat, target: FileFormat, probe: CapabilityProbe) -> list[RouteVerification]:
        """Capability verification for every executable backend declaring the route."""
        return [
            route.backend.verify_route(source, target, probe)
            for route in self.routes(source, target)
            if isinstance(route.backend, ExecutableBackend)
        ]

    def prepare_job(
        self,
        source: Path,
        target: str,
        *,
        probe: CapabilityProbe,
        output_dir: Path | None = None,
        options: Mapping[str, Any] | None = None,
    ) -> PreparedJob:
        """Validate inputs and select a backend whose route is **verified for
        execution**. Fails closed: a route is never executable merely because
        its tool exists. Identity snapshots of the input file and destination
        directory are taken here and re-checked by the runner."""
        src = resolve_input_file(source)
        source_format = detect_format(src)
        target_format = resolve_format(target)
        if source_format.id == target_format.id and source_format.kind is not MediaKind.VIDEO:
            # Video may be re-encoded to its own format (smaller, other size);
            # the output still gets a new, non-colliding name.
            raise NotSupportedError(f"input is already {target_format.name}")
        if not self.routes(source_format, target_format):
            raise NotSupportedError(f"no backend converts {source_format.name} to {target_format.name}")
        verifications = self.verify_routes(source_format, target_format, probe)
        if not verifications:
            raise NotSupportedError(
                f"{source_format.name} -> {target_format.name} is recognised but not executable yet",
                hint="execution is implemented for the ffmpeg and imagemagick backends",
            )
        chosen = next((v for v in verifications if v.verified), None)
        if chosen is None:
            first = verifications[0]
            failed = first.failures[0] if first.failures else None
            raise CapabilityError(
                f"{source_format.name} -> {target_format.name} is not eligible for execution"
                + (f" ({failed.level.value} {failed.subject}: {failed.detail})" if failed else ""),
                details={"routes": [v.to_dict() for v in verifications]},
            )
        backend = next(b for b in self._backends if b.id == chosen.backend)
        out_dir = resolve_output_dir(output_dir) if output_dir is not None else named_parent_dir(source)
        stem = output_stem(Path(os.fspath(source)), source_format)
        intended = propose_output_path(src, target_format.extension, out_dir, stem=stem)
        request = ConversionRequest(src, source_format, target_format, intended, dict(options or {}))
        return PreparedJob(
            job_id=new_job_id(),
            backend=backend,
            request=request,
            output_dir=out_dir,
            output_stem=stem,
            input_identity=snapshot_file(src),
            output_dir_identity=snapshot_dir(out_dir),
            route=chosen,
        )


def output_stem(source: Path, source_format: FileFormat) -> str:
    """The published name's stem: ``photos`` for ``photos.tar.gz`` (archives
    drop their whole extension), else ``Path.stem``."""
    if source_format.kind is MediaKind.ARCHIVE:
        from transmute_files.archives import archive_stem
        return archive_stem(source)
    return source.stem


def default_backends() -> list[Backend]:
    return [ImageMagickBackend(), FFmpegBackend(), PandocBackend(), LibreOfficeBackend(), PopplerBackend(),
            ArchiveBackend(), CompressionBackend(), SevenZipBackend()]


def default_registry(env: ToolEnvironment | None = None) -> BackendRegistry:
    return BackendRegistry(default_backends(), env)
