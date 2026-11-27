"""Analyzer: spelling-independent lookup, same-spelled words kept apart, ``age``.

Three faults found on [Tib.] 3.19-3.20 (reported from latincy-vocab, 2026-11-25):

- Lookup keys were matched as typed, with one all-``u`` and one all-``v`` retry,
  so a u-spelled form never reached a stem holding both letters (``uenus`` →
  ``Venus``, ``uulnus`` → ``vuln``) or a ``j`` (``iam`` → ``jam``,
  ``iuuenis`` → ``juven``). LatinCy pipelines rewrite ``v`` as ``u``, so this
  was every such word in pipeline text.
- Duplicate parses were dropped by lemma, class and features, which also dropped
  the second of two same-spelled words (``caelum`` "chisel" hid ``caelum``
  "sky"; ``lectus`` "chosen men" hid ``lectus`` "bed").
- ``Parse.age`` was filled from the entry's ``freq``.
"""

from __future__ import annotations

import pytest
import spacy
from spacy.tokens import Doc

import latincy_lexicon.spacy  # noqa: F401 — registers whitakers_words
from latincy_lexicon.build import build_analyzer


@pytest.fixture(scope="module")
def analyzer():
    return build_analyzer()


@pytest.fixture(scope="module")
def nlp():
    nlp = spacy.blank("la")
    nlp.add_pipe("whitakers_words")
    return nlp


def _meanings(analyzer, form: str, lemma: str, pos: str) -> list[str]:
    """Distinct meanings among the parses of ``form`` with this lemma and class."""
    out: list[str] = []
    for p in analyzer.analyze(form):
        if (p.lemma, p.pos) == (lemma, pos) and p.meaning not in out:
            out.append(p.meaning)
    return out


def _token(nlp, word: str, lemma: str, pos: str, morph: str = ""):
    doc = Doc(nlp.vocab, words=[word], lemmas=[lemma], pos=[pos], morphs=[morph])
    return nlp(doc)[0]


# --- spelling ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("spellings", "lemma", "pos"),
    [
        (("uenus", "venus", "Venus", "Uenus", "VENVS"), "uenus", "N"),
        (("uulnus", "vulnus"), "uulnus", "N"),
        (("iuuenis", "iuvenis", "juvenis"), "iuuenis", "N"),
        (("iam", "jam", "Iam"), "iam", "ADV"),
        (("coniecerint", "conjecerint"), "conicio", "V"),
        (("uoluit", "voluit"), "uolo", "V"),
    ],
)
def test_every_spelling_reaches_the_entry(analyzer, spellings, lemma, pos):
    for form in spellings:
        found = {(p.lemma, p.pos) for p in analyzer.analyze(form)}
        assert (lemma, pos) in found, f"{form}: {sorted(found)}"


def test_spellings_give_the_same_parses(analyzer):
    def parses(form):
        return sorted(
            (p.lemma, p.pos, p.case, p.number, p.gender, p.word_id)
            for p in analyzer.analyze(form)
        )

    assert parses("uenus") == parses("venus") == parses("Venus")
    assert parses("iuuenis") == parses("juvenis")


def test_stem_and_ending_are_reported_as_typed(analyzer):
    by_form = {
        form: {p.stem_used + "+" + p.ending for p in analyzer.analyze(form)}
        for form in ("uulneris", "vulneris")
    }
    assert "uulner+is" in by_form["uulneris"]
    assert "vulner+is" in by_form["vulneris"]


@pytest.mark.parametrize("form", ["uult", "uis", "mauult"])
def test_uniques_are_reached_in_u_spelling(analyzer, form):
    assert any(p.lemma == form and p.pos == "V" for p in analyzer.analyze(form))


def test_ending_with_j_is_reached_in_i_spelling(analyzer):
    # INFLECTS has the ending `jus` (cu-jus, e-jus, hu-jus).
    assert any(p.pos == "PRON" and p.case == "GEN" for p in analyzer.analyze("eius"))
    assert any(p.pos == "PRON" and p.case == "GEN" for p in analyzer.analyze("ejus"))


def test_enclitic_ue_is_stripped_in_u_spelling(analyzer):
    assert {p.lemma for p in analyzer.analyze("terraue")} >= {"terra"}
    assert {p.lemma for p in analyzer.analyze("terrave")} >= {"terra"}


# --- same-spelled words ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("form", "lemma", "pos", "senses"),
    [
        ("caelo", "caelum", "N", ("chisel", "heaven, sky")),
        ("lectum", "lectus", "N", ("chosen/picked/selected men", "bed, couch")),
        ("gladium", "gladius", "N", ("swordfish", "sword;")),
        ("leonem", "leo", "N", ("Leo (name of several Popes)", "lion;")),
        ("occidit", "occido", "V", ("fall, fall down", "kill, murder")),
        ("carmen", "carmen", "N", ("card for wool", "song")),
    ],
)
def test_same_spelled_words_each_keep_their_parses(analyzer, form, lemma, pos, senses):
    meanings = _meanings(analyzer, form, lemma, pos)
    for sense in senses:
        assert any(m.startswith(sense) for m in meanings), (sense, meanings)


def test_continuation_line_is_not_a_separate_word(analyzer):
    # `Venus` has a main line (the goddess) and a `|` continuation line (sexual
    # activity): one word, so one set of parses, carrying the main meaning.
    meanings = _meanings(analyzer, "Venus", "uenus", "N")
    assert any(m.startswith("Venus, Roman goddess") for m in meanings)
    assert not any(m.startswith("|") for m in meanings)
    for p in analyzer.analyze("caelo"):
        assert not p.meaning.startswith("|")


def test_no_exact_duplicate_parses(analyzer):
    for form in ("caelo", "lectum", "uenus", "amicitiam", "regis"):
        keys = [
            (p.lemma, p.word_id, p.pos, p.case, p.number, p.gender,
             p.tense, p.voice, p.mood, p.person)
            for p in analyzer.analyze(form)
        ]
        assert len(keys) == len(set(keys)), form


# --- age ---------------------------------------------------------------------------------


def test_parse_age_is_the_entry_age_not_its_frequency(analyzer):
    # `caelus` "heaven": age B, freq A. `caelum` "chisel": age X, freq C.
    ages = {(p.lemma, p.freq, p.age) for p in analyzer.analyze("caelo") if p.pos == "N"}
    assert ("caelus", "A", "B") in ages
    assert ("caelum", "C", "X") in ages


# --- glosses through the component -------------------------------------------------------


@pytest.mark.parametrize(
    ("word", "lemma", "pos", "morph", "gloss_start"),
    [
        ("iam", "iam", "ADV", "", "now, already"),
        ("caelo", "caelum", "NOUN", "Case=Abl|Gender=Neut|Number=Sing", "heaven, sky"),
        ("uenus", "uenus", "NOUN", "Case=Nom|Gender=Fem|Number=Sing", "Venus"),
        ("gladio", "gladius", "NOUN", "Case=Abl|Gender=Masc|Number=Sing", "sword"),
        ("leonem", "leo", "NOUN", "Case=Acc|Gender=Masc|Number=Sing", "lion"),
        ("spem", "spes", "NOUN", "Case=Acc|Gender=Fem|Number=Sing", "hope"),
        ("diu", "diu", "ADV", "", "(for) a long"),
        ("uoluit", "uolo", "VERB", "Mood=Ind|Number=Sing|Person=3|Tense=Past", "wish, want"),
    ],
)
def test_gloss_is_the_frequent_word(nlp, word, lemma, pos, morph, gloss_start):
    gloss = _token(nlp, word, lemma, pos, morph)._.gloss
    assert gloss is not None and gloss.startswith(gloss_start), gloss


def test_parse_dicts_carry_entry_age(nlp):
    token = _token(nlp, "caelo", "caelum", "NOUN", "Case=Abl|Gender=Neut|Number=Sing")
    assert {p["age"] for p in token._.ww if p["lemma"] == "caelus"} == {"B"}


# --- plural-only senses ------------------------------------------------------------------

SING_M = "Case={}|Gender=Masc|Number=Sing"
PLUR_M = "Case={}|Gender=Masc|Number=Plur"


@pytest.mark.parametrize(
    ("word", "lemma", "pos", "morph", "gloss_start"),
    [
        # WW: `liber` "children (pl.)" freq A, `liber` "book" freq D.
        ("liber", "liber", "NOUN", SING_M.format("Nom"), "book"),
        ("liberi", "liber", "NOUN", PLUR_M.format("Nom"), "children (pl.)"),
        # `lectus` "chosen men (pl.)" and `lectus` "bed", both freq B.
        ("lectum", "lectus", "NOUN", SING_M.format("Acc"), "bed, couch"),
        # `procer` "nobles (pl.)" freq B, "great man" freq D.
        ("procer", "procer", "NOUN", SING_M.format("Nom"), "great man"),
        ("proceres", "procer", "NOUN", PLUR_M.format("Nom"), "nobles (pl.)"),
        ("suum", "suus", "DET", SING_M.format("Acc"), "his/one's (own)"),
    ],
)
def test_singular_token_does_not_take_a_plural_only_sense(
    nlp, word, lemma, pos, morph, gloss_start
):
    gloss = _token(nlp, word, lemma, pos, morph)._.gloss
    assert gloss is not None and gloss.startswith(gloss_start), gloss


def test_plural_only_sense_stays_when_number_is_unknown_or_it_is_the_only_one(nlp):
    # No Number on the token: nothing to hold against the "(pl.)" sense.
    assert _token(nlp, "liber", "liber", "NOUN")._.gloss == "children (pl.)"
    # `arma` has no singular sense to prefer.
    arma = _token(nlp, "armum", "arma", "NOUN", "Case=Acc|Gender=Neut|Number=Sing")
    assert arma._.gloss is not None


def test_looser_number_markers_are_not_plural_only():
    from latincy_lexicon.spacy import _is_plural_only

    assert _is_plural_only("children (pl.);")
    assert _is_plural_only("nobles (pl.), chiefs, princes; leading men;")
    assert not _is_plural_only("mystery, secret service/rite/worship (usu. pl.); secret;")
    assert not _is_plural_only("book, volume; inner bark of a tree; (pl.) records;")
    assert not _is_plural_only("")
