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


# --- pronoun headwords -------------------------------------------------------------------

BARE_STEMS = {"qu", "aliqu", "h", "ist"}


def test_no_pronoun_headword_is_a_bare_stem(analyzer):
    assert not set(analyzer._headwords.values()) & BARE_STEMS
    lexicon = build_lexicon()
    assert not set(lexicon) & BARE_STEMS
    assert not [e for e in lexicon.get("i", []) if e["pos"] == "PRON"]


@pytest.mark.parametrize(
    ("form", "lemma"),
    [
        ("quae", "qui"), ("quem", "qui"), ("cuius", "qui"), ("quid", "quis"),
        ("hunc", "hic"), ("huius", "hic"), ("istum", "iste"), ("eiusdem", "idem"),
        ("aliquem", "aliquis"), ("aliquod", "aliqui"),
        ("quisnam", "quisnam"), ("quaenam", "quisnam"),
    ],
)
def test_pronoun_forms_parse_to_real_lemmas(analyzer, form, lemma):
    lemmas = {p.lemma for p in analyzer.analyze(form) if p.pos == "PRON"}
    assert lemma in lemmas and not lemmas & BARE_STEMS, lemmas


def test_pronoun_lexicon_entries_under_their_lemmas():
    lexicon = build_lexicon()
    assert any(e["pos"] == "PRON" and e["glosses"][0] == "this" for e in lexicon["hic"])
    assert lexicon["idem"][0]["glosses"][0].startswith("same")
    # PACK entries are keyed by their compound, without the "(w/-dam)" prefix,
    # and no longer sit under `qui` / `quis`.
    assert {e["pos"] for e in lexicon["quidam"]} >= {"PACK", "PRON"}
    for key in ("qui", "quis", "quidam", "quisque", "quilibet", "idem"):
        for e in lexicon[key]:
            assert not any(g.startswith("(w/-") for g in e["glosses"]), (key, e["glosses"])
    assert not [e for e in lexicon["qui"] if e["pos"] == "PACK"
                and not e["glosses"][0].startswith("only ABL with whom")]


# --- qu- neuter plural (INFLECTS 1 8 / 1 9 endings swapped to match DICTLINE) ----------


def _neut_pl_nom(analyzer, form):
    return {(p.lemma, p.pronoun_kind) for p in analyzer.analyze(form)
            if p.pos == "PRON" and p.case == "NOM" and p.number == "P" and p.gender == "N"}


def test_relative_neuter_plural_is_quae_not_qua(analyzer):
    assert ("qui", "REL") in _neut_pl_nom(analyzer, "quae")
    assert ("qui", "REL") not in _neut_pl_nom(analyzer, "qua")
    assert ("quis", "INTERR") in _neut_pl_nom(analyzer, "quae")


def test_indefinite_neuter_plural_qua_stays(analyzer):
    # si qua, aliqua
    assert ("quis", "INDEF") in _neut_pl_nom(analyzer, "qua")
    assert ("aliquis", "INDEF") in _neut_pl_nom(analyzer, "aliqua")


def test_relative_gloss_wins_ties_by_kind(nlp):
    for word, morph in [
        ("quae", "Case=Nom|Gender=Neut|Number=Plur"),
        ("qua", "Case=Abl|Gender=Fem|Number=Sing"),
        ("quem", "Case=Acc|Gender=Masc|Number=Sing"),
    ]:
        doc = Doc(nlp.vocab, words=[word], lemmas=["qui"], pos=["PRON"], morphs=[morph])
        assert nlp(doc)[0]._.gloss == "who", word


def test_idem_parses_and_glosses(analyzer, nlp):
    assert ("idem", "PRON") in _lemmas(analyzer, "idem")
    doc = Doc(nlp.vocab, words=["idem"], lemmas=["idem"], pos=["DET"],
              morphs=["Case=Nom|Gender=Masc|Number=Sing"])
    assert nlp(doc)[0]._.gloss.startswith("same")


def test_idem_does_not_parse_as_eo_imperative(analyzer):
    """The one-letter base of `idem` is read only as the pronoun, not `i` "go!"."""
    parses = analyzer.analyze("idem")
    assert parses[0].lemma == "idem"
    assert ("eo", "V") not in _lemmas(analyzer, "idem")


# --- one parse per reading (WW splits qu- over PRON 1 0 .. 1 9) ----------------------------


def _visible(p):
    return (p.lemma, p.pos, p.case, p.number, p.gender, p.tense, p.voice, p.mood,
            p.person, p.pronoun_kind, p.meaning)


@pytest.mark.parametrize("form", ["quemque", "quisque", "quem", "quae", "cuius", "aliquem",
                                  "quidam", "eius", "eadem", "caelo", "occidit"])
def test_no_parses_identical_to_a_consumer(analyzer, form):
    keys = [_visible(p) for p in analyzer.analyze(form)]
    assert len(keys) == len(set(keys)), form


def test_qu_class_variants_give_one_parse_per_kind_and_sense(analyzer):
    # 0.14.0 candidate: 32 parses, 20 of them `qui` ACC S M from the PRON 1 x lines.
    parses = analyzer.analyze("quemque")
    acc = [p for p in parses if (p.lemma, p.case, p.number, p.gender) == ("qui", "ACC", "S", "M")]
    assert len(acc) == len({(p.pronoun_kind, p.meaning) for p in acc}) <= 4
    assert len(parses) <= 8
    assert len(analyzer.analyze("quisque")) <= 25


def test_collapsed_reading_keeps_the_commoner_line(analyzer):
    # `absum` has a freq A line and a freq D line with the same meaning.
    absum = [p for p in analyzer.analyze("aberat") if p.lemma == "absum"]
    assert absum and all(p.freq == "A" for p in absum)


# --- idem: PRON 4 2 only through -dem, and -dem only on PRON 4 2 --------------------------


@pytest.mark.parametrize("form", ["eius", "ea", "eum", "ei", "eo", "i", "ii", "eaque"])
def test_is_forms_are_not_idem(analyzer, form):
    lemmas = {p.lemma for p in analyzer.analyze(form)}
    assert "idem" not in lemmas, lemmas


@pytest.mark.parametrize("form", ["eius", "ea", "eum", "eaque"])
def test_is_forms_keep_is(analyzer, form):
    assert ("is", "PRON") in _lemmas(analyzer, form)


@pytest.mark.parametrize(
    ("form", "case", "number", "gender"),
    [("idem", "NOM", "S", "M"), ("eadem", "NOM", "S", "F"), ("eiusdem", "GEN", "S", "X"),
     ("eundem", "ACC", "S", "M"), ("eandem", "ACC", "S", "F"), ("eorundem", "GEN", "P", "M"),
     ("iidem", "NOM", "P", "M"), ("eisdem", "DAT", "P", "X")],
)
def test_dem_forms_are_idem_not_is(analyzer, form, case, number, gender):
    parses = analyzer.analyze(form)
    assert any((p.lemma, p.case, p.number, p.gender) == ("idem", case, number, gender)
               for p in parses), form
    assert not {p.lemma for p in parses} & {"is", "eo"}, form


def test_dem_does_not_attach_to_other_words(analyzer):
    # `mercedem` is `merces`, not `merx` + `-dem`; `sedem` not `se` + `-dem`.
    assert "merx" not in {p.lemma for p in analyzer.analyze("mercedem")}
    assert "sui" not in {p.lemma for p in analyzer.analyze("sedem")}


# --- -nam: quisnam / quinam as the lexicon names them -------------------------------------


def test_nam_lemma_follows_the_base_pronoun(analyzer):
    kinds = {(p.lemma, p.pronoun_kind) for p in analyzer.analyze("quaenam") if p.pos == "PRON"}
    assert {("quisnam", "INTERR"), ("quinam", "ADJECT")} <= kinds
    # `quodnam` is only the adjectival `qui` form.
    assert {p.lemma for p in analyzer.analyze("quodnam") if p.pos == "PRON"} == {"quinam"}
    assert {p.lemma for p in analyzer.analyze("quidnam") if p.pos == "PRON"} == {"quisnam"}


def test_nam_lemmas_are_lexicon_headwords():
    lexicon = build_lexicon()
    assert "quisnam" in lexicon and "quinam" in lexicon


def test_ibidem_adverb_ranks_first(analyzer):
    # OVR-009: the adverb (DICTLINE freq D) outranks ibis acc. sg. (freq C)
    parses = analyzer.analyze("ibidem")
    assert (parses[0].lemma, parses[0].pos) == ("ibidem", "ADV")


@pytest.mark.parametrize("form,lemma", [("illa", "ille"), ("ista", "iste"),
                                        ("ipsa", "ipse")])
def test_demonstrative_ablative_feminine(analyzer, form, lemma):
    # INFLECTS has `PRON 6 0 ABL S F a` commented out; the build restores it
    parses = [(p.lemma, p.case, p.number, p.gender) for p in analyzer.analyze(form)]
    assert (lemma, "ABL", "S", "F") in parses
    assert len(parses) == len(set(parses))  # nominative no longer listed twice


def test_istic_forms_take_lemma_istic(analyzer):
    assert {p.lemma for p in analyzer.analyze("istunc")} == {"istic"}
    assert "iste" not in {p.lemma for p in analyzer.analyze("istaec")}
    assert {p.lemma for p in analyzer.analyze("istum")} == {"iste"}
