"""
Regression tests for the 2026-12-17 production job (lionreel_cat_20261217_133818_b8f32cd9) fixes:
1. keep_work.py list/dict compatibility & canonical dict persistence.
2. Resume guard blocking duplicate clips, same-source overlap, and >2 clips/source across mixed source_id formats.
3. Auto-repair skipping unfixable reuse_violations & instrumenting stage timers.
4. Stage 9 QA_FAILED never overwritten by stale CLIPS_SHORTFALL from earlier wait.
5. UI log poller never duplicating lines via appendRawLogs fallback on empty lines: [].
6. Default layout is 'auto' (strict crop explicit via 'smart_crop_only') and Stage A cache key includes layout + aspect.
7. ui_freeze_manifest.json matches on-disk SHA-256 and size 100%.
"""
import hashlib
import json
import os
import sys
import tempfile
import unittest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import bank_enlist
import job_options
import keep_work


class TestDec17ResumeAndQAFixes(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="lionreel_dec17_fix_")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_keep_work_reads_legacy_list_and_writes_canonical_dict(self):
        clip_path = os.path.join(self.tmp_dir, "clip1.mp4")
        with open(clip_path, "wb") as f:
            f.write(b"0" * 2048)

        # Simulate legacy raw list written by old Stage 6 code
        legacy_list = [
            {
                "clip_id": "c_cache_3RYTATc8YaA_6981_7056",
                "base_clip_id": "c_cache_3RYTATc8YaA_6981_7056",
                "source": "cache_3RYTATc8YaA.mp4",
                "start_s": 698.14,
                "dur_s": 7.5,
                "path": clip_path,
                "file": clip_path,
            }
        ]
        manifest_path = os.path.join(self.tmp_dir, keep_work.CLIPS_RENDERED_FILE)
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(legacy_list, f)

        preserved = keep_work.get_preserved_rendered_clips(self.tmp_dir, target_clips_count=4)
        self.assertEqual(len(preserved), 1)
        self.assertEqual(preserved[0]["clip_id"], "c_cache_3RYTATc8YaA_6981_7056")

        # record_clip_rendered must not crash on legacy list and must save canonical dict
        clip2_path = os.path.join(self.tmp_dir, "clip2.mp4")
        with open(clip2_path, "wb") as f:
            f.write(b"1" * 2048)
        keep_work.record_clip_rendered(self.tmp_dir, {
            "clip_id": "c_cache_ym_TqY0JJjs_3652_3727",
            "source": "cache_ym_TqY0JJjs.mp4",
            "start_s": 365.18,
            "dur_s": 7.5,
            "path": clip2_path,
            "plan": {"mode": "blur_fit"},
        })
        with open(manifest_path, "r", encoding="utf-8") as f:
            saved = json.load(f)
        self.assertIsInstance(saved, dict)
        self.assertIn("rendered_clips", saved)
        self.assertEqual(len(saved["rendered_clips"]), 2)
        self.assertEqual(saved["rendered_clips"][1]["crop_mode"], "blur_fit")

    def test_02_resume_guard_blocks_duplicate_clip_and_over_cap_source(self):
        # Exact 3 preserved clips from the Dec 17 failure
        preserved_pool = [
            {
                "clip_id": "c_cache_3RYTATc8YaA_6981_7056",
                "base_clip_id": "c_cache_3RYTATc8YaA_6981_7056",
                "source": "cache_3RYTATc8YaA.mp4",
                "source_id": "3RYTATc8YaA",
                "start_s": 698.14,
                "dur_s": 7.5,
            },
            {
                "clip_id": "c_cache_3RYTATc8YaA_7612_7686",
                "base_clip_id": "c_cache_3RYTATc8YaA_7612_7686",
                "source": "cache_3RYTATc8YaA.mp4",
                "source_id": "3RYTATc8YaA",
                "start_s": 761.15,
                "dur_s": 7.5,
            },
            {
                "clip_id": "c_cache_ym_TqY0JJjs_3652_3727",
                "base_clip_id": "c_cache_ym_TqY0JJjs_3652_3727",
                "source": "cache_ym_TqY0JJjs.mp4",
                "source_id": "ym_TqY0JJjs",
                "start_s": 365.18,
                "dur_s": 7.5,
            },
        ]

        # 1. Exact duplicate clip with mixed 'cache_' source_id prefix must be blocked
        dup_cand = {
            "clip_id": "c_cache_3RYTATc8YaA_6981_7056",
            "source_id": "cache_3RYTATc8YaA",
            "source": "cache_3RYTATc8YaA.mp4",
            "start_s": 698.14,
            "dur_s": 7.5,
        }
        res_dup = bank_enlist.can_add_clip_to_rendered_pool(dup_cand, preserved_pool, target_clips_count=4, allow_reuse=False)
        self.assertFalse(res_dup["allowed"])
        self.assertIn("ALREADY_IN_THIS_VIDEO", res_dup["reason"])

        # 2. A 3rd distinct clip from 3RYTATc8YaA (mixed prefix) must be blocked by per-source cap (2/2)
        cap_cand = {
            "clip_id": "c_cache_3RYTATc8YaA_8242_8317",
            "source_id": "cache_3RYTATc8YaA",
            "source": "cache_3RYTATc8YaA.mp4",
            "start_s": 824.2,
            "dur_s": 7.5,
        }
        res_cap = bank_enlist.can_add_clip_to_rendered_pool(cap_cand, preserved_pool, target_clips_count=4, allow_reuse=False)
        self.assertFalse(res_cap["allowed"])
        self.assertIn("SOURCE_CAP_EXCEEDED", res_cap["reason"])

        # 3. Same source within 3.0s overlap must be blocked
        close_cand = {
            "clip_id": "c_cache_ym_TqY0JJjs_3700_3775",
            "source_id": "cache_ym_TqY0JJjs",
            "source": "cache_ym_TqY0JJjs.mp4",
            "start_s": 370.0,
            "dur_s": 7.5,
        }
        res_close = bank_enlist.can_add_clip_to_rendered_pool(close_cand, preserved_pool, target_clips_count=4, allow_reuse=False)
        self.assertFalse(res_close["allowed"])
        self.assertIn("TOO_CLOSE_TO_EXISTING_CLIP", res_close["reason"])

        # 4. A fresh clip from a new source must be allowed
        fresh_cand = {
            "clip_id": "c_cache_freshCat999_100_175",
            "source_id": "cache_freshCat999",
            "source": "cache_freshCat999.mp4",
            "start_s": 10.0,
            "dur_s": 7.5,
        }
        res_ok = bank_enlist.can_add_clip_to_rendered_pool(fresh_cand, preserved_pool, target_clips_count=4, allow_reuse=False)
        self.assertTrue(res_ok["allowed"], res_ok)

    def test_03_auto_repair_skips_unfixable_reuse_and_instruments_timers(self):
        with open(os.path.join(BASE_DIR, "lion_automate_v97.py"), "r", encoding="utf-8") as f:
            src = f.read()
        self.assertIn('has_unfixable_reuse = bool(rs_gate.get("reuse_violations")', src)
        self.assertIn("[AUTO-REPAIR SKIPPED] Gate 10 failed due to duplicate/reuse violation", src)
        idx_rep = src.index("[AUTO-REPAIR ATTEMPT")
        rep_block = src[idx_rep:idx_rep + 10000]
        self.assertIn('timer.start_stage("concat")', rep_block)
        self.assertIn('timer.start_stage("audio")', rep_block)
        self.assertIn('timer.start_stage("qa")', rep_block)

    def test_04_qa_failure_not_overwritten_by_stale_clips_shortfall(self):
        with open(os.path.join(BASE_DIR, "web_server.py"), "r", encoding="utf-8") as f:
            ws_src = f.read()
        self.assertIn("if CURRENT_JOB_ID and not detected_stage:", ws_src)
        self.assertIn("Clear stale waiting/error job_result.json", ws_src)
        with open(os.path.join(BASE_DIR, "lion_automate_v97.py"), "r", encoding="utf-8") as f:
            eng_src = f.read()
        self.assertIn('"reason_code": "QA_FAILED"', eng_src)

    def test_05_ui_log_poller_no_duplicate_raw_fallback(self):
        with open(os.path.join(BASE_DIR, "gui", "app.js"), "r", encoding="utf-8") as f:
            js_src = f.read()
        self.assertIn("if (Array.isArray(data.lines))", js_src)
        self.assertNotIn("(!data.lines || data.lines.length === 0)", js_src)
        self.assertIn("if (data.reset)", js_src)
        with open(os.path.join(BASE_DIR, "web_server.py"), "r", encoding="utf-8") as f:
            ws_src = f.read()
        self.assertIn('"reset": log_reset', ws_src)

    def test_06_default_layout_is_auto_and_stage_a_cache_key_includes_layout(self):
        ok, cfg, err = job_options.normalize_job_options({"VIDEO_TYPE": "short"})
        self.assertTrue(ok, err)
        self.assertEqual(cfg["layout"], "auto")

        ok2, cfg2, err2 = job_options.normalize_job_options({"VIDEO_TYPE": "short", "LAYOUT_MODE": "smart_crop_only"})
        self.assertTrue(ok2, err2)
        self.assertEqual(cfg2["layout"], "smart_crop")

        with open(os.path.join(BASE_DIR, "lion_automate_v97.py"), "r", encoding="utf-8") as f:
            eng_src = f.read()
        self.assertIn('thresh_hash = f"sharp150_pet80_h88_{layout_mode}_{aspect_ratio}"', eng_src)

    def test_07_ui_freeze_manifest_for_modified_file(self):
        manifest_path = os.path.join(BASE_DIR, "ui_freeze_manifest.json")
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
        rel_path = "gui/app.js"
        meta = manifest[rel_path]
        with open(os.path.join(BASE_DIR, rel_path), "rb") as f:
            raw = f.read()
        self.assertEqual(len(raw), meta["size"], f"Size mismatch for {rel_path}")
        self.assertEqual(hashlib.sha256(raw).hexdigest(), meta["sha256"], f"SHA256 mismatch for {rel_path}")

    def test_08_stage_a_and_stage_6_enforce_80pct_pet_presence_and_gate7_honors_auto_blur_fit(self):
        with open(os.path.join(BASE_DIR, "lion_automate_v97.py"), "r", encoding="utf-8") as f:
            eng_src = f.read()
        self.assertIn("min_pet_presence=0.80", eng_src)
        with open(os.path.join(BASE_DIR, "qa_check.py"), "r", encoding="utf-8") as f:
            qa_src = f.read()
        self.assertIn("min_pet_presence = 0.80", qa_src)
        self.assertIn("lo_x, hi_x = (0.20, 0.80) if is_whole_blur else (0.25, 0.75)", qa_src)

    def test_09_stage_a_preserves_real_rejection_reason_and_stage5_allows_empty_and_force_stop_hidden(self):
        from lion_automate_v97 import evaluate_stage_a_candidate_gate
        rej_plan = {
            "status": "reject",
            "reason": "PET_WIDER_THAN_FRAME (pet at least 96% of the 608px crop in 75% of frames)",
            "framing_score": 0.0,
            "sharpness": 2110.4,
        }
        out = evaluate_stage_a_candidate_gate(dict(rej_plan), min_sharpness_floor=150.0, min_pet_presence=0.80, min_score=0.88)
        self.assertEqual(out["status"], "reject")
        self.assertIn("PET_WIDER_THAN_FRAME", out["reason"])
        self.assertNotIn("INSUFFICIENT_PET_PRESENCE", out["reason"])

        with open(os.path.join(BASE_DIR, "lion_automate_v97.py"), "r", encoding="utf-8") as f:
            eng_src = f.read()
        self.assertIn('"allow_empty": True', eng_src)

        with open(os.path.join(BASE_DIR, "harvest_worker.py"), "r", encoding="utf-8") as f:
            hw_src = f.read()
        self.assertNotIn('_log("HARVEST STOPPED:', hw_src.replace('_log("HARVEST STOPPED: YouTube returned 3 consecutive anti-bot verification prompts; stopping harvest instead of retrying.")', ''))

        with open(os.path.join(BASE_DIR, "gui", "app.js"), "r", encoding="utf-8") as f:
            js_src = f.read()
        self.assertIn('if (forceStopBtn) forceStopBtn.style.display = "none";', js_src)

    def test_failed_clip_ids_helper_matches_render_and_gate(self):
        """Bank growth & immediate replenishment must read _failed_clip_ids (same key as _render_and_gate_candidate)."""
        from lion_automate_v97 import LionReelV97Pipeline
        p = LionReelV97Pipeline.__new__(LionReelV97Pipeline)
        p._failed_clip_ids = {"job_id": "job_abc", "ids": {"c_bad_1": "PET_WIDER_THAN_FRAME"}}
        self.assertEqual(p._get_failed_clip_ids("job_abc"), {"c_bad_1": "PET_WIDER_THAN_FRAME"})
        self.assertEqual(p._get_failed_clip_ids("other_job"), {})

    def test_waiting_exit_code_3_and_stage6_preservation(self):
        """Exit code 3 must keep waiting_for_clips (stage 6) instead of overwriting with error / stage 1."""
        import web_server
        stages = [
            {"id": 1, "status": "DONE", "reason": "", "evidence": ""},
            {"id": 5, "status": "DONE", "reason": "", "evidence": ""},
            {"id": 6, "status": "PENDING", "reason": "", "evidence": ""},
        ]
        updated = web_server.update_stages_list_status(
            stages,
            "waiting_for_clips",
            {"clips_ready": 3, "clips_needed": 4, "stage_index": 6},
        )
        self.assertEqual(updated[0]["status"], "DONE")
        self.assertEqual(updated[2]["status"], "WAITING")
        self.assertIn("3 of 4", updated[2]["evidence"])

        with open(os.path.join(BASE_DIR, "web_server.py"), "r", encoding="utf-8") as f:
            ws_src = f.read()
        self.assertIn("if poll_res == 3:", ws_src)
        self.assertIn("LAST_EXIT_CODE in (None, 0, 3)", ws_src)

    def test_auto_layout_defaults_and_stage_a_parity_and_harvest_text_gate(self):
        """Auto framing default, Stage A layout/early-check parity, timer ordering, and harvest text screening."""
        import inspect
        import auto_reframe
        sig_plan = inspect.signature(auto_reframe.AutoReframeEngine.plan_reframe)
        self.assertEqual(sig_plan.parameters["layout_mode"].default, "auto")
        sig_early = inspect.signature(auto_reframe.AutoReframeEngine.early_check_segment_gate)
        self.assertEqual(sig_early.parameters["layout_mode"].default, "auto")

        with open(os.path.join(BASE_DIR, "lion_automate_v97.py"), "r", encoding="utf-8") as f:
            eng_src = f.read()
        self.assertNotIn('getattr(self, "_failed_in_job"', eng_src)
        self.assertIn('plan.get("layout_mode") != layout_mode', eng_src)
        self.assertIn('early_ok_a, early_msg_a = self.reframer.early_check_segment_gate(', eng_src)
        # Harvest during wait must run inside waiting_for_footage timer, not reframe
        idx_stop_reframe = eng_src.index('timer.stop_stage("reframe")')
        idx_wait_harvest = eng_src.index('run_real_harvest_sync(animal_mode=animal_mode')
        self.assertLess(idx_stop_reframe, idx_wait_harvest)

        with open(os.path.join(BASE_DIR, "harvest_worker.py"), "r", encoding="utf-8") as f:
            hw_src = f.read()
        self.assertIn("check_window_still_text(target_video", hw_src)


if __name__ == "__main__":
    unittest.main()
