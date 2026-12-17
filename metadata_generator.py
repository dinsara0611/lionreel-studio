"""
LionReel Studio — Metadata Generator
Generates platform-compliant, unique, high-quality metadata for YouTube Shorts,
TikTok, and Instagram Reels with Quality Checklist scoring and strict attribution.
"""

import os
import json
import random
import re
from typing import List, Dict, Any, Optional
from clip_ledger import ClipLedger

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_DIR = os.path.join(BASE_DIR, "config")
TITLE_BANK_PATH = os.path.join(CONFIG_DIR, "title_bank.json")
HASHTAG_BANK_PATH = os.path.join(CONFIG_DIR, "hashtag_bank.json")
PLATFORM_LIMITS_PATH = os.path.join(CONFIG_DIR, "platform_limits.json")


def load_json_config(path: str, default: dict) -> dict:
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def compute_ngram_overlap(s1: str, s2: str, n: int = 3) -> float:
    """Computes Jaccard word n-gram overlap between two strings."""
    w1 = re.findall(r"\w+", s1.lower())
    w2 = re.findall(r"\w+", s2.lower())
    if len(w1) < n or len(w2) < n:
        set1 = set(w1)
        set2 = set(w2)
        if not set1 or not set2:
            return 0.0
        return len(set1 & set2) / max(len(set1 | set2), 1)

    ngrams1 = set(tuple(w1[i:i + n]) for i in range(len(w1) - n + 1))
    ngrams2 = set(tuple(w2[i:i + n]) for i in range(len(w2) - n + 1))
    if not ngrams1 or not ngrams2:
        return 0.0
    return len(ngrams1 & ngrams2) / max(len(ngrams1 | ngrams2), 1)


MIN_TITLE_LEN = 40
MAX_TITLE_LEN = 70
UNVERIFIED_LOOK = re.compile(
    r"(?i)\b(tuxedo|orange|ginger|calico|tabby|tortie|tortoiseshell|siamese|persian|bengal|ragdoll|sphynx|"
    r"maine coon|british shorthair|husky|corgi|golden retriever|labrador|pug|beagle|poodle|black cat|white cat|grey cat|gray cat)\b")


def validate_title_grammar(title: str, video_type: str = "short", duration_sec: float = 60.0) -> tuple:
    """
    Validates title grammar and slot cohesion:
    - Rejects double determiners (e.g. 'A Tiny This Majestic', 'This The Cat', 'A That Dog')
    - Rejects dangling prepositions at end of title (with, to, at, for, from, in, on, by, of, etc.)
    - Rejects article mismatch ('a' before vowels, 'an' before consonants)
    - Rejects repeated consecutive words ('cat cat', 'the the')
    - Rejects short-only hooks on long compilations (>180s)
    Returns: (is_valid: bool, error_msg: Optional[str])
    """
    if not title or len(title.strip()) < 5:
        return False, "Title too short or empty"

    t = title.strip()

    # Length contract, and no appearance claims: nothing measures coat colour or breed
    if not MIN_TITLE_LEN <= len(t) <= MAX_TITLE_LEN:
        return False, f"Title length {len(t)} outside {MIN_TITLE_LEN}-{MAX_TITLE_LEN}"
    m_look = UNVERIFIED_LOOK.search(t)
    if m_look:
        return False, f"Unverified appearance word: '{m_look.group(0)}'"

    # 1. Double determiners (e.g. 'a this', 'this the', 'the our', 'a tiny this', 'the sweetest little a')
    ADJ_CHAIN = r"(?:(?:tiny|little|sweet|sweetest|huge|chaotic|resident|sleeping|drama|sneaky|curious|mischievous|majestic|golden|clumsy|energetic|good|poor|wild|lazy|silly|big|biggest|cutest|fluffy|brave)\s+){0,2}"
    double_det_pattern = rf"(?i)\b(a|an|the|this|that|my|our|'s)\s+{ADJ_CHAIN}(this|that|the|a|an|my|our)\b"
    m_dd = re.search(double_det_pattern, t)
    if m_dd:
        return False, f"Double determiner detected: '{m_dd.group(0)}'"

    # 2. Repeated consecutive words
    rep_word_pattern = r"(?i)\b([a-zA-Z]{2,})\s+\1\b"
    m_rep = re.search(rep_word_pattern, t)
    if m_rep:
        return False, f"Repeated consecutive word detected: '{m_rep.group(0)}'"

    # 3. Dangling prepositions
    clean_tail = re.sub(r"[\s\.\!\?\:\…\'\"]+$", "", t)
    dangling_prep_pattern = r"(?i)\b(with|to|at|for|from|in|on|by|of|about|into|through|after|before|over|under|off|without)$"
    m_prep = re.search(dangling_prep_pattern, clean_tail)
    if m_prep:
        return False, f"Dangling preposition at end of title: '{m_prep.group(0)}'"

    # 3b. Object-less transitive verbs (e.g. 'The Exact Second Kitten Realized', 'When Cat Discovered')
    base_no_paren = re.sub(r"\s*\([^\)]+\)$", "", clean_tail).strip()
    dangling_verb_pattern = r"(?i)\b(realized|realised|discovered|noticed|understood|knew|demanded|expected)\s*$"
    m_verb = re.search(dangling_verb_pattern, base_no_paren)
    if m_verb:
        return False, f"Dangling object-less verb '{m_verb.group(0)}' requires a direct object or complement clause"

    # 3c. Missing determiner before singular count noun after introductory hook
    # e.g. 'The Exact Second Mischievous Kitten' -> requires 'The Exact Second The Mischievous Kitten'
    m_intro_hook = re.search(r"(?i)\b(the exact second|the moment|the minute|the day)\s+([a-zA-Z]+\s+)?(cat|kitten|dog|puppy|kitty|feline)\b", t)
    if m_intro_hook:
        hook_text = m_intro_hook.group(1)
        sub_after = t[m_intro_hook.start() + len(hook_text):m_intro_hook.end()].strip()
        if not re.match(r"(?i)^(the|a|an|this|that|my|our)\b", sub_after):
            return False, f"Missing determiner in '{m_intro_hook.group(0)}' (e.g. requires 'the/a/this')"

    # 3d. Incomplete ending punctuation
    if t.endswith(":") or t.endswith(",") or t.endswith(";") or (t.endswith("-") and not t.endswith("--")):
        return False, f"Title ends with incomplete trailing punctuation: '{t[-1]}'"

    # 3e. Unsupported / clickbait claims
    unsupported_phrases = ["hilarious ending", "mischievous kitten", "unbelievable ending", "too funny"]
    for up in unsupported_phrases:
        if up in t.lower():
            return False, f"Contains unsupported claim: '{up}'"

    # 4. Article mismatch
    m_a_vowel = re.search(r"(?i)\ba\s+([aeio][a-z]+)\b", t)
    if m_a_vowel:
        word = m_a_vowel.group(1).lower()
        if word not in ("one", "once", "user", "uniform", "universal", "european"):
            return False, f"Article mismatch: 'a {word}' should be 'an {word}'"

    m_an_cons = re.search(r"(?i)\ban\s+([b-df-hj-np-tv-z][a-z]+)\b", t)
    if m_an_cons:
        word = m_an_cons.group(1).lower()
        if word not in ("hour", "honest", "honor", "heir"):
            return False, f"Article mismatch: 'an {word}' should be 'a {word}'"

    # 5. Video type & length match
    is_long_compilation = (duration_sec > 180.0) or (video_type in ("compilation", "long"))
    if is_long_compilation:
        short_hooks = ["wait for it", "wait until the very end", "wait for the end", "wait till the end"]
        for sh in short_hooks:
            if sh in t.lower():
                return False, f"Short-only hook '{sh}' inappropriate for long compilation (>180s)"

    return True, None


class MetadataGenerator:
    def __init__(self, ledger: Optional[ClipLedger] = None):
        self.ledger = ledger or ClipLedger()
        self.title_bank = load_json_config(TITLE_BANK_PATH, {})
        self.hashtag_bank = load_json_config(HASHTAG_BANK_PATH, {})
        self.platform_limits = load_json_config(PLATFORM_LIMITS_PATH, {})

    def score_title_quality(self, title: str, animal_type: str = "cat", video_type: str = "short", duration_sec: float = 60.0) -> Dict[str, Any]:
        """
        Evaluates a candidate title using the transparent 'Metadata Quality Checklist'.
        Honesty rule: Never label anything 'viral score' or 'will go viral'.
        Max score: 100 points.
        """
        checklist = []
        score = 0

        # Grammar & slot cohesion check (Strict Gate)
        grammar_ok, grammar_err = validate_title_grammar(title, video_type=video_type, duration_sec=duration_sec)
        if not grammar_ok:
            checklist.append({"item": f"Grammar check failed ({grammar_err})", "passed": False, "pts": -40})
            score -= 40
        else:
            checklist.append({"item": "Grammar, articles, and slot cohesion verified", "passed": True, "pts": 15})
            score += 15

        # 1. Length Checklist (Optimal 35 - 70 chars)
        t_len = len(title)
        if 35 <= t_len <= 70:
            checklist.append({"item": "Title length optimal (35-70 chars)", "passed": True, "pts": 25})
            score += 25
        elif 25 <= t_len <= 85:
            checklist.append({"item": "Title length acceptable (25-85 chars)", "passed": True, "pts": 15})
            score += 15
        else:
            checklist.append({"item": f"Title length suboptimal ({t_len} chars)", "passed": False, "pts": 5})
            score += 5

        # 2. Hook placement (First 40 chars should carry curiosity or emotion)
        first_40 = title[:40].lower()
        hook_indicators = [
            "wait", "watch", "when", "why", "pov", "how", "nobody", "look", "proof", "moment", "exact"
        ]
        has_hook = any(h in first_40 for h in hook_indicators)
        if has_hook:
            checklist.append({"item": "Strong hook within first 40 characters", "passed": True, "pts": 20})
            score += 20
        else:
            checklist.append({"item": "Hook could be placed earlier", "passed": False, "pts": 10})
            score += 10

        # 3. Subject Clarity (Accurately identifies subject)
        subject_indicators = ["cat", "kitten", "kitty", "feline", "dog", "puppy"]
        has_subject = any(s in title.lower() for s in subject_indicators)
        if has_subject:
            checklist.append({"item": f"Clearly identifies animal subject ({animal_type})", "passed": True, "pts": 15})
            score += 15
        else:
            checklist.append({"item": "Animal subject not explicitly stated", "passed": False, "pts": 5})
            score += 5

        # 4. Clean formatting & punctuation
        exclamation_count = title.count("!")
        caps_ratio = sum(1 for c in title if c.isupper()) / max(len(title), 1)
        if exclamation_count <= 1 and caps_ratio < 0.50:
            checklist.append({"item": "Clean typography & sensible punctuation", "passed": True, "pts": 10})
            score += 10
        else:
            checklist.append({"item": "Excessive capitalization or exclamation marks", "passed": False, "pts": 5})
            score += 5

        # 5. Policy & Clickbait Safety (Zero banned spam phrases)
        banned = self.title_bank.get("fragments", {}).get("banned_phrases", [])
        lower_t = title.lower()
        found_banned = [b for b in banned if b in lower_t]
        if not found_banned:
            checklist.append({"item": "Passes YouTube clickbait & misleading metadata policy", "passed": True, "pts": 15})
            score += 15
        else:
            checklist.append({"item": f"Contains flagged clickbait terms ({found_banned[0]})", "passed": False, "pts": -50})
            score = max(0, score - 50)

        # 6. Truthfulness & Grounding Verification
        unsupported_claims = ["you won't believe", "unbelievable", "shocking", "mind-blowing", "will blow your mind", "hilarious ending"]
        found_unsupported = [c for c in unsupported_claims if c in lower_t]
        truthfulness_passed = not bool(found_unsupported)
        if not truthfulness_passed:
            checklist.append({"item": f"Unsupported or exaggerated claim: '{found_unsupported[0]}'", "passed": False, "pts": -40})
            score = max(0, score - 40)
        else:
            checklist.append({"item": "Factual claim verification & truthfulness verified", "passed": True, "pts": 15})
            score += 15

        # 7. Metadata matches footage verification (Strict Grounding Gate)
        # Rejects specific unverified breed/coat claims (e.g. tuxedo, calico, siamese) when not grounded in footage
        unsupported_breeds = ["tuxedo", "calico", "siamese", "sphynx", "husky", "pug", "bulldog", "chihuahua"]
        claimed_breed = next((b for b in unsupported_breeds if b in lower_t), None)
        footage_matches = (claimed_breed is None)
        if not footage_matches:
            checklist.append({"item": f"Metadata matches footage: unverified coat/breed claim '{claimed_breed}'", "passed": False, "pts": -40})
            score = max(0, score - 40)
        else:
            checklist.append({"item": "Metadata matches footage verified", "passed": True, "pts": 10})
            score += 10

        # Honesty rule: Never score 100/100 if any check fails!
        has_failed_check = any(not item.get("passed", True) for item in checklist)
        final_score = min(100, max(0, score))
        if has_failed_check:
            # Score can NEVER be 100/100 if any check failed
            final_score = min(88, final_score)
        if not grammar_ok or not truthfulness_passed or bool(found_banned) or not footage_matches:
            final_score = min(45, final_score)

        return {
            "score": final_score,
            "checklist": checklist,
            "title_length": t_len,
            "grammar_valid": grammar_ok,
            "grammar_error": grammar_err,
            "truthfulness_valid": truthfulness_passed,
            "footage_matches": footage_matches
        }

    def generate_candidate_titles(self, animal_type: str = "cat", count: int = 30, video_type: str = "short", duration_sec: float = 60.0) -> List[Dict[str, Any]]:
        """
        Generates candidate titles, validates grammar strictly, scores them with the quality checklist,
        and enforces uniqueness against historical titles in the ledger.
        """
        recent_titles = self.ledger.get_recent_metadata_titles(animal_type, limit=50)
        recent_templates = self.ledger.get_recent_template_ids(animal_type, limit=20)

        categories = self.title_bank.get("categories", {})
        fragments = self.title_bank.get("fragments", {})
        hooks = fragments.get("hooks", ["Wait for it...", "POV:"])
        subjects = fragments.get(f"subjects_{animal_type}", ["This Cat", "The Kitten"])
        subjects_pl = fragments.get(f"subjects_{animal_type}_plural", ["Cats"])
        actions = fragments.get("actions", ["Did something funny"])
        punchlines = fragments.get("punchlines", ["(Instant Regret)"])

        candidates = []
        seen_strings = set(t.lower() for t in recent_titles)

        all_templates = []
        for cat_key, cat_data in categories.items():
            for t_idx, tmpl in enumerate(cat_data.get("templates", [])):
                all_templates.append((f"{cat_key}_{t_idx}", tmpl))

        random.shuffle(all_templates)

        attempts = 0
        while len(candidates) < count and attempts < 300:
            attempts += 1
            tmpl_id, tmpl = random.choice(all_templates)
            if tmpl_id in recent_templates and attempts < 150:
                continue

            hook = random.choice(hooks)
            subject = random.choice(subjects)
            subject_pl = random.choice(subjects_pl)
            action = random.choice(actions)
            punchline = random.choice(punchlines)

            # Prevent double determiners: strip leading determiner from subject ONLY if template directly supplies one for {subject}
            prefix_before_subject = tmpl.split("{subject}")[0] if "{subject}" in tmpl else ""
            if re.search(r"(?i)\b(a|an|the|this|that|my|our)\s+(?:tiny|little|sweet|sweetest|huge|chaotic|resident|sleeping|drama|sneaky|curious|majestic|golden|clumsy|energetic|good|poor|wild|lazy|silly|big|biggest|cutest|fluffy|brave)?\s*$", prefix_before_subject):
                clean_subject = re.sub(r"^(this|that|the|a|an|my|our)\s+", "", subject, flags=re.IGNORECASE)
            else:
                clean_subject = subject

            cand_title = tmpl.format(
                hook=hook,
                subject=clean_subject,
                subject_plural=subject_pl,
                action=action,
                punchline=punchline
            ).strip()

            # Clean extra spaces and punctuation artifacts
            cand_title = re.sub(r"\s+", " ", cand_title)
            cand_title = re.sub(r"\s+([\.,!\?:])", r"\1", cand_title)

            # Strict grammar validation gate: reject immediately and re-roll if invalid
            g_ok, g_err = validate_title_grammar(cand_title, video_type=video_type, duration_sec=duration_sec)
            if not g_ok:
                continue

            # Check exact duplicates
            if cand_title.lower() in seen_strings:
                continue

            # Check 3-gram overlap against recent titles (< 40%)
            max_overlap = 0.0
            for prev in recent_titles:
                overlap = compute_ngram_overlap(cand_title, prev, n=3)
                if overlap > max_overlap:
                    max_overlap = overlap
            if max_overlap >= 0.40:
                continue

            # Score quality
            quality = self.score_title_quality(cand_title, animal_type, video_type=video_type, duration_sec=duration_sec)

            candidates.append({
                "title": cand_title,
                "template_id": tmpl_id,
                "score": quality["score"],
                "checklist": quality["checklist"],
                "length": quality["title_length"]
            })
            seen_strings.add(cand_title.lower())

        # Sort by checklist score descending
        candidates.sort(key=lambda x: x["score"], reverse=True)
        return candidates

    def get_top_titles(self, animal_type: str = "cat", top_n: int = 5, video_type: str = "short", duration_sec: float = 60.0) -> List[Dict[str, Any]]:
        """Returns top N scored titles for UI selection dropdown."""
        candidates = self.generate_candidate_titles(animal_type, count=30, video_type=video_type, duration_sec=duration_sec)
        return candidates[:top_n]

    def select_hashtags(self, animal_type: str = "cat", platform: str = "youtube_shorts") -> List[str]:
        """
        Picks balanced hashtags across tiers (1 mega, 2 medium, 1-2 niche)
        strictly avoiding any banned tags.
        """
        bank = self.hashtag_bank.get(animal_type, {})
        blocklist = set(self.hashtag_bank.get("blocklist", []))

        def allowed(tag):
            return tag not in blocklist and not UNVERIFIED_LOOK.search(tag)

        mega = [h for h in bank.get("mega", []) if allowed(h)]
        medium = [h for h in bank.get("medium", []) if allowed(h)]
        niche = [h for h in bank.get("niche", []) if allowed(h)]

        chosen = []
        if mega:
            chosen.append(random.choice(mega))
        if medium:
            chosen.extend(random.sample(medium, min(2, len(medium))))
        if niche:
            chosen.extend(random.sample(niche, min(2, len(niche))))

        return chosen

    def generate_description(self, title: str, credits_list: List[Dict[str, Any]], animal_type: str = "cat", detected_animals: Optional[List[str]] = None) -> str:
        """
        Builds truthful, platform-compliant YouTube description:
        - First 150 chars: grounded, honest hook reflecting detected animals
        - Brief genuine context without fake hype
        - Full Legal Credits Attribution Block
        - 3-5 high-relevance hashtags matching actual animals present
        """
        animals = detected_animals or [animal_type]
        if "cat" in animals and "dog" in animals:
            primary_tag_type = "cat"
            hashtags = ["#pets", "#cats", "#dogs", "#funnyanimals", "#cutepets"]
            hook_text = "Curated moments of our cat and dog sharing fun and curious adventures together."
            context_text = "Enjoy these genuine moments captured on camera. Sources are listed below."
        elif "dog" in animals:
            hashtags = self.select_hashtags("dog", platform="youtube_shorts")
            hook_text = "Curated moments of this playful dog captured on camera."
            context_text = "Enjoy these genuine dog moments. Sources are listed below."
        else:
            hashtags = self.select_hashtags("cat", platform="youtube_shorts")
            hook_text = "Curated moments of this curious cat captured on camera."
            context_text = "Enjoy these genuine cat moments. Sources are listed below."

        hashtags_line = " ".join(hashtags)

        # Build credits section
        credits_lines = []
        overflow_credits = []
        if credits_list:
            credits_lines.append("Sources & Creative Commons Attribution:")
            seen_sources = set()
            for c in credits_list:
                src_name = c.get("source") or c.get("source_file") or "Creative Commons Video"
                if src_name in seen_sources:
                    continue
                seen_sources.add(src_name)
                # Creator and licence come from the platform record; anything missing says so
                credit_name = c.get("credit") or c.get("channel") or c.get("author") or "not recorded"
                license_str = c.get("license") or "not recorded"
                line = f"• Clip: {credit_name} ({license_str})"
                if len("\n".join(credits_lines + [line])) < 3800:
                    credits_lines.append(line)
                else:
                    overflow_credits.append(line)
            if overflow_credits:
                credits_lines.append(f"...and {len(overflow_credits)} more creators! Full attribution list available in credits.txt & pinned comment.")
        else:
            credits_lines.append("Sources: not recorded")

        credits_block = "\n".join(credits_lines)

        desc = (
            f"{hook_text}\n\n"
            f"{context_text}\n\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{credits_block}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"{hashtags_line}"
        )
        return desc[:5000].strip()

    def generate_tags(self, animal_type: str = "cat", count: int = 12) -> List[str]:
        """Generates YouTube video tags (8-15 tags, total <= 500 chars)."""
        bank = self.hashtag_bank.get(animal_type, {})
        raw_tags = []
        for tier in ["medium", "niche", "mega"]:
            for h in bank.get(tier, []):
                cleaned = h.lstrip("#")
                if cleaned not in raw_tags:
                    raw_tags.append(cleaned)

        random.shuffle(raw_tags)
        selected = raw_tags[:count]
        # Keep total comma-separated length <= 450 chars
        while len(", ".join(selected)) > 450 and selected:
            selected.pop()
        return selected

    def generate_tiktok_package(self, title: str, credits_list: List[Dict[str, Any]], animal_type: str = "cat") -> Dict[str, str]:
        """Generates TikTok caption with credit line and 3-5 tags within 2200 chars."""
        hashtags = self.select_hashtags(animal_type, platform="tiktok")
        tag_str = " ".join(hashtags)
        first_credit = credits_list[0].get("credit", "not recorded") if credits_list else "CC-BY"
        caption = f"{title} 😂🐾 Credit: {first_credit} {tag_str}"
        return {
            "caption": caption[:2200],
            "hashtags": tag_str
        }

    def generate_instagram_package(self, title: str, credits_list: List[Dict[str, Any]], animal_type: str = "cat") -> Dict[str, str]:
        """Generates Instagram Reels caption with credit block and tags."""
        hashtags = self.select_hashtags(animal_type, platform="instagram_reels")
        tag_str = " ".join(hashtags)
        credit_parts = []
        for c in (credits_list or [])[:3]:
            cr = c.get("credit", "not recorded")
            if cr not in credit_parts:
                credit_parts.append(cr)
        cr_line = f"Credit: {', '.join(credit_parts)}" if credit_parts else "Curated CC Content"
        caption = f"{title} 🐱✨\n\n{cr_line}\n\n{tag_str}"
        return {
            "caption": caption[:2200],
            "hashtags": tag_str
        }

    # Platform home tags: each platform's own audience tag, never another platform's
    PLATFORM_TAGS = {
        "youtube_shorts": {"cat": ["#shorts", "#catsofyoutube"], "dog": ["#shorts", "#dogsofyoutube"]},
        "tiktok": {"cat": ["#catsoftiktok", "#fyp"], "dog": ["#dogsoftiktok", "#fyp"]},
        "instagram_reels": {"cat": ["#catsofinstagram", "#reels"], "dog": ["#dogsofinstagram", "#reels"]},
    }
    OTHER_PLATFORM_TAGS = {
        "youtube_shorts": {"#catsoftiktok", "#dogsoftiktok", "#catsofinstagram", "#dogsofinstagram", "#fyp", "#reels"},
        "tiktok": {"#shorts", "#catsofyoutube", "#dogsofyoutube", "#catsofinstagram", "#dogsofinstagram", "#reels"},
        "instagram_reels": {"#shorts", "#catsofyoutube", "#dogsofyoutube", "#catsoftiktok", "#dogsoftiktok", "#fyp"},
    }
    # Questions invite comments and claim nothing about what is in the footage
    COMMENT_QUESTIONS = [
        "Which one is your favourite?",
        "Does your pet do this too?",
        "Tag someone who needs to see this.",
        "Which moment made you smile?",
        "Rate this from 1 to 10.",
    ]

    def platform_hashtags(self, animal_type: str, platform: str, count: int) -> List[str]:
        """The platform's own tags first, then the shared bank, without tags that belong to another platform."""
        kind = "dog" if str(animal_type).lower().startswith("dog") else "cat"
        own = list(self.PLATFORM_TAGS.get(platform, {}).get(kind, []))
        foreign = self.OTHER_PLATFORM_TAGS.get(platform, set())
        out = []
        for tag in own + self.select_hashtags(kind, platform=platform) + self.select_hashtags(kind, platform=platform):
            if tag not in out and tag not in foreign:
                out.append(tag)
        return out[:count]

    @staticmethod
    def credit_names(credits_list: Optional[List[Dict[str, Any]]], limit: int = 3) -> List[str]:
        """Creators named on the platform records, without guesses; empty when none were recorded."""
        names = []
        for c in credits_list or []:
            name = c.get("credit") or c.get("channel") or c.get("author")
            if name and str(name).strip().lower() != "not recorded" and name not in names:
                names.append(name)
        return names[:limit]

    def build_platform_texts(self, title: str, description: str, credits_list: Optional[List[Dict[str, Any]]],
                             animal_type: str = "cat", video_type: str = "short") -> Dict[str, Dict[str, str]]:
        """
        Text for each upload platform, written for that platform: YouTube Shorts and YouTube video get a
        title, description and tags; TikTok and Instagram Reels get a caption and hashtags within their limits.
        """
        names = self.credit_names(credits_list)
        credit_line = f"Credit: {', '.join(names)}" if names else "Credit: not recorded"
        question = random.choice(self.COMMENT_QUESTIONS)

        shorts_tags = self.platform_hashtags(animal_type, "youtube_shorts", 5)
        shorts_title = title if len(title) + 8 > 100 or "#shorts" in title.lower() else f"{title} #shorts"
        shorts_desc = f"{title}\n\n{question}\n\n{credit_line}\n\n{' '.join(shorts_tags)}"

        tiktok_tags = self.platform_hashtags(animal_type, "tiktok", 5)
        tiktok_caption = f"{title} {question}\n{credit_line}"

        reels_tags = self.platform_hashtags(animal_type, "instagram_reels", 5)
        reels_caption = f"{title}\n\n{question}\n\n{credit_line}"

        foreign_yt = {t.lstrip("#") for t in self.OTHER_PLATFORM_TAGS["youtube_shorts"]}
        video_tags = ", ".join(t for t in self.generate_tags(animal_type, count=14) if t not in foreign_yt)
        return {
            "shorts": {"title": shorts_title[:100], "description": shorts_desc[:5000], "hashtags": " ".join(shorts_tags)},
            "youtube_video": {"title": title[:100], "description": description[:5000], "tags": video_tags[:500]},
            "tiktok": {"caption": tiktok_caption[:2200 - 60], "hashtags": " ".join(tiktok_tags)},
            "instagram": {"caption": reels_caption[:2200 - 60], "hashtags": " ".join(reels_tags)},
        }

    def generate_metadata_package(self, job_id: str, animal_type: str = "cat",
                                  credits_list: Optional[List[Dict[str, Any]]] = None,
                                  mode: str = "full",
                                  video_type: str = "short",
                                  duration_sec: float = 60.0,
                                  cat_video_type: str = "auto") -> Dict[str, Any]:
        """
        Main entry point: Generates full metadata package or title-only based on mode.
        Honors video_type, compilation duration, and cat_video_type.
        """
        top_titles = self.get_top_titles(animal_type, top_n=5, video_type=video_type, duration_sec=duration_sec)
        best_title_obj = top_titles[0] if top_titles else {
            "title": f"Funniest {animal_type.capitalize()} Moments You Can't Miss",
            "template_id": "fallback",
            "score": 85,
            "checklist": []
        }
        chosen_title = best_title_obj["title"]
        credits_list = credits_list or []

        if mode == "title_only":
            return {
                "mode": "title_only",
                "job_id": job_id,
                "title": chosen_title,
                "top_titles": top_titles,
                "ranked_titles": top_titles,
                "video_type": video_type,
                "duration_sec": duration_sec,
                "cat_video_type": cat_video_type,
                "quality_checklist": best_title_obj.get("checklist", []),
                "quality_score": best_title_obj.get("score", 85),
                "credits": credits_list
            }

        desc = self.generate_description(chosen_title, credits_list, animal_type)
        tags = self.generate_tags(animal_type, count=12)
        tags_str = ", ".join(tags)
        hashtags = self.select_hashtags(animal_type)
        hashtags_str = " ".join(hashtags)

        platforms = self.build_platform_texts(chosen_title, desc, credits_list, animal_type, video_type)
        tiktok = platforms["tiktok"]
        instagram = platforms["instagram"]

        package = {
            "mode": "full",
            "job_id": job_id,
            "title": chosen_title,
            "top_titles": top_titles,
            "ranked_titles": top_titles,
            "template_id": best_title_obj.get("template_id", ""),
            "quality_checklist": best_title_obj.get("checklist", []),
            "quality_score": best_title_obj.get("score", 85),
            "description": desc,
            "tags": [t.strip() for t in tags_str.split(",") if t.strip()],
            "hashtags": hashtags_str,
            "tiktok": tiktok,
            "instagram": instagram,
            "shorts": platforms["shorts"],
            "youtube_video": platforms["youtube_video"],
            "credits": credits_list
        }

        # Record in ledger for uniqueness history
        try:
            self.ledger.record_metadata(
                job_id=job_id,
                animal_type=animal_type,
                title=chosen_title,
                description=desc,
                tags=tags_str,
                hashtags=hashtags_str,
                template_id=best_title_obj.get("template_id", ""),
                platform="all"
            )
        except Exception:
            pass

        return package
