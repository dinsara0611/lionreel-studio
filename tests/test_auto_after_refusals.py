"""Refusals that only mean 'does not fit a vertical crop' say so, and never use up bank footage."""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import auto_reframe
import job_options
from clip_ledger import ClipLedger, is_layout_only_rejection


def test_rejected_plan_reports_its_real_reason(tmp_path):
    f = tmp_path / "v.mp4"
    f.write_bytes(b"x" * 2000)
    plan = {"status": "reject", "reason": "PET_WIDER_THAN_FRAME (98%)", "framing_score": 0.0}
    ok, msg = auto_reframe.AutoReframeEngine(detector=object()).early_check_segment_gate(str(f), 0, 7.5, plan)
    assert ok is False and msg.startswith("PET_WIDER_THAN_FRAME")


def test_layout_refusals_are_recognised():
    for r in ("EARLY_ABORT (PET_WIDER_THAN_FRAME (pet 98%))", "POST_CROP_GATE_FAIL (PET_CUT_OFF: x)",
              "EARLY_ABORT (PREDICTED_BAD_FRAMING (22.2% < 90%))"):
        assert is_layout_only_rejection(r), r
    for r in ("CHANNEL_MARK (x)", "BURNED_IN_SOURCE_TEXT", "LOW_SHARPNESS (1 < 150.0)", None, ""):
        assert not is_layout_only_rejection(r), r


def test_layout_refusal_keeps_the_clip_in_the_bank(tmp_path):
    ledger = ClipLedger(db_path=str(tmp_path / "l.db"))
    src = tmp_path / "cache_a.mp4"
    src.write_bytes(b"x")
    with sqlite3.connect(ledger.db_path) as c:
        c.execute("INSERT INTO clips (clip_id, source_id, source_url_or_path, start_s, end_s, is_verified, times_used, animal_type, pending_short_id) "
                  "VALUES ('c1','cache_a',?,10,17.5,1,0,'cat','j')", (str(src),))
        c.commit()
    ledger.release_single_clip("c1", reason="EARLY_ABORT (PET_WIDER_THAN_FRAME (x))")
    assert ledger.reject_window(str(src), 10, 17.5, "POST_CROP_GATE_FAIL (PET_CUT_OFF: x)") == 0
    with sqlite3.connect(ledger.db_path) as c:
        verified, reason, pending = c.execute("select is_verified, rejection_reason, pending_short_id from clips").fetchone()
    assert verified == 1 and not reason and pending is None
    # A real defect is still recorded
    assert ledger.reject_window(str(src), 10, 17.5, "CHANNEL_MARK (x)") == 1


def test_old_saved_smart_crop_becomes_auto_and_strict_is_explicit():
    ok, cfg, err = job_options.normalize_job_options({"VIDEO_TYPE": "short", "LAYOUT_MODE": "smart_crop_only"})
    assert ok and cfg["layout"] == "smart_crop", err
