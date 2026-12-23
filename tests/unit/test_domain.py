import json
import random
from fractions import Fraction

import pytest

from autocut.domain.edit_plan import (Caption, EditPlan, Export, Segment, Timeline, Word, merge_with_next, remove_segment,
                                      retime_caption, set_caption_text, split_segment, trim_segment)


def plan(*segs, fps=(30, 1), **kw):
    return EditPlan("abc12345", segments=[Segment(*s) if isinstance(s, tuple) else s for s in segs],
                    export=Export(1280, 720, *fps), **kw)


def test_roundtrip_and_version():
    p = plan((0, 1000), captions=[Caption("Olá, ação!", 0, 500, [Word("Olá,", 0, 200), Word("ação!", 210, 500)])])
    assert EditPlan.loads(p.dumps()).to_dict() == p.to_dict()
    with pytest.raises(ValueError):
        EditPlan.from_dict({**p.to_dict(), "version": 99})
    bad = json.loads(p.dumps())
    bad["segments"][0]["src_out"] = -5
    with pytest.raises(ValueError):
        EditPlan.from_dict(bad)


@pytest.mark.parametrize("fps", [(24000, 1001), (25, 1), (30000, 1001), (60, 1)])
def test_rounding_never_accumulates(fps):
    rnd = random.Random(4)
    segs, pos = [], 0
    for _ in range(3000):
        d = rnd.randint(101, 1999)
        segs.append((pos, pos + d))
        pos += d + 37
    tl = Timeline(plan(*segs, fps=fps))
    total = sum(b - a for a, b in segs)
    assert tl.duration == total
    counts = [tl.seg_frames(i) for i in range(len(segs))]
    assert all(a[1] == b[0] for a, b in zip(counts, counts[1:]))
    assert abs(tl.frames - total * Fraction(*fps) / 1000) <= Fraction(1, 2)
    assert abs(tl.sample(total) - tl.frames * 48000 / Fraction(*fps)) <= 1


def test_caption_remap_after_many_cuts():
    p = plan((1000, 2000), (5000, 7000), (9000, 9500))
    p.captions = [Caption("um", 1100, 1500), Caption("fora", 3000, 4000), Caption("dois", 5500, 6500),
                  Caption("três", 9100, 9400)]
    got = [(c.text, c.start, c.end) for c in Timeline(p).captions()]
    assert got == [("um", 100, 500), ("dois", 1500, 2500), ("três", 3100, 3400)]


def test_caption_drops_only_removed_words():
    p = plan((0, 1000), (2000, 3000))
    p.captions = [Caption("a b c", 500, 2500, [Word("a", 500, 900), Word("b", 1200, 1800), Word("c", 2100, 2500)])]
    c = Timeline(p).captions()[0]
    assert c.text == "a c" and (c.start, c.end) == (500, 1500)


def test_transition_overlap_and_mapping():
    p = plan((0, 2000), Segment(5000, 7000, transition="crossfade", transition_ms=400))
    p.captions = [Caption("x", 5500, 6000)]
    tl = Timeline(p)
    assert tl.duration == 3600 and tl.start == [0, 1600]
    assert tl.captions()[0].start == 2100
    assert tl.to_source(1700) == 5100 and tl.to_timeline(5100) == 1700


def test_manual_edits_change_plan():
    p = plan((0, 4000), (6000, 8000))
    assert split_segment(p, 1000) and [s.src_out for s in p.segments] == [1000, 4000, 8000]
    assert not split_segment(p, 1010)
    assert remove_segment(p, p.segments[0].id) and Timeline(p).duration == 5000
    assert merge_with_next(p, p.segments[0].id) and (p.segments[0].src_in, p.segments[0].src_out) == (1000, 8000)
    assert not remove_segment(p, p.segments[0].id)
    assert trim_segment(p, p.segments[0].id, 500, 99999, 9000) and p.segments[0].src_out == 9000


def test_trim_cannot_overlap_neighbours():
    p = plan((0, 1000), (2000, 3000), (4000, 5000))
    trim_segment(p, p.segments[1].id, 0, 9999, 6000)
    assert (p.segments[1].src_in, p.segments[1].src_out) == (1000, 4000)


def test_caption_edits():
    p = plan((0, 1000), (3000, 6000))
    p.captions = [Caption("oi mundo", 3100, 3900, [Word("oi", 3100, 3400), Word("mundo", 3500, 3900)])]
    c = p.captions[0]
    assert retime_caption(p, c.id, 2000, 2800)
    assert (c.start, c.end) == (4000, 4800) and c.words[1].start == 4400
    assert set_caption_text(p, c.id, "olá planeta") and c.words[1].text == "planeta"
    assert set_caption_text(p, c.id, "olá querido planeta") and c.words == []
