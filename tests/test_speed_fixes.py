"""
Speed fixes for the footage search and render (2026-11-27). A job spent 30 minutes and made nothing:
- watermark corner checks seeked once per sample, and re-checked the same bank windows every job
- the channel-mark check read 40 frames one after another with exact seeks (358 s on one AV1 source)
- a second video from a channel already rejected for its mark was downloaded and checked again
- bank windows grown to clip length failed framing, were kept, and were rendered again next job
"""
import json
import os

import cv2
import numpy as np
import pytest


def _make_video(path, seconds=12, fps=30, logo=True):
    """A small test video: a changing picture, with a fixed channel badge in one corner when logo is set."""
    w, h = 640, 360
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    rng = np.random.default_rng(7)
    for _ in range(seconds * fps):
        frame = cv2.resize(rng.integers(0, 255, (9, 16, 3), dtype=np.uint8), (w, h), interpolation=cv2.INTER_CUBIC)
        if logo:
            cv2.rectangle(frame, (20, 20), (260, 64), (255, 255, 255), -1)
            cv2.putText(frame, "CHANNEL", (30, 56), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 0), 3)
        out.write(frame)
    out.release()
    return str(path)


def _old_read(cap, sample_indices, total_frames, fps):
    frames = []
    for f_idx in sample_indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, min(f_idx, total_frames - 1))
        ret, frame = cap.read()
        if ret and frame is not None:
            frames.append(frame)
    return frames


def test_one_pass_reading_gives_the_same_frames_as_seeking(tmp_path):
    import watermark_detector as wd

    video = _make_video(tmp_path / "v.mp4")
    cap = cv2.VideoCapture(video)
    fps = cap.get(cv2.CAP_PROP_FPS)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    indices = [int(2 * fps) + int(7.5 * fps * (i + 0.5) / 8) for i in range(8)]
    seeked = _old_read(cap, indices, total, fps)
    read_through = wd._read_sample_frames(cap, indices, total, fps)
    cap.release()
    assert len(read_through) == len(seeked) == 8
    assert all((a == b).all() for a, b in zip(seeked, read_through))


def test_parallel_keyframe_sampling_still_finds_a_fixed_mark(tmp_path):
    import persistent_mark as pm

    frames = pm._sample_gray(_make_video(tmp_path / "logo.mp4", seconds=30))
    assert len(frames) == pm.N_FRAMES
    assert pm.find_marks_in_frames(frames), "the fixed channel box must still be found"


def test_marked_channel_is_skipped_after_one_rejection(tmp_path, monkeypatch):
    import harvest_worker as hw

    monkeypatch.setattr(hw, "_marked_channels_path", lambda: str(tmp_path / "marked_channels.json"))
    assert not hw.is_marked_channel("Cute Cat Cozy Corner")
    hw.remember_marked_channel("Cute Cat Cozy Corner", "LDa1O9cUdQI", "BLOCKED_CHANNEL_MARK: CHANNEL_MARK")
    assert hw.is_marked_channel("cute cat cozy corner ")  # Same channel, however it is written.
    assert not hw.is_marked_channel("Another Channel")
    saved = json.loads((tmp_path / "marked_channels.json").read_text(encoding="utf-8"))
    assert saved["cute cat cozy corner"]["video_id"] == "LDa1O9cUdQI"


def test_marked_channels_are_seeded_from_blocked_sources(tmp_path, monkeypatch):
    import sqlite3

    import harvest_worker as hw

    db = tmp_path / "ledger.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE blocked_sources (source_path TEXT, source_name TEXT, reason TEXT, blocked_at TEXT)")
        conn.execute("INSERT INTO blocked_sources VALUES ('C:/cache/cache_LDa1O9cUdQI.mp4', 'cache_LDa1O9cUdQI.mp4', "
                     "'BLOCKED_CHANNEL_MARK: CHANNEL_MARK', '')")
        conn.execute("INSERT INTO blocked_sources VALUES ('C:/cache/cache_pswGA9UoRWI.mp4', 'cache_pswGA9UoRWI.mp4', "
                     "'BLOCKED_LOW_RES', '')")

    class Ledger:
        db_path = str(db)

    monkeypatch.setattr(hw, "_marked_channels_path", lambda: str(tmp_path / "marked_channels.json"))
    monkeypatch.setattr(hw.source_licenses, "load_records",
                        lambda: {"LDa1O9cUdQI": {"creator": "Branded Cats"}, "pswGA9UoRWI": {"creator": "Low Res Cats"}})
    hw.seed_marked_channels(Ledger())
    assert hw.is_marked_channel("Branded Cats")
    assert not hw.is_marked_channel("Low Res Cats")  # Blocked for resolution, not for a mark.


def test_downloads_ask_for_h264_first():
    import harvest_worker as hw

    first_choice = hw.DOWNLOAD_FORMAT.split("/")[0]
    assert "vcodec^=avc1" in first_choice and "height<=1080" in first_choice
    assert hw.DOWNLOAD_FORMAT.endswith("/best")  # Still downloads a video that has no H.264 version.


def test_grown_window_that_failed_framing_is_remembered(tmp_path, monkeypatch):
    import lion_automate_v97 as la

    monkeypatch.setattr(la, "_grown_failures_path", lambda: str(tmp_path / "grown.json"))
    window = (44.1, 51.6)
    assert la.grown_window_failure("bcmsggm6aw4", window, "9:16", "smart_crop") is None
    la.remember_grown_window_failure("bcmsggm6aw4", *window, "9:16", "smart_crop",
                                     reason="EARLY_ABORT (PREDICTED_BAD_FRAMING (0.0% < 80%))")
    assert "BAD_FRAMING" in la.grown_window_failure("bcmsggm6aw4", window, "9:16", "smart_crop")
    assert la.grown_window_failure("bcmsggm6aw4", window, "16:9", "smart_crop") is None  # Other shape.
    assert la.grown_window_failure("bcmsggm6aw4", (44.1, 51.6), "9:16", "blur_bg") is None  # Other layout.


def test_corner_check_is_measured_once_per_window(tmp_path, monkeypatch):
    import lion_automate_v97 as la

    monkeypatch.setattr(la, "_corner_checks_path", lambda: str(tmp_path / "corners.json"))
    assert la.corner_check_result("C:/cache/cache_ABC.mp4", 16.0, 7.5) is None
    la.remember_corner_check("C:/cache/cache_ABC.mp4", 16.0, 7.5, (False, None, 0.0, "No watermark"))
    assert la.corner_check_result("cache_ABC", 16.0, 7.5) == (False, None, 0.0, "No watermark")  # Same source key.
    assert la.corner_check_result("cache_ABC", 30.0, 7.5) is None  # Another window is checked anew.
