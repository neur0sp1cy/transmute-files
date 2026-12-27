"""ImageMagick 7 backend: still-image conversion.

The preview (:meth:`ImageMagickBackend.plan`) and the executed job use the
same argv builder (:func:`convert_argv`), so ``transmute-files plan`` shows
exactly what ``transmute-files convert`` runs:

* The input is the verified, already-open file descriptor (``PNG:fd:N``; for
  the libheif formats AVIF/HEIC ``AVIF:/dev/fd/N``, because ImageMagick's HEIC
  coder cannot read the ``fd:`` form). No user path reaches ImageMagick, so its
  filename syntax (``[0]``, ``*``, ``%d``) can never be triggered by a name.
* Explicit coder prefixes on both sides; content sniffing cannot pick MVG,
  MSL, SVG, PS... TRANSMUTE's ``policy.xml`` additionally refuses them.
* The output is a fixed name (``output.webp``) in a private staging
  directory; the runner publishes it without replacing anything.
* **Multi-frame inputs.** Formats that hold one image (PNG, JPEG) would be
  split into ``name-0.png``, ``name-1.png``...; for those targets only the
  first frame is converted, and the job reports a ``frames_discarded``
  warning when the input really had more than one.
* **Quality presets** (``high``/``balanced``/``small``) map to per-format
  settings in :data:`PRESETS`; ``strip`` removes metadata (after applying the
  EXIF orientation to the pixels so images don't end up rotated).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

import os
import stat

from transmute_core.errors import CapabilityError, UsageError
from transmute_core.paths import ensure_distinct
from transmute_files import signatures
from transmute_files.backend import (
    Backend,
    Capability,
    CommandStep,
    ConversionPlan,
    ConversionRequest,
    Requirement,
    pairs,
)
from transmute_files.capabilities import (
    CapabilityCheck,
    CapabilityLevel,
    CapabilityProbe,
    RouteVerification,
    MagickPolicy,
    job_check,
    magick_policy_allows,
    parse_magick_policies,
    parse_policy_file,
)
from transmute_core.runner import controlled_env
from transmute_files.execution import (
    DEFAULT_JOB_TIMEOUT,
    ExecutableBackend,
    ExecutionContext,
    InputInspection,
    JobCommand,
    run_tool,
)
from transmute_files.formats import FileFormat

READ = ("png", "jpeg", "webp", "avif", "tiff", "heic", "gif", "bmp")
# HEIC *writing* depends on how libheif/ImageMagick were built (HEVC encoder
# licensing); it is not offered.
WRITE = ("png", "jpeg", "webp", "avif", "tiff", "gif", "bmp", "ico")
# SVG input is not offered: ImageMagick 7.1.2's SVG coder first asks to run the
# external Inkscape delegate, which TRANSMUTE's policy denies (all delegates),
# so it never reaches librsvg. Allowing that delegate would let an external
# program parse untrusted SVG, which loosens the policy.

CODERS = {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP", "avif": "AVIF", "tiff": "TIFF", "heic": "HEIC", "gif": "GIF",
          "bmp": "BMP", "ico": "ICO"}
#: Fixed settings per target. An ICO holds square images of at most 256×256:
#: the source is fitted (aspect kept) and centred on a transparent 256×256
#: canvas, then stored at the standard icon sizes in one file.
TARGET_SETTINGS: Mapping[str, tuple[str, ...]] = {
    "ico": ("-background", "none", "-gravity", "center", "-resize", "256x256", "-extent", "256x256",
            "-define", "icon:auto-resize=256,128,64,48,32,16"),
}

# libheif-backed coders read descriptors only through a /dev/fd path.
DEV_FD_FORMATS = frozenset({"avif", "heic"})

# Inputs that may contain more than one frame/page/image.
MAY_BE_MULTI_IMAGE = frozenset({"gif", "webp", "tiff", "avif", "heic"})
# Targets that store several images in one file ("+" in `magick -list format`).
# Others (PNG, JPEG) are split into numbered files by ImageMagick.
ADJOIN_TARGETS = frozenset({"gif", "webp", "tiff", "avif"})

QUALITY_PRESETS = ("high", "balanced", "small")
#: Per-target settings for each preset. PNG and GIF are lossless/palette
#: formats: presets do not change them (reported as ``preset_applied: false``).
PRESETS: Mapping[str, Mapping[str, tuple[str, ...]]] = {
    "jpeg": {"high": ("-quality", "92"), "balanced": ("-quality", "82"),
             "small": ("-quality", "65", "-sampling-factor", "4:2:0")},
    "webp": {"high": ("-quality", "90"), "balanced": ("-quality", "80"),
             "small": ("-quality", "60", "-define", "webp:method=6")},
    "avif": {"high": ("-quality", "75"), "balanced": ("-quality", "60"), "small": ("-quality", "45")},
    "tiff": {"high": ("-compress", "LZW"), "balanced": ("-compress", "Zip"), "small": ("-compress", "Zip")},
}
OPTION_KEYS = frozenset({"quality", "strip"})

PLAN_WARNINGS = (
    "preview only: capabilities, ImageMagick policy and the input itself are checked when the conversion runs",
    "the input is still parsed by ImageMagick/delegate libraries; this is not a sandbox",
)


def frame_selection(src_id: str, dst_id: str, target_name: str) -> tuple[str, list[str]]:
    """Frame selector suffix and preview warnings so that exactly one output file results."""
    if src_id not in MAY_BE_MULTI_IMAGE:
        return "", []
    if dst_id in ADJOIN_TARGETS:
        return "", ["all frames/pages are kept in the single output file"]
    return "[0]", [f"if the input has several frames/pages, only the first is converted "
                   f"({target_name} holds one image)"]


def input_ref(src_id: str, fd: int | str) -> str:
    """How ImageMagick is told to read descriptor ``fd`` (without coder prefix)."""
    return f"/dev/fd/{fd}" if src_id in DEV_FD_FORMATS else f"fd:{fd}"


def validate_options(options: Mapping[str, Any]) -> tuple[str | None, bool]:
    unknown = sorted(set(options) - OPTION_KEYS)
    if unknown:
        raise UsageError(f"unknown image option(s): {', '.join(unknown)}")
    quality = options.get("quality")
    if quality is not None and quality not in QUALITY_PRESETS:
        raise UsageError(f"unknown quality preset {quality!r}", hint=f"choose one of: {', '.join(QUALITY_PRESETS)}")
    strip = options.get("strip", False)
    if not isinstance(strip, bool):
        raise UsageError("option 'strip' must be true or false")
    return quality, strip


def preset_args(dst_id: str, quality: str | None) -> tuple[str, ...]:
    if quality is None:
        return ()
    return PRESETS.get(dst_id, {}).get(quality, ())


def convert_argv(magick: str, src_id: str, dst_id: str, fd: int | str, output_name: str,
                 options: Mapping[str, Any], timeout: float) -> tuple[str, ...]:
    """The one argv builder used by both the preview and the job."""
    quality, strip = validate_options(options)
    selector, _ = frame_selection(src_id, dst_id, dst_id)
    settings: list[str] = []
    if strip:
        settings += ["-auto-orient", "-strip"]
    settings += preset_args(dst_id, quality)
    settings += TARGET_SETTINGS.get(dst_id, ())
    return (
        magick,
        *EXECUTION_LIMITS,
        "-limit", "time", str(max(1, int(timeout))),
        f"{CODERS[src_id]}:{input_ref(src_id, fd)}{selector}",
        *settings,
        f"{CODERS[dst_id]}:{output_name}",
    )


# TRANSMUTE's own policy (denies delegates, all non-supported coders, "@" paths),
# loaded via MAGICK_CONFIGURE_PATH for every probe, job and validation.
POLICY_DIR = os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir, "data", "imagemagick")
POLICY_DIR = os.path.realpath(POLICY_DIR)
POLICY_FILE = os.path.join(POLICY_DIR, "policy.xml")


def magick_env() -> dict[str, str]:
    return {"MAGICK_CONFIGURE_PATH": POLICY_DIR}


#: A coder TRANSMUTE's policy refuses; used to prove the policy is enforced.
ENFORCEMENT_PROBE = ("-size", "1x1", "xc:red", "null:")
NOT_AUTHORIZED = "not authorized by the security policy"


def effective_policies(listed: list[MagickPolicy], enforced: Callable[[], bool]) -> list[MagickPolicy]:
    """The policies to evaluate routes against.

    Normally ``magick -list policy`` (every loaded file, merged). ImageMagick
    7.1.2-36 (Arch, Nov 2026) lists nothing although policies are applied. Then
    TRANSMUTE's own ``policy.xml`` is read directly, and ``enforced()`` must
    show that ImageMagick really applies it (a coder it denies is refused);
    otherwise this fails closed. System policies loaded alongside can only be
    stricter for these checks to matter, since TRANSMUTE's file denies first."""
    if listed:
        return listed
    if not enforced():
        raise CapabilityError("ImageMagick lists no policy and did not refuse a coder TRANSMUTE's policy denies: "
                              "the policy is not in effect")
    return parse_policy_file(POLICY_FILE)


def _policy_file_check() -> CapabilityCheck:
    try:
        st = os.stat(POLICY_FILE)
    except OSError as exc:
        return CapabilityCheck(CapabilityLevel.POLICY, "transmute policy file", False, f"missing: {exc.strerror}")
    safe = stat.S_ISREG(st.st_mode) and not st.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
    return CapabilityCheck(CapabilityLevel.POLICY, "transmute policy file", safe,
                           POLICY_FILE if safe else "not a regular file or writable by group/others")


def _transmute_policy_loaded(policies: list) -> CapabilityCheck:
    ours = [p for p in policies if p.source and os.path.realpath(p.source) == POLICY_FILE]
    denies_delegates = any(p.domain == "delegate" and p.pattern == "*" and p.rights == frozenset({"none"})
                           for p in ours)
    return CapabilityCheck(CapabilityLevel.POLICY, "transmute policy loaded", denies_delegates,
                           "delegates denied by TRANSMUTE policy" if denies_delegates
                           else "ImageMagick did not load TRANSMUTE's policy (MAGICK_CONFIGURE_PATH ignored?)")


# Resource limits passed to every executed `magick` (verified accepted by IM 7.1.2).
EXECUTION_LIMITS = (
    "-limit", "memory", "1GiB",
    "-limit", "map", "2GiB",
    "-limit", "disk", "8GiB",
    "-limit", "width", "32KP",
    "-limit", "height", "32KP",
    "-limit", "area", "512MP",
)


def _refuses_denied_coder(probe: CapabilityProbe, tool: Any) -> bool:
    outcome = probe.runner((tool.path, *ENFORCEMENT_PROBE), env=controlled_env(extra=magick_env()),
                           timeout=probe.timeout, expected_executable=tool.launch_identity)
    return outcome.returncode != 0 and NOT_AUTHORIZED in outcome.stderr.tail


class ImageMagickBackend(Backend, ExecutableBackend):
    id = "imagemagick"
    name = "ImageMagick"
    requirements = (Requirement("magick", "image conversion", package_hint="imagemagick"),)
    can_plan = True
    execution_tools = ("magick",)

    def capabilities(self) -> Iterable[Capability]:
        yield from pairs(self.id, READ, WRITE)

    def plan(self, request: ConversionRequest) -> ConversionPlan:
        ensure_distinct(request.source, request.output)
        src_id, dst_id = request.source_format.id, request.target_format.id
        _, frame_warnings = frame_selection(src_id, dst_id, request.target_format.name)
        output_name = f"output.{request.target_format.extension}"
        argv = convert_argv("magick", src_id, dst_id, "<input-fd>", output_name, request.options,
                            DEFAULT_JOB_TIMEOUT)
        step = CommandStep(argv, f"convert to {request.target_format.name}: reads {request.source} through a "
                                 f"verified open descriptor (<input-fd>), writes {output_name} in a private staging "
                                 f"directory, then publishes it as {request.output} (or 'name (1)' etc. if taken)")
        return ConversionPlan(self.id, request, (step,), warnings=(*PLAN_WARNINGS, *frame_warnings))

    # -- execution contract -------------------------------------------------

    def verify_route(self, source: FileFormat, target: FileFormat, probe: CapabilityProbe) -> RouteVerification:
        checks: list[CapabilityCheck] = []
        tool, exe = probe.executable_check("magick")
        checks.append(exe)
        if tool is None:
            return RouteVerification(self.id, source.id, target.id, tuple(checks))
        src_coder, dst_coder = CODERS.get(source.id), CODERS.get(target.id)
        if src_coder is None or dst_coder is None or not self.supports(source, target):
            checks.append(CapabilityCheck(CapabilityLevel.DECODER, f"{source.id}->{target.id}", False,
                                          "route not declared by this backend"))
            return RouteVerification(self.id, source.id, target.id, tuple(checks), (tool,))
        checks.append(_policy_file_check())
        try:
            formats = probe.magick_formats(tool, magick_env())
            policies = effective_policies(probe.magick_policies(tool, magick_env()),
                                          lambda: _refuses_denied_coder(probe, tool))
        except CapabilityError as exc:
            checks.append(CapabilityCheck(CapabilityLevel.DECODER, src_coder, False, exc.message))
            return RouteVerification(self.id, source.id, target.id, tuple(checks), (tool,))

        src_fmt, dst_fmt = formats.get(src_coder), formats.get(dst_coder)
        checks.append(CapabilityCheck(CapabilityLevel.DECODER, src_coder, bool(src_fmt and src_fmt.read),
                                      "coder can read" if src_fmt and src_fmt.read else "coder missing or read-only"))
        dst_ok = bool(dst_fmt and dst_fmt.write)
        checks.append(CapabilityCheck(CapabilityLevel.ENCODER, dst_coder, dst_ok,
                                      "coder can write" if dst_ok else "coder missing or cannot write"))
        sig_ok = signatures.has_signature_check(target.extension)
        checks.append(CapabilityCheck(CapabilityLevel.ENCODER, f"verify .{target.extension}", sig_ok,
                                      "output signature check available" if sig_ok else "no output signature check"))
        checks.append(_transmute_policy_loaded(policies))
        for domain, subjects, right in (
            ("coder", [src_coder], "read"),
            ("module", [src_fmt.module] if src_fmt else [src_coder], "read"),
            ("coder", [dst_coder], "write"),
            ("module", [dst_fmt.module] if dst_fmt else [dst_coder], "write"),
            ("path", [input_ref(source.id, 0)], "read"),
            ("path", [f"output.{target.extension}"], "write"),
        ):
            ok, reason = magick_policy_allows(policies, domain=domain, subjects=subjects, right=right)
            checks.append(CapabilityCheck(CapabilityLevel.POLICY, f"{domain}:{subjects[0]}:{right}", ok, reason))
        modules = {"source": src_fmt.module if src_fmt else src_coder, "target": dst_fmt.module if dst_fmt else dst_coder}
        return RouteVerification(self.id, source.id, target.id, tuple(checks), (tool,),
                                 evidence={"policies": tuple(policies), "modules": modules})

    def revalidate_route(self, route: RouteVerification, ctx: ExecutionContext,
                         probe: CapabilityProbe) -> tuple[CapabilityCheck, ...]:
        """Policy can change without the binary changing (policy.xml edited,
        a new file in a search path). Re-read it at job time, under the job's
        deadline/cancellation, and require it to be unchanged; also evaluate
        the path domain against the actual descriptor name used."""
        outcome = run_tool(ctx, (ctx.tools["magick"].path, "-list", "policy"), "ImageMagick policy re-check",
                           extra_env=magick_env())
        if outcome.returncode != 0 or outcome.stdout.truncated:
            return (job_check(CapabilityLevel.POLICY, "policy re-check", False, "could not re-read policy"),)
        def enforced() -> bool:
            probe_outcome = run_tool(ctx, (ctx.tools["magick"].path, *ENFORCEMENT_PROBE), "ImageMagick policy probe",
                                     extra_env=magick_env())
            return probe_outcome.returncode != 0 and NOT_AUTHORIZED in probe_outcome.stderr.tail
        try:
            current = tuple(effective_policies(parse_magick_policies(outcome.stdout.tail), enforced))
        except CapabilityError as exc:
            return (job_check(CapabilityLevel.POLICY, "policy re-check", False, exc.message),)
        checks = [job_check(
            CapabilityLevel.POLICY, "policy unchanged since verification",
            current == route.evidence.get("policies"),
            "unchanged" if current == route.evidence.get("policies") else "policy changed; prepare the job again",
        )]
        src_id = route.source
        for subject, right in ((input_ref(src_id, ctx.input_fd), "read"), (ctx.output_name, "write")):
            ok, reason = magick_policy_allows(current, domain="path", subjects=[subject], right=right)
            checks.append(job_check(CapabilityLevel.POLICY, f"path:{subject}:{right}", ok, reason))
        return tuple(checks)

    def validate_output(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection,
                        output_fd: int) -> tuple[CapabilityCheck, ...]:
        """Decode the staged output's headers with ``identify -ping`` forcing
        the target coder. Any stderr, non-zero exit, missing frame or zero
        dimension is a failure. This is a structural check, not a full decode."""
        coder = CODERS[request.target_format.id]
        outcome = run_tool(ctx, (ctx.tools["magick"].path, "identify", *EXECUTION_LIMITS,
                                 "-ping", "-format", "%m %w %h\\n",
                                 f"{coder}:{input_ref(request.target_format.id, output_fd)}"),
                           "output validation", pass_fds=(output_fd,), max_capture_bytes=256 * 1024,
                           extra_env=magick_env())
        frames = [line.split() for line in outcome.stdout.tail.splitlines() if line.strip()]
        problems = []
        if outcome.returncode != 0:
            problems.append(f"identify exited {outcome.returncode}")
        if outcome.stderr.tail.strip():
            problems.append(outcome.stderr.tail.strip().splitlines()[-1][:200])
        if outcome.stdout.truncated:
            problems.append("identify output truncated")
        if not frames:
            problems.append("no image found")
        for frame in frames:
            if len(frame) != 3 or frame[0].upper() != coder or not all(x.isdigit() and int(x) > 0 for x in frame[1:]):
                problems.append(f"unexpected frame description {' '.join(frame)!r}")
                break
        return (job_check(CapabilityLevel.ENCODER, f"output {coder}", not problems,
                                "; ".join(problems) if problems else f"{len(frames)} image(s) identified"),)

    def inspect_input(self, request: ConversionRequest, ctx: ExecutionContext, probe: CapabilityProbe) -> InputInspection:
        head = os.pread(ctx.input_fd, signatures.HEAD_BYTES, 0)
        ok = signatures.matches(ctx.input_extension, head)
        detail = "content matches extension" if ok else f"content does not look like .{ctx.input_extension}"
        checks = [job_check(CapabilityLevel.INPUT, "signature", ok, detail)]
        info: dict[str, Any] = {}
        src_id, dst_id = request.source_format.id, request.target_format.id
        if ok and frame_selection(src_id, dst_id, "")[0]:
            # Only the first frame will be written: count frames so the job can
            # warn when some are actually discarded.
            frames = self._count_frames(src_id, ctx)
            if frames is None:
                checks.append(job_check(CapabilityLevel.INPUT, "frames", False,
                                        "ImageMagick could not read the image (damaged or unsupported file)"))
            else:
                info["frames"] = frames
        return InputInspection(tuple(checks), info=info)

    @staticmethod
    def _count_frames(src_id: str, ctx: ExecutionContext) -> int | None:
        outcome = run_tool(ctx, (ctx.tools["magick"].path, "identify", *EXECUTION_LIMITS, "-ping", "-format", "x\\n",
                                 f"{CODERS[src_id]}:{input_ref(src_id, ctx.input_fd)}"),
                           "frame count", pass_fds=(ctx.input_fd,), max_capture_bytes=256 * 1024,
                           extra_env=magick_env())
        frames = outcome.stdout.tail.count("x")
        if outcome.returncode != 0 or frames == 0:
            return None
        return frames

    def build_command(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection) -> JobCommand:
        src_id, dst_id = request.source_format.id, request.target_format.id
        argv = convert_argv(ctx.tools["magick"].path, src_id, dst_id, ctx.input_fd, ctx.output_name,
                            request.options, ctx.timeout)
        warnings: list[dict[str, Any]] = []
        frames = inspection.info.get("frames", 1)
        if frames > 1:
            warnings.append({"code": "frames_discarded", "frames": frames,
                             "message": f"only the first of {frames} frames/pages was converted "
                                        f"({request.target_format.name} holds one image)"})
        quality = request.options.get("quality")
        if quality is not None and not preset_args(dst_id, quality):
            warnings.append({"code": "preset_not_applicable", "preset": quality,
                             "message": f"{request.target_format.name} is lossless here; "
                                        f"the '{quality}' preset does not change it"})
        return JobCommand(argv, f"convert to {request.target_format.name}", extra_env=magick_env(),
                          warnings=tuple(warnings))
