"""A cat video shows cats, and with reuse off no moment appears twice in one video."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bank_enlist
import qa_check
from pet_detector import judge_species_frames, wanted_pet_classes, check_window_species

CAT, DOG = ("cat", 0.9), ("dog", 0.9)


def test_wanted_classes_per_video_kind():
    assert wanted_pet_classes("cat") == ("cat",)
    assert wanted_pet_classes("dog") == ("dog",)
    assert set(wanted_pet_classes("mix")) == {"cat", "dog"}


def test_cat_window_passes():
    r = judge_species_frames([[CAT]] * 8 + [[], []], "cat")
    assert r["passed"] is True and r["wanted_share"] == 0.8


def test_dog_footage_is_refused_in_a_cat_video():
    # The husky clip from job 20261111_102031: dog in 6 of 10 frames
    r = judge_species_frames([[DOG]] * 6 + [[CAT]] * 3 + [[]], "cat")
    assert r["passed"] is False and r["reason"].startswith("WRONG_ANIMAL")


def test_half_cat_half_dog_window_is_refused():
    r = judge_species_frames([[CAT]] * 5 + [[DOG]] * 4 + [[]], "cat")
    assert r["passed"] is False


def test_a_weak_wrong_box_is_a_misread_not_another_animal():
    # A fluffy cat read as "dog 0.39" in a few frames must not sink a real cat clip
    r = judge_species_frames([[CAT]] * 7 + [[("dog", 0.39)]] * 3, "cat")
    assert r["passed"] is True and r["wrong_share"] == 0.0


def test_cat_and_dog_together_is_fine_for_a_cat_video():
    r = judge_species_frames([[CAT, DOG]] * 10, "cat")
    assert r["passed"] is True


def test_mixed_video_accepts_both():
    assert judge_species_frames([[DOG]] * 5 + [[CAT]] * 5, "mix")["passed"] is True


def test_no_animal_at_all_is_refused():
    assert judge_species_frames([[]] * 10, "cat")["passed"] is False


def test_unreadable_source_is_not_a_pass():
    assert judge_species_frames([], "cat")["passed"] is None
    assert check_window_species("C:/nope/missing.mp4", 0.0, 5.0, "cat")["passed"] is None


class FakeLedger:
    def is_window_rejected_by_overlap(self, *a):
        return False, ""

    def is_window_used_in_production(self, *a, **kw):
        return False, "OK"


def rendered(clip_id, source, start, dur=7.5):
    # The shape the engine stores for a rendered clip: "source", no "source_id" and no "end_s"
    return {"clip_id": clip_id, "base_clip_id": clip_id, "source": source, "start_s": start, "dur_s": dur}


def evaluate(cand, selected, monkeypatch, target=6):
    monkeypatch.setattr(bank_enlist.source_licenses, "status_of", lambda *_: "CC")
    return bank_enlist.evaluate_candidate_for_enlistment(
        cand=cand, job_id="job1", animal_type="cat", ledger=FakeLedger(),
        selected_clips=selected, target_clips_count=target, allow_reuse=False)


def test_clip_already_in_the_video_is_not_enlisted_again(monkeypatch):
    # Job 20261111_102031 used c_cache_k4V6EAZNFdQ_2450_2525 as clip 1 and again as clip 6
    selected = [rendered("c_cache_k4V6EAZNFdQ_2450_2525", "cache_k4V6EAZNFdQ.mp4", 245.0)]
    cand = {"clip_id": "c_cache_k4V6EAZNFdQ_2450_2525", "source_id": "cache_k4V6EAZNFdQ",
            "source_url_or_path": "C:/cache/cache_k4V6EAZNFdQ.mp4", "start_s": 245.0, "end_s": 252.5}
    r = evaluate(cand, selected, monkeypatch)
    assert r["usable"] is False and r["reason"].startswith("ALREADY_IN_THIS_VIDEO")


def test_overlapping_window_of_a_rendered_clip_is_too_close(monkeypatch):
    selected = [rendered("c_a_100", "cache_a.mp4", 10.0)]
    cand = {"clip_id": "c_a_120", "source_id": "cache_a", "start_s": 12.0, "end_s": 19.5}
    assert evaluate(cand, selected, monkeypatch)["reason"].startswith("TOO_CLOSE_TO_EXISTING_CLIP")


def test_source_cap_counts_rendered_clips(monkeypatch):
    selected = [rendered(f"c_a_{i}", "cache_a.mp4", i * 60.0) for i in range(3)]
    cand = {"clip_id": "c_a_900", "source_id": "cache_a", "start_s": 900.0, "end_s": 907.5}
    assert evaluate(cand, selected, monkeypatch)["reason"].startswith("SOURCE_CAP_EXCEEDED")


def test_fresh_clip_from_another_source_is_usable(monkeypatch):
    selected = [rendered("c_a_100", "cache_a.mp4", 10.0)]
    cand = {"clip_id": "c_b_50", "source_id": "cache_b", "start_s": 5.0, "end_s": 12.5}
    assert evaluate(cand, selected, monkeypatch)["usable"] is True


def mapping_with_repeat():
    ids = ["c_k4_2450", "c_2n_2350", "c_2n_1550", "c_2n_2950", "c_bx_50", "c_k4_2450"]
    return [{"clip_id": i, "start_s": float(n)} for n, i in enumerate(ids)]


def job_dir(tmp_path, allow_reuse):
    (tmp_path / "job_config.json").write_text(json.dumps({"allow_reuse": allow_reuse}), encoding="utf-8")
    return str(tmp_path)


def test_repeat_fails_the_gate_when_reuse_is_off(tmp_path):
    r = qa_check.check_repeat_spacing_gate("", clip_mapping=mapping_with_repeat(), work_job_dir=job_dir(tmp_path, False))
    assert r["passed"] is False and r["reuse_violations"] == [{"base_id": "c_k4_2450", "times_used": 2}]


def test_repeat_share_is_counted_from_the_clips(tmp_path):
    # It used to say "0% repeat (100% unique moments)" for this exact video
    r = qa_check.check_repeat_spacing_gate("", clip_mapping=mapping_with_repeat(), work_job_dir=job_dir(tmp_path, False))
    assert r["repeat_share_pct"] == 16.7 and "unique" not in r["repeat_share_str"]


def test_repeat_is_allowed_when_the_job_allows_reuse(tmp_path):
    r = qa_check.check_repeat_spacing_gate("", clip_mapping=mapping_with_repeat(), work_job_dir=job_dir(tmp_path, True))
    assert r["passed"] is True and r["reuse_violations"] == []


def test_unique_clips_pass_with_reuse_off(tmp_path):
    clips = [{"clip_id": f"c_{i}", "start_s": float(i)} for i in range(6)]
    r = qa_check.check_repeat_spacing_gate("", clip_mapping=clips, work_job_dir=job_dir(tmp_path, False))
    assert r["passed"] is True and r["repeat_share_pct"] == 0.0
