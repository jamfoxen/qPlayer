#!/usr/bin/env python3
"""qPlayer - a Qt video/audio player with a built-in trim / compress / convert editor (qcut)."""

import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from array import array
from collections import deque

import gi

# GStreamer hands video frames to Qt as OpenGL textures
os.environ["QSG_RHI_BACKEND"] = "opengl"

gi.require_version("Gst", "1.0")
gi.require_version("GstPlay", "1.0")
import shiboken6  # noqa: E402
from gi.repository import Gio, GLib, Gst, GstPlay  # noqa: E402
from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog  # noqa: E402

APP_ID = "dev.qcut.QuickCut"

SPEEDS = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2, 3]

MODES = ["Fast trim (no re-encode)", "Quality", "Target size"]
QUALITY_NAMES = ["High", "Balanced", "Small", "Tiny"]
RESOLUTIONS = [("Original", None), ("1080p", 1080), ("720p", 720), ("480p", 480)]
AUDIO_KBPS = 128  # audio track bitrate inside video exports
VIDEO_EXTS = "mp4 mkv webm mov avi m4v ts mts m2ts mpg mpeg wmv flv ogv 3gp gif".split()

# kind: video | gif | audio.  quals: per QUALITY_NAMES (crf for video, kbps for audio).
FORMATS = [
    dict(name="MP4 · H.264", kind="video", ext="mp4", vcodec="libx264", acodec="aac",
         quals=[20, 24, 28, 32], args=["-preset", "faster"], twopass=True),
    dict(name="MP4 · H.265 (smaller)", kind="video", ext="mp4", vcodec="libx265", acodec="aac",
         quals=[22, 26, 30, 34], args=["-preset", "faster", "-tag:v", "hvc1",
                                       "-x265-params", "log-level=error"], twopass=False),
    dict(name="WebM · VP9", kind="video", ext="webm", vcodec="libvpx-vp9", acodec="libopus",
         quals=[30, 34, 38, 42], args=["-deadline", "good", "-cpu-used", "4", "-row-mt", "1"],
         crf_args=["-b:v", "0"], twopass=True),
    dict(name="WebM · AV1 (smallest)", kind="video", ext="webm", vcodec="libsvtav1",
         acodec="libopus", quals=[28, 34, 40, 46], args=["-preset", "8"], twopass=False),
    dict(name="MKV · H.264", kind="video", ext="mkv", vcodec="libx264", acodec="aac",
         quals=[20, 24, 28, 32], args=["-preset", "faster"], twopass=True),
    dict(name="MOV · H.264", kind="video", ext="mov", vcodec="libx264", acodec="aac",
         quals=[20, 24, 28, 32], args=["-preset", "faster"], twopass=True),
    dict(name="GIF", kind="gif", ext="gif", quals=[(20, 720), (15, 540), (12, 480), (10, 320)]),
    dict(name="MP3", kind="audio", ext="mp3", acodec="libmp3lame", quals=[320, 192, 128, 96],
         max_kbps=320, match="mp3"),
    dict(name="AAC (M4A)", kind="audio", ext="m4a", acodec="aac", quals=[256, 192, 128, 96],
         max_kbps=512, match="aac"),
    dict(name="Opus", kind="audio", ext="opus", acodec="libopus", quals=[192, 128, 96, 64],
         max_kbps=500, per_ch=256, match="opus"),
    dict(name="OGG Vorbis", kind="audio", ext="ogg", acodec="libvorbis", quals=[256, 192, 128, 96],
         max_kbps=500, per_ch=240, match="vorbis"),
    dict(name="FLAC (lossless)", kind="audio", ext="flac", acodec="flac", quals=None, match="flac"),
    dict(name="WAV (lossless)", kind="audio", ext="wav", acodec="pcm_s16le", quals=None,
         match="pcm_"),
]


# ---------------------------------------------------------------- helpers

def audio_info(stream):
    return {
        "acodec": stream.get("codec_name", ""),
        "sample_rate": int(stream.get("sample_rate") or 0),
        "channels": stream.get("channels", 0),
    }


def track_name(stream, i, kind):
    tags = stream.get("tags", {})
    parts = [tags[k] for k in ("title", "language") if tags.get(k) and tags[k] != "und"]
    return " · ".join(parts) or f"{kind} {i + 1}"


def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", path],
        capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"
              and not s.get("disposition", {}).get("attached_pic")), None)
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    a = audio[0] if audio else None
    if not v and not a:
        raise ValueError("No audio or video streams found.")
    fmt = data.get("format", {})
    dur = float(fmt.get("duration") or (v or a).get("duration") or 0)
    if dur <= 0:
        raise ValueError("Couldn't determine the duration.")
    return {
        "duration": dur,
        "has_video": v is not None,
        "has_audio": a is not None,
        "width": (v or {}).get("width", 0),
        "height": (v or {}).get("height", 0),
        "audio_on": [0] if audio else [],  # tracks being played / exported
        "audio_tracks": [audio_info(s) for s in audio],
        "audio_names": [track_name(s, i, "Audio") for i, s in enumerate(audio)],
        "sub_names": [track_name(s, i, "Subtitles") for i, s in enumerate(
            s for s in streams if s.get("codec_type") == "subtitle")],
        **audio_info(a or {}),
        "size": int(fmt.get("size") or os.path.getsize(path)),
    }


def neighbours(path):
    """The videos before and after path in its folder, by name (clip 2 before clip 10); "" if none."""
    def order(name):
        return [int(p) if p.isdecimal() else p for p in re.split(r"(\d+)", name.casefold())], name
    folder, name = os.path.split(path)
    try:
        with os.scandir(folder) as entries:
            names = [e.name for e in entries if not e.name.startswith(".") and e.is_file()
                     and e.name.rpartition(".")[2].lower() in VIDEO_EXTS]
    except OSError:
        return "", ""
    # compared by name, not looked up, so it still works if path was deleted or renamed
    here = order(name)
    before = max((n for n in names if order(n) < here), key=order, default="")
    after = min((n for n in names if order(n) > here), key=order, default="")
    return tuple(n and os.path.join(folder, n) for n in (before, after))


def fmt_time(sec):
    sec = max(0.0, sec)
    m, s = divmod(sec, 60)
    h, m = divmod(int(m), 60)
    return f"{h}:{m:02d}:{s:05.2f}" if h else f"{m:02d}:{s:05.2f}"


def fmt_size(b):
    for unit in ("B", "KB", "MB", "GB"):
        if b < 1024 or unit == "GB":
            return f"{b:.1f} {unit}" if unit != "B" else f"{int(b)} B"
        b /= 1024


def output_path(src, ext):
    base, src_ext = os.path.splitext(src)
    ext = "." + ext if ext else (src_ext or ".mkv")
    cand = f"{base}-qcut{ext}"
    i = 1
    while os.path.exists(cand):
        cand = f"{base}-qcut-{i}{ext}"
        i += 1
    return cand


def total_kbps(target_mb, dur, headroom=0.95):
    return target_mb * 8 * 1024 * 1024 / 1000 / max(dur, 0.1) * headroom


def target_video_kbps(target_mb, dur, audio_kbps):
    return max(80, int(total_kbps(target_mb, dur) - audio_kbps))


def audio_cap(fmt, channels):
    return min(fmt["max_kbps"], fmt.get("per_ch", 10_000) * max(1, min(channels or 2, 2)))


def target_audio_kbps(target_mb, dur, fmt, channels):
    return int(min(audio_cap(fmt, channels), max(8, total_kbps(target_mb, dur, 0.97))))


def supports_target(fmt):
    return fmt["kind"] == "video" or (fmt["kind"] == "audio" and fmt["quals"])


def build_cmds(src, dst, t_in, t_out, mode, fmt, quality, height, mute,
               target_mb, info, passlog):
    """Return a list of ffmpeg argv lists to run in sequence.

    mode: 0 copy, 1 quality, 2 target size.  fmt: an entry of FORMATS (ignored for copy).
    quality: index into QUALITY_NAMES.
    """
    dur = max(0.01, t_out - t_in)
    head = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-progress", "pipe:1", "-nostats",
            "-ss", f"{t_in:.3f}", "-i", src, "-t", f"{dur:.3f}"]
    faststart = ["-movflags", "+faststart"] if dst.endswith((".mp4", ".m4a", ".mov")) else []

    if mode == 0:
        if info["has_video"]:
            maps = ["-map", "0:v:0"] + ([] if mute else ["-map", "0:a?"])
        else:
            maps = ["-map", "0:a"]
        codec = ["-c", "copy"]
        ac = info["acodec"]
        if not info["has_video"] and (ac in ("flac", "alac") or ac.startswith("pcm_")):
            codec = ["-c:a", ac]  # lossless anyway; re-encode so headers get the right length
        return [head + maps + codec + ["-avoid_negative_ts", "make_zero"] + faststart + [dst]]

    if mode == 2 and not supports_target(fmt):
        mode = 1

    # ---- audio-only output
    if fmt["kind"] == "audio":
        a = audio_map(info["audio_on"]) + ["-vn", "-c:a", fmt["acodec"]]
        if fmt["quals"]:
            kbps = (min(fmt["quals"][quality], audio_cap(fmt, info["channels"])) if mode == 1
                    else target_audio_kbps(target_mb, dur, fmt, info["channels"]))
            a += ["-b:a", f"{kbps}k"]
        return [head + a + faststart + [dst]]

    # ---- GIF
    if fmt["kind"] == "gif":
        fps, width = fmt["quals"][quality]
        scale = (f"scale=-2:'min({height},ih)'" if height
                 else f"scale='min({width},iw)':-2")
        vf = (f"fps={fps},{scale}:flags=lanczos,split[a][b];"
              f"[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4")
        return [head + ["-map", "0:v:0", "-an", "-vf", vf, "-loop", "0", dst]]

    # ---- video
    if height:
        vf = f"scale=-2:'min({height},trunc(ih/2)*2)'"
    else:
        vf = "scale=trunc(iw/2)*2:trunc(ih/2)*2"
    tag = [] if dst.endswith((".mp4", ".mov")) else _strip_tag(fmt["args"])
    video = (["-map", "0:v:0", "-c:v", fmt["vcodec"]] + tag +
             ["-pix_fmt", "yuv420p", "-vf", vf])
    use_audio = info["has_audio"] and not mute
    audio = (audio_map(info["audio_on"]) + ["-c:a", fmt["acodec"], "-b:a", f"{AUDIO_KBPS}k"]
             if use_audio else ["-an"])
    tail = faststart + [dst]

    if mode == 1:
        crf = ["-crf", str(fmt["quals"][quality])] + fmt.get("crf_args", [])
        return [head + video + crf + audio + tail]

    kbps = target_video_kbps(target_mb, dur, AUDIO_KBPS if use_audio else 0)
    rate = ["-b:v", f"{kbps}k"]
    if fmt["vcodec"] != "libsvtav1":
        rate += ["-maxrate", f"{int(kbps * 1.5)}k", "-bufsize", f"{kbps * 2}k"]
    if not fmt["twopass"]:
        return [head + video + rate + audio + tail]
    rate += ["-passlogfile", passlog]
    pass1 = head + video + rate + ["-pass", "1", "-an", "-f", "null", os.devnull]
    pass2 = head + video + rate + ["-pass", "2"] + audio + tail
    return [pass1, pass2]


def _strip_tag(args):
    out, skip = [], False
    for x in args:
        if skip:
            skip = False
            continue
        if x == "-tag:v":
            skip = True
            continue
        out.append(x)
    return out


def audio_map(tracks):
    """ffmpeg arguments that pick one audio track, or mix several into one."""
    if len(tracks) == 1:
        return ["-map", f"0:a:{tracks[0]}"]
    inputs = "".join(f"[0:a:{t}]" for t in tracks)
    return ["-filter_complex", f"{inputs}amix=inputs={len(tracks)}:normalize=0[mix]",
            "-map", "[mix]"]


def compute_peaks(path, duration, tracks=(0,), buckets=1500):
    """Decode audio to a low-rate mono stream and return a list of peak levels (0..1)."""
    rate = 4000 if duration < 900 else 1000
    try:
        raw = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", path, *audio_map(tracks), "-ac", "1",
             "-ar", str(rate), "-f", "s16le", "-"],
            capture_output=True, check=True).stdout
    except (subprocess.CalledProcessError, OSError):
        return None
    samples = array("h")
    samples.frombytes(raw[: len(raw) // 2 * 2])
    n = len(samples)
    if not n:
        return None
    buckets = min(buckets, n)
    peaks = []
    for i in range(buckets):
        chunk = samples[i * n // buckets:(i + 1) * n // buckets]
        peaks.append(max(max(chunk), -min(chunk)) / 32768 if chunk else 0)
    top = max(peaks) or 1
    return [p / top for p in peaks]


# ---------------------------------------------------------------- playback

Gst.init(None)  # needed before subclassing its types


class TrackMixer(Gst.Bin):
    """Plays every audio track through one mixer; unselected tracks are muted.

    Tracks can have different sample rates, which audiomixer refuses, so each is resampled first.
    """

    def __init__(self, video_sink):
        super().__init__()
        self.mixer = Gst.ElementFactory.make("audiomixer")
        self.add(self.mixer)
        src = self.mixer.get_static_pad("src")
        self.add_pad(Gst.GhostPad.new("src", src))
        self.tracks = []  # (input pad, mixer pad)
        # playbin seeks through the video sink, which flushes the mixer behind its back and
        # freezes playback, so hand those seeks to the mixer: it seeks the whole file properly
        video_sink.get_static_pad("sink").add_probe(
            Gst.PadProbeType.EVENT_UPSTREAM, self._redirect_seek)
        # the mixer always answers "not seekable"; stay silent so the video branch answers
        src.add_probe(Gst.PadProbeType.QUERY_UPSTREAM, self._skip_seekable_query)
        src.add_probe(Gst.PadProbeType.EVENT_DOWNSTREAM, self._add_group)

    def _redirect_seek(self, _pad, info):
        event = info.get_event()
        if event.type != Gst.EventType.SEEK:
            return Gst.PadProbeReturn.OK
        self.mixer.send_event(Gst.Event.new_seek(*event.parse_seek()))
        return Gst.PadProbeReturn.HANDLED

    def _skip_seekable_query(self, _pad, info):
        if info.get_query().type == Gst.QueryType.SEEKING:
            return Gst.PadProbeReturn.DROP
        return Gst.PadProbeReturn.OK

    def _add_group(self, pad, info):
        # the mixer's output has no group id, and then playsink holds back a switched subtitle
        # track until every other stream has been switched too
        event = info.get_event()
        if event.type != Gst.EventType.STREAM_START or event.parse_group_id()[0]:
            return Gst.PadProbeReturn.OK
        track = self.tracks[0][0].get_sticky_event(Gst.EventType.STREAM_START, 0)
        known, group = track.parse_group_id() if track else (False, 0)
        if not known:
            return Gst.PadProbeReturn.OK
        grouped = Gst.Event.new_stream_start(event.parse_stream_start())
        grouped.set_group_id(group)
        pad.push_event(grouped)
        return Gst.PadProbeReturn.HANDLED

    def do_request_new_pad(self, _template, _name, _caps):
        conv = Gst.parse_bin_from_description("audioconvert ! audioresample", True)
        self.add(conv)
        conv.sync_state_with_parent()
        mix_pad = self.mixer.request_pad_simple("sink_%u")
        mix_pad.props.mute = True  # until the player says which tracks are on
        conv.get_static_pad("src").link(mix_pad)
        pad = Gst.GhostPad.new(f"sink_{len(self.tracks)}", conv.get_static_pad("sink"))
        pad.set_active(True)
        self.add_pad(pad)
        self.tracks.append((pad, mix_pad))
        return pad

    def select(self, stream_ids):
        for pad, mix_pad in self.tracks:
            mix_pad.props.mute = pad.get_stream_id() not in stream_ids


for _name, _dir, _presence in (("sink_%u", Gst.PadDirection.SINK, Gst.PadPresence.REQUEST),
                               ("src", Gst.PadDirection.SRC, Gst.PadPresence.ALWAYS)):
    TrackMixer.add_pad_template(
        Gst.PadTemplate.new(_name, _dir, _presence, Gst.Caps.from_string("audio/x-raw")))


def _c_pointer(qt_object):
    """The C++ address of a PySide object, in the form GObject properties accept."""
    new = ctypes.pythonapi.PyCapsule_New
    new.restype, new.argtypes = ctypes.py_object, [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p]
    return new(shiboken6.getCppPointer(qt_object)[0], None, None)


class Player:
    """GStreamer playback into a QML video item.  Knows nothing else about the window."""

    def __init__(self, path, audio_tracks, video_item):
        if not Gst.ElementFactory.find("qml6glsink"):
            raise RuntimeError("The GStreamer Qt 6 video sink is missing. Install it with:\n"
                               "sudo dnf install gstreamer1-plugins-good-qt6")
        # the Qt sink ignores subtitles, so gloverlaycompositor draws them into the picture
        sink = Gst.parse_bin_from_description(
            "glupload ! glcolorconvert ! gloverlaycompositor ! glcolorconvert ! qml6glsink name=out",
            True)
        sink.get_by_name("out").set_property("widget", _c_pointer(video_item))
        self.play = GstPlay.Play.new(None)
        config = self.play.get_config()
        GstPlay.Play.config_set_seek_accurate(config, True)
        GstPlay.Play.config_set_position_update_interval(config, 40)
        self.play.set_config(config)
        self.pipeline = self.play.get_pipeline()
        self.pipeline.set_property("video-sink", sink)
        self.mixer = None
        if audio_tracks > 1:
            self.mixer = TrackMixer(sink)
            self.pipeline.set_property("audio-stream-combiner", self.mixer)
        self.text_overlays = []
        self.sub_overlays = []
        self.subtitle = None
        self.hide_subtitles = True
        self.lift = 0
        self.pipeline.connect("deep-element-added", self._on_element)
        self.signals = GstPlay.PlaySignalAdapter.new(self.play)
        self.play.set_uri(Gio.File.new_for_path(path).get_uri())
        self.play.set_volume(1)

    def _on_element(self, _pipeline, _bin, element):
        kind = element.get_factory().get_name() if element.get_factory() else ""
        if kind == "subtitleoverlay":
            element.props.silent = self.hide_subtitles
            element.connect("notify::silent", self._keep_hidden)
            self.sub_overlays.append(element)
        elif kind == "textoverlay":
            element.props.ypad = 25 + self.lift
            self.text_overlays.append(element)

    def seek(self, sec):
        self.play.seek(int(sec * Gst.SECOND))

    def set_audio(self, tracks, position):
        streams = self.play.get_media_info().get_audio_streams()
        self.mixer.select([streams[i].get_stream_id() for i in tracks])
        self.seek(position)  # drops already mixed audio, so the change is heard at once

    def set_subtitle(self, i, position=0.0):
        """i: track index, or None for off."""
        if i is not None and i != self.subtitle:
            # GstPlay's own track setter would drop all audio tracks but one
            info = self.play.get_media_info()
            streams = (info.get_video_streams() + info.get_audio_streams()
                       + [info.get_subtitle_streams()[i]])
            self.pipeline.send_event(
                Gst.Event.new_select_streams([x.get_stream_id() for x in streams]))
            self.subtitle = i
            self.seek(position)  # show the new track's current line now, not its next one
        # "off" only hides the text: a subtitle stream that was switched off never resumes
        self.hide_subtitles = i is None
        for e in self.sub_overlays:
            e.props.silent = self.hide_subtitles

    def _keep_hidden(self, overlay, _prop):
        # playsink shows subtitles again whenever it rebuilds its chain
        if overlay.props.silent != self.hide_subtitles:
            overlay.props.silent = self.hide_subtitles

    def lift_subtitles(self, pixels):
        # shortcut: moves plain text subtitles only; ASS and picture subtitles stay where the file puts them
        self.lift = pixels
        for e in self.text_overlays:
            e.props.ypad = 25 + pixels  # 25 is the element's own default


# ---------------------------------------------------------------- app logic behind the QML window

class Backend(QObject):
    """Everything qplayer.qml shows or calls."""

    fileChanged = Signal()
    tracksChanged = Signal()
    playingChanged = Signal()
    positionChanged = Signal()
    peaksChanged = Signal()
    editingChanged = Signal()
    optionsChanged = Signal()  # trim range and export settings
    exportChanged = Signal()
    toast = Signal(str, str)  # text, file to show in the file manager
    problem = Signal(str, str)  # heading, details

    def _setting(name, kind, notify):
        def write(self, value):
            if value != getattr(self, name):
                setattr(self, name, value)
                notify.__get__(self).emit()
        return Property(kind, lambda self: getattr(self, name), write, notify=notify)

    mode = _setting("_mode", int, optionsChanged)
    format = _setting("_format", int, optionsChanged)
    quality = _setting("_quality", int, optionsChanged)
    resolution = _setting("_resolution", int, optionsChanged)
    targetMb = _setting("_target_mb", int, optionsChanged)
    removeAudio = _setting("_remove_audio", bool, optionsChanged)
    loop = _setting("_loop", bool, optionsChanged)

    def __init__(self, editing=False):
        super().__init__()
        self.video_item = None  # set once the window exists
        self.player = None
        self.info = None
        self.src = ""
        self.at = ""  # place in the folder: src, or a later file that would not open
        self.duration = 0.0
        self.t_in = self.t_out = 0.0
        self._position = 0.0
        self._playing = False
        self._editing = editing
        self._speed = 1.0
        self._volume = 1.0
        self._muted = False
        self._subtitle = -1
        self._lift = 0.0
        self._tracks_ready = False
        self._peaks = []
        self.peaks_tracks = None
        self.formats = FORMATS
        self._mode, self._format, self._quality, self._resolution = 1, 0, 1, 0
        self._target_mb, self._remove_audio, self._loop = 10, False, True
        self.job = None
        self.proc = None
        self._progress, self._progress_text = -1.0, ""
        self.inhibit_cookie = 0

    # ---- opening files
    @Slot()
    def chooseFile(self):
        path, _ = QFileDialog.getOpenFileName(
            None, "Open video or audio", os.path.dirname(self.src),
            "Video and audio (" + " ".join("*." + e for e in VIDEO_EXTS) +
            " *.mp3 *.m4a *.aac *.opus *.ogg *.oga *.flac *.wav *.wma);;All files (*)")
        if path:
            self.open(path)

    @Slot(QUrl)
    def openUrl(self, url):
        self.open(url.toLocalFile())

    @Slot(int)
    def step(self, d):
        """Open the previous (-1) or next (1) video in the folder."""
        # not while editing: it would throw away the trim
        if self.info and self.info["has_video"] and not self._editing:
            path = neighbours(self.at)[d > 0]
            if path:
                self.open(path)

    def open(self, path):
        self.at = path
        try:
            info = probe(path)
            player = Player(path, len(info["audio_names"]), self.video_item)
        except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as e:
            detail = (getattr(e, "stderr", None) or str(e)).strip()
            self.fileChanged.emit()
            self.problem.emit("Can't open file", f"{path}\n\n{detail}")
            return
        self.close_player()
        self.info, self.player, self.src = info, player, path
        self.duration = info["duration"]
        self.t_in, self.t_out = 0.0, self.duration
        self._position = 0.0
        self._subtitle = -1
        self._tracks_ready = False
        self._peaks, self.peaks_tracks = [], None
        kinds = {"video", "gif"} if info["has_video"] else set()
        if info["has_audio"]:
            kinds.add("audio")
        self.formats = [f for f in FORMATS if f["kind"] in kinds]
        self._format = self._default_format()
        self._resolution, self._remove_audio = 0, False
        self._target_mb = 10 if info["has_video"] else 5

        sig = player.signals
        sig.connect("position-updated", self._on_tick)
        sig.connect("state-changed", self._on_state)
        sig.connect("end-of-stream", self._on_eos)
        sig.connect("error", self._on_media_error)
        sig.connect("media-info-updated", self._on_media_ready)
        self._apply_volume()
        if self._speed != 1:
            player.play.set_rate(self._speed)
        for s in (self.fileChanged, self.tracksChanged, self.positionChanged,
                  self.peaksChanged, self.optionsChanged):
            s.emit()
        self._want_peaks()
        if self._editing:
            player.play.pause()
        else:
            player.play.play()

    def close_player(self):
        if self.player:
            self.player.signals.run_dispose()  # drops the handlers, so nothing fires late
            self.player.play.stop()
            self.player = None
            self._set_playing(False)

    def shutdown(self):
        if self.job:
            self.cancelExport()
            shutil.rmtree(self.job["passdir"], ignore_errors=True)
            if os.path.exists(self.job["dst"]):
                os.remove(self.job["dst"])  # half-written
        self.close_player()

    def _default_format(self):
        if not self.info["has_video"]:
            for i, f in enumerate(self.formats):
                if f.get("match") and self.info["acodec"].startswith(f["match"]):
                    return i
        return 0

    @Property("QVariantMap", notify=fileChanged)
    def file(self):
        if not self.info:
            return {"open": False, "name": "", "detail": "", "duration": 0, "isVideo": False,
                    "hasAudio": False, "audio": [], "subtitles": [], "formats": [],
                    "previous": False, "next": False}
        i = self.info
        if i["has_video"]:
            detail = f"{i['width']}×{i['height']}"
        else:
            ch = {1: "mono", 2: "stereo"}.get(i["channels"], f"{i['channels']} ch")
            detail = f"{i['acodec'].upper()} · {i['sample_rate'] / 1000:g} kHz {ch}"
        before, after = neighbours(self.at) if i["has_video"] else ("", "")
        return {"open": True, "previous": bool(before), "next": bool(after), "name": os.path.basename(self.src),
                "detail": f"{detail} · {fmt_time(self.duration)} · {fmt_size(i['size'])}",
                "width": i["width"], "height": i["height"],
                "duration": self.duration, "isVideo": i["has_video"], "hasAudio": i["has_audio"],
                "audio": i["audio_names"], "subtitles": i["sub_names"],
                "formats": [f["name"] for f in self.formats]}

    # ---- playback
    @Property(float, notify=positionChanged)
    def position(self):
        return self._position

    @Property(bool, notify=playingChanged)
    def playing(self):
        return self._playing

    @Slot(float)
    def seek(self, t):
        if not self.player:
            return
        self._position = min(max(0.0, t), self.duration)
        self.player.seek(self._position)
        self.positionChanged.emit()

    @Slot()
    def togglePlay(self):
        if not self.player:
            return
        if self._playing:
            self.player.play.pause()
            return
        start, end = (self.t_in, self.t_out) if self._editing else (0.0, self.duration)
        if self._position >= end - 0.05 or self._position < start:
            self.seek(start)
        self.player.play.play()

    def _on_tick(self, _sig, ns):
        if ns == Gst.CLOCK_TIME_NONE:
            return
        self._position = min(ns / Gst.SECOND, self.duration)
        if self._editing and self._playing and self._position >= self.t_out:
            self._selection_ended()
        self.positionChanged.emit()

    def _selection_ended(self):
        if self._loop and not self.job:
            self.seek(self.t_in)
            self.player.play.play()
        else:
            self.player.play.pause()

    def _on_eos(self, *a):
        self._position = self.duration
        if self._editing:
            self._selection_ended()
        self.positionChanged.emit()

    def _on_state(self, _sig, state):
        if state != GstPlay.PlayState.BUFFERING:
            self._set_playing(state == GstPlay.PlayState.PLAYING)

    def _set_playing(self, playing):
        if playing == self._playing:
            return
        self._playing = playing
        self._keep_screen_on(playing and self.info["has_video"])
        self.playingChanged.emit()

    def _keep_screen_on(self, on):
        if on == bool(self.inhibit_cookie):
            return
        method, args = (("Inhibit", GLib.Variant("(ss)", ("qPlayer", "Playing video"))) if on
                        else ("UnInhibit", GLib.Variant("(u)", (self.inhibit_cookie,))))
        self.inhibit_cookie = 0
        try:
            reply = Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
                "org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver",
                "org.freedesktop.ScreenSaver", method, args, None,
                Gio.DBusCallFlags.NO_AUTO_START, 1000, None)
            if on:
                self.inhibit_cookie = reply.unpack()[0]
        except GLib.Error:
            pass  # no screen locker running

    def _on_media_error(self, _sig, err, *a):
        self.toast.emit(f"Playback problem: {err.message}", "")

    @Property(float, notify=tracksChanged)
    def speed(self):
        return self._speed

    @Slot(float)
    def setSpeed(self, speed):
        self._speed = speed
        if self.player:
            self.player.play.set_rate(speed)
        self.tracksChanged.emit()

    @Slot(int)
    def stepSpeed(self, d):
        """To the next preset up or down; the speed can be anywhere between two of them."""
        if d > 0:
            self.setSpeed(next((s for s in SPEEDS if s > self._speed), SPEEDS[-1]))
        else:
            self.setSpeed(next((s for s in reversed(SPEEDS) if s < self._speed), SPEEDS[0]))

    @Property(float, notify=tracksChanged)
    def volume(self):
        return self._volume

    @Property(bool, notify=tracksChanged)
    def muted(self):
        return self._muted

    @Slot(float)
    def setVolume(self, volume):
        self._volume = min(max(volume, 0.0), 1.0)
        if self._volume > 0:
            self._muted = False
        self._apply_volume()

    @Slot()
    def toggleMute(self):
        self._muted = not self._muted
        self._apply_volume()

    def _apply_volume(self):
        if self.player:
            self.player.play.set_mute(self._muted)
            self.player.play.set_volume(self._volume ** 3)  # cubic: sounds even to the ear
        self.tracksChanged.emit()

    # ---- audio and subtitle tracks
    def _on_media_ready(self, _sig, media):
        if self._tracks_ready or (media.get_number_of_audio_streams() != len(self.info["audio_names"])
                                  or media.get_number_of_subtitle_streams()
                                  != len(self.info["sub_names"])):
            return
        self._tracks_ready = True
        if self.player.mixer:
            self.player.set_audio(self.info["audio_on"], self._position)
        self.player.set_subtitle(None)
        self.tracksChanged.emit()

    @Property(bool, notify=tracksChanged)
    def tracksReady(self):
        return self._tracks_ready

    @Property("QVariantList", notify=tracksChanged)
    def audioOn(self):
        return self.info["audio_on"] if self.info else []

    @Slot(int)
    def toggleAudio(self, i):
        self._set_audio(sorted(set(self.info["audio_on"]) ^ {i}))

    @Slot()
    def nextAudio(self):
        if self.info and len(self.info["audio_names"]) > 1:
            self._set_audio([(self.info["audio_on"][-1] + 1) % len(self.info["audio_names"])])

    def _set_audio(self, on):
        if on and self._tracks_ready:  # silence is what mute is for
            tracks = [self.info["audio_tracks"][i] for i in on]
            self.info.update(tracks[0], audio_on=on, channels=max(t["channels"] for t in tracks))
            self.player.set_audio(on, self._position)
            self._peaks = []
            self.peaksChanged.emit()
            self._want_peaks()
            self.optionsChanged.emit()
        self.tracksChanged.emit()

    @Property(int, notify=tracksChanged)
    def subtitle(self):
        return self._subtitle

    @Slot(int)
    def setSubtitle(self, i):
        """i: track index, or -1 for off."""
        if self._tracks_ready:
            self._subtitle = i
            self.player.set_subtitle(None if i < 0 else i, self._position)
            self.liftSubtitles(self._lift)
            self.tracksChanged.emit()

    @Slot(float)
    def liftSubtitles(self, fraction):
        """Draw subtitles this share of the picture's height above their usual place."""
        self._lift = fraction
        if self.player and self._subtitle >= 0:
            self.player.lift_subtitles(int(fraction * self.info["height"]))

    @Slot()
    def nextSubtitle(self):
        if self.info and self.info["sub_names"]:
            i = self._subtitle + 1
            self.setSubtitle(i if i < len(self.info["sub_names"]) else -1)

    @Property("QVariantList", notify=peaksChanged)
    def peaks(self):
        return self._peaks

    def _want_peaks(self):
        # decoding a whole film for its waveform is slow, so only do it when it is shown
        info = self.info
        if not info or not info["has_audio"] or not (self._editing or not info["has_video"]):
            return
        tracks = info["audio_on"]
        if self.peaks_tracks == tracks:
            return
        self.peaks_tracks = tracks
        src, duration = self.src, self.duration

        def work():
            GLib.idle_add(apply, compute_peaks(src, duration, tracks))

        def apply(peaks):
            if self.info is info and info["audio_on"] == tracks:
                self._peaks = peaks or []
                self.peaksChanged.emit()
        threading.Thread(target=work, daemon=True).start()

    # ---- trimming
    @Property(bool, notify=editingChanged)
    def editing(self):
        return self._editing

    @Slot()
    def toggleEditing(self):
        self._editing = not self._editing
        self._want_peaks()
        self.editingChanged.emit()

    @Property(float, notify=optionsChanged)
    def tIn(self):
        return self.t_in

    @Property(float, notify=optionsChanged)
    def tOut(self):
        return self.t_out

    @Slot(float)
    def setIn(self, t):
        self.t_in = min(max(0.0, t), max(0.0, self.t_out - 0.1))
        self.optionsChanged.emit()

    @Slot(float)
    def setOut(self, t):
        self.t_out = max(min(self.duration, t), min(self.duration, self.t_in + 0.1))
        self.optionsChanged.emit()

    @Slot()
    def resetTrim(self):
        self.t_in, self.t_out = 0.0, self.duration
        self.optionsChanged.emit()

    @Slot(float, result=str)
    def clock(self, t):
        return fmt_time(t)

    # ---- export settings
    @property
    def fmt(self):
        return self.formats[self._format]

    def _effective_mode(self):
        if self._mode == 2 and not supports_target(self.fmt):
            return 1
        return self._mode

    @Property("QVariantMap", constant=True)
    def choices(self):
        return {"modes": MODES, "qualities": QUALITY_NAMES, "resolutions": [r[0] for r in RESOLUTIONS]}

    @Property("QVariantMap", notify=optionsChanged)
    def rows(self):
        """Which export settings apply right now."""
        mode, fmt = self._effective_mode(), self.fmt
        return {"format": mode != 0,
                "quality": mode == 1 and bool(fmt["quals"]),
                "target": mode == 2,
                "resolution": mode != 0 and fmt["kind"] in ("video", "gif"),
                "removeAudio": bool(self.info) and self.info["has_video"] and self.info["has_audio"]
                and (mode == 0 or fmt["kind"] == "video")}

    @Property(str, notify=optionsChanged)
    def estimate(self):
        if not self.info:
            return ""
        mode, fmt = self._effective_mode(), self.fmt
        clip = self.t_out - self.t_in
        target = self._target_mb
        if mode == 0:
            est = self.info["size"] * clip / max(self.duration, 0.01)
            txt = f"≈ {fmt_size(est)}. Instant, no quality loss, keeps the original format."
            if self.info["has_video"]:
                txt += " Video cuts snap to the nearest keyframe, so the start may be slightly off."
        elif fmt["kind"] == "gif":
            txt = "Animated GIF with an optimised palette. GIFs get big fast; keep clips short."
        elif fmt["kind"] == "audio":
            if not fmt["quals"]:
                txt = "Lossless: exact copy of the audio, larger files."
            elif mode == 1:
                kbps = min(fmt["quals"][self._quality],
                           audio_cap(fmt, self.info["channels"]))
                txt = f"{fmt['name']} at {kbps} kb/s ≈ {fmt_size(kbps * 125 * clip)}."
            else:
                kbps = target_audio_kbps(target, clip, fmt, self.info["channels"])
                txt = f"{fmt['name']} at {kbps} kb/s to land under {target:.0f} MB."
                if kbps >= audio_cap(fmt, self.info["channels"]):
                    txt += " (Already at max bitrate — the file will be smaller than the target.)"
            if self.info["has_video"]:
                txt = "Extracts the audio track. " + txt
        elif mode == 1:
            txt = f"{fmt['name']} re-encode with frame-accurate cuts. Size depends on content."
        else:
            use_audio = self.info["has_audio"] and not self._remove_audio
            kbps = target_video_kbps(target, clip, AUDIO_KBPS if use_audio else 0)
            passes = "Two-pass " if fmt["twopass"] else ""
            txt = f"{passes}{fmt['name']} at ~{kbps} kb/s video to land under {target:.0f} MB."
            if kbps < 300:
                txt += " That's a very low bitrate — consider a lower resolution."
        if self._mode == 2 and mode == 1:
            txt = f"Target size isn't available for {fmt['name']}; using Quality. " + txt
        n = len(self.info["audio_on"])
        if n > 1 and mode != 0 and fmt["kind"] != "gif" and not (
                self.info["has_video"] and self._remove_audio):
            txt += f" The {n} selected audio tracks are mixed into one."
        return txt

    # ---- export
    @Property(float, notify=exportChanged)
    def progress(self):
        """0..1 while exporting, else -1."""
        return self._progress

    @Property(str, notify=exportChanged)
    def progressText(self):
        return self._progress_text

    def _set_progress(self, fraction, text=""):
        self._progress, self._progress_text = fraction, text
        self.exportChanged.emit()

    @Slot()
    def export(self):
        if self.job or not self.player:
            return
        self.player.play.pause()
        mode, fmt = self._effective_mode(), self.fmt
        dst = output_path(self.src, None if mode == 0 else fmt["ext"])
        passdir = tempfile.mkdtemp(prefix="qcut-")
        cmds = build_cmds(
            self.src, dst, self.t_in, self.t_out, mode, fmt,
            self._quality,
            RESOLUTIONS[self._resolution][1],
            self._remove_audio and self.info["has_video"], self._target_mb,
            self.info, os.path.join(passdir, "pass"))
        self.job = {"cmds": cmds, "i": 0, "dst": dst, "passdir": passdir,
                    "dur": self.t_out - self.t_in, "err": deque(maxlen=12),
                    "cancelled": False}
        self._set_progress(0.0, "Starting…")
        self._run_next()

    def _run_next(self):
        job = self.job
        argv = job["cmds"][job["i"]]
        try:
            self.proc = Gio.Subprocess.new(
                argv, Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
        except GLib.Error as e:
            self._finish(False, e.message)
            return
        out = Gio.DataInputStream.new(self.proc.get_stdout_pipe())
        err = Gio.DataInputStream.new(self.proc.get_stderr_pipe())
        out.read_line_async(GLib.PRIORITY_DEFAULT, None, self._on_progress_line, out)
        err.read_line_async(GLib.PRIORITY_DEFAULT, None, self._on_err_line, err)
        self.proc.wait_async(None, self._on_proc_done)

    def _on_progress_line(self, stream, res, data):
        try:
            line, _ = stream.read_line_finish_utf8(res)
        except GLib.Error:
            return
        if line is None or not self.job:
            return
        if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
            try:
                us = int(line.split("=", 1)[1])
            except ValueError:
                us = 0
            n = len(self.job["cmds"])
            frac = min(1.0, max(0.0, us / 1e6 / max(self.job["dur"], 0.01)))
            total = (self.job["i"] + frac) / n
            label = f"{int(total * 100)}%"
            if n > 1:
                label += f"  (pass {self.job['i'] + 1}/{n})"
            self._set_progress(total, label)
        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, self._on_progress_line, data)

    def _on_err_line(self, stream, res, data):
        try:
            line, _ = stream.read_line_finish_utf8(res)
        except GLib.Error:
            return
        if line is None or not self.job:
            return
        self.job["err"].append(line)
        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, self._on_err_line, data)

    def _on_proc_done(self, proc, res):
        try:
            proc.wait_finish(res)
        except GLib.Error:
            pass
        job = self.job
        if not job:
            return
        if job["cancelled"]:
            self._finish(False, None)
        elif proc.get_if_exited() and proc.get_exit_status() == 0:
            job["i"] += 1
            if job["i"] < len(job["cmds"]):
                self._run_next()
            else:
                self._finish(True, None)
        else:
            msg = "\n".join(job["err"]) or "ffmpeg failed"
            self._finish(False, msg)

    @Slot()
    def cancelExport(self):
        if self.job and self.proc:
            self.job["cancelled"] = True
            self.proc.force_exit()

    def _finish(self, ok, error):
        job, self.job, self.proc = self.job, None, None
        shutil.rmtree(job["passdir"], ignore_errors=True)
        self._set_progress(-1.0)
        if ok:
            size = os.path.getsize(job["dst"])
            self.toast.emit(f"Saved {os.path.basename(job['dst'])} ({fmt_size(size)})", job["dst"])
            return
        if os.path.exists(job["dst"]):
            try:
                os.remove(job["dst"])
            except OSError:
                pass
        if error:
            self.problem.emit("Export failed", error[-1500:])
        else:
            self.toast.emit("Export cancelled", "")

    @Slot(str)
    def showInFolder(self, path):
        show_in_folder(path)


def show_in_folder(path):
    uri = Gio.File.new_for_path(path).get_uri()
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        bus.call_sync("org.freedesktop.FileManager1", "/org/freedesktop/FileManager1",
                      "org.freedesktop.FileManager1", "ShowItems",
                      GLib.Variant("(ass)", ([uri], "")), None,
                      Gio.DBusCallFlags.NONE, 2000, None)
    except GLib.Error:
        Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(os.path.dirname(path)).get_uri(), None)


# ---------------------------------------------------------------- app

def create(editing=False):
    """Build the window; returns (app, engine, backend).  Keep all three alive."""
    Gst.ElementFactory.make("qml6glsink")  # loading the plugin registers its QML video item
    app = QApplication(sys.argv[:1])
    app.setApplicationName("qPlayer")
    app.setDesktopFileName(APP_ID)
    backend = Backend(editing)
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("backend", backend)
    here = os.path.dirname(os.path.realpath(__file__))
    engine.load(QUrl.fromLocalFile(os.path.join(here, "qplayer.qml")))
    if not engine.rootObjects():
        sys.exit("qPlayer could not load its window. Is gstreamer1-plugins-good-qt6 installed?")
    backend.video_item = engine.rootObjects()[0].findChild(QQuickItem, "video")
    app.aboutToQuit.connect(backend.shutdown)
    return app, engine, backend


def main():
    flags = [a for a in sys.argv[1:] if a == "--edit"]
    paths = [a for a in sys.argv[1:] if a != "--edit"]
    for extra in paths[1:]:
        subprocess.Popen([sys.executable, os.path.realpath(__file__), *flags, extra])
    app, engine, backend = create(bool(flags))
    if paths:
        # the video output needs the window's GL context, which exists once the loop runs
        QTimer.singleShot(0, lambda: backend.open(os.path.abspath(paths[0])))
    code = app.exec()
    del engine  # before the backend its bindings point at
    return code


if __name__ == "__main__":
    sys.exit(main())
