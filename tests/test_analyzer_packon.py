"""PACKON pronouns parse as themselves, and ADDONS tackons are read correctly.

Before: `quidam` parsed only as `qui` + tackon `-dam` (gloss "who"), likewise
`quisque`, `quisquam`, `quicumque`; and the ADDONS parser read each tackon's
meaning line (which starts with ``TACKON``) as a new tackon, giving tackons
``w/hic``, ``with``, ``of``, ``!`` and dropping the real tackon's meaning.
"""

from __future__ import annotations

import pytest
import spacy
from spacy.tokens import Doc

import latincy_lexicon.spacy  # noqa: F401 — registers whitakers_words
from latincy_lexicon.build import build_analyzer, build_lexicon, data_dir
from latincy_lexicon.parsers.addons import parse_addons


@pytest.fixture(scope="module")
def analyzer():
    return build_analyzer()


@pytest.fixture(scope="module")
def nlp():
    nlp = spacy.blank("la")
    nlp.add_pipe("whitakers_words")
    return nlp


def _lemmas(analyzer, form):
    return {(p.lemma, p.pos) for p in analyzer.analyze(form)}


# --- ADDONS parser -----------------------------------------------------------------------


def test_tackons_are_only_real_fixes():
    tackons = [a for a in parse_addons(data_dir() / "ADDONS.LAT")
               if str(a.addon_type).endswith("TACKON")]
    fixes = {a.fix for a in tackons}
    assert {"que", "ne", "ve", "dam", "quam", "cumque", "dem"} <= fixes
    assert not fixes & {"w/hic", "with", "of", "!", "w/gen", "w/personal", "(what)-ever"}
    assert all(a.fix.isalpha() for a in tackons)


def test_tackon_keeps_its_meaning():
    by_fix = {a.fix: a.meaning for a in parse_addons(data_dir() / "ADDONS.LAT")
              if str(a.addon_type).endswith("TACKON")}
    assert by_fix["cine"].startswith("w/hic this?")
    assert by_fix["met"].startswith("w/personal self, own")


# --- PACKON parses -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("form", "lemma"),
    [
        ("quidam", "quidam"), ("quaedam", "quidam"), ("quoddam", "quidam"),
        ("cuiusdam", "quidam"), ("quibusdam", "quidam"), ("quendam", "quidam"),
        ("quandam", "quidam"), ("quorundam", "quidam"), ("quarundam", "quidam"),
        ("quisque", "quisque"), ("quaeque", "quisque"), ("quidque", "quisque"),
        ("quisquam", "quisquam"), ("cuiusquam", "quisquam"), ("quemquam", "quisquam"),
        ("quicumque", "quicumque"), ("quaecumque", "quicumque"),
        ("quilibet", "quilibet"), ("quiuis", "quiuis"), ("quoduis", "quiuis"),
        ("quispiam", "quispiam"),
    ],
)
def test_packon_form_parses_as_its_pronoun(analyzer, form, lemma):
    assert (lemma, "PRON") in _lemmas(analyzer, form)


def test_packon_parse_keeps_case_number_gender(analyzer):
    feats = {(p.case, p.number, p.gender) for p in analyzer.analyze("cuiusdam")
             if p.lemma == "quidam"}
    assert any(c == "GEN" and n == "S" for c, n, _ in feats)


def test_dam_replaces_the_plain_relative(analyzer):
    # `quidam` is never `qui` + `-dam`: no qu- relative parse is left.
    assert not {(lemma, pos) for lemma, pos in _lemmas(analyzer, "quaedam")} & {
        ("qui", "PRON"), ("qu", "PRON"), ("quis", "PRON")}


def test_que_keeps_the_enclitic_reading(analyzer):
    # `quaeque` can be `quae` + `-que` "and which" as well as `quisque`.
    lemmas = _lemmas(analyzer, "quaeque")
    assert ("quisque", "PRON") in lemmas
    assert {("qui", "PRON"), ("qu", "PRON")} & lemmas


def test_words_that_only_look_like_packons_keep_their_own_parse(analyzer):
    assert ("quoque", "ADV") in _lemmas(analyzer, "quoque")
    assert ("quamquam", "CONJ") in _lemmas(analyzer, "quamquam")
    assert ("regnum", "N") in _lemmas(analyzer, "regnumque")


def test_quivis_lexicon_key_is_normalized():
    lexicon = build_lexicon()
    assert "quiuis" in lexicon and "quivis" not in lexicon


# --- glosses -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("word", "lemma", "pos", "morph", "gloss"),
    [
        ("quidam", "quidam", "DET", "Case=Nom|Gender=Masc|Number=Sing", "certain"),
        ("cuiusdam", "quidam", "DET", "Case=Gen|Gender=Masc|Number=Sing", "certain"),
        ("quemquam", "quisquam", "PRON", "Case=Acc|Gender=Masc|Number=Sing", "any"),
        ("quaeque", "quisque", "DET", "Case=Nom|Gender=Fem|Number=Sing", "whoever it be"),
        ("quaecumque", "quicumque", "PRON", "Case=Nom|Gender=Neut|Number=Plur", "whoever"),
        ("quae", "qui", "PRON", "Case=Nom|Gender=Fem|Number=Sing", "who"),
    ],
)
def test_packon_gloss(nlp, word, lemma, pos, morph, gloss):
    doc = Doc(nlp.vocab, words=[word], lemmas=[lemma], pos=[pos], morphs=[morph])
    assert nlp(doc)[0]._.gloss == gloss
