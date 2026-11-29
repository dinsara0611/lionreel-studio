"""Each upload platform gets its own text, with its own tags and only recorded credits."""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from metadata_generator import MetadataGenerator

CREDITS = [{"credit": "Jess & Jericho", "license": "Creative Commons Attribution license (reuse allowed)"},
           {"credit": "not recorded", "license": None}]


def texts(animal="cat"):
    g = MetadataGenerator.__new__(MetadataGenerator)
    MetadataGenerator.__init__(g)
    return g.build_platform_texts("Who Allowed This Little Explorer To Be This Relatable?", "Long YouTube description",
                                  CREDITS, animal_type=animal)


def tags_of(s):
    return re.findall(r"#\w+", s)


def test_every_platform_has_its_own_text():
    t = texts()
    assert set(t) == {"shorts", "youtube_video", "tiktok", "instagram"}
    assert t["shorts"]["title"].endswith("#shorts") and len(t["shorts"]["title"]) <= 100
    assert t["youtube_video"]["title"] == "Who Allowed This Little Explorer To Be This Relatable?"
    assert t["youtube_video"]["description"] == "Long YouTube description"
    assert t["tiktok"]["caption"] != t["instagram"]["caption"]


def test_each_platform_uses_its_own_tags_only():
    t = texts()
    assert "#catsoftiktok" in tags_of(t["tiktok"]["hashtags"])
    assert "#catsofinstagram" in tags_of(t["instagram"]["hashtags"])
    assert "#shorts" in tags_of(t["shorts"]["hashtags"])
    assert not {"#shorts", "#catsofyoutube", "#catsofinstagram"} & set(tags_of(t["tiktok"]["hashtags"]))
    assert not {"#shorts", "#catsoftiktok", "#fyp"} & set(tags_of(t["instagram"]["hashtags"]))
    for k in ("tiktok", "instagram"):
        assert 3 <= len(tags_of(t[k]["hashtags"])) <= 5


def test_dog_videos_get_dog_tags():
    t = texts("dog")
    assert "#dogsoftiktok" in tags_of(t["tiktok"]["hashtags"])
    assert not any("cat" in x for x in tags_of(t["tiktok"]["hashtags"]))


def test_credits_name_only_recorded_creators():
    t = texts()
    for k in ("tiktok", "instagram"):
        assert "Credit: Jess & Jericho" in t[k]["caption"]
        assert "not recorded" not in t[k]["caption"].split("Credit:")[1].split("\n")[0].replace("Jess & Jericho", "")


def test_no_invented_attribution_in_the_description():
    g = MetadataGenerator.__new__(MetadataGenerator)
    MetadataGenerator.__init__(g)
    d = g.generate_description("T", [{"source": "a"}], "cat")
    assert "Verified CC Contributor" not in d and "Creative Commons Attribution 4.0" not in d
    assert "not recorded" in d


def test_youtube_tags_have_no_other_platform_tags():
    t = texts()
    tags = [x.strip() for x in t["youtube_video"]["tags"].split(",")]
    assert tags and not {"catsoftiktok", "catsofinstagram", "fyp", "reels"} & set(tags)
