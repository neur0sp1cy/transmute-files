"""Capability verification for executable routes.

Five distinct questions, never conflated:

========================  =========================================================
Level                     Meaning
========================  =========================================================
``executable``            the tool resolves to an absolute, executable, non-setuid,
                          non-world-writable regular file
``decoder``               the installed build can read the source format/codecs
``encoder``               the installed build can write the target format/codecs
``policy``                the tool's security policy permits the operation
``input``                 (job time) the actual input matches what was verified:
                          content signature, stream codecs
========================  =========================================================

A route is **eligible for execution** (``RouteVerification.verified``) only if
every check passed and each of the first four levels has at least one check.
Anything that cannot be established (probe failed, timed out, unparseable
output, unevaluable policy pattern, TRANSMUTE's ImageMagick policy not loaded)
is a failed check.

What eligibility does **not** mean: that a particular conversion will succeed
(that depends on the input), that the tool's output will be valid (checked
separately per job), or that the tool is safe against malicious input. The
checks reflect the tool's state at probe time; facts that can change
independently of the binary (ImageMagick policy) are re-checked when a job
starts, and the binary's identity is re-checked too, but a change after that
re-check is not detected.

Probes run the tools with the same controlled environment used for jobs
(:func:`transmute_core.runner.controlled_env`), so e.g. the ImageMagick policy
observed here is the policy in effect at execution time. Results are cached
per executable path *and* file identity, so a replaced binary is re-probed.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import tempfile
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from transmute_core.errors import CapabilityError, TransmuteError
from transmute_core.publish import FileIdentity, snapshot_file
from transmute_core.runner import ProcessOutcome, ProcessSpec, check_executable, controlled_env, run_probe, \
    run_process
from transmute_files.backend import SystemToolEnvironment, ToolEnvironment


class CapabilityLevel(str, Enum):
    EXECUTABLE = "executable"
    DECODER = "decoder"
    ENCODER = "encoder"
    POLICY = "policy"
    INPUT = "input"


REQUIRED_LEVELS = frozenset({CapabilityLevel.EXECUTABLE, CapabilityLevel.DECODER,
                             CapabilityLevel.ENCODER, CapabilityLevel.POLICY})


@dataclass(frozen=True)
class CapabilityCheck:
    """One established fact. ``phase`` says *when* it was established:
    ``"static"`` = at route preparation from tool probes (input-independent);
    ``"job"`` = while running a job (policy re-check, input inspection,
    output validation)."""

    level: CapabilityLevel
    subject: str
    ok: bool
    detail: str = ""
    phase: str = "static"

    def to_dict(self) -> dict[str, Any]:
        return {"level": self.level.value, "subject": self.subject, "ok": self.ok, "detail": self.detail,
                "phase": self.phase}


def job_check(level: CapabilityLevel, subject: str, ok: bool, detail: str = "") -> CapabilityCheck:
    return CapabilityCheck(level, subject, ok, detail, phase="job")


@dataclass(frozen=True)
class ResolvedTool:
    name: str
    path: str
    identity: FileIdentity

    def still_valid(self) -> bool:
        try:
            return snapshot_file(self.path) == self.identity
        except OSError:
            return False

    @property
    def launch_identity(self) -> tuple[int, int, int, int]:
        """(dev, ino, size, mtime_ns) handed to the launcher, which refuses to
        execute anything else (see ``transmute_core._launcher``)."""
        i = self.identity
        return (i.dev, i.ino, i.size, i.mtime_ns)


@dataclass(frozen=True)
class RouteVerification:
    backend: str
    source: str
    target: str
    checks: tuple[CapabilityCheck, ...]
    #: Tools resolved (and pinned by identity) while verifying.
    tools: tuple[ResolvedTool, ...] = ()
    #: Facts the decision depended on that can change independently of the
    #: binaries (e.g. parsed ImageMagick policies); re-checked at job time.
    evidence: Mapping[str, Any] = field(default_factory=dict)

    @property
    def verified(self) -> bool:
        levels = {c.level for c in self.checks}
        return bool(self.checks) and all(c.ok for c in self.checks) and REQUIRED_LEVELS <= levels

    @property
    def failures(self) -> list[CapabilityCheck]:
        return [c for c in self.checks if not c.ok]

    def with_checks(self, extra: Iterable[CapabilityCheck]) -> RouteVerification:
        return RouteVerification(self.backend, self.source, self.target, self.checks + tuple(extra), self.tools,
                                 self.evidence)

    def to_dict(self) -> dict[str, Any]:
        missing = sorted(level.value for level in REQUIRED_LEVELS - {c.level for c in self.checks})
        return {
            "backend": self.backend,
            "source": self.source,
            "target": self.target,
            "verified": self.verified,
            "missing_levels": missing,
            "tools": {t.name: t.path for t in self.tools},
            "checks": [c.to_dict() for c in self.checks],
        }

    def raise_unless_verified(self) -> None:
        if not self.verified:
            failed = self.failures
            first = failed[0] if failed else None
            raise CapabilityError(
                f"{self.source} -> {self.target} via {self.backend} is not eligible for execution"
                + (f": {first.level.value} {first.subject}: {first.detail}" if first else ""),
                details=self.to_dict(),
            )


# ---------------------------------------------------------------------------
# Pure parsers (unit-tested against synthetic and real output)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MagickFormat:
    name: str
    module: str
    read: bool
    write: bool
    multi: bool


_MAGICK_FORMAT_ROW = re.compile(r"^\s*([A-Z0-9][A-Z0-9_-]*)\*?\s+(\S+)\s+([r-])([w-])([+-])\s")


def parse_magick_formats(text: str) -> dict[str, MagickFormat]:
    formats: dict[str, MagickFormat] = {}
    for line in text.splitlines():
        m = _MAGICK_FORMAT_ROW.match(line)
        if m:
            name, module, r, w, plus = m.groups()
            formats[name.upper()] = MagickFormat(name.upper(), module.upper(), r == "r", w == "w", plus == "+")
    if not formats:
        raise CapabilityError("could not parse `magick -list format` output")
    return formats


@dataclass(frozen=True)
class MagickPolicy:
    domain: str
    rights: frozenset[str] | None = None
    pattern: str | None = None
    name: str | None = None
    value: str | None = None
    source: str | None = None  # the policy.xml it came from ("Path:" line)


def parse_magick_policies(text: str) -> list[MagickPolicy]:
    """Parse `magick -list policy`. Returns policies in file order."""
    policies: list[MagickPolicy] = []
    current: dict[str, Any] | None = None
    saw_path = False
    source: str | None = None

    def flush() -> None:
        nonlocal current
        if current is not None:
            policies.append(MagickPolicy(**current))
            current = None

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise CapabilityError(f"unparseable ImageMagick policy line: {line!r}")
        key, value = key.strip().lower(), value.strip()
        if key == "path":
            flush()
            current = None
            saw_path = True
            source = value
            continue
        if key == "policy":
            flush()
            current = {"domain": value.lower(), "source": source}
        elif current is None:
            raise CapabilityError(f"ImageMagick policy attribute outside a policy: {line!r}")
        elif key == "rights":
            tokens = {t.lower() for t in re.split(r"[^A-Za-z]+", value) if t}
            current["rights"] = frozenset(tokens)
        elif key in {"pattern", "name", "value"}:
            current[key] = value
        else:
            current.setdefault("value", value)  # unknown attribute: keep, harmless
    flush()
    if not saw_path and text.strip():
        raise CapabilityError("could not parse `magick -list policy` output")
    # Empty output (ImageMagick 7.1.2-36 lists nothing) returns []; callers
    # must then prove the policy is enforced (imagemagick.effective_policies).
    return policies


def _expand_braces(pattern: str) -> list[str] | None:
    """ImageMagick allows '{A,B,C}' alternatives. Only a single brace group is
    supported; anything more complex returns None (= cannot evaluate)."""
    if pattern.count("{") != pattern.count("}") or pattern.count("{") > 1:
        return None
    if "{" not in pattern:
        return [pattern]
    head, rest = pattern.split("{", 1)
    body, tail = rest.split("}", 1)
    return [head + alt + tail for alt in body.split(",")]


def _pattern_matches(pattern: str, subject: str) -> bool | None:
    alternatives = _expand_braces(pattern)
    if alternatives is None:
        return None
    return any(fnmatch.fnmatchcase(subject.upper(), alt.upper()) for alt in alternatives)


#: Domains ImageMagick 7 documents for policy.xml. Anything else cannot be
#: evaluated and makes the route ineligible.
KNOWN_POLICY_DOMAINS = frozenset({"undefined", "cache", "coder", "delegate", "filter", "module", "path",
                                  "resource", "system"})


def parse_policy_file(path: str) -> list[MagickPolicy]:
    """Policies of one ImageMagick ``policy.xml`` (TRANSMUTE's own, trusted
    file), in file order, as ``-list policy`` would report them."""
    import xml.etree.ElementTree as ET

    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise CapabilityError(f"cannot read ImageMagick policy file {path}: {exc}") from exc
    policies = []
    for el in root.iter("policy"):
        rights = el.get("rights")
        policies.append(MagickPolicy(
            domain=(el.get("domain") or "").lower(),
            rights=frozenset(r.strip().lower() for r in rights.split("|")) if rights else None,
            pattern=el.get("pattern"), name=el.get("name"), value=el.get("value"), source=path))
    return policies


def magick_policy_allows(
    policies: Sequence[MagickPolicy], *, domain: str, subjects: Sequence[str], right: str
) -> tuple[bool, str]:
    """Evaluate coder/module/path policies the way ImageMagick does: start
    open, later matching policies override earlier ones. Unknown patterns fail
    closed."""
    allowed = True
    reason = "no restricting policy"
    for policy in policies:
        if policy.domain not in KNOWN_POLICY_DOMAINS:
            return False, f"unknown ImageMagick policy domain {policy.domain!r}: cannot evaluate"
        if policy.domain != domain:
            continue
        if policy.rights is None or policy.pattern is None:
            return False, f"{domain} policy without rights/pattern: cannot evaluate"
        for subject in subjects:
            hit = _pattern_matches(policy.pattern, subject)
            if hit is None:
                return False, f"cannot evaluate {domain} policy pattern {policy.pattern!r}"
            if hit:
                rights = policy.rights
                allowed = "all" in rights or right in rights
                if "none" in rights:
                    allowed = False
                reason = f"{domain} policy {policy.pattern!r} rights={'|'.join(sorted(rights))}"
    return allowed, reason


@dataclass(frozen=True)
class FFmpegComponents:
    demuxers: frozenset[str]
    muxers: frozenset[str]
    encoders: frozenset[str]
    decodable_codecs: frozenset[str]
    input_protocols: frozenset[str]
    output_protocols: frozenset[str]


_FF_FORMAT_ROW = re.compile(r"^ ([D ])([E ])([d ]) +(\S+)")
_FF_ENCODER_ROW = re.compile(r"^ ([VASD.])[A-Z.]{5} +(\S+)")
_FF_CODEC_ROW = re.compile(r"^ ([D.])([E.])([VASDT.])[A-Z.]{3} +(\S+)")


def _after_separator(text: str) -> list[str]:
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() and set(line.strip()) == {"-"}:
            return lines[i + 1:]
    raise CapabilityError("could not parse FFmpeg listing (no separator line)")


def parse_ffmpeg_formats(text: str) -> tuple[frozenset[str], frozenset[str]]:
    """``ffmpeg -formats``/``-demuxers``/``-muxers`` -> (demuxer names, muxer names).
    Comma-separated aliases ("mov,mp4,m4a") are split."""
    demux: set[str] = set()
    mux: set[str] = set()
    for line in _after_separator(text):
        m = _FF_FORMAT_ROW.match(line)
        if not m:
            continue
        d, e, _dev, names = m.groups()
        for name in names.split(","):
            if d == "D":
                demux.add(name)
            if e == "E":
                mux.add(name)
    return frozenset(demux), frozenset(mux)


def parse_ffmpeg_encoders(text: str) -> frozenset[str]:
    return frozenset(m.group(2) for line in _after_separator(text) if (m := _FF_ENCODER_ROW.match(line)))


def parse_ffmpeg_codecs(text: str) -> frozenset[str]:
    """Codec names that have at least one decoder ('D' flag)."""
    return frozenset(
        m.group(4) for line in _after_separator(text) if (m := _FF_CODEC_ROW.match(line)) and m.group(1) == "D"
    )


def parse_ffmpeg_protocols(text: str) -> tuple[frozenset[str], frozenset[str]]:
    section: str | None = None
    found: dict[str, set[str]] = {"input": set(), "output": set()}
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.lower() in {"input:", "output:"}:
            section = stripped[:-1].lower()
        elif section and stripped and " " not in stripped:
            found[section].add(stripped)
    if not found["input"]:
        raise CapabilityError("could not parse `ffmpeg -protocols` output")
    return frozenset(found["input"]), frozenset(found["output"])


# ---------------------------------------------------------------------------
# Probe
# ---------------------------------------------------------------------------

ProbeRunner = Callable[..., ProcessOutcome]

#: Caching policy. Format/codec/encoder listings depend on the executable and
#: the shared libraries it loads. The cache key includes the executable's
#: identity (dev/ino/size/mtime), so a replaced binary is always re-probed;
#: library upgrades are not visible in that key, hence a time limit. Policy
#: listings are configuration that can change at any moment and are never
#: cached. Every job additionally re-checks the executable identity at launch
#: and re-reads policy (see ``ExecutableBackend.revalidate_route``).
DEFAULT_CACHE_TTL = 300.0
UNCACHED_ARGS = frozenset({("-list", "policy")})

# A tiny valid PCM WAV (0.1 s of silence, 8 kHz mono 16-bit) used to test the
# exact ffprobe invocation TRANSMUTE relies on.
_SELFTEST_FRAMES = 800


def _selftest_wav() -> bytes:
    import struct
    data = b"\x00\x00" * _SELFTEST_FRAMES
    fmt = struct.pack("<HHIIHH", 1, 1, 8000, 16000, 2, 16)
    return (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack("<I", 16) + fmt
            + b"data" + struct.pack("<I", len(data)) + data)


@dataclass(frozen=True)
class FFprobeFeatures:
    demuxers: frozenset[str]
    input_protocols: frozenset[str]
    selftest_ok: bool
    selftest_detail: str


@dataclass
class CapabilityProbe:
    """Resolves tools and runs read-only capability probes (see caching policy above)."""

    env: ToolEnvironment = field(default_factory=SystemToolEnvironment)
    runner: ProbeRunner = run_probe
    timeout: float = 20.0
    cache_ttl: float = DEFAULT_CACHE_TTL
    clock: Callable[[], float] = time.monotonic
    _cache: dict[tuple[Any, ...], tuple[float, Any]] = field(default_factory=dict, repr=False)

    # -- executables --------------------------------------------------------

    def resolve_tool(self, name: str) -> ResolvedTool:
        info = self.env.find(name)
        if not info.available or info.path is None:
            raise CapabilityError(f"required tool not found on PATH: {name}")
        try:
            path = os.path.realpath(info.path, strict=True)
            check_executable(path)
            identity = snapshot_file(path)
        except TransmuteError as exc:
            raise CapabilityError(f"{name}: {exc.message}") from exc
        except OSError as exc:
            raise CapabilityError(f"{name}: cannot inspect {info.path}: {exc.strerror}") from exc
        return ResolvedTool(name, path, identity)

    def resolve_companion(self, tool: ResolvedTool, filename: str) -> ResolvedTool:
        """An executable installed next to a resolved tool (e.g. LibreOffice's
        ``oosplash`` beside the ``soffice`` wrapper script), pinned the same way."""
        path = os.path.join(os.path.dirname(tool.path), filename)
        try:
            if os.path.realpath(path, strict=True) != path:
                raise CapabilityError(f"{filename}: {path} is a symbolic link")
            check_executable(path)
            identity = snapshot_file(path)
        except TransmuteError as exc:
            raise CapabilityError(f"{filename}: {exc.message}") from exc
        except OSError as exc:
            raise CapabilityError(f"{filename}: cannot inspect {path}: {exc.strerror}") from exc
        return ResolvedTool(filename, path, identity)

    def executable_check(self, name: str) -> tuple[ResolvedTool | None, CapabilityCheck]:
        try:
            tool = self.resolve_tool(name)
        except CapabilityError as exc:
            return None, CapabilityCheck(CapabilityLevel.EXECUTABLE, name, False, exc.message)
        return tool, CapabilityCheck(CapabilityLevel.EXECUTABLE, name, True, tool.path)

    # -- cache --------------------------------------------------------------

    def _get(self, key: tuple[Any, ...]) -> tuple[bool, Any]:
        hit = self._cache.get(key)
        if hit is None or self.clock() - hit[0] > self.cache_ttl:
            return False, None
        return True, hit[1]

    def _put(self, key: tuple[Any, ...], value: Any) -> Any:
        self._cache[key] = (self.clock(), value)
        return value

    def _cached(self, key: tuple[Any, ...], compute: Callable[[], Any]) -> Any:
        found, value = self._get(key)
        return value if found else self._put(key, compute())

    # -- running probes -----------------------------------------------------

    def run(self, tool: ResolvedTool, args: Sequence[str], extra_env: Mapping[str, str] | None = None) -> str:
        env_items = tuple(sorted((extra_env or {}).items()))
        key = ("run", tool.path, tool.identity, tuple(args), env_items)
        cacheable = tuple(args) not in UNCACHED_ARGS
        if cacheable:
            found, value = self._get(key)
            if found:
                return value
        if not tool.still_valid():
            raise CapabilityError(f"{tool.name} changed on disk since it was resolved")
        try:
            outcome = self.runner((tool.path, *args), env=controlled_env(extra=dict(env_items)),
                                  timeout=self.timeout, expected_executable=tool.launch_identity)
        except TransmuteError as exc:  # launch failures, executable changed, ...
            raise CapabilityError(f"probe could not run: {tool.name} {' '.join(args)}: {exc.message}") from exc
        if outcome.timed_out:
            raise CapabilityError(f"probe timed out: {tool.name} {' '.join(args)}")
        if outcome.termination_uncertain:
            raise CapabilityError(f"probe did not terminate cleanly: {tool.name} {' '.join(args)}")
        if outcome.returncode != 0:
            raise CapabilityError(f"probe failed: {tool.name} {' '.join(args)}", details=outcome.summary())
        if outcome.stdout.truncated:
            raise CapabilityError(f"probe output too large: {tool.name} {' '.join(args)}")
        return self._put(key, outcome.stdout.tail) if cacheable else outcome.stdout.tail

    def magick_formats(self, tool: ResolvedTool, extra_env: Mapping[str, str] | None = None) -> dict[str, MagickFormat]:
        key = ("fmt", tool, tuple(sorted((extra_env or {}).items())))
        return self._cached(key, lambda: parse_magick_formats(self.run(tool, ("-list", "format"), extra_env)))

    def magick_policies(self, tool: ResolvedTool, extra_env: Mapping[str, str] | None = None) -> list[MagickPolicy]:
        """Never cached: policy is configuration that changes independently of the binary."""
        return parse_magick_policies(self.run(tool, ("-list", "policy"), extra_env))

    def ffmpeg_components(self, tool: ResolvedTool) -> FFmpegComponents:
        def compute() -> FFmpegComponents:
            base = ("-hide_banner",)
            demux, _ = parse_ffmpeg_formats(self.run(tool, (*base, "-demuxers")))
            _, mux = parse_ffmpeg_formats(self.run(tool, (*base, "-muxers")))
            inputs, outputs = parse_ffmpeg_protocols(self.run(tool, (*base, "-protocols")))
            return FFmpegComponents(
                demuxers=demux,
                muxers=mux,
                encoders=parse_ffmpeg_encoders(self.run(tool, (*base, "-encoders"))),
                decodable_codecs=parse_ffmpeg_codecs(self.run(tool, (*base, "-codecs"))),
                input_protocols=inputs,
                output_protocols=outputs,
            )

        return self._cached(("ff", tool), compute)

    def ffprobe_features(self, tool: ResolvedTool) -> FFprobeFeatures:
        """What *ffprobe itself* supports (it may be built differently from
        ffmpeg), plus a functional self-test of the exact invocation used for
        input inspection and output validation: fd protocol, forced demuxer,
        ``-count_packets``, ``-show_entries`` and the JSON writer."""

        def compute() -> FFprobeFeatures:
            base = ("-hide_banner",)
            demux, _ = parse_ffmpeg_formats(self.run(tool, (*base, "-demuxers")))
            inputs, _ = parse_ffmpeg_protocols(self.run(tool, (*base, "-protocols")))
            ok, detail = self._ffprobe_selftest(tool)
            return FFprobeFeatures(demux, inputs, ok, detail)

        return self._cached(("ffprobe", tool), compute)

    def _ffprobe_selftest(self, tool: ResolvedTool) -> tuple[bool, str]:
        with tempfile.TemporaryDirectory(prefix="transmute-selftest-") as tmp:
            path = os.path.join(tmp, "selftest.wav")
            with open(path, "wb") as fh:
                fh.write(_selftest_wav())
            fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
            try:
                if not tool.still_valid():
                    return False, "ffprobe changed on disk"
                outcome = run_process(ProcessSpec(
                    argv=(tool.path, "-hide_banner", "-v", "error", "-protocol_whitelist", "fd", "-fd", str(fd),
                          "-f", "wav", "-count_packets",
                          "-show_entries", "stream=codec_type,codec_name,nb_read_packets:format=duration",
                          "-of", "json", "fd:"),
                    env=controlled_env(), pass_fds=(fd,), timeout=self.timeout, max_capture_bytes=256 * 1024,
                    expected_executable=tool.launch_identity,
                ))
            except TransmuteError as exc:
                return False, f"self-test could not run: {exc.message}"
            finally:
                os.close(fd)
        if not outcome.ok or outcome.stderr.tail.strip():
            return False, (outcome.stderr.tail.strip().splitlines() or [f"exit {outcome.returncode}"])[-1][:200]
        try:
            data = json.loads(outcome.stdout.tail)
            stream = data["streams"][0]
            packets = int(stream["nb_read_packets"])
            duration = float(data["format"]["duration"])
        except (ValueError, KeyError, IndexError, TypeError):
            return False, "self-test output did not have the expected structure"
        if stream.get("codec_type") != "audio" or stream.get("codec_name") != "pcm_s16le" or packets <= 0 \
                or duration <= 0:
            return False, f"unexpected self-test result: {stream}"
        return True, f"fd input, forced demuxer, -count_packets and JSON output work ({packets} packets)"
