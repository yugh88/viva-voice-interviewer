from viva_core.speech_filter import SpeechFilter


def run(chunks: list[str]) -> tuple[list[str], SpeechFilter]:
    f = SpeechFilter()
    out: list[str] = []
    for c in chunks:
        out += f.feed(c)
        if f.degenerate:
            break
    out += f.flush()
    return out, f


def test_normal_reply_comes_out_sentence_by_sentence() -> None:
    out, f = run(["Okay, thanks. ", "What was your ", "part specifically?"])
    assert out == ["Okay, thanks. ", "What was your part specifically? "]
    assert not f.degenerate


def test_invisible_characters_and_odd_spaces_are_removed() -> None:
    out, _ = run(["Can you describe\u202f—\u202fin\u202fdetail\u202f—\u202fa recent\u200b issue?"])
    assert out == ["Can you describe — in detail — a recent issue? "]


def test_production_junk_is_detected_and_the_half_sentence_dropped() -> None:
    junk = "\xa0\u200b\xa0\u200b\xa0\xa0\xa0\u200b\xa0\xa0\u200b" * 4
    out, f = run(["Okay, thanks. What", junk, "more"])
    assert f.degenerate
    assert out == ["Okay, thanks. "]
    assert f.spoken == "Okay, thanks."


def test_ellipsis_spam_is_detected() -> None:
    out, f = run(["Okay, thanks. Walk", "\xa0\xa0\xa0\xa0\xa0…\xa0\xa0...\xa0\xa0…\xa0…\xa0...\xa0\xa0...\xa0…\xa0…\xa0…\xa0…"])
    assert f.degenerate and out == ["Okay, thanks. "]


def test_punctuation_only_pieces_never_reach_tts() -> None:
    out, _ = run(["Got it. ", "... ", "Next question?"])
    assert all(any(ch.isalpha() for ch in s) for s in out)


def test_tidy_cleans_stored_junk_for_display() -> None:
    from viva_core.speech_filter import tidy

    stored = "Okay, thanks. What\xa0\u200b\xa0\u200b\xa0\xa0...\xa0\xa0…\xa0…\n\n---\xa0\xa0...\xa0……"
    assert tidy(stored) == "Okay, thanks. What"
    assert tidy("Got it. Next question?") == "Got it. Next question?"
