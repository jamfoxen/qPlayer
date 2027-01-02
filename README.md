<h1><img src="qplayer.svg" width="40" align="top" alt=""> qPlayer</h1>

A video and audio player for Linux with a quick editor built in. The controls float over the picture and fade away while you watch. Press **E** and the same window lets you trim, compress or convert the file.

![qPlayer playing a video](docs/player.png)

## What it does

**Playing**

- Plays several audio tracks at the same time, such as game sound and microphone
- Subtitles built into the file
- Any speed from 0.25× to 3×
- Arrows at the sides of the window for the previous and next video in the same folder, in name order
- Audio files, shown as a waveform

**Editing**

- Trim by dragging the handles on the waveform, and loop the selection to check it
- **Fast trim** copies the video without re-encoding it, so it is quick and loses no quality, but the cut may not land on the exact frame
- **Quality** re-encodes with frame-accurate cuts, at one of four quality levels
- **Target size** aims to fit the clip under a size in MB that you choose
- Scale down to 1080p, 720p or 480p, or remove the audio
- Exports to MP4, WebM, MKV, MOV and GIF, and to audio formats (MP3, AAC, Opus, OGG, FLAC and WAV)

The original file is never changed. The export is saved next to it as `name-qcut.mp4`. If several audio tracks are ticked, they are mixed into one.

![Trimming a clip, with the export panel open](docs/editor.png)

## Install

### Flatpak

Download the ready-made build and install it (64-bit Intel and AMD PCs):

```sh
curl -LO https://github.com/jamfoxen/qPlayer/releases/latest/download/qPlayer.flatpak
flatpak install --user qPlayer.flatpak
```

If you don't have the KDE runtime yet, Flatpak downloads it from Flathub. Start qPlayer from your app menu, or with:

```sh
flatpak run dev.qcut.QuickCut video.mkv
```

To update, download and install the newest file the same way.

The Flatpak can read and write your files, because exports are saved next to the original. It does not add the Dolphin menu entry. Use either the Flatpak or `install.sh`, not both, since they share one app menu entry.

### Fedora, without Flatpak

```sh
sudo dnf install ffmpeg-free python3-gobject python3-pyside6 gstreamer1-plugins-good-qt6 gstreamer1-plugins-bad-free
./install.sh
```

This installs the `qcut` command and the app menu entry for your user, and adds **Quick Edit** to Dolphin's right-click menu.

### Other distributions

Install these, then run `./install.sh`:

- Python 3 with PyGObject and PySide6 (including Qt Quick)
- GStreamer 1.26 or newer with the base, good and bad plugins, the `qml6glsink` element, and the GstPlay typelib
- `ffmpeg` and `ffprobe`

Only Fedora has been tested. If a file won't play, your system is probably missing the GStreamer decoder for it.

## Use

```sh
qcut video.mkv          # play
qcut --edit video.mkv   # open in the editor, paused
```

You can also drop a file onto the window. Drag the picture to move the window, click it to pause, and double-click it for fullscreen.

| Key | Action |
| --- | --- |
| `Space` | Play or pause |
| `←` `→` | Back or forward 1 second (with `Shift`, 1/30 of a second) |
| `Page Up` `Page Down` | Previous or next video in the folder (not while editing) |
| `↑` `↓` | Volume |
| `M` | Mute |
| `[` `]` | Slower or faster |
| `A` | Next audio track |
| `S` | Next subtitle track, or off |
| `F` | Fullscreen |
| `Home` `End` | Start or end (of the selection while editing) |
| `E` | Open or close the editor |
| `Ctrl+O` | Open a file |
| `Esc` | Cancel the export, leave fullscreen, or close |

While editing:

| Key | Action |
| --- | --- |
| `I` `O` | Set the start or end of the clip |
| `L` | Loop the selection |
| `Ctrl+E` or `Ctrl+Enter` | Export |

## Known limits

- After a jump or a change of subtitle track, a line that is already partway through may not appear. The next one will.
- Styled (ASS) and picture subtitles don't move up to make room for the controls.

## Development

| File | Contents |
| --- | --- |
| `qcut.py` | Playback (GStreamer), export (ffmpeg) and app logic |
| `qplayer.qml` | The window |
| `flatpak/` | Flatpak manifest, app menu entry and store details |

Run it from this folder with `python3 qcut.py video.mkv`. The tests cover export, audio tracks and the order of videos in a folder: `python3 test_qcut.py`.

To build the Flatpak yourself (about 1.6 GB of build tools):

```sh
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user flathub org.flatpak.Builder
flatpak run org.flatpak.Builder --user --install --force-clean --install-deps-from=flathub build-dir flatpak/dev.qcut.QuickCut.yml
```

To make the release file, add `--repo=.flatpak-builder/repo` to that command, then run:

```sh
flatpak build-bundle --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo .flatpak-builder/repo qPlayer.flatpak dev.qcut.QuickCut stable
```

## Uninstall

```sh
flatpak uninstall --user dev.qcut.QuickCut   # Flatpak
```

```sh
# install.sh
rm -r ~/.local/share/qplayer
rm ~/.local/bin/qcut ~/.local/share/applications/dev.qcut.QuickCut.desktop
rm ~/.local/share/kio/servicemenus/qcut.desktop
rm ~/.local/share/icons/hicolor/scalable/apps/dev.qcut.QuickCut.svg
```

## Licence

[GPL-3.0-or-later](LICENSE)
