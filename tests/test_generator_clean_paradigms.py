"""Clean-paradigm regressions from the 2026-10-28 latincy-learn bug report.

A. verb alternates filtered by ``include_variants=False``; the discriminator no
   longer over-flags irregular / misdetected-conjugation verbs; clean forms
   listed first within a cell.
B. -ius/-ium genitive singular: one canonical spelling (-ii; -i for personal
   names), matching ``format_principal_parts``.
C. eo's medieval V 1 1 duplicate entry yields only alternates.
D. public ``build_generator`` / ``Generator.generate_entry`` / ``attested=``.

Uses the bundled data (``build_generator``), not a prebuilt analyzer.json.
"""

from __future__ import annotations

import pytest

from latincy_lexicon import build_generator, build_lexicon, format_principal_parts


@pytest.fixture(scope="module")
def gen():
    return build_generator(use_cache=False)


def _cell(gen, lemma, pos=None, include_variants=False, **want):
    return [
        (f.form, f.alternate)
        for f in gen.generate(lemma, pos=pos, include_variants=include_variants)
        if all(f"{k}={v}" in f.feats.split("|") for k, v in want.items())
    ]


PERF3 = dict(Tense="Past", Person="3", Mood="Ind", Voice="Act", VerbForm="Fin")
PRES = dict(Tense="Pres", Mood="Ind", Voice="Act", VerbForm="Fin")


# --- A ---------------------------------------------------------------------

def test_sigmatic_perfects_filtered_by_default(gen):
    assert _cell(gen, "servo", "V", Number="Sing", **PERF3) == [("servavit", False)]
    assert _cell(gen, "amo", "V", Number="Sing", **PERF3) == [("amavit", False)]
    assert not [f for f in gen.generate("servo", pos="V") if f.alternate]


def test_clean_form_listed_before_alternate(gen):
    for sort in ("ud", "paradigm"):
        forms = gen.generate("servo", pos="V", include_variants=True, sort=sort)
        cells: dict[str, list] = {}
        for f in forms:
            cells.setdefault(f.feats, []).append(f)
        for fs in cells.values():
            if any(not f.alternate for f in fs):
                assert not fs[0].alternate, [f.form for f in fs]
                flags = [f.alternate for f in fs]
                assert flags == sorted(flags)


def test_capio_sigmatic_class_is_alternate(gen):
    forms = gen.generate("capio", pos="V", include_variants=True)
    capso = [f for f in forms if f.form == "capso"]
    assert capso and all(f.alternate for f in capso)
    assert _cell(gen, "capio", "V", Number="Sing", **{**PERF3, "Person": "1"}) == [
        ("cepi", False)
    ]


@pytest.mark.parametrize("lemma,expected", [
    ("sum", ["sum", "es", "est", "sumus", "estis", "sunt"]),
    ("possum", ["possum", "potes", "potest", "possumus", "potestis", "possunt"]),
    ("eo", ["eo", "is", "it", "imus", "itis", "eunt"]),
    ("fero", ["fero", "fers", "fert", "ferimus", "fertis", "ferunt"]),
    ("nolo", ["nolo", "nolumus", "nolunt"]),
])
def test_irregular_present_is_clean(gen, lemma, expected):
    got = {f for f, alt in _cell(gen, lemma, "V", **PRES) if not alt}
    assert set(expected) <= got


@pytest.mark.parametrize("lemma,inf", [
    ("sum", "esse"), ("possum", "posse"), ("volo", "velle"), ("nolo", "nolle"),
    ("malo", "malle"), ("fero", "ferre"), ("eo", "ire"),
])
def test_irregular_infinitive_is_clean(gen, lemma, inf):
    infs = _cell(gen, lemma, "V", VerbForm="Inf", Tense="Pres", Voice="Act")
    assert (inf, False) in infs


@pytest.mark.parametrize("lemma,forms", [
    # 1st-conj verbs the headword heuristic read as 2nd/4th/3rd conjugation.
    ("creo", ["creo", "creas", "creat"]),
    ("nuntio", ["nuntio", "nuntias", "nuntiat"]),
    ("do", ["do", "das", "dat"]),
    ("sto", ["sto", "stas", "stat"]),
])
def test_first_conjugation_by_class(gen, lemma, forms):
    got = {f for f, alt in _cell(gen, lemma, "V", **PRES) if not alt}
    assert set(forms) <= got


def test_edo_put_forth_is_third_conjugation(gen):
    """OVR-006: edo "put forth" is V 3 1 (edebat), not V 1 1 (edabat)."""
    imp3 = {f for f, _ in _cell(gen, "edo", "V", include_variants=True,
                                Tense="Imp", Mood="Ind", Voice="Act",
                                Person="3", Number="Sing")}
    assert "edebat" in imp3
    assert "edabat" not in imp3


# --- B ---------------------------------------------------------------------

@pytest.mark.parametrize("lemma,gen_sg", [
    ("filius", "filii"), ("ingenium", "ingenii"), ("consilium", "consilii"),
    ("Palatium", "Palatii"),  # place name (WW kind L): common-noun rule
    # personal names (WW kind N) keep -i at every period (Bennett §25.1)
    ("Claudius", "Claudi"), ("Pompeius", "Pompei"), ("Vergilius", "Vergili"),
    # OVR-007: -ius names DICTLINE codes N 2 1, recoded N 2 5
    ("Octavius", "Octavi"), ("Mercurius", "Mercuri"), ("Theodosius", "Theodosi"),
    ("Sulpicius", "Sulpici"),  # also recoded kind P → N, which gives -i
])
def test_ius_genitive_matches_principal_parts(gen, lemma, gen_sg):
    clean = _cell(gen, lemma, "N", Case="Gen", Number="Sing")
    assert clean == [(gen_sg, False)]
    lex = build_lexicon(use_cache=False)
    cits = {format_principal_parts(e) for e in lex[lemma.lower().replace("v", "u")] if e["pos"] == "N"}
    assert any(c.split(", ")[1] == gen_sg for c in cits if c)


def test_ius_contracted_genitive_kept_as_alternate(gen):
    allf = _cell(gen, "filius", "N", include_variants=True, Case="Gen", Number="Sing")
    assert allf == [("filii", False), ("fili", True)]
    # the vocative fili is unaffected
    assert ("fili", False) in _cell(gen, "filius", "N", Case="Voc", Number="Sing")


@pytest.mark.parametrize("lemma,stem", [
    ("Octavius", "Octavi"), ("Mercurius", "Mercuri"), ("Theodosius", "Theodosi"),
    ("Constantius", "Constanti"), ("Honorius", "Honori"), ("Ignatius", "Ignati"),
    ("Sulpicius", "Sulpici"),
])
def test_ovr_007_ius_names_decline_like_lucius(gen, lemma, stem):
    """OVR-007: N 2 1 → N 2 5 gives voc. -i (was -ie) and gen. -i with -ii as the
    alternate (was -ii only)."""
    assert _cell(gen, lemma, "N", include_variants=True,
                 Case="Voc", Number="Sing") == [(stem, False)]
    assert _cell(gen, lemma, "N", include_variants=True,
                 Case="Gen", Number="Sing") == [(stem, False), (stem + "i", True)]


def test_ovr_007_records_only_the_changes_made():
    """OVR-007 lists two changes; an entry already kind N records only the class
    change. Sulpicius (DICTLINE kind P) records both."""
    lex = build_lexicon(use_cache=False)
    def fields(key):
        (entry,) = [e for e in lex[key] if e["pos"] == "N" and e["decl_var"] == 5]
        return [(r["field"], r["original_value"]) for r in entry["_overrides"]
                if r["id"] == "OVR-007"]
    assert fields("octauius") == [("decl_var", 1)]
    assert fields("sulpicius") == [("decl_var", 1), ("noun_kind", "P")]


def test_personal_name_full_genitive_kept_as_alternate(gen):
    allf = _cell(gen, "Claudius", "N", include_variants=True, Case="Gen", Number="Sing")
    assert allf == [("Claudi", False), ("Claudii", True)]


@pytest.mark.parametrize("lemma", ["claudius", "pompeius"])
def test_proper_name_keeps_capital_under_lowercase_lemma(gen, lemma):
    # only curated false capitals (deus) split into lowercase + capital variant
    cap = lemma.capitalize()
    for iv in (False, True):
        assert _cell(gen, lemma, "N", include_variants=iv, Case="Gen", Number="Sing") \
            == _cell(gen, cap, "N", include_variants=iv, Case="Gen", Number="Sing")
    assert not [f for f in gen.generate(lemma, include_variants=True) if f.form[:1].islower()]


def test_deus_still_splits_case(gen):
    assert ("deus", False) in _cell(gen, "deus", "N", Case="Nom", Number="Sing")
    assert ("Deus", True) in _cell(gen, "deus", "N", include_variants=True,
                                   Case="Nom", Number="Sing")


# --- C ---------------------------------------------------------------------

def test_eo_medieval_duplicate_entry_is_alternate(gen):
    assert _cell(gen, "eo", "V", include_variants=True,
                 Number="Sing", Person="3", **PRES) == [("it", False), ("eat", True)]
    clean = {f.form for f in gen.generate("eo", pos="V")}
    assert {"it", "ire", "ivit"} <= clean
    assert not {"eare", "evit"} & clean  # (eat survives: real pres. subjunctive)


# --- D ---------------------------------------------------------------------

def test_generate_entry_keeps_homographs_apart(gen):
    entries = [e for e in gen.lookup("pario") if e["pos"] == "V"]
    by_class = {
        (e["decl_which"], e["decl_var"]): {f.form for f in gen.generate_entry(e, "pario")}
        for e in entries
    }
    assert "peperit" in by_class[(3, 1)] and "pariabit" not in by_class[(3, 1)]
    assert "pariabit" in by_class[(1, 1)] and "peperit" not in by_class[(1, 1)]


def test_generate_attested_selects_entry(gen):
    bear = {f.form for f in gen.generate("pario", pos="V", attested="peperit")}
    debt = {f.form for f in gen.generate("pario", pos="V", attested="pariabit")}
    assert "pariet" in bear and "pariabit" not in bear
    assert "pariabit" in debt and "peperit" not in debt
    # no entry generates it → all entries
    merged = {f.form for f in gen.generate("pario", pos="V", attested="xyz")}
    assert {"pariet", "pariabit"} <= merged


# --- irregular participles; cell-level WW age/freq codes ---------------------

PPL = dict(VerbForm="Part", Tense="Pres", Voice="Act", Number="Sing")


@pytest.mark.parametrize("lemma,nom,gen_sg", [
    ("eo", "iens", "euntis"), ("adeo", "adiens", "adeuntis"), ("volo", "volens", "volentis"),
])
def test_variant_class_present_participle(gen, lemma, nom, gen_sg):
    assert (nom, False) in _cell(gen, lemma, "V", Case="Nom", **PPL)
    assert (gen_sg, False) in _cell(gen, lemma, "V", Case="Gen", **PPL)


def test_eo_gerundive(gen):
    assert ("eundum", False) in _cell(gen, "eo", "V", Case="Acc", Gender="Neut",
                                      VerbForm="Part", Tense="Fut", Voice="Pass")


def test_eo_late_participle_genitive_is_alternate(gen):
    # VPAR 6 1 -ientis is coded E D beside the standard -euntis
    cell = _cell(gen, "eo", "V", include_variants=True, Case="Gen", **PPL)
    assert cell[0] == ("euntis", False) and ("ientis", True) in cell


def test_sum_compounds_get_no_stem2_participle(gen):
    # VPAR 5 1 would build abens/prodens; WW lists absens etc. as ADJ entries
    forms = {f.form for f in gen.generate("absum", pos="V", include_variants=True)}
    assert "abens" not in forms


def test_fio_early_infinitive_is_alternate(gen):
    inf = dict(VerbForm="Inf", Tense="Pres", Voice="Act")
    assert _cell(gen, "fio", "V", include_variants=True, **inf) == [
        ("fieri", False), ("fiere", True)]


def test_less_frequent_rule_beside_standard_is_alternate(gen):
    # -antum (freq C) beside -antium; 3pl perfect -ere beside -erunt
    assert ("amantum", True) in _cell(gen, "amo", "V", include_variants=True,
                                      Case="Gen", VerbForm="Part", Tense="Pres",
                                      Number="Plur")
    cell = _cell(gen, "amo", "V", include_variants=True, Number="Plur", **PERF3)
    assert cell[0] == ("amaverunt", False) and ("amavere", True) in cell


# --- 0.14.0 review findings ------------------------------------------------

def test_attested_alternate_falls_back_to_all_entries(gen):
    # capso is only ever an alternate (class 8): no homograph to pick
    for lemma, form in (("capio", "capso"), ("eo", "eare")):
        assert gen.generate(lemma, pos="V", attested=form) == gen.generate(lemma, pos="V")


def test_shadowed_entry_keeps_cells_its_sibling_cannot_fill(gen):
    # adsto's classical entry has no supine stem; the archaic one supplies it
    fap = {f.form for f in gen.generate("adsto", pos="V")
           if "Tense=Fut" in f.feats and "VerbForm=Part" in f.feats and "Voice=Act" in f.feats}
    assert "adstaturus" in fap
    assert "incolatum" in {f.form for f in gen.generate("incolo", pos="V")}
    # ...but stays an alternate where the sibling has a form
    assert ("evit", True) in _cell(gen, "eo", "V", include_variants=True,
                                   Number="Sing", **PERF3)


def test_greek_and_latin_declension_do_not_shadow_each_other(gen):
    # aspis N 3 1 (age E) beside N 3 7 (freq C): both acc. pl. stay clean
    acc = {f.form for f in gen.generate("aspis")
           if f.feats == "Case=Acc|Gender=Fem|Number=Plur"}
    assert {"aspides", "aspidas"} <= acc
    gen_sg = {f.form for f in gen.generate("ascesis")
              if f.feats == "Case=Gen|Gender=Fem|Number=Sing"}
    assert {"ascesis", "asceseos"} <= gen_sg
    # same-declension period twins still shadow (lacus 2nd behind 4th)
    assert gen._shadowed_entry_ids("lacus")
    assert not gen._shadowed_entry_ids("aspis")


def test_override_shadowed_entry_deguno(gen):
    # OVR-008: deguno V 1 1 and V 3 1 tie on freq; the 1st conjugation is
    # marked shadowed, so the default paradigm is 3rd conjugation only
    pres3 = dict(Tense="Pres", Person="3", Number="Sing", Mood="Ind",
                 Voice="Act", VerbForm="Fin")
    assert _cell(gen, "deguno", "V", **pres3) == [("degunit", False)]
    assert ("degunat", True) in _cell(gen, "deguno", "V",
                                      include_variants=True, **pres3)
    inf = {f.form for f in gen.generate("deguno")
           if "VerbForm=Inf" in f.feats and "Voice=Act" in f.feats}
    assert inf == {"degunere"}


@pytest.mark.parametrize("lemma,active", [
    ("hortor", "hortat"), ("sequor", "seque"), ("loquor", "loquit"),
])
def test_deponent_active_forms_are_not_generated(gen, lemma, active):
    # WORDS Allowed_Stem: DEP takes no active finite or infinitive forms
    every = gen.generate(lemma, include_variants=True)
    finite_act = [f.form for f in every if "Voice=Act" in f.feats
                  and "VerbForm=Part" not in f.feats]
    assert finite_act == [], lemma
    assert active not in {f.form for f in every}
    # participles and gerundive stay
    parts = {f.form for f in gen.generate(lemma) if "VerbForm=Part" in f.feats}
    assert parts, lemma


def test_semideponent_forms_follow_words(gen):
    every = gen.generate("audeo", include_variants=True)
    fin = {f.form for f in every if "VerbForm=Fin" in f.feats}
    assert {"audet", "audebat", "audeat"} <= fin
    assert not fin & {"audetur", "audebatur", "ausi", "ausit", "auserat"}
    assert "ausus" in {f.form for f in every}


@pytest.mark.parametrize("lemma,kept,gone", [
    ("audeo", {"audere"}, {"auderi", "auderier", "ausisse"}),
    ("gaudeo", {"gaudere"}, {"gauderi", "gauderier"}),
    ("soleo", {"solere"}, {"soleri", "solerier"}),
    ("fido", {"fidere"}, {"fidi", "fidier"}),
])
def test_semideponent_infinitives(gen, lemma, kept, gone):
    # past WORDS, which checks semideponents in finite moods only: no present
    # passive or perfect active infinitive (the perfect is ``ausus esse``)
    every = gen.generate(lemma, include_variants=True)
    inf = {f.form for f in every if "VerbForm=Inf" in f.feats}
    assert not inf & gone, lemma
    assert kept <= {f.form for f in gen.generate(lemma)
                    if "VerbForm=Inf" in f.feats}, lemma


def test_fio_compounds_keep_active_coded_infinitive(gen):
    # WW codes ``fieri`` active, so the semideponent infinitive check keeps it
    for lemma in ("fio", "patefio"):
        inf = {f.form for f in gen.generate(lemma) if "VerbForm=Inf" in f.feats}
        assert lemma[:-1] + "eri" in inf, lemma


def test_rule_without_a_stem_does_not_cover_its_cell(gen):
    # aio's imperfect has a standard rule on stem1 (aiebam) and a freq-B rule
    # on stem2 (aibam). With stem1 missing, the stem1 rule yields nothing, so
    # aibam is the cell's only form and must not be hidden as an alternate.
    entry = dict(next(e for e in gen.lookup("aio") if e["verb_kind"] != "IMPERS"))
    entry["stem1"] = "zzz"
    impf1 = [
        (f.form, f.alternate) for f in gen.generate_entry(entry, "aio")
        if "Tense=Imp" in f.feats and "Mood=Ind" in f.feats
        and "Person=1" in f.feats and "Number=Sing" in f.feats
    ]
    assert impf1 == [("aibam", False)]
    # the real entry keeps aibam as an alternate beside aiebam
    real = _cell(gen, "aio", "V", include_variants=True, Tense="Imp",
                 Mood="Ind", Person="1", Number="Sing")
    assert ("aiebam", False) in real and ("aibam", True) in real


def test_impersonal_entry_is_third_person_only(gen):
    entry = next(e for e in gen.lookup("oporteo") if e["verb_kind"] == "IMPERS")
    forms = gen.generate_entry(entry, "oporteo", include_variants=True)
    persons = {f.feats.split("Person=")[1][0] for f in forms
               if "Person=" in f.feats}
    assert persons == {"3"}
    assert {"oportet", "oportuit", "oportere"} <= {f.form for f in forms}


def test_deponent_keeps_passive_forms(gen):
    clean = {f.form for f in gen.generate("hortor")}
    assert {"hortor", "hortatur", "hortari", "hortare", "hortans",
            "hortaturus", "hortatus", "hortandus"} <= clean


@pytest.mark.parametrize("lemma,gone,kept", [
    ("facio", {"faci", "facitur", "facior"}, {"factus", "faciendus", "facere"}),
    ("patefacio", {"patefaci", "patefacitur"}, {"patefactus", "patefacere"}),
])
def test_facio_present_passive_is_alternate(gen, lemma, gone, kept):
    clean = {f.form for f in gen.generate(lemma)}
    assert not clean & gone, lemma
    assert kept <= clean, lemma
    every = {f.form for f in gen.generate(lemma, include_variants=True)}
    assert gone <= every, lemma


def test_prefix_compound_of_facio_keeps_its_passive(gen):
    clean = {f.form for f in gen.generate("conficio")}
    assert {"conficitur", "confici"} <= clean


def test_possum_has_no_future_infinitive(gen):
    clean = {f.form for f in gen.generate("possum")}
    assert "potfore" not in clean
    assert {"posse", "potuisse"} <= clean


def test_attested_keeps_same_sense_siblings_together(gen):
    clean = {f.form for f in gen.generate("adsto", pos="V", attested="adstaturus")}
    assert {"adstat", "adstaturus"} <= clean


def test_no_bare_endings_from_empty_stems(gen):
    for lemma, pos in (("abactus", "ADJ"), ("ambo", None)):
        forms = {f.form for f in gen.generate(lemma, pos=pos, include_variants=True)}
        assert not forms & {"or", "oris", "mus", "a", "ae", "is"}, lemma


@pytest.mark.parametrize("lemma,standard,alternate", [
    ("duco", "duc", "duce"), ("adduco", "adduc", "adduce"), ("edico", "edic", "edice"),
    ("facio", "fac", "face"),
    ("rego", "rege", "reg"), ("capio", "cape", "cap"), ("conficio", "confice", "confic"),
    ("adlicio", "adlicie", "adlici"),  # stem2 keeps the -i
])
def test_third_conj_imperative_2sg(gen, lemma, standard, alternate):
    """dic/duc/fac and compounds take the bare stem (A&G §182); every other
    3rd-conj verb, 3rd-io included, takes stem + e. WW builds both shapes."""
    cell = dict(_cell(gen, lemma, "V", include_variants=True, Mood="Imp",
                      Tense="Pres", Voice="Act", Person="2", Number="Sing"))
    assert cell.get(standard) is False
    assert cell.get(alternate) is True


def test_volo_uniques_stay_with_volo_wish(gen):
    """vult/vultis/vis bind to volo "wish" (V 6 2), not to volo "fly" (V 1 1)."""
    by_class = {
        (e["decl_which"], e["decl_var"]): {f.form for f in gen.generate_entry(e, "uolo")}
        for e in gen.lookup("uolo") if e["pos"] == "V"
    }
    assert {"vult", "vultis", "vis"} <= by_class[(6, 2)]
    assert not {"vult", "vultis", "vis"} & by_class[(1, 1)]
    picked = {f.form for f in gen.generate("uolo", attested="uult")}
    assert "velle" in picked and "volare" not in picked


# --- to_lookup_dict: lowercase twins of capitalized forms -------------------

def test_lookup_lowercase_lemma_gets_both_spellings(gen):
    """A lemma given in lowercase keeps the capitalized form and adds its
    lowercase twin (0.13.0 coverage); the value is the lemma as given."""
    table = gen.to_lookup_dict(["achilles"])
    assert table["Achillem"] == "achilles"
    assert table["achillem"] == "achilles"


def test_lookup_capitalized_lemma_keeps_capitals_only_by_default(gen):
    table = gen.to_lookup_dict(["Achilles"])
    assert table["Achillem"] == "Achilles"
    assert "achillem" not in table
    assert table == gen.to_lookup_dict(["Achilles"], lowercase_keys=False)


def test_lookup_lowercase_keys_forced_on_and_off(gen):
    on = gen.to_lookup_dict(["Achilles"], lowercase_keys=True)
    assert on["achillem"] == "Achilles" and on["Achillem"] == "Achilles"
    off = gen.to_lookup_dict(["achilles"], lowercase_keys=False)
    assert "achillem" not in off and off["Achillem"] == "achilles"
    exact = {f.form for f in gen.generate("achilles", include_variants=True)}
    assert set(off) == exact


@pytest.mark.parametrize("name,word,form", [
    ("marius", "mare", "mari"), ("lucius", "lux", "luci"),
    ("servius", "servus", "servi"), ("claudius", "claudus", "claudi"),
])
def test_lookup_exact_form_beats_lowercased_name(gen, name, word, form):
    """A form a listed lemma generates exactly keeps that lemma, in either
    order; the name keeps its capitalized key."""
    for order in ([name, word], [word, name]):
        table = gen.to_lookup_dict(order)
        assert table[form] == word
        assert table[form.capitalize()] == name
    # alone, the name is the only candidate for the lowercase key
    assert gen.to_lookup_dict([name])[form] == name


@pytest.mark.parametrize("order", [["achillas", "achilles"], ["achilles", "achillas"]])
def test_lookup_twin_follows_its_capitalized_key(gen, order):
    """Two lowercase-given names sharing a form: key and twin go to the first."""
    table = gen.to_lookup_dict(order)
    assert table["Achillis"] == order[0]
    assert table["achillis"] == order[0]


def test_lookup_deus_and_all_caps(gen):
    """deus already generates its lowercase forms; twins add nothing. A stem
    with non-initial capitals folds as a whole."""
    assert (gen.to_lookup_dict(["deus"], lowercase_keys=False)
            == gen.to_lookup_dict(["deus"])
            == gen.to_lookup_dict(["deus"], lowercase_keys=True))
    assert gen.to_lookup_dict(["spqr"]) == {"SPQR": "spqr", "spqr": "spqr"}
    assert gen.to_lookup_dict(["SPQR"]) == {"SPQR": "SPQR"}


def test_lookup_pos_filter_applies_to_twins(gen):
    table = gen.to_lookup_dict(["claudius"], pos="N")
    assert table["claudi"] == "claudius"
    assert not gen.to_lookup_dict(["claudius"], pos="V")


def test_lookup_twins_are_additive_over_the_lexicon(gen):
    """Over every lemma: no exact key changes, and each added key is the
    lowercase spelling of a capitalized key with the same lemma."""
    lemmas = list(gen._lemma_index)
    exact = gen.to_lookup_dict(lemmas, lowercase_keys=False)
    default = gen.to_lookup_dict(lemmas)  # lemma keys are lowercase: all fold
    sample = [k for k in lemmas if k.startswith("ach")]
    assert (gen.to_lookup_dict(sample)
            == gen.to_lookup_dict(sample, lowercase_keys=True))
    assert all(default[k] == v for k, v in exact.items())
    extra = set(default) - set(exact)
    assert extra and all(k == k.lower() for k in extra)
    sources: dict[str, set[str]] = {}
    for k, v in exact.items():
        if k != k.lower():
            sources.setdefault(k.lower(), set()).add(v)
    assert all(default[k] in sources.get(k, ()) for k in extra)
    # every capitalized key has its lowercase spelling in the table
    assert all(k.lower() in default for k in exact if k != k.lower())


# ---------------------------------------------------------------------------
# proper=: a lemma's capitalized vs lowercase entries (lucius, gallus, cupido)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("lemma,name_form,common_form", [
    ("lucius", "Luci", "lucii"),       # praenomen (N 2 5, gen. -i) / "pike" (N 2 1)
    ("gallus", "Galli", "galli"),      # Gaul / "cock"
    ("cupido", "Cupidinis", "cupidinis"),
])
def test_generate_proper_selects_entries(gen, lemma, name_form, common_form):
    both = {f.form for f in gen.generate(lemma, pos="N")}
    assert {name_form, common_form} <= both
    names = {f.form for f in gen.generate(lemma, pos="N", proper=True)}
    common = {f.form for f in gen.generate(lemma, pos="N", proper=False)}
    assert name_form in names and common_form not in names
    assert common_form in common and name_form not in common
    assert all(f[:1].isupper() for f in names)
    assert all(not f[:1].isupper() for f in common)


def test_generate_proper_falls_back_when_no_entry_of_that_kind(gen):
    """A lemma with only one kind of entry keeps it: roma has no lowercase
    entry, amor no capitalized one. deus (stem De) counts as lowercase."""
    assert gen.generate("roma", proper=False) == gen.generate("roma")
    assert gen.generate("amor", proper=True) == gen.generate("amor")
    assert gen.generate("deus", proper=False) == gen.generate("deus")
    assert gen.generate("deus", proper=True) == gen.generate("deus")


def test_paradigm_generator_picks_entry_by_token():
    """paradigm_generator: PROPN → capitalized entry, NOUN → lowercase; other
    parts of speech follow the token's spelling unless sentence-initial."""
    import spacy

    from latincy_lexicon.spacy import ParadigmGenerator, _wants_proper_entry

    nlp = spacy.blank("la")
    pipe = ParadigmGenerator(nlp, "paradigm_generator")
    pipe._generator = build_generator()

    doc = nlp.make_doc("Lucium lucium Puniceum puniceum Puniceum")
    for tok, pos in zip(doc, ["PROPN", "NOUN", "ADJ", "ADJ", "ADJ"]):
        tok.pos_ = pos
    for tok, lem in zip(doc, ["lucius", "lucius", "puniceus", "puniceus", "puniceus"]):
        tok.lemma_ = lem
    doc[1].is_sent_start = False
    doc[2].is_sent_start = False
    doc[3].is_sent_start = False
    doc[4].is_sent_start = True
    assert [_wants_proper_entry(t) for t in doc] == [True, False, True, False, None]

    doc = pipe(doc)
    forms = [{f["form"] for f in t._.paradigm} for t in doc]
    assert "Luci" in forms[0] and "luci" not in forms[0]
    assert "lucii" in forms[1] and "Luci" not in forms[1]
    assert "Punicei" in forms[2] and "punicei" not in forms[2]
    assert "punicei" in forms[3] and "Punicei" not in forms[3]
    assert {"Punicei", "punicei"} <= forms[4]


def test_idem_paradigm_carries_dem(gen):
    clean = {f.form for f in gen.generate("idem")}
    assert {"idem", "eadem", "eiusdem", "eidem", "eundem", "eandem", "eodem",
            "eorundem", "earundem", "eosdem", "easdem", "eisdem", "iisdem",
            "eaedem", "iidem"} == clean
    every = {f.form for f in gen.generate("idem", include_variants=True)}
    assert every - clean == {"isdem"}


# --- pronoun paradigms -------------------------------------------------------

def _forms(gen, lemma, **kw):
    return {f.form for f in gen.generate(lemma, **kw)}


@pytest.mark.parametrize("lemma,expected", [
    ("quidam", {"quidam", "quaedam", "quiddam", "quoddam", "cujusdam", "cuidam",
                "quendam", "quandam", "quodam", "quadam", "quorundam",
                "quarundam", "quibusdam", "quosdam", "quasdam"}),
    ("quisque", {"quisque", "quique", "quaeque", "quidque", "quodque",
                 "cujusque", "cuique", "quemque", "quamque", "quoque", "quaque",
                 "quorumque", "quarumque", "quibusque", "quosque", "quasque"}),
    ("quicumque", {"quicumque", "quaecumque", "quodcumque", "cujuscumque",
                   "cuicumque", "quemcumque", "quamcumque", "quocumque",
                   "quacumque", "quorumcumque", "quarumcumque", "quibuscumque",
                   "quoscumque", "quascumque"}),
    ("quisnam", {"quisnam", "quaenam", "quidnam", "cujusnam", "cuinam",
                 "quemnam", "quamnam", "quonam", "quanam", "quinam",
                 "quorumnam", "quarumnam", "quibusnam", "quosnam", "quasnam"}),
])
def test_compound_pronoun_paradigm(gen, lemma, expected):
    # qu- form + tackon, from DICTLINE's PACK entries; m → n before -dam
    assert _forms(gen, lemma) == expected
    # the spaCy component asks with pos="PRON" (DET and PRON tokens)
    assert _forms(gen, lemma, pos="PRON") == expected


def test_compound_pronoun_alternates(gen):
    # dat./abl. pl. `quis-` beside `quibus-`; -lubet / -cunque spellings;
    # the plural of quisquam, which DICTLINE marks "(no pl.)"
    assert "quisdam" in _forms(gen, "quidam", include_variants=True) - _forms(gen, "quidam")
    assert {"quilubet", "quaelubet"} <= (
        _forms(gen, "quilibet", include_variants=True) - _forms(gen, "quilibet"))
    assert "quicunque" not in _forms(gen, "quicumque")
    clean = _forms(gen, "quisquam")
    assert {"quisquam", "quidquam", "quicquam", "cuiquam", "quemquam"} <= clean
    assert not clean & {"quorumquam", "quibusquam", "quosquam"}


@pytest.mark.parametrize("lemma", ["qui", "quis", "aliquis"])
def test_qu_pronoun_has_no_foreign_uniques(gen, lemma):
    every = _forms(gen, lemma, include_variants=True)
    assert not every & {"unusquisque", "uniuscuiusque", "unicuique", "quemquem",
                        "quoquo", "quippiam", "quicquam", "quidquid", "chodchod"}


def test_qui_and_quis_clean_paradigms(gen):
    assert _forms(gen, "qui") == {
        "qui", "quae", "quod", "cujus", "cui", "quem", "quam", "quo", "qua",
        "quorum", "quarum", "quibus", "quos", "quas"}
    quis = _forms(gen, "quis")
    assert {"quis", "quid", "cujus", "cui", "quem", "quibus"} <= quis
    assert "quod" not in quis
    # indefinite `qua` (nom. sg. fem., nom./acc. pl. neut.) is an alternate
    nom_f = [(f.form, f.alternate) for f in gen.generate("qui", include_variants=True)
             if "Case=Nom" in f.feats and "Gender=Fem" in f.feats
             and "Number=Sing" in f.feats]
    assert nom_f == [("quae", False), ("qua", True)]


def test_unique_only_pronouns(gen):
    assert _forms(gen, "quisquis") == {
        "quisquis", "quidquid", "quicquid", "quodquod", "quemquem", "quoquo"}
    forms = gen.generate("unusquisque")
    assert {f.form for f in forms} == {"unusquisque", "uniuscuiusque", "unicuique"}
    # UNIQUES.LAT also codes `uniuscuiusque` as accusative
    assert not [f for f in forms if "Case=Acc" in f.feats]


def test_hic_iste_ille_paradigms(gen):
    hic = _forms(gen, "hic", pos="PRON")
    assert hic == {"hic", "haec", "hoc", "huius", "huic", "hunc", "hanc", "hac",
                   "hi", "hae", "horum", "harum", "his", "hos", "has"}
    assert "ec" in _forms(gen, "hic", pos="PRON", include_variants=True)
    # iste and istic are separate lemmas (the PRON 3 1 entry is istic)
    iste = _forms(gen, "iste")
    assert not iste & {"istic", "istunc", "istaec", "istoc", "istuius", "ec"}
    assert {"istic", "istunc", "istaec"} <= _forms(gen, "istic", pos="PRON")
    assert "ec" not in _forms(gen, "istic", include_variants=True)
    # ablative singular feminine (INFLECTS has the rule commented out)
    for lemma, form in (("ille", "illa"), ("iste", "ista"), ("ipse", "ipsa")):
        abl_f = [f.form for f in gen.generate(lemma)
                 if "Case=Abl" in f.feats and "Gender=Fem" in f.feats]
        assert abl_f == [form], lemma


# --- UNIQUES.LAT forms belong to one word each --------------------------------
# UNIQUES.LAT names no lemma. The generator used to guess one by a 2-letter
# prefix, which put `boum` under `bonitas`, `cedo` under `capio`, `di` under
# `diabolus`, and `chely` under every indeclinable noun.


def test_every_bundled_unique_is_bound(gen):
    unbound = [
        (u["form"], u["pos"])
        for u in gen._uniques
        if (u["form"], u["pos"], u.get("decl_which", 0), u.get("decl_var", 0))
        not in gen._UNIQUE_LEMMA_OVERRIDES
    ]
    assert unbound == []


@pytest.mark.parametrize("lemma,stray", [
    ("bonitas", "boum"), ("bombyx", "bobus"), ("capio", "cedo"), ("cado", "cette"),
    ("diabolus", "di"), ("discipulus", "dis"), ("decanus", "deus"), ("abba", "chely"),
    ("miliarius", "mi"), ("mens", "mensuum"), ("rumor", "rusi"), ("agnosco", "agatur"),
    ("expers", "exspes"), ("res", "republicae"), ("nox", "nonus"), ("assum", "afore"),
])
def test_unique_not_attached_to_other_words(gen, lemma, stray):
    forms = {f.form for f in gen.generate(lemma, include_variants=True)}
    assert stray not in forms


@pytest.mark.parametrize("lemma,forms", [
    ("bos", {"boum", "bobus"}), ("deus", {"di", "dii", "dis", "diis"}), ("meus", {"mi"}),
    ("chelys", {"chely", "chelyn"}), ("absum", {"afore", "aforet"}), ("malo", {"mavis", "mavult"}),
    ("video", {"viden"}), ("ago", {"agatur"}), ("mensis", {"mensuum"}),
])
def test_unique_attached_to_its_own_word(gen, lemma, forms):
    got = {f.form for f in gen.generate(lemma, include_variants=True)}
    assert forms <= got


def test_rusi_is_alternate(gen):
    rusi = [f for f in gen.generate("rus", include_variants=True) if f.form == "rusi"]
    assert rusi and all(f.alternate for f in rusi)
    assert "rusi" not in {f.form for f in gen.generate("rus")}
