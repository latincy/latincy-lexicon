"""``whitakers_words`` must not gloss a proper name as an unrelated word.

An inflected name often segments as another word (``Medeam`` → medeor "heal",
``Liguriam`` → ligurio "lick", ``Latonam`` → latus "wide"). For a PROPN token, a
parse whose headword is not the lemma is set aside when Lewis & Short has the
lemma, or when the parse is a verb. Foreign noun/adjective parses otherwise stay,
because they rescue mis-tagged common words (``Naues`` → navis).
"""

from __future__ import annotations

import json

import pytest
import spacy
from spacy.tokens import Doc

import latincy_lexicon.spacy  # noqa: F401 — ensure factory is registered

# lemma → L&S gloss ("" = entry present in the index, no gloss in the store)
LS = {
    "medea": "a celebrated sorceress",
    "latona": "mother of Apollo and Diana",
    "aulis": "a seaport town in Boeotia",
    "elis": "the most westerly district of the Peloponnesus",
    "glaux": "a plant",
    "ilias": "",
    "eius": "gen.",   # L&S cross-reference stub for a form of `is`
}

# (surface, lemma, gloss before the fix)
NAMES = [
    ("Medeam", "Medea", "heal, cure"),
    ("Latonam", "Latona", "wide, broad"),
    ("Aulidem", "Aulis", "kind of bivalve"),
    ("Elide", "Elis", "strike or dash out"),
    ("Liguriam", "Liguria", "lick, lick up"),
    ("Glauce", "Glaux", "bluish gray"),
    ("Iliadem", "Ilias", "Ilium, Troy"),
]
DEM_MISPARSES = {"Aulidem", "Iliadem"}

# (surface = lemma, headword of the rescuing entry, gloss)
RESCUES = [
    ("Naues", "navis", "ship"),
    ("Uestes", "vestis", "garment, clothing, blanket"),
    ("Styges", "Styx", "Styx river"),
    ("Senatu", "senatus", "senate"),
    ("Monstrus", "monstrum", "monster"),
    ("Aegyptii", "Aegyptius", "Egyptian, inhabitant of Egypt"),
]


def _token(nlp, word: str, lemma: str, pos: str = "PROPN"):
    return nlp(Doc(nlp.vocab, words=[word], lemmas=[lemma], pos=[pos]))[0]


@pytest.fixture(scope="module")
def nlp_plain():
    nlp = spacy.blank("la")
    nlp.add_pipe("whitakers_words")
    return nlp


@pytest.fixture(scope="module")
def nlp_ls(tmp_path_factory):
    d = tmp_path_factory.mktemp("ls")
    index = {lemma: [f"n{i}"] for i, lemma in enumerate(LS)}
    senses = {
        f"n{i}": {"senses": [{"display_gloss": gloss}]}
        for i, gloss in enumerate(LS.values()) if gloss
    }
    (d / "index.json").write_text(json.dumps(index), encoding="utf-8")
    (d / "senses.json").write_text(json.dumps(senses), encoding="utf-8")
    nlp = spacy.blank("la")
    nlp.add_pipe(
        "whitakers_words",
        config={"ls_index_path": str(d / "index.json"),
                "ls_senses_path": str(d / "senses.json")},
    )
    return nlp


@pytest.mark.parametrize("word,lemma,wrong", NAMES)
def test_name_takes_lewis_short_gloss_not_the_parse(nlp_ls, word, lemma, wrong):
    tok = _token(nlp_ls, word, lemma)
    # L&S gloss when it has one; no gloss (Liguria: not in L&S, verb parse
    # rejected; Ilias: in L&S without a gloss) rather than another word's.
    assert tok._.gloss == (LS.get(lemma.lower()) or None)
    assert tok._.gloss != wrong
    # The citation form downstream reads from lexicon[0]: not the other word's.
    assert not tok._.lexicon
    # The analysis itself is kept. `Aulidem` and `Iliadem` had only `-dem`
    # misparses (`Auli`, `Ilia` + `-dem`); `-dem` now attaches to `idem` only,
    # so they have no analysis.
    if word not in DEM_MISPARSES:
        assert tok._.ww


@pytest.mark.parametrize("word,lemma", [("Medeam", "Medea"), ("Elide", "Elis"),
                                         ("Liguriam", "Liguria")])
def test_name_never_takes_a_verb_parse(nlp_plain, word, lemma):
    """Without L&S, a verb parse of a PROPN is still rejected."""
    tok = _token(nlp_plain, word, lemma)
    assert tok._.gloss is None
    assert not tok._.lexicon
    assert tok._.ww and tok._.ww[-1]["pos"] == "V"


@pytest.mark.parametrize("word,lemma,gloss", [("Latonam", "Latona", "wide, broad"),
                                               ("Glauce", "Glaux", "bluish gray")])
def test_adjective_parse_of_a_name_needs_lewis_short(nlp_plain, word, lemma, gloss):
    """Known limit: without L&S, a foreign ADJ/N parse still glosses the name
    (rejecting those would also drop the rescues below)."""
    assert _token(nlp_plain, word, lemma)._.gloss == gloss


@pytest.mark.parametrize("word,headword,gloss", RESCUES)
@pytest.mark.parametrize("which", ["nlp_plain", "nlp_ls"])
def test_mistagged_common_word_keeps_its_rescue(request, which, word, headword, gloss):
    tok = _token(request.getfixturevalue(which), word, word)
    assert tok._.gloss == gloss
    assert tok._.lexicon[0]["headword"] == headword


@pytest.mark.parametrize("which", ["nlp_plain", "nlp_ls"])
def test_rule_is_propn_only(request, which):
    """A non-PROPN token keeps its parse gloss whatever its lemma."""
    nlp = request.getfixturevalue(which)
    assert _token(nlp, "Medeam", "Medea", pos="NOUN")._.gloss == "heal, cure"
    assert _token(nlp, "Caesarem", "Caesar")._.gloss == "Caesar"


def test_closed_class_parse_is_never_set_aside(nlp_ls):
    """A sentence-initial function word tagged PROPN keeps its pronoun parse even
    though L&S lists the form (as a cross-reference stub)."""
    tok = _token(nlp_ls, "Eius", "eius")
    assert tok._.gloss and tok._.gloss != "gen."
    assert tok._.lexicon[0]["headword"] == "is"


@pytest.mark.parametrize("word,lemma", [("Dictam", "Dicte"), ("Victa", "Victa")])
def test_name_never_takes_a_participle_parse(nlp_plain, word, lemma):
    """Participle (VPAR) parses count as verbs for the PROPN rule."""
    assert _token(nlp_plain, word, lemma)._.gloss is None
