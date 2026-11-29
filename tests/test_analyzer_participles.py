"""Analyzer: participles and gerundives built from the present stem.

INFLECTS builds the present participle and the gerundive (and so the gerund
forms ``-ndi``, ``-ndo``, ``-ndum``) from stem 1, class 5 from stem 2; the
perfect passive and future active participles from stem 4. Verb stems were
indexed under VPAR for stem keys 3 and 4 only, so ``legens``, ``amandus`` and
``monendo`` had no parse.
"""

from __future__ import annotations

import pytest

from latincy_lexicon.build import build_analyzer


@pytest.fixture(scope="module")
def analyzer():
    return build_analyzer()


def _vpar(analyzer, form: str, lemma: str) -> list:
    return [p for p in analyzer.analyze(form) if p.pos == "VPAR" and p.lemma == lemma]


@pytest.mark.parametrize("form,lemma", [
    ("amans", "amo"), ("amantem", "amo"),        # 1st
    ("monens", "moneo"),                         # 2nd
    ("legens", "lego"), ("legentis", "lego"),    # 3rd
    ("capiens", "capio"),                        # 3rd -io
    ("audiens", "audio"),                        # 4th
])
def test_present_participle_parses(analyzer, form, lemma):
    parses = _vpar(analyzer, form, lemma)
    assert parses
    assert all(p.tense == "PRES" and p.voice == "ACTIVE" for p in parses)


@pytest.mark.parametrize("form,lemma", [
    ("amandus", "amo"), ("monendum", "moneo"), ("legendo", "lego"),
    ("audiendum", "audio"), ("capiendi", "capio"), ("monendo", "moneo"),
])
def test_gerundive_parses(analyzer, form, lemma):
    parses = _vpar(analyzer, form, lemma)
    assert parses
    assert all(p.tense == "FUT" and p.voice == "PASSIVE" for p in parses)


@pytest.mark.parametrize("form,lemma", [
    ("amatus", "amo"), ("amaturus", "amo"), ("lectum", "lego"),
])
def test_stem4_participles_unchanged(analyzer, form, lemma):
    assert _vpar(analyzer, form, lemma)


def test_lexicalized_participle_keeps_its_entry(analyzer):
    """``amans`` "lover" (N) and ``amans`` "loving" (ADJ) stay alongside the
    new participle parse of ``amo``."""
    parses = analyzer.analyze("amans")
    assert {("amans", "N"), ("amans", "ADJ"), ("amo", "VPAR")} <= {
        (p.lemma, p.pos) for p in parses
    }


@pytest.mark.parametrize("form,expected_lemma", [
    ("ardente", "ardens"),         # ADJ "burning"
    ("continentem", "continens"),  # N "mainland" / ADJ "adjacent"
    ("iurando", "iurandum"),       # N "oath"
])
def test_lexicalized_entry_outranks_present_stem_participle(analyzer, form, expected_lemma):
    """A form with its own N/ADJ entry keeps that entry's gloss first."""
    from latincy_lexicon.spacy import _lexicalized_participle_first

    parses = sorted((p.to_dict() for p in analyzer.analyze(form)),
                    key=lambda d: d["pos"] != "VPAR")  # VPAR first, as a ranker might
    ranked = _lexicalized_participle_first(parses)
    assert ranked[0]["lemma"] == expected_lemma
    assert ranked[-1]["pos"] == "VPAR"


def test_participle_without_own_entry_keeps_its_place(analyzer):
    """``suspicans`` has no N/ADJ entry, so its participle parse stays first."""
    from latincy_lexicon.spacy import _lexicalized_participle_first

    parses = [p.to_dict() for p in analyzer.analyze("suspicans")]
    assert _lexicalized_participle_first(parses)[0]["lemma"] == "suspicor"
