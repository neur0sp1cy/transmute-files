"""``transmute-files`` command-line interface.

* ``convert`` converts images, audio (including audio extracted from
  video files), video and documents through :class:`transmute_files.jobs.JobRunner` (originals are
  never modified; outputs never replace an existing file).
* ``doctor``, ``formats``, ``capabilities``, ``plan`` and ``info`` only
  inspect: they run read-only tool probes at most and never write files.

Nothing here installs software. Parsing and rendering only; the work happens
in the registry and job runner.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
from collections.abc import Callable, Sequence
from pathlib import Path

from transmute_core.output import ArgumentParser, add_json_flag, emit_json, run_cli
from transmute_files import __version__, dependencies, install
from transmute_core.errors import (
    BatchIncompleteError,
    CapabilityError,
    JobCancelledError,
    NotSupportedError,
    TransmuteError,
    UsageError,
    exit_code_for,
)
from transmute_core.runner import CancelToken
from transmute_files.backends.ffmpeg import (
    AUDIO_PRESETS, REMUX_TARGETS, RESOLUTIONS, VIDEO_CODECS, VIDEO_TARGETS, probe_media,
)
from transmute_files.backends.imagemagick import PRESETS, QUALITY_PRESETS
from transmute_files.capabilities import CapabilityProbe
from transmute_files.documents import document_facts
from transmute_files.archive_jobs import (
    archive_facts, archive_target, prepare_convert, prepare_create, prepare_extract,
)
from transmute_files.secrets import ArchiveSecrets, Secret, parse_secrets_json
from dataclasses import replace
from transmute_files.archives import LEVELS, levels_apply
from transmute_files.formats import FORMATS, SINGLE_FILE_COMPRESSION, MediaKind, detect_format, resolve_format
from transmute_files.jobs import JobRunner, PreparedJob
from transmute_files.registry import BackendRegistry, default_registry

PROG = "transmute-files"

# Overridable in tests.
_registry_factory = default_registry
_probe_factory = CapabilityProbe
_runner_factory = JobRunner


def _registry() -> BackendRegistry:
    return _registry_factory()


def _cmd_doctor(args: argparse.Namespace) -> int:
    """Engine facts, then per category: which tools are found, what they
    enable, and the Arch packages (with the exact command) for what is
    missing. Read-only: it never installs anything."""
    registry = _registry()
    statuses = registry.status()
    by_id = {b.id: b for b in registry.backends}
    deps = dependencies.inventory(registry.env)
    dependencies.refine_encrypted(deps, _seven_zip_abilities(registry, deps))
    engine = install.engine_info()
    terminal = install.command_status()
    if args.json:
        emit_json({
            "ok": True,
            "command": "doctor",
            "result": {
                "engine": engine,
                **deps,
                "terminal_command": terminal,
                "backends": [
                    {
                        "id": s.backend,
                        "name": by_id[s.backend].name,
                        "available": s.available,  # kept for compatibility; == tools_found
                        "tools_found": s.tools_found,
                        "capability_verified": s.capability_verified,
                        "can_plan": by_id[s.backend].can_plan,
                        "tools": [{"name": t.name, "path": t.path} for t in s.tools],
                        "missing": [{"tool": m.tool, "package_hint": m.package_hint} for m in s.missing],
                    }
                    for s in statuses
                ],
            },
        })
        return 0
    where = (f"bundled with the Omarchy plugin ({Path(engine['location']).parent.parent})" if engine["bundled"]
             else f"Python package ({engine['location']})")
    print(f"TRANSMUTE Files {engine['version']} (engine API {engine['api']}) · Python {engine['python']}")
    print(f"engine: {where}")
    print("required: Python 3.11 or newer: found. Everything below is optional; each category works on its own.\n")
    for cat in deps["categories"]:
        found = [t["name"] + (f" {t['version']}" if t.get("version") else "") for t in cat["tools"] if t["found"]]
        print(f"[{cat['state']:<7}] {cat['name']:<19} {cat['enables']}")
        if found:
            print(f"          found:   {', '.join(found)}")
        for t in cat["tools"]:
            if not t["found"]:
                kind = "needs" if t["required"] else "adds"
                print(f"          missing: {t['name']} (Arch package {t['package']}) {kind} {t['purpose']}")
        if cat.get("note"):
            print(f"          limit:   {cat['note']}")
        if cat["install_command"]:
            print(f"          install: {cat['install_command']}")
        if cat.get("update_command"):
            print(f"          update:  {cat['update_command']}")
    if deps["install_missing_command"]:
        print(f"\nEverything missing:  {deps['install_missing_command']}")
    print(f"Every category:      {deps['install_all_command']}")
    print("TRANSMUTE never installs packages or runs sudo itself; run these commands yourself if you want them.")
    if engine["bundled"]:
        states = {"linked": "linked", "absent": "not linked (optional: 'transmute-files link')",
                  "other_engine": "points to another TRANSMUTE engine ('transmute-files link' repoints it)",
                  "foreign": "taken by another installation (left alone)"}
        print(f"\nterminal command {terminal['path']}: {states[terminal['state']]}")
        if terminal["state"] == "linked" and not terminal["bin_dir_on_path"]:
            print(f"          note: {Path(terminal['path']).parent} is not on PATH")
    print("\nfound = the executable is on PATH (7-Zip's version is checked too). Codecs, coders, delegates")
    print("and security policy are NOT verified here, so 'found' does not mean a conversion will work.")
    print("'formats --outputs' and 'capabilities --from X --to Y' check routes; 'convert' checks again before running.")
    return 0


def _cmd_link(args: argparse.Namespace) -> int:
    result = install.link()
    if args.json:
        emit_json({"ok": True, "command": "link", "result": result})
    else:
        verb = {"unchanged": "already linked", "linked": "linked", "relinked": "relinked"}[result["action"]]
        print(f"{result['path']} → {result['target']} ({verb})")
        if not result["bin_dir_on_path"]:
            print(f"note: {Path(result['path']).parent} is not on your PATH; add it to use 'transmute-files'")
    return 0


def _cmd_unlink(args: argparse.Namespace) -> int:
    result = install.unlink()
    if args.json:
        emit_json({"ok": True, "command": "unlink", "result": result})
    elif result["action"] == "removed":
        print(f"removed {result['path']}")
    elif result["action"] == "left_alone":
        print(f"{result['path']} is not TRANSMUTE's link; left unchanged")
    else:
        print(f"{result['path']}: not linked; nothing to do")
    return 0


def _cmd_uninstall(args: argparse.Namespace) -> int:
    result = install.uninstall()
    if args.json:
        emit_json({"ok": True, "command": "uninstall", "result": result})
        return 0
    cmd = result["command"]
    if cmd["action"] == "removed":
        print(f"removed the terminal command {cmd['path']}")
    elif cmd["action"] == "left_alone":
        print(f"{cmd['path']} is not TRANSMUTE's link; left unchanged")
    print(f"removed the engine cache {result['cache']}" if result["cache_removed"] else "no engine cache to remove")
    print("Kept: your conversion outputs, settings, and all system packages (remove packages with pacman if you want).")
    print(f"To remove the plugin and its bundled engine: {result['next']}")
    return 0


#: A typical source per kind for checking that an output format is usable.
_SAMPLE_SOURCE = {MediaKind.IMAGE: ("png", "jpeg"), MediaKind.AUDIO: ("wav", "flac"), MediaKind.VIDEO: ("mp4", "mkv"),
                  MediaKind.DOCUMENT: ("docx", "odt")}


def _seven_zip_abilities(registry: BackendRegistry, deps: dict[str, object]) -> dict[str, object] | None:
    """What the found 7-Zip can do, from the same checks every job runs
    (version floor, AES codec): ``None`` when 7-Zip is not on PATH or did not
    report itself. Costs one cached ``7z i``."""
    cat = next(c for c in deps["categories"] if c["id"] == "encrypted")  # type: ignore[union-attr]
    seven = next((b for b in registry.backends if b.id == "sevenzip"), None)
    if seven is None or not all(t["found"] for t in cat["tools"]):
        return None
    from transmute_files.backends.sevenzip import SAFE_LINKS_VERSION
    probe = _probe_factory()
    creates = seven.verify_operation("create", None, resolve_format("zip"), probe)  # type: ignore[attr-defined]
    opens = seven.verify_operation("extract", resolve_format("7z"), None, probe)  # type: ignore[attr-defined]
    version = next((c.detail for c in opens.checks if c.subject == "7-Zip version"), None)
    if version is None:
        return None
    version = version.split(";")[0]
    return {"version": None if version == "unknown" else version, "creates": creates.verified,
            "opens": opens.verified, "opens_needs": f"{SAFE_LINKS_VERSION[0]}.{SAFE_LINKS_VERSION[1]:02d}"}


def _verified_outputs(registry: BackendRegistry) -> dict[str, object]:
    """Output formats with at least one verified route from a typical source of
    the same kind (and video → GIF), the usable video codecs, and whether
    stream copy is possible. Static checks only, like 'capabilities'."""
    probe = _probe_factory()
    outputs = []
    for fmt in FORMATS:
        if fmt.kind not in _SAMPLE_SOURCE:
            continue
        first, other = _SAMPLE_SOURCE[fmt.kind]
        source = resolve_format(other if fmt.id == first else first)
        if not registry.routes(source, fmt):
            continue  # input-only format
        verified = any(v.verified for v in registry.verify_routes(source, fmt, probe))
        outputs.append({"id": fmt.id, "name": fmt.name, "kind": fmt.kind.value, "verified": verified})
    video_ok = any(o["verified"] for o in outputs if o["kind"] == "video")
    codecs: list[str] = []
    if video_ok:
        try:
            encoders = probe.ffmpeg_components(probe.resolve_tool("ffmpeg")).encoders
        except TransmuteError:
            encoders = frozenset()
        codecs = [name for name, enc in VIDEO_CODECS.items() if enc in encoders]
    # The verified document matrix (source -> targets): document routes differ
    # per source (PDF only extracts text; EPUB needs Pandoc).
    doc_formats = [f for f in FORMATS if f.kind is MediaKind.DOCUMENT]
    routes: dict[str, list[str]] = {}
    for src in doc_formats:
        ok = [dst.id for dst in doc_formats if dst.id != src.id and registry.routes(src, dst)
              and any(v.verified for v in registry.verify_routes(src, dst, probe))]
        if ok:
            routes[src.id] = ok
    pdf_text = "txt" in routes.get("pdf", [])
    # Document tools that are not installed, with the Arch package to install
    # (informational; TRANSMUTE never installs anything).
    missing = sorted({(m.tool, m.package_hint or "") for st, b in zip(registry.status(), registry.backends)
                      if any(resolve_format(c.target).kind is MediaKind.DOCUMENT for c in b.capabilities())
                      for m in st.missing})
    documents = {"routes": routes, "pdf_text": pdf_text,
                 "missing_tools": [{"tool": t, "package": pkg} for t, pkg in missing]}
    return {"outputs": outputs, "video_codecs": codecs, "copy_streams": video_ok, "documents": documents,
            "archives": _verified_archives(registry, probe)}


def _verified_archives(registry: BackendRegistry, probe: CapabilityProbe) -> dict[str, object]:
    """What this machine can create, extract and convert (static checks)."""
    from transmute_files import archives as arc
    by_id = {b.id: b for b in registry.backends}
    bsdtar, compress = by_id.get("archive"), by_id.get("compress")

    def ok(backend: object, op: str, src: str | None, dst: str | None) -> bool:
        if backend is None:
            return False
        route = backend.verify_operation(op, resolve_format(src) if src else None,  # type: ignore[attr-defined]
                                         resolve_format(dst) if dst else None, probe)
        return bool(route.verified)

    create = [f for f in arc.WRITABLE if ok(bsdtar, "create", None, f)]
    create += [f for f in arc.SINGLE if ok(compress, "create", None, f)]
    extract = [f for f in arc.READABLE if ok(bsdtar, "extract", f, None)]
    extract += [f for f in arc.SINGLE if ok(compress, "extract", f, None)]
    convert = {}
    for src in arc.READABLE:
        targets = [dst for dst in arc.WRITABLE if dst != src and src in extract and dst in create
                   and ok(bsdtar, "convert", src, dst)]
        if targets:
            convert[src] = targets
    statuses = {st.backend: st for st in registry.status()}
    missing: list[dict[str, str]] = []
    for backend_id in ("archive", "compress"):
        backend, status = by_id.get(backend_id), statuses.get(backend_id)
        if backend is None or status is None:
            continue
        for req, tool in zip(backend.requirements, status.tools):
            if not tool.available:
                missing.append({"tool": req.tool, "package": req.package_hint or ""})
    seven = by_id.get("sevenzip")
    encrypt = [f for f in ("zip", "7z") if ok(seven, "create", None, f)]
    decrypt = [f for f in ("zip", "7z", "rar") if ok(seven, "extract", f, None)]
    if seven is not None and not encrypt:
        status = statuses.get("sevenzip")
        if status is not None and not status.available:
            missing.append({"tool": "7z", "package": "7zip"})
    return {"create": create, "extract": extract, "convert": convert,
            "levels": [f for f in create if arc.levels_apply(f)], "encrypt": encrypt, "decrypt": decrypt,
            "missing_tools": missing}


def _cmd_formats(args: argparse.Namespace) -> int:
    registry = _registry()
    if getattr(args, "outputs", False):
        result = _verified_outputs(registry)
        if args.json:
            emit_json({"ok": True, "command": "formats", "result": result})
            return 0
        for o in result["outputs"]:  # type: ignore[union-attr]
            print(f"  [{'ok  ' if o['verified'] else 'FAIL'}] {o['kind']:<8} {o['id']}")
        print(f"video codecs: {', '.join(result['video_codecs']) or 'none'}")  # type: ignore[arg-type]
        print(f"copy streams (remux): {'yes' if result['copy_streams'] else 'no'}")
        arcs = result["archives"]  # type: ignore[index]
        print(f"archives: create {', '.join(arcs['create']) or 'none'}; extract {', '.join(arcs['extract']) or 'none'}")
        docs = result["documents"]  # type: ignore[index]
        print(f"pdf text extraction: {'yes' if docs['pdf_text'] else 'no'}")
        for m in docs["missing_tools"]:
            print(f"document tool not installed: {m['tool']}" + (f" (Arch package: {m['package']})" if m["package"] else ""))
        return 0
    if args.source:
        fmt = resolve_format(args.source)
        targets = registry.targets_for(fmt, available_only=args.available)
        if args.json:
            emit_json({"ok": True, "command": "formats", "result": {"source": fmt.id, "targets": targets}})
        else:
            scope = " (tools found on PATH; capability not verified)" if args.available else " (declared)"
            print(f"{fmt.name} ({fmt.id}) conversion targets{scope}:")
            for target, backends in targets.items():
                print(f"  {target:<10} via {', '.join(backends)}")
            if not targets:
                print("  (nothing" + (" with installed tools" if args.available else "") + ")")
        return 0
    if args.json:
        emit_json({
            "ok": True,
            "command": "formats",
            "result": [
                {"id": f.id, "name": f.name, "kind": f.kind.value, "extensions": list(f.extensions), "mime": f.mime}
                for f in FORMATS
            ],
        })
        return 0
    for kind in MediaKind:
        members = [f for f in FORMATS if f.kind is kind]
        print(f"{kind.value}: " + ", ".join(f"{f.id} (.{', .'.join(f.extensions)})" for f in members))
    return 0


def _cmd_plan(args: argparse.Namespace) -> int:
    registry = _registry()
    output_dir = Path(args.output_dir) if args.output_dir else None
    plan = registry.plan(Path(args.input), args.to, output_dir=output_dir, options=_image_options(args))
    if args.json:
        emit_json({"ok": True, "command": "plan", "result": plan.to_dict()})
        return 0
    print(f"backend: {plan.backend}")
    print(f"input:   {plan.request.source}")
    print(f"output:  {plan.request.output}")
    for step in plan.steps:
        print(f"step:    {step.description}")
        print("argv:    " + " ".join(repr(a) if (" " in a or not a) else a for a in step.argv))
    print(f"status:  {'verified' if plan.execution_verified else 'NOT VERIFIED FOR EXECUTION'}")
    for warning in plan.warnings:
        print(f"warning: {warning}")
    print("\n(dry run: nothing was executed; 'convert' runs this after checking capabilities and the input)")
    return 0


def _cmd_capabilities(args: argparse.Namespace) -> int:
    registry = _registry()
    source, target = resolve_format(args.source), resolve_format(args.target)
    verifications = registry.verify_routes(source, target, _probe_factory())
    if not verifications:
        raise NotSupportedError(f"no executable backend for {source.name} -> {target.name}")
    verified = any(v.verified for v in verifications)
    if args.json:
        payload = {"source": source.id, "target": target.id, "verified": verified,
                   "routes": [v.to_dict() for v in verifications]}
        if verified:
            emit_json({"ok": True, "command": "capabilities", "result": payload})
            return 0
        raise CapabilityError(f"{source.id} -> {target.id} is not eligible for execution", details=payload)
    for v in verifications:
        status = "ELIGIBLE (all static capability checks passed)" if v.verified else "NOT ELIGIBLE (a check failed)"
        print(f"{v.backend}: {source.id} -> {target.id}: {status}")
        for c in v.checks:
            line = f"  [{'ok  ' if c.ok else 'FAIL'}] {c.phase:<6} {c.level.value:<10} {c.subject:<28} {c.detail}"
            print(line.rstrip())
        missing = v.to_dict()["missing_levels"]
        if missing:
            print(f"  missing levels: {', '.join(missing)}")
    print("\nThese are static checks (tool probes, independent of any input). Each job additionally runs")
    print("job-time checks: executable identity at launch, policy re-read, input inspection and output")
    print("validation. Eligible does not guarantee that a conversion succeeds or that the tool is safe")
    print("against malicious input.")
    return 0 if verified else int(CapabilityError.exit_code)


# --- convert -------------------------------------------------------------------

_TARGETS_HELP = ("png, jpeg (jpg), webp, avif, tiff, gif, bmp, ico · mp3, aac (m4a), ogg, flac, wav, opus, aiff, "
                 "alac (m4a) · mp4, mkv, mov, webm · pdf, docx, odt, md, txt, html, rtf, epub · archives: zip, 7z, "
                 "tar, tar.gz, tar.bz2, tar.xz, tar.zst")


def _image_options(args: argparse.Namespace, target_id: str | None = None) -> dict[str, object]:
    """``--quality`` given -> that preset. Not given -> ``balanced`` for
    ``convert`` where presets apply (lossy/compressed targets), nothing
    otherwise, so lossless targets don't warn about an implicit default."""
    options: dict[str, object] = {}
    quality = getattr(args, "quality", None)
    remux = bool(getattr(args, "copy_streams", False))
    if remux:
        if quality:
            raise UsageError("--quality does not apply when copying streams (nothing is re-encoded)")
        options["remux"] = True
    video_codec = getattr(args, "video_codec", None)
    if video_codec:
        options["video_codec"] = video_codec
    if quality is None and not remux and (target_id in PRESETS or target_id in AUDIO_PRESETS
                                          or target_id in VIDEO_TARGETS):
        quality = "balanced"
    if quality:
        options["quality"] = quality
    if getattr(args, "strip", False):
        options["strip"] = True
    resolution = getattr(args, "resolution", None)
    if resolution and resolution != "original":
        options["resolution"] = resolution  # applied to video sources only (see _convert_one)
    return options


class _Events:
    """``--progress``: JSON lines on stdout while the batch runs (``--json``),
    or a single updating status line on stderr (human mode). The final JSON
    envelope is unchanged and always the last stdout line."""

    def __init__(self, as_json: bool, total: int) -> None:
        self.as_json = as_json
        self.total = total
        self.lock = threading.Lock()

    def emit(self, event: dict[str, object]) -> None:
        with self.lock:
            if self.as_json:
                sys.stdout.write(json.dumps({**event, "total": self.total}, ensure_ascii=False,
                                            separators=(",", ":")) + "\n")
                sys.stdout.flush()
            elif event["event"] == "progress":
                name = Path(str(event["input"])).name
                pct = f"{event['fraction'] * 100:5.1f}%" if "fraction" in event else \
                      f"{event.get('out_time_s', 0):.0f} s"
                sys.stderr.write(f"\r[{int(event['file']) + 1}/{self.total}] {name}  {pct}   ")  # type: ignore[call-overload]
                sys.stderr.flush()

    def end_line(self) -> None:
        if not self.as_json:
            with self.lock:
                sys.stderr.write("\r\033[K")
                sys.stderr.flush()

    def observer(self, index: int, raw: str):  # type: ignore[no-untyped-def]
        # FFmpeg's out_time can dip while it interleaves streams; reported
        # progress only ever moves forward.
        best = {"fraction": -1.0, "out_time_s": -1.0}

        def on_event(ev) -> None:  # type: ignore[no-untyped-def]
            if ev.kind != "progress":
                return
            data = {k: ev.data[k] for k in ("fraction", "out_time_s") if k in ev.data}
            key = "fraction" if "fraction" in data else "out_time_s"
            if key not in data or data[key] <= best[key]:
                return
            best[key] = data[key]
            self.emit({"event": "progress", "file": index, "input": raw, **data})
        return on_event


class _CancelOnSignal:
    """SIGINT/SIGTERM cancel the running job instead of killing the CLI, so the
    tool's process group is stopped and staging cleaned up (main thread only)."""

    SIGNALS = (signal.SIGINT, signal.SIGTERM)

    def __init__(self, token: CancelToken) -> None:
        self.token = token
        self.previous: dict[int, object] = {}

    def __enter__(self) -> _CancelOnSignal:
        if threading.current_thread() is threading.main_thread():
            for sig in self.SIGNALS:
                self.previous[sig] = signal.signal(sig, lambda *_: self.token.cancel())
        return self

    def __exit__(self, *exc: object) -> None:
        for sig, handler in self.previous.items():
            signal.signal(sig, handler)  # type: ignore[arg-type]


def _file_size(path: object) -> int | None:
    """Size of a file, or the total size of the files in a folder (archives:
    folder inputs and extracted folders). Symlinks are not followed."""
    try:
        p = Path(str(path))
        st = p.lstat()
    except (OSError, TypeError):
        return None
    if not p.is_dir() or p.is_symlink():
        return st.st_size
    total = 0
    for root, _dirs, files in os.walk(p):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def _check_route_kind(source_format, target_kind: MediaKind, target_id: str = "") -> None:  # type: ignore[no-untyped-def]
    """Images convert to images (and videos to GIF); audio targets take audio
    files or the audio track of a video; video targets take videos; documents
    convert only to documents."""
    if source_format.kind is MediaKind.ARCHIVE or target_kind is MediaKind.ARCHIVE:
        if source_format.kind is not MediaKind.ARCHIVE:
            raise NotSupportedError(f"{source_format.name} is not an archive; use 'archive' to pack files")
        if target_kind is not MediaKind.ARCHIVE:
            raise NotSupportedError(f"{source_format.name} is an archive; use 'extract' to unpack it")
        if source_format.id in SINGLE_FILE_COMPRESSION or target_id in SINGLE_FILE_COMPRESSION:
            raise NotSupportedError("GZ, BZ2, XZ and ZST hold one file, not an archive: use 'archive FILE --to gz' "
                                    "to compress a file and 'extract' to decompress it")
        return
    if source_format.kind is MediaKind.DOCUMENT and target_kind is not MediaKind.DOCUMENT:
        raise NotSupportedError(f"{source_format.name} is a document; choose a document format to convert it")
    if target_kind is MediaKind.DOCUMENT and source_format.kind is not MediaKind.DOCUMENT:
        raise NotSupportedError(f"{source_format.name} is not a document")
    if target_kind is MediaKind.IMAGE and source_format.kind is MediaKind.VIDEO and target_id == "gif":
        return
    if target_kind is MediaKind.IMAGE and source_format.kind is not MediaKind.IMAGE:
        raise NotSupportedError(f"{source_format.name} is not an image; choose an audio format to convert it")
    if target_kind is MediaKind.AUDIO and source_format.kind not in (MediaKind.AUDIO, MediaKind.VIDEO):
        raise NotSupportedError(f"{source_format.name} has no audio to convert")
    if target_kind is MediaKind.VIDEO and source_format.kind is not MediaKind.VIDEO:
        raise NotSupportedError(f"{source_format.name} is not a video")


def _prepare_conversion(registry: BackendRegistry, probe: CapabilityProbe, raw: str, target: str,
                        output_dir: Path | None, options: dict[str, object],
                        target_kind: MediaKind) -> PreparedJob:
    source_format = None
    try:
        source_format = detect_format(Path(raw))
    except TransmuteError:
        pass  # prepare_job reports the precise problem
    if source_format is not None:
        _check_route_kind(source_format, target_kind, target)
    if source_format is not None and source_format.kind is not MediaKind.VIDEO and (
            options.get("remux") or options.get("video_codec")):
        raise UsageError("--copy-streams and --video-codec apply to video files only")
    if source_format is None or source_format.kind is not MediaKind.VIDEO:
        options = {k: v for k, v in options.items() if k != "resolution"}
    return registry.prepare_job(Path(raw), target, probe=probe, output_dir=output_dir, options=options)


def _prepare_archive_conversion(registry: BackendRegistry, probe: CapabilityProbe, raw: str, target: str,
                                output_dir: Path | None, options: dict[str, object],
                                secrets: ArchiveSecrets) -> PreparedJob:
    try:
        source_format = detect_format(Path(raw))
    except TransmuteError:
        source_format = None
    if source_format is not None:
        _check_route_kind(source_format, MediaKind.ARCHIVE, target)
    return prepare_convert(registry, raw, target, probe=probe, output_dir=output_dir, options=options,
                           secrets=secrets)


def _convert_one(registry: BackendRegistry, probe: CapabilityProbe, runner: JobRunner, raw: str, target: str,
                 output_dir: Path | None, options: dict[str, object], token: CancelToken,
                 target_kind: MediaKind = MediaKind.IMAGE, events: _Events | None = None,
                 index: int = 0, prepare: Callable[[], PreparedJob] | None = None,
                 inputs: Sequence[str] | None = None) -> dict[str, object]:
    """One job and its result entry. ``prepare`` replaces the conversion
    preparation (archive create/extract); ``inputs`` lists every input of a
    multi-input job (the entry's ``input`` is the first one)."""
    sizes = [_file_size(i) for i in (inputs or [raw])]
    entry: dict[str, object] = {"input": raw, "state": "failed", "job": None, "output": None, "output_name": None,
                                "input_bytes": sum(sizes) if all(isinstance(x, int) for x in sizes) else None,  # type: ignore[arg-type]
                                "output_bytes": None, "warnings": [], "error": None}
    if inputs is not None:
        entry["inputs"] = list(inputs)
    try:
        job = prepare() if prepare is not None else _prepare_conversion(
            registry, probe, raw, target, output_dir, options, target_kind)
    except TransmuteError as exc:
        entry["error"] = exc.to_dict()
        return entry
    if events:
        events.emit({"event": "start", "file": index, "input": raw})
    result = runner.run(job, cancel=token, on_event=events.observer(index, raw) if events else None)
    data = result.to_dict()
    entry.update({
        "job": data["job"], "state": data["state"], "output": data["output"], "output_name": data["output_name"],
        "output_path_status": data["output_path_status"], "warnings": data["warnings"], "error": data["error"],
        "output_bytes": _file_size(result.output) if result.output else None,
    })
    return entry


def _human_size(n: object) -> str:
    if not isinstance(n, int):
        return "?"
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return "?"  # pragma: no cover


def _print_entry(entry: dict[str, object]) -> None:
    inputs = entry.get("inputs") or []
    name = f"{len(inputs)} items" if len(inputs) > 1 else Path(str(entry["input"])).name  # type: ignore[arg-type]
    state = entry["state"]
    if state == "completed":
        out = entry["output"] or f"{entry['output_name']} (directory moved; see warnings)"
        line = f"✓ {name} → {out}  {_human_size(entry['input_bytes'])} → {_human_size(entry['output_bytes'])}"
        if isinstance(entry["input_bytes"], int) and isinstance(entry["output_bytes"], int) and entry["input_bytes"]:
            line += f" ({(entry['output_bytes'] - entry['input_bytes']) * 100 / entry['input_bytes']:+.0f}%)"
        print(line)
    elif state == "not_started":
        print(f"– {name}: not started (cancelled)")
    elif state == "cancelled":
        print(f"✗ {name}: cancelled (no output written)")
    else:
        error = entry["error"] or {}
        print(f"✗ {name}: {error.get('message', 'failed')}")  # type: ignore[union-attr]
        tail = (error.get("details") or {}).get("stderr_tail", "")  # type: ignore[union-attr]
        if tail.strip():
            print(f"    {tail.strip().splitlines()[-1][:200]}")
        if error.get("hint"):  # type: ignore[union-attr]
            print(f"    hint: {error['hint']}")  # type: ignore[index]
    for warning in entry["warnings"]:  # type: ignore[union-attr]
        print(f"    warning: {warning.get('message', warning.get('code'))}")
    sys.stdout.flush()


def _cmd_convert(args: argparse.Namespace) -> int:
    target = resolve_format(args.to)
    output_dir = Path(args.output_dir) if args.output_dir else None
    secrets: ArchiveSecrets | None = None
    if target.kind is MediaKind.ARCHIVE:
        if getattr(args, "quality", None) or getattr(args, "strip", False):
            raise UsageError("--quality and --strip do not apply to archives; use --level")
        options: dict[str, object] = {"operation": "convert"}
        if args.level or levels_apply(target.id):
            options["level"] = args.level or "balanced"
        if args.encrypt and target.id not in ("zip", "7z"):
            raise UsageError(f"{target.name} cannot be encrypted", hint="only ZIP and 7z support encryption (AES-256)")
        secrets = _read_secrets(args, want_new=args.encrypt)
    else:
        if getattr(args, "level", None) or args.encrypt or args.allow_unencrypted or args.secrets_stdin \
                or args.ask_password:
            raise UsageError("--level and the password options apply to archives only")
        options = _image_options(args, target.id)
    registry, probe = _registry(), _probe_factory()
    runner = _runner_factory(probe)
    token = CancelToken()
    entries: list[dict[str, object]] = []
    events = _Events(bool(args.json), len(args.inputs)) if getattr(args, "progress", False) else None
    with _CancelOnSignal(token):
        for index, raw in enumerate(args.inputs):
            if token.cancelled:
                entries.append({"input": raw, "state": "not_started", "job": None, "output": None,
                                "output_name": None, "input_bytes": _file_size(raw), "output_bytes": None,
                                "warnings": [], "error": None})
            elif secrets is not None:
                entries.append(_with_password_retries(args, raw, secrets, lambda sec, raw=raw, index=index: _convert_one(
                    registry, probe, runner, raw, target.id, output_dir, options, token, target.kind, events, index,
                    prepare=lambda: _prepare_archive_conversion(registry, probe, raw, target.id, output_dir, options,
                                                                sec))))
            else:
                entries.append(_convert_one(registry, probe, runner, raw, target.id, output_dir, options, token,
                                            target.kind, events, index))
            if events:
                events.end_line()
                events.emit({"event": "file", "file": index, "input": raw, "state": entries[-1]["state"]})
            if not args.json:
                _print_entry(entries[-1])

    result = {"target": target.id, "quality": options.get("quality"), "strip": bool(options.get("strip")),
              "mode": "copy_streams" if options.get("remux") else "convert"}
    if target.kind is MediaKind.ARCHIVE:
        result.update(operation="convert", level=options.get("level"), encrypted=bool(args.encrypt))
    return _finish(args, "convert", entries, result)


def _finish(args: argparse.Namespace, command: str, entries: list[dict[str, object]],
            result: dict[str, object]) -> int:
    """The batch envelope (JSON) or summary line, and the exit code."""
    counts = {state: sum(1 for e in entries if e["state"] == state)
              for state in ("completed", "failed", "cancelled", "not_started")}
    result = {**result, "jobs": entries, "summary": {"total": len(entries), **counts}}
    error: dict[str, object] | None = None
    if counts["cancelled"] or counts["not_started"]:
        error = JobCancelledError(f"cancelled: {counts['completed']} converted, {counts['cancelled']} interrupted, "
                                  f"{counts['not_started']} not started").to_dict()
    elif counts["failed"] == 1 and len(entries) == 1:
        error = {k: v for k, v in (entries[0]["error"] or {}).items() if k != "details"}  # type: ignore[union-attr]
    elif counts["failed"]:
        error = BatchIncompleteError(f"{counts['failed']} of {len(entries)} files failed").to_dict()
    exit_code = int(exit_code_for(str(error.get("code")))) if error else 0

    if args.json:
        payload: dict[str, object] = {"ok": error is None, "command": command}
        if error is not None:
            payload["error"] = error
        payload["result"] = result
        emit_json(payload)
        return exit_code
    if len(entries) > 1 or error is not None:
        verb = {"archive": "created", "extract": "extracted"}.get(command, "converted")
        parts = [f"{counts['completed']} {verb}"]
        parts += [f"{counts[k]} {k.replace('_', ' ')}" for k in ("failed", "cancelled", "not_started") if counts[k]]
        print(", ".join(parts))
    return exit_code


# --- passwords (M5A) ------------------------------------------------------------------
# Passwords come from a terminal prompt (no echo) or from --secrets-stdin (one
# JSON object on stdin, for the GUI and scripts). Never from arguments or the
# environment; never printed, logged or put into results.

SECRETS_STDIN_MAX = 64 * 1024


def _has_terminal() -> bool:
    try:
        os.close(os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY))
        return True
    except OSError:
        return False


def _prompt(text: str) -> Secret:
    if not _has_terminal():
        raise UsageError("no terminal for the password prompt", hint="pass passwords with --secrets-stdin")
    import getpass
    return Secret(getpass.getpass(text))


def _prompt_new_password() -> Secret:
    first = _prompt("New archive password: ")
    if not first.matches(_prompt("Repeat the password: ")):
        raise UsageError("the passwords do not match")
    return first


def _read_secrets(args: argparse.Namespace, *, want_new: bool) -> ArchiveSecrets:
    data: dict[str, object] = {}
    if getattr(args, "secrets_stdin", False):
        raw = sys.stdin.read(SECRETS_STDIN_MAX + 1)
        if len(raw) > SECRETS_STDIN_MAX:
            raise UsageError("--secrets-stdin input is too large")
        data = parse_secrets_json(raw)
        del raw
    # The existing archive's password first, then the new archive's.
    password = data.get("password")
    if getattr(args, "ask_password", False) and password is None and not data.get("per_input"):
        password = _prompt("Archive password: ")
    new = data.get("new_password") if want_new else None
    if want_new and new is None:
        if getattr(args, "secrets_stdin", False):
            raise UsageError("--encrypt with --secrets-stdin needs \"new_password\"")
        new = _prompt_new_password()
    return ArchiveSecrets(password=password, per_input=dict(data.get("per_input") or {}),  # type: ignore[arg-type]
                          new_password=new, encrypt_names=not getattr(args, "no_encrypt_names", False),  # type: ignore[arg-type]
                          allow_unencrypted=bool(getattr(args, "allow_unencrypted", False)))


def _with_password_retries(args: argparse.Namespace, raw: str, secrets: ArchiveSecrets,
                           run: Callable[[ArchiveSecrets], dict[str, object]]) -> dict[str, object]:
    """Run once; at a terminal (without --secrets-stdin), ask for the password
    when it is missing or wrong, up to three times."""
    interactive = not getattr(args, "secrets_stdin", False) and _has_terminal()
    for attempt in range(4):
        entry = run(secrets)
        code = (entry.get("error") or {}).get("code")  # type: ignore[union-attr]
        if not interactive or attempt == 3 or code not in ("password_required", "incorrect_password"):
            return entry
        if code == "incorrect_password" and not args.json:
            print(f"✗ {Path(raw).name}: wrong password", file=sys.stderr)
        secret = _prompt(f"Password for {Path(raw).name}: ")
        secrets = replace(secrets, per_input={**secrets.per_input, raw: secret})
    return entry  # pragma: no cover


def _cmd_archive(args: argparse.Namespace) -> int:
    """Pack all inputs into one archive (or compress one file)."""
    target = archive_target(args.to)
    level = args.level or ("balanced" if levels_apply(target.id) else None)
    options: dict[str, object] = {"level": level} if level else {}
    if args.encrypt and target.id not in ("zip", "7z"):
        raise UsageError(f"{target.name} cannot be encrypted", hint="only ZIP and 7z support encryption (AES-256)")
    secrets = _read_secrets(args, want_new=args.encrypt) if args.encrypt else None
    output_dir = Path(args.output_dir) if args.output_dir else None
    registry, probe = _registry(), _probe_factory()
    runner = _runner_factory(probe)
    token = CancelToken()
    events = _Events(bool(args.json), 1) if getattr(args, "progress", False) else None
    with _CancelOnSignal(token):
        entry = _convert_one(registry, probe, runner, args.inputs[0], target.id, output_dir, options, token,
                             MediaKind.ARCHIVE, events, 0, inputs=args.inputs,
                             prepare=lambda: prepare_create(registry, args.inputs, target.id, probe=probe,
                                                            output_dir=output_dir, name=args.name, options=options,
                                                            secrets=secrets))
        if events:
            events.end_line()
            events.emit({"event": "file", "file": 0, "input": args.inputs[0], "state": entry["state"]})
        if not args.json:
            _print_entry(entry)
    return _finish(args, "archive", [entry], {"operation": "create", "target": target.id, "level": level,
                                              "name": args.name, "encrypted": bool(args.encrypt)})


def _cmd_extract(args: argparse.Namespace) -> int:
    """Unpack each archive into its own folder (or decompress GZ/BZ2/XZ/ZST)."""
    output_dir = Path(args.output_dir) if args.output_dir else None
    secrets = _read_secrets(args, want_new=False)
    registry, probe = _registry(), _probe_factory()
    runner = _runner_factory(probe)
    token = CancelToken()
    entries: list[dict[str, object]] = []
    events = _Events(bool(args.json), len(args.inputs)) if getattr(args, "progress", False) else None
    with _CancelOnSignal(token):
        for index, raw in enumerate(args.inputs):
            if token.cancelled:
                entries.append({"input": raw, "state": "not_started", "job": None, "output": None,
                                "output_name": None, "input_bytes": _file_size(raw), "output_bytes": None,
                                "warnings": [], "error": None})
            else:
                entries.append(_with_password_retries(args, raw, secrets, lambda sec, raw=raw, index=index: _convert_one(
                    registry, probe, runner, raw, "", output_dir, {}, token, MediaKind.ARCHIVE, events, index,
                    prepare=lambda: prepare_extract(registry, raw, probe=probe, output_dir=output_dir, secrets=sec))))
            if events:
                events.end_line()
                events.emit({"event": "file", "file": index, "input": raw, "state": entries[-1]["state"]})
            if not args.json:
                _print_entry(entries[-1])
    return _finish(args, "extract", entries, {"operation": "extract"})


def _cmd_info(args: argparse.Namespace) -> int:
    """Read-only facts per file: format and size for any file; duration,
    bitrate, channels, sample rate and codec for audio and video; page count
    (PDF) or word count (text, DOCX, ODT, EPUB) for documents."""
    probe = _probe_factory()
    entries: list[dict[str, object]] = []
    for raw in args.inputs:
        entry: dict[str, object] = {"input": raw, "format": None, "kind": None, "bytes": _file_size(raw),
                                    "media": None, "error": None}
        try:
            fmt = detect_format(Path(raw))
            entry.update({"format": fmt.id, "kind": fmt.kind.value})
            if fmt.kind in (MediaKind.AUDIO, MediaKind.VIDEO):
                entry["media"] = probe_media(Path(raw), probe)
            elif fmt.kind is MediaKind.DOCUMENT:
                entry["document"] = document_facts(Path(raw), probe)
            elif fmt.kind is MediaKind.ARCHIVE:
                entry["archive"] = archive_facts(Path(raw), probe)
        except TransmuteError as exc:
            entry["error"] = exc.to_dict()
        entries.append(entry)
    failed = [e for e in entries if e["error"]]
    if args.json:
        payload: dict[str, object] = {"ok": not failed, "command": "info", "result": {"files": entries}}
        if failed:
            payload["error"] = (failed[0]["error"] if len(entries) == 1
                                else BatchIncompleteError(f"{len(failed)} of {len(entries)} files could not be read").to_dict())
        emit_json(payload)
    else:
        for e in entries:
            name = Path(str(e["input"])).name
            if e["error"]:
                print(f"✗ {name}: {e['error']['message']}")  # type: ignore[index]
                continue
            media = e["media"] or {}
            line = f"{name}: {e['format']} ({e['kind']}), {_human_size(e['bytes'])}"
            doc = e.get("document") or {}
            if doc.get("pages"):
                line += f", {doc['pages']} page{'s' if doc['pages'] != 1 else ''}"
            if doc.get("words") is not None:
                line += f", {doc['words']} words"
            if doc.get("encrypted"):
                line += ", password-protected"
            arc = e.get("archive") or {}
            if arc.get("files") is not None and not arc.get("single_file"):
                files, dirs = arc["files"], arc["dirs"]
                line += (f", {files} file{'s' if files != 1 else ''}, {dirs} folder{'s' if dirs != 1 else ''}, "
                         f"{_human_size(arc['unpacked_bytes'])} unpacked")
                if arc.get("ratio") is not None:
                    line += f", archive is {arc['ratio'] * 100:.0f}% of that"
            if arc.get("encrypted"):
                line += ", password-protected"
            if arc.get("unsafe"):
                line += ", UNSAFE: " + arc["unsafe"][0]
            audio = media.get("audio") if isinstance(media, dict) else None
            if isinstance(media, dict) and media.get("duration_s"):
                line += f", {_duration(media['duration_s'])}"
            video = media.get("video_info") if isinstance(media, dict) else None
            if video:
                line += f", {video['codec']} {video['width']}×{video['height']}"
                if video.get("fps"):
                    line += f" {video['fps']:g} fps"
            if audio:
                line += f", {audio['codec']}"
                if audio.get("sample_rate"):
                    line += f" {audio['sample_rate'] / 1000:g} kHz"
                if audio.get("channels"):
                    line += f" {audio['channels']} ch"
            if isinstance(media, dict) and media.get("bit_rate"):
                line += f", {round(media['bit_rate'] / 1000)} kbit/s"
            if isinstance(media, dict) and media.get("audio_streams") == 0:
                line += ", no audio stream"
            print(line)
    if not failed:
        return 0
    return int(exit_code_for(str(failed[0]["error"]["code"]))) if len(entries) == 1 else 1  # type: ignore[index]


def _duration(seconds: object) -> str:
    total = int(round(float(seconds)))  # type: ignore[arg-type]
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def build_parser() -> ArgumentParser:
    parser = ArgumentParser(
        prog=PROG,
        description="TRANSMUTE Files: local-first file conversion. Originals are never modified and "
                    "existing files are never replaced.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    common = add_json_flag(parser)
    sub = parser.add_subparsers(dest="command", metavar="COMMAND", parser_class=ArgumentParser)

    p_doctor = sub.add_parser("doctor", parents=[common],
                              help="report the engine, which conversion tools are found per category, and "
                                   "the Arch packages that would add the missing ones (installs nothing)")
    p_doctor.set_defaults(handler=_cmd_doctor)

    p_link = sub.add_parser("link", parents=[common],
                            help="make 'transmute-files' a terminal command: symlink ~/.local/bin/transmute-files "
                                 "to the plugin's bundled engine (never replaces another file)")
    p_link.set_defaults(handler=_cmd_link)
    p_unlink = sub.add_parser("unlink", parents=[common],
                              help="remove ~/.local/bin/transmute-files if it is TRANSMUTE's link")
    p_unlink.set_defaults(handler=_cmd_unlink)
    p_uninstall = sub.add_parser("uninstall", parents=[common],
                                 help="remove what the engine keeps outside the plugin (terminal link, cache); "
                                      "then remove the plugin with 'omarchy plugin remove'")
    p_uninstall.set_defaults(handler=_cmd_uninstall)

    p_formats = sub.add_parser("formats", parents=[common], help="list formats, or targets for one source format")
    p_formats.add_argument("--from", dest="source", metavar="FORMAT", help="show conversion targets for FORMAT")
    p_formats.add_argument("--outputs", action="store_true",
                           help="list output formats with a verified conversion route on this system (runs "
                                "read-only tool probes), plus available video codecs and stream copy")
    p_formats.add_argument("--available", action="store_true",
                           help="only targets whose tools are found on PATH (capability not verified)")
    p_formats.set_defaults(handler=_cmd_formats)

    p_caps = sub.add_parser("capabilities", parents=[common],
                            help="check whether a conversion route is eligible for execution (runs read-only tool probes)")
    p_caps.add_argument("--from", dest="source", required=True, metavar="FORMAT")
    p_caps.add_argument("--to", dest="target", required=True, metavar="FORMAT")
    p_caps.set_defaults(handler=_cmd_capabilities)

    p_convert = sub.add_parser(
        "convert", parents=[common],
        help="convert images (png, jpeg, webp, avif, tiff, gif, bmp, ico), audio (mp3, aac, ogg, flac, wav, opus, "
             "aiff, alac; also the audio of videos), video (mp4, mkv, mov, webm; gif from video; avi/mpg inputs) "
             "or documents (pdf, docx, odt, md, txt, html, rtf, epub; doc inputs; pdf to txt extracts text)",
        description="Convert one or more files, one after another. Each output is written next to its input "
                    "(or into --output-dir) as NAME.EXT, or 'NAME (1).EXT' etc. if that name is taken. "
                    "Ctrl-C/SIGTERM cancels the running conversion; remaining files are reported as not started.")
    p_convert.add_argument("inputs", nargs="+", metavar="FILE", help="input image, audio, video or document file(s)")
    p_convert.add_argument("--to", required=True, metavar="FORMAT", help=_TARGETS_HELP)
    p_convert.add_argument("--quality", choices=QUALITY_PRESETS,
                           help="quality preset for lossy targets (jpeg/webp/avif, tiff compression; mp3/aac/ogg/opus; "
                                "video); default: balanced. png, gif, bmp, ico, flac, wav, aiff and alac are lossless "
                                "and unaffected")
    p_convert.add_argument("--strip", action="store_true",
                           help="remove metadata: EXIF/GPS/comments/profiles for images (orientation applied "
                                "first); tags and chapters for audio and video; not available for documents")
    p_convert.add_argument("--resolution", choices=tuple(RESOLUTIONS), default="original",
                           help="video only: limit the short side to 1080p/720p/480p (never upscales); "
                                "default: original")
    p_convert.add_argument("--video-codec", choices=tuple(VIDEO_CODECS),
                           help="video encoder for mp4/mkv/mov: h264 (default, plays everywhere) or hevc "
                                "(H.265: smaller files, needs a newer player)")
    p_convert.add_argument("--copy-streams", action="store_true",
                           help="change the container without re-encoding (remux) to " + "/".join(REMUX_TARGETS)
                                + ": the video and audio are copied exactly; fails if the target container "
                                  "cannot hold them (never falls back to re-encoding)")
    p_convert.add_argument("--level", choices=LEVELS,
                           help="archives only: compression of the new archive (fast, balanced, maximum)")
    p_convert.add_argument("--encrypt", action="store_true",
                           help="archives, to zip/7z: encrypt the new archive (AES-256; password asked or from "
                                "--secrets-stdin)")
    p_convert.add_argument("--no-encrypt-names", action="store_true", help="7z with --encrypt: file names readable")
    p_convert.add_argument("--allow-unencrypted", action="store_true",
                           help="archives: confirm that a password-protected archive may become an unencrypted one")
    p_convert.add_argument("--ask-password", action="store_true",
                           help="archives: ask once for the password of protected archives")
    p_convert.add_argument("--secrets-stdin", action="store_true",
                           help='archives: passwords as one JSON object on stdin: {"password", "passwords", '
                                '"new_password"}')
    p_convert.add_argument("--progress", action="store_true",
                           help="report progress while converting: JSON lines before the final envelope with "
                                "--json, a status line on stderr otherwise")
    p_convert.add_argument("--output-dir", metavar="DIR", help="directory for the outputs (default: next to each input)")
    p_convert.set_defaults(handler=_cmd_convert)

    p_archive = sub.add_parser(
        "archive", parents=[common],
        help="pack files and folders into one archive (zip, 7z, tar, tar.gz, tar.bz2, tar.xz, tar.zst), or "
             "compress one file (gz, bz2, xz, zst)",
        description="Create ONE archive from all inputs, keeping their folder structure (each input becomes a "
                    "top-level item; empty folders are kept, symlinks are stored as links, special files are "
                    "skipped). Saved as NAME.EXT in --output-dir, by default the inputs' common folder (or the "
                    "first input's folder); 'NAME (1).EXT' if taken. gz/bz2/xz/zst compress exactly one file "
                    "(report.txt -> report.txt.gz). Sources are never changed.")
    p_archive.add_argument("inputs", nargs="+", metavar="PATH", help="files and folders to pack")
    p_archive.add_argument("--to", required=True, metavar="FORMAT",
                           help="zip, 7z, tar, tar.gz, tar.bz2, tar.xz, tar.zst · gz, bz2, xz, zst (one file)")
    p_archive.add_argument("--name", metavar="NAME",
                           help="archive name without extension (default: the single input's name, else the "
                                "inputs' common folder name, else 'Archive')")
    p_archive.add_argument("--level", choices=LEVELS,
                           help="compression: fast, balanced (default) or maximum; tar is not compressed. Maximum "
                                "is slower and not always noticeably smaller")
    p_archive.add_argument("--encrypt", action="store_true",
                           help="zip/7z only: AES-256 with a password asked at the terminal (twice, not shown) or "
                                "given with --secrets-stdin; 7z also hides the file names")
    p_archive.add_argument("--no-encrypt-names", action="store_true",
                           help="7z with --encrypt: leave the file names readable (default: encrypted)")
    p_archive.add_argument("--secrets-stdin", action="store_true",
                           help='read passwords as one JSON object from stdin: {"new_password": "..."}')
    p_archive.add_argument("--output-dir", metavar="DIR", help="folder for the archive")
    p_archive.add_argument("--progress", action="store_true", help="report start/end events (no percentage)")
    p_archive.set_defaults(handler=_cmd_archive)

    p_extract = sub.add_parser(
        "extract", parents=[common],
        help="unpack archives (zip, 7z, tar, tar.gz/bz2/xz/zst, rar) into their own folders, or decompress "
             "gz/bz2/xz/zst files",
        description="Each archive is unpacked into a new folder named after it next to it (or in --output-dir); "
                    "an archive holding a single folder or file yields that item. Existing files are never "
                    "replaced: 'NAME (1)' is used. Unsafe archives (absolute paths, '..', links pointing outside, "
                    "device files) and password-protected archives are refused.")
    p_extract.add_argument("inputs", nargs="+", metavar="ARCHIVE", help="archive(s) or compressed file(s)")
    p_extract.add_argument("--output-dir", metavar="DIR", help="folder to unpack into (default: next to each archive)")
    p_extract.add_argument("--ask-password", action="store_true",
                           help="ask once at the terminal for a password used for every protected archive "
                                "(otherwise asked per archive when needed)")
    p_extract.add_argument("--secrets-stdin", action="store_true",
                           help='read passwords as one JSON object from stdin: {"password": "...", '
                                '"passwords": {"ARCHIVE": "..."}}')
    p_extract.add_argument("--progress", action="store_true", help="report start/end events (no percentage)")
    p_extract.set_defaults(handler=_cmd_extract)

    p_info = sub.add_parser("info", parents=[common],
                            help="show format, size, (audio/video) duration, bitrate and channels, (documents) pages or "
                                 "words (read-only)")
    p_info.add_argument("inputs", nargs="+", metavar="FILE", help="file(s) to inspect")
    p_info.set_defaults(handler=_cmd_info)

    p_plan = sub.add_parser("plan", parents=[common], help="show the command a conversion would run (dry run)")
    p_plan.add_argument("input", help="input file")
    p_plan.add_argument("--to", required=True, metavar="FORMAT", help="target format, e.g. webp, mp3, pdf")
    p_plan.add_argument("--output-dir", metavar="DIR", help="directory for the output (default: next to input)")
    p_plan.add_argument("--quality", choices=QUALITY_PRESETS, help="image quality preset (as for convert)")
    p_plan.add_argument("--strip", action="store_true", help="remove image metadata (as for convert)")
    p_plan.set_defaults(handler=_cmd_plan)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    return run_cli(PROG, build_parser, argv)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
