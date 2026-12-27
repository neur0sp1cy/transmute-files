"""FFmpeg backend: audio conversion and extraction (M3A), video conversion
and video → GIF (M3B).

Video jobs (M3B) map the first real video stream (cover art never counts)
and the first audio stream, encode with a quality preset
(:data:`VIDEO_PRESETS`; x264 CRF / VP9 constant quality), downscale by the
short side to an optional resolution (never upscale), keep the source frame
rate, and write MP4/MOV with ``+faststart``. GIFs use a palette, a preset
frame rate and width, and a duration cap. What is dropped (extra audio,
subtitles) is reported as warnings.

Audio jobs map the first real audio stream (``-map 0:a:0``; cover art is a
video stream and never counts), apply a quality preset per target
(:data:`AUDIO_PRESETS`; FLAC and WAV are lossless and take none), resample or
downmix only where the target format requires it (MP3: ≤48 kHz, ≤2
channels), keep 24-bit depth in WAV for high-depth lossless sources, and
report what changed as warnings. Tags are kept unless ``strip`` is set.

Input hardening in the plan (see docs/ARCHITECTURE.md §8.3 for limits):

* ``file:`` prefix — selects the *outer protocol* only. It stops a filename
  such as ``concat:a|b`` or ``http:x`` being interpreted as a protocol URL. It
  does **not** choose the demuxer: without ``-f`` FFmpeg probes the *content*,
  so a file named ``x.mkv`` containing an HLS playlist or ``ffconcat`` script
  would be opened by the ``hls``/``concat`` demuxer, which then opens
  *secondary resources* named inside the file.
* ``-f <demuxer>`` — forces the demuxer that matches the file extension, so
  content probing cannot select a playlist/script demuxer. Names were
  verified against ``ffmpeg -h demuxer=<name>`` (FFmpeg n9.0.2). A mislabelled
  file then fails instead of being reinterpreted.
* ``-protocol_whitelist file`` — any nested open is limited to local files
  (no network). It does *not* stop a demuxer reading other local files.
* ``mov`` demuxer: ``-enable_drefs 0 -use_absolute_path 0`` pin the
  (already default) refusal to follow external data references.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from typing import Any

from pathlib import Path

from transmute_core.errors import CapabilityError, InvalidInputError, NotSupportedError, TransmuteError
from transmute_core.paths import ensure_distinct, resolve_input_file
from transmute_core.process import path_arg
from transmute_core.publish import open_verified_input, snapshot_file
from transmute_core.runner import ProcessSpec, controlled_env, run_process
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
    ResolvedTool,
    RouteVerification,
    job_check,
)
from transmute_files.backends.imagemagick import validate_options
from transmute_files.execution import ExecutableBackend, ExecutionContext, InputInspection, JobCommand, run_tool
from transmute_files.formats import FileFormat, MediaKind, detect_format

VIDEO = ("mp4", "mkv", "mov", "webm")
#: Video formats TRANSMUTE reads but does not write (legacy containers).
VIDEO_INPUT_ONLY = ("avi", "mpeg")
VIDEO_SOURCES = VIDEO + VIDEO_INPUT_ONLY
AUDIO = ("mp3", "wav", "flac", "ogg", "aac", "opus", "aiff")
#: Audio formats written but never detected from a file name (ALAC shares
#: .m4a with AAC; an ALAC .m4a input is read as "aac" and decoded by codec).
AUDIO_OUTPUT_ONLY = ("alac",)

# File extension -> FFmpeg demuxer name, verified with `ffmpeg -h demuxer=NAME`.
# Keyed by extension, not format id, because one format id can map to
# different containers (".m4a" is MP4/mov, ".aac" is raw ADTS).
DEMUXER_BY_EXTENSION: dict[str, str] = {
    "mp4": "mov", "m4v": "mov", "mov": "mov", "m4a": "mov",
    "mkv": "matroska", "webm": "matroska",
    "mp3": "mp3",
    "wav": "wav",
    "flac": "flac",
    "ogg": "ogg", "oga": "ogg",
    "aac": "aac",
    "opus": "ogg",
    "aiff": "aiff", "aif": "aiff",
    "avi": "avi",
    "mpg": "mpeg", "mpeg": "mpeg",
}

DEMUXER_OPTIONS: dict[str, tuple[str, ...]] = {
    "mov": ("-enable_drefs", "0", "-use_absolute_path", "0"),
    # Legacy containers often leave packets without timestamps (B-frames);
    # generate them so copying or transcoding into modern muxers works.
    "mpeg": ("-fflags", "+genpts"),
    "avi": ("-fflags", "+genpts"),
}

PLAN_WARNINGS = (
    "not verified for execution: encoder/muxer availability for the target is not probed",
    "the input is still parsed by FFmpeg's demuxers/decoders; run untrusted media with resource limits",
)


def _file_url(path: str) -> str:
    return "file:" + path


# --- execution (M1A) -----------------------------------------------------------
# Target format -> (muxer, video encoder | None, audio encoder | None). Explicit
# codecs make encoder availability verifiable instead of depending on whatever
# default a given FFmpeg build picks. Names verified with `ffmpeg -h muxer=` and
# `ffmpeg -encoders` (n9.0.2).
TARGETS: dict[str, tuple[str, str | None, str | None]] = {
    "mp4": ("mp4", "libx264", "aac"),
    "mov": ("mov", "libx264", "aac"),
    "mkv": ("matroska", "libx264", "aac"),
    "webm": ("webm", "libvpx-vp9", "libopus"),
    "gif": ("gif", "gif", None),
    "mp3": ("mp3", None, "libmp3lame"),
    "wav": ("wav", None, "pcm_s16le"),
    "flac": ("flac", None, "flac"),
    "ogg": ("ogg", None, "libvorbis"),
    "aac": ("ipod", None, "aac"),  # .m4a
    "opus": ("opus", None, "libopus"),
    "aiff": ("aiff", None, "pcm_s16be"),
    "alac": ("ipod", None, "alac"),  # .m4a
}
PROBE_MAX_BYTES = 1024 * 1024

# Muxer -> demuxer used to read our own output back for validation, and the
# codec name ffprobe reports for each encoder we select.
OUTPUT_DEMUXER = {"mp4": "mov", "mov": "mov", "ipod": "mov", "matroska": "matroska", "webm": "matroska",
                  "gif": "gif", "mp3": "mp3", "wav": "wav", "flac": "flac", "ogg": "ogg", "opus": "ogg",
                  "aiff": "aiff"}
ENCODER_CODEC = {"libx264": "h264", "libvpx-vp9": "vp9", "gif": "gif", "aac": "aac", "libopus": "opus",
                 "libmp3lame": "mp3", "pcm_s16le": "pcm_s16le", "pcm_s24le": "pcm_s24le", "flac": "flac",
                 "libvorbis": "vorbis", "libx265": "hevc", "pcm_s16be": "pcm_s16be", "pcm_s24be": "pcm_s24be",
                 "alac": "alac"}

# --- audio (M3A) ----------------------------------------------------------------
#: Quality presets per lossy audio target. MP3 and Vorbis use their encoders'
#: VBR quality scales (approximate average bitrates in comments); AAC (the
#: native encoder) uses an average bitrate. FLAC and WAV are lossless: presets
#: don't apply (reported as preset_not_applicable when asked for explicitly).
AUDIO_PRESETS: dict[str, dict[str, tuple[str, ...]]] = {
    "mp3": {"high": ("-q:a", "0"), "balanced": ("-q:a", "2"), "small": ("-q:a", "5")},   # ~245/190/130 kbit/s
    "ogg": {"high": ("-q:a", "8"), "balanced": ("-q:a", "5"), "small": ("-q:a", "3")},   # ~256/160/112 kbit/s
    "aac": {"high": ("-b:a", "256k"), "balanced": ("-b:a", "192k"), "small": ("-b:a", "128k")},
    "opus": {"high": ("-b:a", "192k"), "balanced": ("-b:a", "128k"), "small": ("-b:a", "96k")},
}
LOSSLESS_AUDIO_TARGETS = frozenset({"flac", "wav", "aiff", "alac"})
#: Codecs that store audio without loss (anything else is treated as lossy).
LOSSLESS_CODECS = frozenset({"flac", "alac", "wavpack", "tta", "ape", "mlp", "truehd"})
MP3_MAX_RATE = 48000
MP3_MAX_CHANNELS = 2
_HIGH_DEPTH_FMTS = frozenset({"s32", "s32p", "flt", "fltp", "dbl", "dblp"})

MEDIA_ENTRIES = ("stream=index,codec_type,codec_name,sample_rate,channels,channel_layout,bits_per_raw_sample,"
                 "sample_fmt,bit_rate,width,height,avg_frame_rate,r_frame_rate"
                 ":stream_disposition=attached_pic:format=duration,bit_rate")

# --- video (M3B) ----------------------------------------------------------------
VIDEO_TARGETS = ("mp4", "mkv", "mov", "webm")
#: Video encoder settings per preset. x264: constant rate factor (lower =
#: better) with a speed preset; VP9: constant quality (-b:v 0) with libvpx's
#: speed setting and row multithreading.
VIDEO_PRESETS: dict[str, dict[str, tuple[str, ...]]] = {
    "libx264": {"high": ("-preset", "slow", "-crf", "19"),
                "balanced": ("-preset", "medium", "-crf", "23"),
                "small": ("-preset", "medium", "-crf", "28")},
    "libvpx-vp9": {"high": ("-crf", "26", "-b:v", "0", "-deadline", "good", "-cpu-used", "2", "-row-mt", "1"),
                   "balanced": ("-crf", "32", "-b:v", "0", "-deadline", "good", "-cpu-used", "3", "-row-mt", "1"),
                   "small": ("-crf", "38", "-b:v", "0", "-deadline", "good", "-cpu-used", "4", "-row-mt", "1")},
    # x265's CRF scale sits ~4-6 above x264's for similar quality; its own
    # console logging is silenced (FFmpeg's -loglevel does not reach it).
    "libx265": {"high": ("-preset", "medium", "-crf", "22", "-x265-params", "log-level=error"),
                "balanced": ("-preset", "medium", "-crf", "26", "-x265-params", "log-level=error"),
                "small": ("-preset", "medium", "-crf", "30", "-x265-params", "log-level=error")},
}
#: ``--video-codec``: encoder per choice and the containers that accept it.
VIDEO_CODECS: dict[str, str] = {"h264": "libx264", "hevc": "libx265"}
HEVC_TARGETS = frozenset({"mp4", "mkv", "mov"})

# --- stream copy / remux (M3C) ---------------------------------------------------
#: Codecs each container accepts when streams are copied unchanged. Deliberately
#: limited to combinations that FFmpeg writes without experimental flags and
#: that common players handle; anything else is refused, never re-encoded.
REMUX_TARGETS = ("mp4", "mkv", "mov", "webm")
_PCM = frozenset({"pcm_s16le", "pcm_s16be", "pcm_s24le", "pcm_s24be", "pcm_s32le", "pcm_f32le", "pcm_u8"})
REMUX_VIDEO: dict[str, frozenset[str]] = {
    "mp4": frozenset({"h264", "hevc", "av1", "mpeg4"}),
    "mov": frozenset({"h264", "hevc", "mpeg4", "mjpeg", "prores"}),
    "mkv": frozenset({"h264", "hevc", "av1", "vp8", "vp9", "mpeg4", "mpeg1video", "mpeg2video", "mjpeg",
                      "prores", "theora", "msmpeg4v3"}),
    "webm": frozenset({"vp8", "vp9", "av1"}),
}
REMUX_AUDIO: dict[str, frozenset[str]] = {
    "mp4": frozenset({"aac", "mp3", "alac", "ac3", "eac3"}),
    "mov": frozenset({"aac", "mp3", "alac", "ac3"}) | _PCM,
    "mkv": frozenset({"aac", "mp3", "mp2", "opus", "vorbis", "flac", "alac", "ac3", "eac3", "dts", "truehd"}) | _PCM,
    "webm": frozenset({"opus", "vorbis"}),
}
#: Audio inside video outputs.
VIDEO_AUDIO_PRESETS: dict[str, dict[str, tuple[str, ...]]] = {
    "aac": {"high": ("-b:a", "192k"), "balanced": ("-b:a", "160k"), "small": ("-b:a", "128k")},
    "libopus": {"high": ("-b:a", "160k"), "balanced": ("-b:a", "128k"), "small": ("-b:a", "96k")},
}
#: Short-side limits; "original" keeps the source size.
RESOLUTIONS: dict[str, int | None] = {"original": None, "1080p": 1080, "720p": 720, "480p": 480}
#: Video → GIF: (frames per second, maximum width) per preset, and a length cap.
GIF_PRESETS: dict[str, tuple[int, int]] = {"high": (15, 640), "balanced": (12, 480), "small": (10, 320)}
GIF_MAX_SECONDS = 15
AV_OPTION_KEYS = frozenset({"quality", "strip", "resolution", "video_codec", "remux"})


def _int(value: Any) -> int | None:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _int_or_zero(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _rate(value: Any) -> float | None:
    """ffprobe frame rates are fractions ("30000/1001"); 0/0 means unknown."""
    try:
        num, _, den = str(value).partition("/")
        rate = float(num) / float(den or 1)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return round(rate, 3) if 0 < rate < 1000 else None


def validate_av_options(options: Any) -> tuple[str | None, bool, str]:
    from transmute_core.errors import UsageError
    unknown = sorted(set(options) - AV_OPTION_KEYS)
    if unknown:
        raise UsageError(f"unknown option(s): {', '.join(unknown)}")
    quality, strip = validate_options({k: v for k, v in options.items() if k in ("quality", "strip")})
    resolution = str(options.get("resolution") or "original")
    if resolution not in RESOLUTIONS:
        raise UsageError(f"unknown resolution {resolution!r}", hint=f"choose one of: {', '.join(RESOLUTIONS)}")
    return quality, strip, resolution


def video_mode(options: Any, target_id: str) -> tuple[bool, str]:
    """(stream copy?, video codec choice) for a request, validated against the
    target. Errors are usage errors: they depend only on the options."""
    from transmute_core.errors import UsageError
    remux = bool(options.get("remux"))
    codec = str(options.get("video_codec") or "h264")
    if codec not in VIDEO_CODECS:
        raise UsageError(f"unknown video codec {codec!r}", hint=f"choose one of: {', '.join(VIDEO_CODECS)}")
    if remux:
        if target_id not in REMUX_TARGETS:
            raise UsageError(f"copying streams needs a video container target ({', '.join(REMUX_TARGETS)}), "
                             f"not {target_id}")
        if options.get("video_codec"):
            raise UsageError("--video-codec does not apply when copying streams (nothing is re-encoded)")
        if str(options.get("resolution") or "original") != "original":
            raise UsageError("--resolution does not apply when copying streams (nothing is re-encoded)")
    elif codec == "hevc" and target_id not in HEVC_TARGETS:
        raise UsageError(f"H.265 can be written to {', '.join(sorted(HEVC_TARGETS))}, not {target_id}",
                         hint="WebM holds VP9; leave --video-codec at h264 for other targets")
    return remux, codec


def remux_plan(target_id: str, media: dict[str, Any],
               name: str | None = None) -> tuple[list[str], list[dict[str, Any]], dict[str, Any]]:
    """Stream mapping for a stream copy, or StreamCopyIncompatibleError when the
    target container cannot hold the main streams as they are. Keeps the first
    real video stream and every audio stream the container accepts (extra
    tracks it cannot hold are dropped with a warning); subtitles, data streams
    and cover art are not copied. Returns (args, warnings, expected codecs)."""
    from transmute_core.errors import StreamCopyIncompatibleError
    v = media.get("video_info")
    name = name or target_id.upper()
    if not v:
        raise StreamCopyIncompatibleError("the file has no video stream to copy")
    problems = []
    if v.get("codec") not in REMUX_VIDEO[target_id]:
        problems.append(f"video {v.get('codec') or 'unknown'}")
    tracks = list(media.get("audio_tracks") or [])
    kept = [t for t in tracks if t.get("codec") in REMUX_AUDIO[target_id]]
    if tracks and tracks[0] not in kept:
        problems.append(f"audio {tracks[0].get('codec') or 'unknown'}")
    if problems:
        raise StreamCopyIncompatibleError(
            f"{name} cannot hold this file's {' and '.join(problems)} without re-encoding",
            hint="choose another container (MKV accepts most codecs) or convert instead of copying streams",
            details={"target": target_id, "video_codec": v.get("codec"),
                     "audio_codecs": [t.get("codec") for t in tracks]})
    args = ["-map", f"0:{v.get('index', 0)}"]
    for t in kept:
        args += ["-map", f"0:{t['index']}"]
    args += ["-c", "copy"]
    if target_id in ("mp4", "mov"):
        if v.get("codec") == "hevc":
            args += ["-tag:v", "hvc1"]  # the tag Apple players require for HEVC
        args += ["-movflags", "+faststart"]
    warnings: list[dict[str, Any]] = []
    dropped = [t for t in tracks if t not in kept]
    if dropped:
        warnings.append({"code": "audio_tracks_dropped", "streams": len(dropped),
                         "message": f"{len(dropped)} extra audio track(s) ({', '.join(str(t.get('codec')) for t in dropped)}) "
                                    f"cannot be stored in {name} and were not copied"})
    if media.get("subtitle_streams"):
        warnings.append({"code": "subtitles_dropped", "streams": media["subtitle_streams"],
                         "message": "subtitles are not carried over"})
    expected = {"video": v.get("codec"), "audio": [t.get("codec") for t in kept]}
    return args, warnings, expected


def remux_checks(streams: list[dict[str, Any]], expected: dict[str, Any]) -> tuple[CapabilityCheck, ...]:
    """Stream copy: the output must hold exactly the mapped streams, in map
    order (``-map`` video, then each kept audio track), each with its original
    codec and at least one packet. Two AAC tracks in must be two AAC tracks
    out; a missing or empty track fails (an audio track with no packets in
    the source is therefore refused rather than published unverified)."""
    def packets(s: dict[str, Any]) -> int:
        try:
            return int(s.get("nb_read_packets", 0))
        except (TypeError, ValueError):
            return 0

    checks = []
    for kind, codecs in (("video", [expected.get("video")]), ("audio", list(expected.get("audio") or []))):
        out = [s for s in streams if s.get("codec_type") == kind]
        if len(out) != len(codecs):
            checks.append(job_check(CapabilityLevel.ENCODER, f"output {kind} streams", False,
                                    f"{len(out)} {kind} stream(s), expected {len(codecs)}"))
        for i, codec in enumerate(codecs):
            got = out[i] if i < len(out) else {}
            n = packets(got)
            ok = got.get("codec_name") == str(codec) and n > 0
            label = f"output {kind}:{codec}" if kind == "video" else f"output audio #{i + 1}:{codec}"
            checks.append(job_check(CapabilityLevel.ENCODER, label, ok,
                                    f"{n} packet(s)" if ok else
                                    ("stream missing" if not got else
                                     f"{got.get('codec_name') or 'unknown'} with {n} packet(s)")))
    return tuple(checks)


def _even(n: float) -> int:
    return max(2, int(round(n / 2)) * 2)


def scaled_size(width: int | None, height: int | None, resolution: str) -> tuple[int, int] | None:
    """Target size for a short-side limit, or None to keep the source size
    (no limit, unknown size, or the source is already at or below it)."""
    limit = RESOLUTIONS.get(resolution)
    if not limit or not width or not height or min(width, height) <= limit:
        return None
    f = limit / min(width, height)
    return _even(width * f), _even(height * f)


def video_settings(target_id: str, venc: str, aenc: str | None, quality: str | None, resolution: str,
                   media: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    """Mapping, encoder and filter arguments plus warnings for a video (or
    video → GIF) conversion."""
    q = quality or "balanced"
    v = media.get("video_info") or {}
    w, h = v.get("width"), v.get("height")
    args: list[str] = ["-map", f"0:{v.get('index', 0)}"]
    warnings: list[dict[str, Any]] = []
    has_audio = media.get("audio_index") is not None
    limit = RESOLUTIONS.get(resolution)
    if limit and w and h and min(w, h) <= limit and target_id != "gif":  # GIF presets set their own size
        warnings.append({"code": "resolution_kept", "resolution": resolution,
                         "message": f"the source is {w}×{h}; kept its size (no upscaling to {resolution})"})
    if target_id == "gif":
        fps, max_w = GIF_PRESETS[q]
        size = scaled_size(w, h, resolution) or ((w, h) if w and h else None)
        if size and size[0] > max_w:
            size = (max_w, max(2, int(round(size[1] * max_w / size[0]))))
        scale = f"scale={size[0]}:{size[1]}:flags=lanczos," if size else f"scale='min(iw,{max_w})':-2:flags=lanczos,"
        args += ["-an", "-vf", f"fps={fps},{scale}split[a][b];[a]palettegen=stats_mode=diff[p];"
                               "[b][p]paletteuse=dither=bayer:bayer_scale=4"]
        duration = media.get("duration_s")
        if duration and duration > GIF_MAX_SECONDS:
            args += ["-t", str(GIF_MAX_SECONDS)]
            warnings.append({"code": "gif_trimmed", "seconds": GIF_MAX_SECONDS,
                             "message": f"GIFs are limited to the first {GIF_MAX_SECONDS} s "
                                        f"(the video is {duration:.0f} s)"})
        if has_audio:
            warnings.append({"code": "gif_no_audio", "message": "GIF has no sound; the audio is not included"})
        return args, warnings
    if has_audio and aenc:
        args += ["-map", f"0:{media['audio_index']}"]
    size = scaled_size(w, h, resolution)
    scale = f"scale={size[0]}:{size[1]}" if size else "scale=trunc(iw/2)*2:trunc(ih/2)*2"
    args += ["-c:v", venc, *VIDEO_PRESETS.get(venc, {}).get(q, ()), "-pix_fmt", "yuv420p", "-vf", scale]
    if has_audio and aenc:
        args += ["-c:a", aenc, *VIDEO_AUDIO_PRESETS.get(aenc, {}).get(q, ())]
    else:
        args += ["-an"]
    if target_id in ("mp4", "mov"):
        if venc == "libx265":
            args += ["-tag:v", "hvc1"]  # the tag Apple players require for HEVC
        args += ["-movflags", "+faststart"]
    if (media.get("audio_streams") or 0) > 1:
        warnings.append({"code": "extra_audio_streams", "streams": media["audio_streams"],
                         "message": f"the input has {media['audio_streams']} audio streams; only the first was kept"})
    if media.get("subtitle_streams"):
        warnings.append({"code": "subtitles_dropped", "streams": media["subtitle_streams"],
                         "message": "subtitles are not carried over"})
    return args, warnings


def _is_lossless_codec(codec: str) -> bool:
    return codec in LOSSLESS_CODECS or codec.startswith("pcm_")


def summarize_streams(data: Any) -> dict[str, Any]:
    """Reduce ffprobe JSON to what conversions and the GUI need. The first
    audio stream is the one converted; video streams flagged ``attached_pic``
    are cover art, not video."""
    streams = [s for s in (data.get("streams") or []) if isinstance(s, dict)] if isinstance(data, dict) else []
    fmt = data.get("format") if isinstance(data, dict) and isinstance(data.get("format"), dict) else {}
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    video = [s for s in streams if s.get("codec_type") == "video"]
    cover = [s for s in video if (s.get("disposition") or {}).get("attached_pic") == 1]
    real_video = [s for s in video if s not in cover]
    first = audio[0] if audio else None
    subtitles = [s for s in streams if s.get("codec_type") == "subtitle"]
    try:
        duration = float(fmt.get("duration")) if fmt.get("duration") not in (None, "N/A") else None
    except (TypeError, ValueError):
        duration = None
    summary: dict[str, Any] = {
        "duration_s": round(duration, 3) if duration and duration > 0 else None,
        "bit_rate": _int(fmt.get("bit_rate")),
        "audio_streams": len(audio),
        "video": bool(real_video),
        "cover_art": bool(cover),
        "subtitle_streams": len(subtitles),
        "audio_index": _int_or_zero(first.get("index")) if first is not None else None,
        "audio_tracks": [{"index": _int_or_zero(s.get("index")), "codec": str(s.get("codec_name") or "")}
                         for s in audio],
        "audio": None,
        "video_info": None,
    }
    if real_video:
        v = real_video[0]
        summary["video_info"] = {
            "index": _int_or_zero(v.get("index")),
            "codec": str(v.get("codec_name") or ""),
            "width": _int(v.get("width")),
            "height": _int(v.get("height")),
            "fps": _rate(v.get("avg_frame_rate")) or _rate(v.get("r_frame_rate")),
            "bit_rate": _int(v.get("bit_rate")),
        }
    if first is not None:
        codec = str(first.get("codec_name") or "")
        bits = _int(first.get("bits_per_raw_sample"))
        sample_fmt = str(first.get("sample_fmt") or "")
        summary["audio"] = {
            "codec": codec,
            "sample_rate": _int(first.get("sample_rate")),
            "channels": _int(first.get("channels")),
            "channel_layout": first.get("channel_layout") or None,
            "bits": bits,
            "bit_rate": _int(first.get("bit_rate")),
            "lossless": _is_lossless_codec(codec),
            "high_depth": (bits or 0) > 16 or (codec.startswith("pcm_") and sample_fmt in _HIGH_DEPTH_FMTS),
        }
    return summary


def audio_encoder_for(target_id: str, audio: dict[str, Any] | None) -> str | None:
    """The audio encoder for a target. WAV keeps 24-bit depth for high-depth
    lossless sources (pcm_s24le); 16-bit otherwise, as for decoded lossy audio."""
    aenc = TARGETS[target_id][2]
    if audio and audio.get("lossless") and audio.get("high_depth"):
        if target_id == "wav":
            return "pcm_s24le"
        if target_id == "aiff":
            return "pcm_s24be"
    return aenc


def audio_settings(target_id: str, quality: str | None, audio: dict[str, Any] | None,
                   info: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    """Encoder settings and user-facing warnings for an audio conversion."""
    args: list[str] = []
    warnings: list[dict[str, Any]] = []
    preset = AUDIO_PRESETS.get(target_id, {}).get(quality or "", ())
    args += preset
    if quality and not preset:
        warnings.append({"code": "preset_not_applicable", "preset": quality,
                         "message": f"{TARGET_NAMES.get(target_id, target_id)} is lossless; "
                                    f"the '{quality}' preset does not change it"})
    audio = audio or {}
    rate, channels = audio.get("sample_rate"), audio.get("channels")
    if target_id == "mp3" and rate and rate > MP3_MAX_RATE:
        args += ["-ar", str(MP3_MAX_RATE)]
        warnings.append({"code": "resampled", "from_hz": rate, "to_hz": MP3_MAX_RATE,
                         "message": f"MP3 supports up to 48 kHz; resampled from {rate / 1000:g} kHz"})
    if target_id == "mp3" and channels and channels > MP3_MAX_CHANNELS:
        args += ["-ac", str(MP3_MAX_CHANNELS)]
        warnings.append({"code": "downmixed", "from_channels": channels, "to_channels": MP3_MAX_CHANNELS,
                         "message": f"MP3 holds at most 2 channels; downmixed {channels} → 2"})
    if target_id == "flac" and not (audio.get("lossless") and audio.get("high_depth")):
        # Decoded lossy or 16-bit audio: store 16-bit (the encoder would pick
        # 32-bit from float samples, doubling the size for nothing).
        args += ["-sample_fmt", "s16"]
    if target_id == "alac" and not (audio.get("lossless") and audio.get("high_depth")):
        args += ["-sample_fmt", "s16p"]  # likewise: ALAC would otherwise store 32-bit
    if target_id in LOSSLESS_AUDIO_TARGETS and audio.get("codec") and not audio.get("lossless"):
        warnings.append({"code": "lossy_source", "codec": audio.get("codec"),
                         "message": f"the source is already lossy ({audio.get('codec')}); "
                                    f"{TARGET_NAMES.get(target_id, target_id)} keeps it exactly as decoded "
                                    "but cannot restore detail that was removed"})
    if (info.get("audio_streams") or 0) > 1:
        warnings.append({"code": "extra_audio_streams", "streams": info["audio_streams"],
                         "message": f"the input has {info['audio_streams']} audio streams; only the first was converted"})
    if info.get("cover_art"):
        warnings.append({"code": "cover_art_not_kept", "message": "embedded cover art is not carried over"})
    return args, warnings


TARGET_NAMES = {"mp3": "MP3", "wav": "WAV", "flac": "FLAC", "ogg": "Ogg Vorbis", "aac": "AAC", "opus": "Opus",
                "aiff": "AIFF", "alac": "ALAC"}


def probe_media(path: Path, probe: CapabilityProbe, *, timeout: float = 20.0) -> dict[str, Any]:
    """Read-only media facts for one audio/video file (the ``info`` command):
    same hardening as job inspection (verified fd, signature check, forced
    demuxer, fd-only protocol, controlled environment, pinned executable)."""
    src = resolve_input_file(path)
    fmt = detect_format(src)
    if fmt.kind not in (MediaKind.AUDIO, MediaKind.VIDEO):
        raise NotSupportedError(f"{fmt.name} is not an audio or video file")
    ext = src.suffix.lower().lstrip(".")
    opts = _input_options(ext)
    if opts is None:  # pragma: no cover - every audio/video extension is mapped (tested)
        raise NotSupportedError(f"no forced demuxer for .{ext}")
    tool = probe.resolve_tool("ffprobe")
    fd = open_verified_input(src, snapshot_file(src))
    try:
        if not signatures.matches(ext, os.pread(fd, signatures.HEAD_BYTES, 0)):
            raise InvalidInputError(f"content does not look like .{ext}")
        outcome = run_process(ProcessSpec(
            argv=(tool.path, "-hide_banner", "-v", "error", "-protocol_whitelist", "fd", "-fd", str(fd), *opts,
                  "-show_entries", MEDIA_ENTRIES, "-of", "json", "fd:"),
            env=controlled_env(), pass_fds=(fd,), timeout=timeout, max_capture_bytes=PROBE_MAX_BYTES,
            expected_executable=tool.launch_identity,
        ))
    finally:
        os.close(fd)
    if not outcome.ok or outcome.stdout.truncated:
        reason = (outcome.stderr.tail.strip().splitlines() or [f"ffprobe exited {outcome.returncode}"])[-1]
        raise InvalidInputError(f"cannot read media information: {reason[:200]}")
    try:
        data = json.loads(outcome.stdout.tail)
    except ValueError as exc:
        raise InvalidInputError("cannot read media information: unparseable ffprobe output") from exc
    return summarize_streams(data)


class FFmpegProgress:
    """Parses `-progress pipe:1` key=value lines into progress dicts."""

    def __init__(self, duration_s: float | None) -> None:
        self.duration_us = duration_s * 1_000_000 if duration_s and duration_s > 0 else None

    def __call__(self, stream: str, line: str) -> dict[str, Any] | None:
        if stream != "stdout":
            return None
        key, _, value = line.partition("=")
        if key == "out_time_us" and value.strip().lstrip("-").isdigit():
            out_us = max(0, int(value))
            data: dict[str, Any] = {"out_time_s": round(out_us / 1_000_000, 3)}
            if self.duration_us:
                data["fraction"] = round(min(1.0, out_us / self.duration_us), 4)
            return data
        if key == "progress" and value.strip() == "end":
            return {"fraction": 1.0} if self.duration_us else {"done": True}
        return None


def _input_options(extension: str) -> tuple[str, ...] | None:
    demuxer = DEMUXER_BY_EXTENSION.get(extension.lower())
    if demuxer is None:
        return None
    return ("-f", demuxer, *DEMUXER_OPTIONS.get(demuxer, ()))


class FFmpegBackend(Backend, ExecutableBackend):
    id = "ffmpeg"
    name = "FFmpeg"
    requirements = (Requirement("ffmpeg", "audio/video transcoding", package_hint="ffmpeg"),)
    can_plan = True
    execution_tools = ("ffmpeg", "ffprobe")

    def capabilities(self) -> Iterable[Capability]:
        yield from pairs(self.id, VIDEO_SOURCES, VIDEO)
        for fmt in VIDEO:  # same-format re-encode (smaller, other resolution); a new name is chosen
            yield Capability(fmt, fmt, self.id, "re-encode")
        yield from pairs(self.id, VIDEO_SOURCES, ("gif",), notes="animated GIF; large files without tuning")
        yield from pairs(self.id, VIDEO_SOURCES, AUDIO + AUDIO_OUTPUT_ONLY, notes="extracts the audio track")
        yield from pairs(self.id, AUDIO, AUDIO + AUDIO_OUTPUT_ONLY)

    def plan(self, request: ConversionRequest) -> ConversionPlan:
        ensure_distinct(request.source, request.output)
        warnings = list(PLAN_WARNINGS)
        input_args: list[str] = ["-protocol_whitelist", "file"]
        demuxer = DEMUXER_BY_EXTENSION.get(request.source.suffix.lower().lstrip("."))
        if demuxer:
            input_args += ["-f", demuxer, *DEMUXER_OPTIONS.get(demuxer, ())]
        else:  # pragma: no cover - every declared input extension is mapped (tested)
            warnings.append("demuxer is selected by content probing; secondary resource access is possible")
        argv = (
            "ffmpeg",
            "-hide_banner",
            "-nostdin",  # never read the terminal
            "-n",  # never overwrite an existing output
            *input_args,
            "-i", _file_url(path_arg(request.source)),
            *self._codec_args(request),
            _file_url(path_arg(request.output)),
        )
        step = CommandStep(argv, f"transcode to {request.target_format.name}")
        return ConversionPlan(self.id, request, (step,), warnings=tuple(warnings))

    @staticmethod
    def _codec_args(request: ConversionRequest) -> tuple[str, ...]:
        if request.source_format.id in VIDEO_SOURCES and request.target_format.id not in VIDEO + ("gif",):
            return ("-vn",)  # drop video when extracting audio
        return ()

    # -- execution contract -------------------------------------------------

    def verify_route(self, source: FileFormat, target: FileFormat, probe: CapabilityProbe) -> RouteVerification:
        checks: list[CapabilityCheck] = []
        tools: list[ResolvedTool] = []
        for name in self.execution_tools:
            tool, exe = probe.executable_check(name)
            checks.append(exe)
            if tool is not None:
                tools.append(tool)
        ffmpeg = next((t for t in tools if t.name == "ffmpeg"), None)
        if ffmpeg is None or len(tools) != len(self.execution_tools):
            return RouteVerification(self.id, source.id, target.id, tuple(checks), tuple(tools))
        if not self.supports(source, target) or target.id not in TARGETS:
            checks.append(CapabilityCheck(CapabilityLevel.DECODER, f"{source.id}->{target.id}", False,
                                          "route not declared by this backend"))
            return RouteVerification(self.id, source.id, target.id, tuple(checks), tuple(tools))
        try:
            comps = probe.ffmpeg_components(ffmpeg)
        except CapabilityError as exc:
            checks.append(CapabilityCheck(CapabilityLevel.DECODER, "ffmpeg components", False, exc.message))
            return RouteVerification(self.id, source.id, target.id, tuple(checks), tuple(tools))

        checks.append(CapabilityCheck(CapabilityLevel.DECODER, "protocol:fd", "fd" in comps.input_protocols,
                                      "input via inherited file descriptor"))
        ffprobe = next(t for t in tools if t.name == "ffprobe")
        try:
            pf = probe.ffprobe_features(ffprobe)
        except CapabilityError as exc:
            checks.append(CapabilityCheck(CapabilityLevel.DECODER, "ffprobe features", False, exc.message))
            return RouteVerification(self.id, source.id, target.id, tuple(checks), tuple(tools))
        checks.append(CapabilityCheck(CapabilityLevel.DECODER, "ffprobe self-test", pf.selftest_ok,
                                      pf.selftest_detail))
        checks.append(CapabilityCheck(CapabilityLevel.DECODER, "ffprobe protocol:fd", "fd" in pf.input_protocols,
                                      "inspection and validation read via fd"))
        needed_probe_demuxers = {DEMUXER_BY_EXTENSION.get(ext) for ext in source.extensions}
        needed_probe_demuxers.add(OUTPUT_DEMUXER.get(TARGETS[target.id][0]))
        for name in sorted(d for d in needed_probe_demuxers if d) or ["?"]:
            checks.append(CapabilityCheck(CapabilityLevel.DECODER, f"ffprobe demuxer:{name}",
                                          name in pf.demuxers, "present" if name in pf.demuxers else "missing"))
        for ext in source.extensions:
            demuxer = DEMUXER_BY_EXTENSION.get(ext)
            ok = demuxer is not None and demuxer in comps.demuxers
            checks.append(CapabilityCheck(CapabilityLevel.DECODER, f"demuxer:{demuxer or '?'} (.{ext})", ok,
                                          "present" if ok else "no forced demuxer available"))
        muxer, venc, aenc = TARGETS[target.id]
        checks.append(CapabilityCheck(CapabilityLevel.ENCODER, f"muxer:{muxer}", muxer in comps.muxers, ""))
        checks.append(CapabilityCheck(CapabilityLevel.ENCODER, "protocol:file", "file" in comps.output_protocols, ""))
        for enc in (venc, aenc):
            if enc:
                checks.append(CapabilityCheck(CapabilityLevel.ENCODER, f"encoder:{enc}", enc in comps.encoders, ""))
        sig_ok = signatures.has_signature_check(target.extension)
        checks.append(CapabilityCheck(CapabilityLevel.ENCODER, f"verify .{target.extension}", sig_ok, ""))
        checks.append(CapabilityCheck(
            CapabilityLevel.POLICY, "not applicable", True,
            "FFmpeg has no policy mechanism to check; restrictions are applied in argv "
            "(-protocol_whitelist fd, forced demuxer)",
        ))
        return RouteVerification(self.id, source.id, target.id, tuple(checks), tuple(tools))

    def inspect_input(self, request: ConversionRequest, ctx: ExecutionContext, probe: CapabilityProbe) -> InputInspection:
        checks: list[CapabilityCheck] = []
        head = os.pread(ctx.input_fd, signatures.HEAD_BYTES, 0)
        sig_ok = signatures.matches(ctx.input_extension, head)
        checks.append(job_check(CapabilityLevel.INPUT, "signature", sig_ok,
                                      "content matches extension" if sig_ok else
                                      f"content does not look like .{ctx.input_extension}"))
        opts = _input_options(ctx.input_extension)
        if not sig_ok or opts is None:
            if opts is None:
                checks.append(job_check(CapabilityLevel.INPUT, "demuxer", False, "no forced demuxer"))
            return InputInspection(tuple(checks))

        os.lseek(ctx.input_fd, 0, os.SEEK_SET)
        outcome = run_tool(
            ctx,
            (ctx.tools["ffprobe"].path, "-hide_banner", "-v", "error",
             "-protocol_whitelist", "fd", "-fd", str(ctx.input_fd), *opts,
             "-show_entries", MEDIA_ENTRIES, "-of", "json", "fd:"),
            "input inspection (ffprobe)",
            pass_fds=(ctx.input_fd,),
            max_capture_bytes=PROBE_MAX_BYTES,
        )
        os.lseek(ctx.input_fd, 0, os.SEEK_SET)
        if not outcome.ok or outcome.stdout.truncated or outcome.stderr.tail.strip():
            # Any ffprobe error output means decoding behaviour is uncertain: refuse.
            checks.append(job_check(CapabilityLevel.INPUT, "ffprobe", False,
                                    (outcome.stderr.tail.strip().splitlines() or ["probe failed"])[-1][:300]))
            return InputInspection(tuple(checks), info={"probe": outcome.summary()})
        try:
            data = json.loads(outcome.stdout.tail)
            streams = [s for s in data.get("streams", []) if isinstance(s, dict)]
            duration = float(data.get("format", {}).get("duration", 0) or 0) or None
            media = summarize_streams(data)
        except (ValueError, TypeError, AttributeError):
            checks.append(job_check(CapabilityLevel.INPUT, "ffprobe", False, "unparseable ffprobe output"))
            return InputInspection(tuple(checks))

        comps = probe.ffmpeg_components(ctx.tools["ffmpeg"])
        target_id = request.target_format.id
        _muxer, venc, aenc = TARGETS[target_id]
        remux, vcodec = video_mode(request.options, target_id)
        if remux:
            if request.source_format.id == target_id:
                raise NotSupportedError(
                    f"the file is already {request.target_format.name}; copying its streams into a new "
                    f"{request.target_format.name} would only duplicate it",
                    hint="choose another container, or convert to re-encode it")
            args, warnings, expected = remux_plan(target_id, media, request.target_format.name)
            checks.append(job_check(CapabilityLevel.INPUT, "stream copy", True,
                                    f"{target_id} accepts video {expected['video']}"
                                    + (f" and audio {', '.join(expected['audio'])}" if expected["audio"] else "")))
            return InputInspection(tuple(checks), duration_s=duration,
                                   info={"streams": len(streams), "media": media,
                                         "remux": {"args": args, "warnings": warnings, "expected": expected}})
        if target_id in HEVC_TARGETS:  # H.264 or H.265; WebM is always VP9, GIF always GIF
            venc = VIDEO_CODECS[vcodec]
            if venc not in comps.encoders:
                checks.append(job_check(CapabilityLevel.ENCODER, f"encoder:{venc}", False, "not in this build"))
        if not venc:
            # Audio target: only the first real audio stream is converted;
            # cover art (attached_pic) is a video stream and never counts.
            aenc = audio_encoder_for(request.target_format.id, media["audio"])
            if aenc not in comps.encoders:
                checks.append(job_check(CapabilityLevel.ENCODER, f"encoder:{aenc}", False, "not in this build"))
        needed = [k for k, enc in (("video", venc), ("audio", aenc)) if enc]
        relevant = [s for s in streams if s.get("codec_type") in needed
                    and not (s.get("codec_type") == "video" and (s.get("disposition") or {}).get("attached_pic") == 1)]
        if not venc:
            relevant = relevant[:1]
        else:
            # Only the first real video stream and the first audio stream are converted.
            vids = [s for s in relevant if s.get("codec_type") == "video"][:1]
            auds = [s for s in relevant if s.get("codec_type") == "audio"][:1]
            relevant = vids + auds
            if not vids:
                checks.append(job_check(CapabilityLevel.INPUT, "streams", False, "input has no video stream"))
        if not relevant:
            checks.append(job_check(CapabilityLevel.INPUT, "streams", False,
                                          f"input has no {' or '.join(needed)} stream"))
        for stream in relevant:
            codec = str(stream.get("codec_name", ""))
            ok = codec in comps.decodable_codecs
            checks.append(job_check(CapabilityLevel.DECODER, f"codec:{codec or '?'} ({stream.get('codec_type')})",
                                          ok, "decoder available" if ok else "no decoder in this build"))
        relevant_types = sorted({str(s.get("codec_type")) for s in relevant})
        return InputInspection(tuple(checks), duration_s=duration,
                               info={"streams": len(streams), "relevant_types": relevant_types,
                                     "media": media, "audio_encoder": aenc, "video_encoder": venc})

    def build_command(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection) -> JobCommand:
        opts = _input_options(ctx.input_extension)
        if opts is None:  # pragma: no cover - inspect_input already failed closed
            raise CapabilityError(f"no forced demuxer for .{ctx.input_extension}")
        muxer, venc, aenc = TARGETS[request.target_format.id]
        quality, strip, resolution = validate_av_options(request.options)
        warnings: list[dict[str, Any]] = []
        codec: list[str] = ["-sn", "-dn"]
        remux = inspection.info.get("remux")
        if venc and venc != "gif":
            venc = str(inspection.info.get("video_encoder") or venc)
        if remux:
            codec += [*remux["args"]]
            warnings = list(remux["warnings"])
            if strip:
                codec += ["-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact"]
        elif not venc:
            media = dict(inspection.info.get("media") or {})
            aenc = str(inspection.info.get("audio_encoder") or aenc)
            settings, warnings = audio_settings(request.target_format.id, quality, media.get("audio"), media)
            codec += ["-vn", "-map", "0:a:0", "-c:a", aenc, *settings]
            if strip:
                codec += ["-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact", "-flags:a", "+bitexact"]
        else:
            media = dict(inspection.info.get("media") or {})
            if venc == "gif":
                settings, warnings = video_settings(request.target_format.id, venc, None, quality, resolution, media)
                codec += [*settings, "-c:v", "gif"]
            else:
                # 4:2:0 needs even dimensions; yuv420p keeps the output widely playable.
                settings, warnings = video_settings(request.target_format.id, venc, aenc, quality, resolution, media)
                codec += settings
            if strip:
                codec += ["-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact"]
        argv = (
            ctx.tools["ffmpeg"].path,
            "-hide_banner", "-nostdin", "-n", "-loglevel", "error",
            # Fail instead of producing a packetless file (e.g. zero-frame input),
            # and treat decoding errors as fatal rather than best-effort.
            "-abort_on", "empty_output", "-xerror",
            "-progress", "pipe:1", "-nostats",
            "-protocol_whitelist", "fd", "-fd", str(ctx.input_fd), *opts, "-i", "fd:",
            *codec,
            "-f", muxer, "file:" + ctx.output_name,
        )
        action = "copy streams into" if remux else "transcode to"
        return JobCommand(argv, f"{action} {request.target_format.name}",
                          progress=FFmpegProgress(inspection.duration_s), warnings=tuple(warnings))

    def validate_output(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection,
                        output_fd: int) -> tuple[CapabilityCheck, ...]:
        """Read the staged output back with ffprobe (forced demuxer, fd input,
        ``-count_packets``) and require each expected stream with the expected
        codec and at least one packet. Exit status != 0, any ffprobe error
        output, or unparseable results are failures. This demuxes the whole
        file but does not decode every frame: it rules out packetless or
        structurally unreadable output, not every kind of corruption."""
        muxer, venc, aenc = TARGETS[request.target_format.id]
        demuxer = OUTPUT_DEMUXER[muxer]
        outcome = run_tool(
            ctx,
            (ctx.tools["ffprobe"].path, "-hide_banner", "-v", "error",
             "-protocol_whitelist", "fd", "-fd", str(output_fd), "-f", demuxer, "-count_packets",
             "-show_entries", "stream=codec_type,codec_name,nb_read_packets", "-of", "json", "fd:"),
            "output validation (ffprobe)",
            pass_fds=(output_fd,),
            max_capture_bytes=PROBE_MAX_BYTES,
        )
        if outcome.returncode != 0 or outcome.stderr.tail.strip() or outcome.stdout.truncated:
            reason = (outcome.stderr.tail.strip().splitlines() or [f"ffprobe exited {outcome.returncode}"])[-1]
            return (job_check(CapabilityLevel.ENCODER, "output readable", False, reason[:300]),)
        try:
            streams = [s for s in json.loads(outcome.stdout.tail).get("streams", []) if isinstance(s, dict)]
        except (ValueError, AttributeError):
            return (job_check(CapabilityLevel.ENCODER, "output readable", False, "unparseable ffprobe output"),)

        expected: list[tuple[str, str]] = []
        relevant_input = set(inspection.info.get("relevant_types", ()))
        remux = inspection.info.get("remux")
        if remux:
            return remux_checks(streams, remux["expected"])
        if venc and venc != "gif":
            venc = str(inspection.info.get("video_encoder") or venc)
        if venc:
            expected.append(("video", ENCODER_CODEC[venc]))
        aenc = str(inspection.info.get("audio_encoder") or aenc or "") if not venc else aenc
        if aenc and (not venc or "audio" in relevant_input):
            expected.append(("audio", ENCODER_CODEC[aenc]))
        checks = []
        for kind, codec in expected:
            match = [s for s in streams if s.get("codec_type") == kind and s.get("codec_name") == codec]
            try:
                packets = max((int(s.get("nb_read_packets", 0)) for s in match), default=0)
            except (TypeError, ValueError):
                packets = 0
            ok = packets > 0
            checks.append(job_check(CapabilityLevel.ENCODER, f"output {kind}:{codec}", ok,
                                          f"{packets} packet(s)" if ok else "stream missing or has no packets"))
        return tuple(checks)
