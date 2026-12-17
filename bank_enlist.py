"""
LIONREEL STUDIO — BANK GROWTH & ENLISTMENT ENGINE (SHORTAGE FIX 2)
Fixes the bank growth bug:
- Coalesces repeated identical growth notifications into a single event
- Evaluates newly verified windows immediately
- Logs exact rejection reason if a new window cannot be enlisted
"""

import os

import source_licenses
from typing import Dict, Any, List

# Frozen frames at the end of a video are a defect, so only a blink's worth may be padded.
MAX_CLONE_PAD_SEC = 0.5


def extended_window(start_s: float, end_s: float, target_sec: float, source_dur: float, is_free):
    """
    Grows a short window to target_sec with the footage right after it, or else right before it.
    is_free(a, b) says whether that added footage may be used. None means neither side can.
    """
    need = target_sec - (end_s - start_s)
    if need <= 0:
        return start_s, end_s
    if end_s + need <= source_dur and is_free(end_s, end_s + need):
        return start_s, end_s + need
    if start_s - need >= 0 and is_free(start_s - need, start_s):
        return start_s - need, end_s
    return None


def clone_pad_seconds(shortfall_sec: float, allow_shorter: bool = False) -> float:
    """Seconds of cloned frames allowed to close a gap at the end of the video."""
    if allow_shorter or shortfall_sec <= 0.05 or shortfall_sec > MAX_CLONE_PAD_SEC:
        return 0.0
    return shortfall_sec


class BankGrowthManager:
    def __init__(self, initial_count: int = 0):
        self.last_count = initial_count
        self.last_event_time = 0.0

    def update_count(self, count: int):
        self.last_count = count

    def handle_growth(self, current_count: int) -> Dict[str, Any]:
        """
        Deduplicates identical growth counts into one event.
        Returns should_enlist=True only on genuine positive growth.
        """
        if current_count > self.last_count:
            growth = current_count - self.last_count
            prev = self.last_count
            self.last_count = current_count
            return {
                "should_enlist": True,
                "growth": growth,
                "prev_count": prev,
                "new_count": current_count
            }
        return {
            "should_enlist": False,
            "growth": 0,
            "prev_count": self.last_count,
            "new_count": current_count,
            "reason": "IDENTICAL_OR_NO_GROWTH"
        }

def _clip_source_base(clip: Dict[str, Any]) -> str:
    """Canonical source key without folder, extension, or 'cache_' prefix."""
    from clip_ledger import source_key
    cinfo = clip.get("clip_info") or clip.get("cinfo") or {}
    for obj in (clip, cinfo if isinstance(cinfo, dict) else {}):
        for key in ("source_id", "source_url_or_path", "source_path", "source_abs_path", "source"):
            val = obj.get(key)
            if val:
                sk = source_key(str(val))
                if sk:
                    return sk
    return ""


def _clip_window(clip: Dict[str, Any]):
    """(start, end) in source seconds for a bank row or a rendered clip."""
    cinfo = clip.get("clip_info") or clip.get("cinfo") or {}
    st_raw = clip.get("start_s")
    if st_raw is None and isinstance(cinfo, dict):
        st_raw = cinfo.get("start_s")
    st = float(st_raw or 0.0)
    en = clip.get("end_s")
    if en is None and isinstance(cinfo, dict):
        en = cinfo.get("end_s")
    if en is None:
        dur = clip.get("dur_s") or clip.get("duration") or (cinfo.get("computed_dur") if isinstance(cinfo, dict) else None) or 7.5
        en = st + float(dur)
    return st, float(en)


def _base_clip_id(clip: Dict[str, Any]) -> str:
    import re
    cid = str(clip.get("base_clip_id") or clip.get("clip_id") or "").strip()
    if not cid and isinstance(clip.get("clip_info"), dict):
        cid = str(clip["clip_info"].get("base_clip_id") or clip["clip_info"].get("clip_id") or "").strip()
    return re.sub(r'_(?:rep|use)\d+.*$', '', cid) if cid else ""


def can_add_clip_to_rendered_pool(
    cand: Dict[str, Any],
    selected_clips: List[Dict[str, Any]],
    target_clips_count: int = 4,
    allow_reuse: bool = False
) -> Dict[str, Any]:
    """
    Single guard used before queueing, rendering, or appending ANY clip into a job's rendered pool.
    Prevents duplicate clip IDs, overlapping windows from the same source, and per-source cap violations
    (especially when resuming a job with already-preserved clips).
    """
    if not cand or not isinstance(cand, dict):
        return {"allowed": False, "reason": "INVALID_CANDIDATE"}

    from clip_ledger import MAX_CLIPS_PER_SOURCE_SHORT
    cid = str(cand.get("clip_id") or "").strip()
    base_cid = _base_clip_id(cand)
    src_base = _clip_source_base(cand)
    st, en = _clip_window(cand)

    # 1. Never duplicate the same clip_id or base_clip_id in one video when reuse is off
    if not allow_reuse:
        for idx, prev in enumerate(selected_clips or []):
            p_cid = str(prev.get("clip_id") or "").strip()
            p_base = _base_clip_id(prev)
            if (cid and cid in (p_cid, p_base)) or (base_cid and base_cid in (p_cid, p_base)):
                return {"allowed": False, "reason": f"ALREADY_IN_THIS_VIDEO: clip {cid or base_cid} is already clip {idx + 1}"}

    # 2. Enforce per-source cap (Shorts: max 2 per source; Long: max 50% / 3+)
    if src_base and not allow_reuse:
        if target_clips_count <= 8:
            max_per_source = min(MAX_CLIPS_PER_SOURCE_SHORT, max(1, target_clips_count // 2))
        else:
            max_per_source = max(2, target_clips_count // 2)
        curr_from_source = sum(1 for c in (selected_clips or []) if _clip_source_base(c) == src_base)
        if curr_from_source >= max_per_source:
            return {"allowed": False, "reason": f"SOURCE_CAP_EXCEEDED: already using {curr_from_source}/{max_per_source} clips from '{src_base}'"}

        # 3. 3.0s spacing / no overlap between windows of the same source
        for prev in (selected_clips or []):
            if _clip_source_base(prev) == src_base:
                p_st, p_en = _clip_window(prev)
                if not (st - p_en >= 3.0 or p_st - en >= 3.0):
                    return {"allowed": False, "reason": f"TOO_CLOSE_TO_EXISTING_CLIP: [{st:.1f}-{en:.1f}] overlaps/is within 3.0s of [{p_st:.1f}-{p_en:.1f}]"}

    return {"allowed": True, "reason": "OK"}


def evaluate_candidate_for_enlistment(
    cand: Dict[str, Any],
    job_id: str,
    animal_type: str,
    ledger,
    selected_clips: List[Dict[str, Any]],
    target_clips_count: int = 4,
    allow_reuse: bool = False,
    refused_clip_ids: Any = None
) -> Dict[str, Any]:
    """
    Evaluates whether a candidate can be enlisted right now, or logs the exact reason why not.
    """
    cid = cand.get("clip_id")
    src = cand.get("source_id") or os.path.basename(str(cand.get("source_url_or_path") or ""))
    src_base = _clip_source_base(cand) or os.path.splitext(src)[0].lower()
    st = float(cand.get("start_s") or 0.0)
    en = float(cand.get("end_s") or (st + 7.5))

    # -1. Already refused earlier in this job
    if refused_clip_ids and cid and cid in refused_clip_ids:
        return {"usable": False, "reason": f"ALREADY_REFUSED_IN_THIS_JOB: {cid}"}

    # 0. Legal sources only
    if source_licenses.status_of(cand.get("source_url_or_path") or src) == source_licenses.NOT_SHOWN:
        return {"usable": False, "reason": "NO_CC_LICENCE: the platform shows no Creative Commons licence for this video"}

    # 1. Rejection memory check
    is_rej, rej_reason = ledger.is_window_rejected_by_overlap(src_base, st, en)
    if is_rej:
        return {"usable": False, "reason": f"OVERLAPS_REJECTED_WINDOW: {rej_reason}"}

    # 2. Reuse off: never a moment already in a finished video. Cooldown only orders choices,
    # so during a shortage a fresh window from a recent source is still allowed.
    if not allow_reuse:
        is_used, used_reason = ledger.is_window_used_in_production(src_base, st, en, channel=animal_type, exclude_job_id=job_id)
        if is_used:
            return {"usable": False, "reason": f"ALREADY_USED: {used_reason}"}

    # 3-5. Same-video duplicate, per-source cap, and 3.0s same-source spacing check
    pool_chk = can_add_clip_to_rendered_pool(cand, selected_clips, target_clips_count=target_clips_count, allow_reuse=allow_reuse)
    if not pool_chk["allowed"]:
        return {"usable": False, "reason": pool_chk["reason"]}

    return {"usable": True, "reason": "OK", "candidate": cand}
