"""Run with: python3 test_qcut.py"""
import os
import subprocess
import tempfile

import qcut


def test_export_uses_selected_audio_tracks():
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, "in.mkv"), os.path.join(d, "out.mp4")
        # track 1 is a tone, track 2 is silence
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=64x64:d=2",
             "-f", "lavfi", "-i", "sine=d=2", "-f", "lavfi", "-i", "anullsrc=d=2",
             "-map", "0", "-map", "1", "-map", "2", "-shortest",
             "-metadata:s:a:1", "title=Silent", src], check=True)
        info = qcut.probe(src)
        assert info["audio_names"] == ["Audio 1", "Silent"]
        assert max(qcut.compute_peaks(src, 2, [0])) == 1
        assert max(qcut.compute_peaks(src, 2, [1])) == 0
        for tracks, loud in (([0], True), ([1], False), ([0, 1], True)):
            info["audio_on"] = tracks
            for cmd in qcut.build_cmds(src, dst, 0.5, 1.5, 1, qcut.FORMATS[0], 1, None,
                                       False, 10, info, ""):
                subprocess.run(cmd, check=True, capture_output=True)
            out = qcut.probe(dst)
            assert abs(out["duration"] - 1) < 0.1
            assert len(out["audio_names"]) == 1
            assert (max(qcut.compute_peaks(dst, 1)) > 0) == loud


def test_neighbours_follow_the_folder():
    with tempfile.TemporaryDirectory() as d:
        for name in ("clip 10.mp4", "Clip 2.MKV", "clip 1.mp4", "notes.txt", ".clip 3.mp4"):
            open(os.path.join(d, name), "w").close()
        os.mkdir(os.path.join(d, "clip 4.mp4"))

        def names(name):
            return [os.path.basename(p) for p in qcut.neighbours(os.path.join(d, name))]
        assert names("clip 1.mp4") == ["", "Clip 2.MKV"]
        assert names("Clip 2.MKV") == ["clip 1.mp4", "clip 10.mp4"]
        assert names("clip 10.mp4") == ["Clip 2.MKV", ""]
        assert names("clip 5 deleted.mp4") == ["Clip 2.MKV", "clip 10.mp4"]
    assert qcut.neighbours(os.path.join(d, "gone.mp4")) == ("", "")


if __name__ == "__main__":
    test_neighbours_follow_the_folder()
    test_export_uses_selected_audio_tracks()
    print("ok")
