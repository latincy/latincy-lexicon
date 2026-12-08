"""Morphological form generator: lemma → all inflected forms.

The inverse of the Analyzer. Given a Latin lemma, looks it up in DICTLINE
to get its stems and class, then applies INFLECTS rules to generate all
inflected forms with UD feature strings.

Data source: the same ``analyzer.json`` that the Analyzer uses.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path

from latincy_lexicon.align.normalize import normalize_latin
from latincy_lexicon.analyzer import _parse_ud_morph
from latincy_lexicon.canonical import (
    SIGMATIC_CLASS,
    entry_verb_stems,
    is_participle_alternate,
    is_verb_form_alternate,
)
from latincy_lexicon.principal_parts import (
    LOWERCASE_DISPLAY_HEADWORDS,
    ius_genitive_ending,
)

# ---------------------------------------------------------------------------
# WW → UD feature mapping constants
# ---------------------------------------------------------------------------

_MOOD_MAP = {"IND": "Ind", "SUB": "Sub", "IMP": "Imp", "INF": "Inf", "PPL": "Part"}
_VOICE_MAP = {"ACTIVE": "Act", "PASSIVE": "Pass"}
_NUMBER_MAP = {"S": "Sing", "P": "Plur"}
_CASE_MAP = {
    "NOM": "Nom", "GEN": "Gen", "DAT": "Dat",
    "ACC": "Acc", "ABL": "Abl", "VOC": "Voc", "LOC": "Loc",
}
_GENDER_MAP = {"M": "Masc", "F": "Fem", "N": "Neut", "C": "Com"}
_COMPARISON_MAP = {"POS": "Pos", "COMP": "Cmp", "SUPER": "Sup"}


def _gender_compatible(rule_gender: str, entry_gender: str) -> bool:
    """Whether an INFLECTS rule's gender applies to a noun of *entry_gender*.

    Nouns have one inherent gender, so a rule tagged with a conflicting
    specific gender — e.g. the common-gender ``-es`` plural rules of the 3rd
    declension applied to a neuter noun like *carmen* — must be skipped, or it
    over-generates spurious forms (``carmines``). ``X`` (unspecified) on either
    side imposes no constraint. Common gender (``C``) and masculine/feminine
    share endings, so they are treated as mutually compatible.
    """
    if not entry_gender or entry_gender == "X":
        return True
    if not rule_gender or rule_gender == "X":
        return True
    if rule_gender == entry_gender:
        return True
    if entry_gender == "C" and rule_gender in ("M", "F"):
        return True
    if rule_gender == "C" and entry_gender in ("M", "F"):
        return True
    return False


def _build_feats(rule: dict, pos: str, entry: dict | None = None) -> str:
    """Build a UD feature string from an INFLECTS rule dict.

    Args:
        rule: An INFLECTS rule dict with WW-style keys.
        pos: The WW part-of-speech (V, VPAR, SUPINE, N, ADJ, etc.).
        entry: Optional DICTLINE entry for gender fallback (nouns).

    Returns:
        Pipe-separated UD feature string, e.g. "Mood=Ind|Number=Sing|..."
        sorted alphabetically by key.
    """
    feats: dict[str, str] = {}

    # -- Aspect (derived from tense for verbs) --
    # All perfect-system tenses (perfect, pluperfect, future-perfect) are
    # perfective. Tagging FUTP with Aspect=Perf is what keeps the future
    # perfect (amavero) distinguishable from the simple future (amabo) —
    # both map to Tense=Fut.
    tense = rule.get("tense", "X")
    if tense in ("PRES", "IMPF"):
        feats["Aspect"] = "Imp"
    elif tense in ("PERF", "PLUP", "FUTP"):
        feats["Aspect"] = "Perf"

    # -- Case --
    case_val = rule.get("case_val", "X")
    if case_val in _CASE_MAP:
        feats["Case"] = _CASE_MAP[case_val]

    # -- Gender (from rule, or fall back to entry for nouns) --
    # A noun has one inherent gender, but WW's declension rules are tagged
    # Gender=Com when they serve both masc and fem (1st decl: agricola M /
    # cura F). For nouns with a specific lexicon gender, prefer that over a
    # rule's Com tag so cura reads Fem, not Com. Genuinely common-gender
    # nouns (entry gender 'C', e.g. civis) keep Com.
    gender = rule.get("gender", "X")
    entry_gender = entry.get("gender") if entry else None
    if pos == "N" and gender == "C" and entry_gender in ("M", "F", "N"):
        feats["Gender"] = _GENDER_MAP[entry_gender]
    elif gender in _GENDER_MAP:
        feats["Gender"] = _GENDER_MAP[gender]
    elif entry and pos == "N" and entry.get("gender") in _GENDER_MAP:
        feats["Gender"] = _GENDER_MAP[entry["gender"]]

    # -- Mood (finite verbs only) --
    mood = rule.get("mood", "X")
    if mood in _MOOD_MAP and pos == "V":
        feats["Mood"] = _MOOD_MAP[mood]

    # -- Number --
    number = rule.get("number", "X")
    if number in _NUMBER_MAP:
        feats["Number"] = _NUMBER_MAP[number]

    # -- Person --
    person = rule.get("person", "0")
    if person in ("1", "2", "3"):
        feats["Person"] = person

    # -- Tense (UD mapping) --
    _tense_map = {
        "PRES": "Pres", "IMPF": "Imp", "FUT": "Fut",
        "PERF": "Past", "PLUP": "Pqp", "FUTP": "Fut",
    }
    if tense in _tense_map:
        feats["Tense"] = _tense_map[tense]

    # -- VerbForm --
    if pos == "V":
        mood_val = rule.get("mood", "X")
        if mood_val == "INF":
            feats["VerbForm"] = "Inf"
        else:
            feats["VerbForm"] = "Fin"
    elif pos == "VPAR":
        feats["VerbForm"] = "Part"
    elif pos == "SUPINE":
        feats["VerbForm"] = "Sup"

    # -- Voice --
    voice = rule.get("voice", "X")
    if voice in _VOICE_MAP:
        feats["Voice"] = _VOICE_MAP[voice]

    # -- Comparison (adjectives/adverbs) --
    comparison = rule.get("comparison", "X")
    if comparison in _COMPARISON_MAP:
        feats["Degree"] = _COMPARISON_MAP[comparison]

    # Sort by key and join
    return "|".join(f"{k}={v}" for k, v in sorted(feats.items()))


def _ud_pos(entry: dict) -> str:
    """Map a WW DICTLINE entry to a UD UPOS tag.

    Args:
        entry: A DICTLINE entry dict with 'pos' and 'verb_kind' keys.

    Returns:
        UD UPOS string (e.g. 'VERB', 'AUX', 'NOUN', 'ADJ').
    """
    pos = entry.get("pos", "")
    verb_kind = entry.get("verb_kind", "X")

    _POS_MAP = {
        "N": "NOUN",
        "ADJ": "ADJ",
        "ADV": "ADV",
        "PRON": "PRON",
        "PACK": "DET",
        "NUM": "NUM",
        "CONJ": "CCONJ",
        "PREP": "ADP",
        "INTERJ": "INTJ",
    }

    if pos in ("V", "VPAR", "SUPINE"):
        if verb_kind == "TO_BE":
            return "AUX"
        return "VERB"
    return _POS_MAP.get(pos, "X")


#: Verb classes whose participle table is keyed to the variant (VPAR W V rather
#: than VPAR W 0): eo and its compounds (6 1), volo/nolo/malo (6 2), inquam
#: (7 2). Class 5 is left out: its VPAR 5 1 rules build sum-compound
#: participles on stem2 (``abens``, ``prodens``), while WW lists the real ones
#: (``absens``, ``praesens``, ``potens``) as separate ADJ entries.
_VPAR_VARIANT_CLASSES = {6, 7}

#: Rule fields that name a verb or participle paradigm cell.
_VERB_CELL_FIELDS = ("tense", "voice", "mood", "person", "number", "case_val", "gender")


def _is_dem_entry(entry: dict) -> bool:
    """The PRON 4 2 entry (``idem``): DICTLINE stores it as the stem of ``is``
    with INFLECTS endings that only stand with the tackon ``-dem`` (ADDONS.LAT;
    ``un`` + ``dem`` = ``eundem``, ``orun`` + ``dem`` = ``eorundem``). The
    generator adds the ``-dem``, so ``idem`` gets its own paradigm."""
    return (
        entry.get("pos") == "PRON"
        and (entry.get("decl_which"), entry.get("decl_var")) == (4, 2)
    )


#: Tackons that make a compound pronoun's paradigm (ADDONS.LAT PACKONs). `-cum`
#: (`quocum`) is left out: it is a preposition on a few ablatives, not a paradigm.
_PACK_TACKONS = frozenset({
    "dam", "que", "quam", "cumque", "cunque", "libet", "lubet", "vis", "piam",
    "nam",
})
#: Spelling variants of a tackon: their forms are alternates (`quilubet`).
_VARIANT_TACKONS = frozenset({"cunque", "lubet"})
#: Compound pronouns the build adds a PRON lexicon entry for, with the compound
#: itself as stem (`build._PACKON_PRONOUNS`). Their forms come from DICTLINE's
#: PACK entries, not from that stem (`quidam` + `em`).
_COMPOUND_PRONOUN_STEMS = frozenset({
    "quisquam", "quisque", "quidam", "quispiam", "quilibet", "quiuis",
    "quicumque",
})


def _pack_tackon(entry: dict) -> str:
    """The tackon a PACK entry's forms take (`dam` for `quidam`), or ``""``."""
    if entry.get("pos") != "PACK":
        return ""
    tackon = entry.get("tackon") or ""
    return tackon if tackon in _PACK_TACKONS else ""


def _is_compound_stub(entry: dict) -> bool:
    """The build's PRON entry for a compound pronoun (stem = the compound)."""
    return (
        entry.get("pos") == "PRON"
        and entry.get("stem2") == "zzz"
        and normalize_latin(entry.get("stem1") or "") in _COMPOUND_PRONOUN_STEMS
    )


def _join_tackon(form: str, tackon: str) -> str:
    """`quem` + `dam` = `quendam`: INFLECTS leaves the m → n before `-dam` to
    the program ("handled in algorithm")."""
    if tackon == "dam" and form.endswith("m"):
        form = form[:-1] + "n"
    return form + tackon


def _entry_has_pos(entry: dict, pos: str) -> bool:
    """POS filter for ``generate``: a PACK entry is a pronoun."""
    return entry["pos"] == pos or (pos == "PRON" and entry["pos"] == "PACK")


_FINITE_MOODS = ("IND", "SUB", "IMP")
_PRES_SYS = ("PRES", "IMPF", "FUT")
_PERF_SYS = ("PERF", "PLUP", "FUTP")


def _verb_kind_allows(entry: dict, rule: dict) -> bool:
    """Whether WORDS accepts a V rule for *entry*'s verb kind.

    INFLECTS is keyed by conjugation only, so its rules give every verb a full
    active and passive. WORDS filters them by DICTLINE verb kind
    (``Allowed_Stem``, ``words_engine-list_sweep.adb``); this ports those
    checks, and rejected forms are not generated:

    - DEP: no active indicative, subjunctive, imperative or infinitive, except
      the future active infinitive (``hortat``, ``seque``, ``hortare`` inf.).
    - SEMIDEP: no present-system passive and no perfect-system active
      (``audetur``, ``ausi``). WORDS checks only the indicative, subjunctive
      and imperative; the infinitive is checked here too, so the present
      passive and perfect active infinitives are dropped (``auderi``,
      ``gauderi``, ``ausisse``: the perfect is ``ausus esse``) and the
      present active infinitive is kept (``audere``, and ``fieri``, which WW
      codes active).
    - IMPERS: 3rd person only (``pluis``). WORDS also rejects the infinitive
      (person 0); it is kept here (``pluere``, ``oportere``).
    """
    kind = entry.get("verb_kind")
    voice, mood, tense = rule.get("voice"), rule.get("mood"), rule.get("tense")
    if kind == "DEP":
        if voice == "ACTIVE" and mood == "INF" and tense == "FUT":
            return True
        return not (voice == "ACTIVE" and mood in (*_FINITE_MOODS, "INF"))
    if kind == "SEMIDEP" and mood in (*_FINITE_MOODS, "INF"):
        return not (
            (voice == "PASSIVE" and tense in _PRES_SYS)
            or (voice == "ACTIVE" and tense in _PERF_SYS)
        )
    if kind == "IMPERS" and mood != "INF":
        return str(rule.get("person")) == "3"
    return True


def _verb_cell(rule: dict) -> tuple:
    return tuple(rule.get(k) for k in _VERB_CELL_FIELDS)


def _clean_first(forms: list["Form"]) -> list["Form"]:
    """Within each cell (same UPOS + feats), list non-alternate forms first.

    Cells keep their positions; only the forms inside a multi-form cell are
    reordered (stably), so "first form of a cell" is always a clean one when
    the cell has one.
    """
    positions: dict[tuple[str, str], list[int]] = {}
    for i, f in enumerate(forms):
        positions.setdefault((f.upos, f.feats), []).append(i)
    out = list(forms)
    for idxs in positions.values():
        if len(idxs) > 1:
            cell = sorted((forms[i] for i in idxs), key=lambda f: f.alternate)
            for i, f in zip(idxs, cell):
                out[i] = f
    return out


def _freq_rank(entry: dict) -> int:
    """WW frequency code → rank (lower is more frequent; unknown sorts last)."""
    freq = entry.get("freq") or ""
    return "ABCDEFINM".index(freq) if len(freq) == 1 and freq in "ABCDEFINM" else 9


# INFLECTS noun variants for "Greek" declensions (N 1 6-8, 2 6-9, 3 6-9).
_GREEK_NOUN_DECL: frozenset[tuple[int, int]] = frozenset(
    {(1, 6), (1, 7), (1, 8), (2, 6), (2, 7), (2, 8), (2, 9),
     (3, 6), (3, 7), (3, 8), (3, 9)}
)


def _is_greek_noun(entry: dict) -> bool:
    """True if *entry* is a noun in one of WW's Greek declension variants."""
    return entry["pos"] == "N" and (
        (entry.get("decl_which"), entry.get("decl_var")) in _GREEK_NOUN_DECL
    )


def _first_sense(entry: dict) -> str:
    """An entry's meaning up to the first ``;`` (lowercased, trimmed)."""
    return (entry.get("meaning") or "").split(";")[0].strip().lower()


def _is_proper_entry(entry: dict) -> bool:
    """True if the entry's first real stem is capitalized (a proper name or
    adjective), except the WW-capitalized common nouns in
    ``LOWERCASE_DISPLAY_HEADWORDS`` (``deus``, stem ``De``)."""
    for i in (1, 2, 3, 4):
        stem = entry.get(f"stem{i}") or ""
        if stem and stem != "zzz":
            return (
                stem[:1].isupper()
                and (entry.get("stem1"), entry["pos"]) not in LOWERCASE_DISPLAY_HEADWORDS
            )
    return False


def _drop_fake_comparatives(forms: list["Form"]) -> list["Form"]:
    """Drop synthetic Degree=Cmp/Sup rows that don't actually compare.

    WW emits comparative/superlative rows for every adjective and adverb,
    even non-gradable ones (``cum`` → a spurious ``cumius``/``cum`` Cmp). A
    Cmp/Sup form whose surface also occurs with a positive or degree-less
    reading of the same UPOS is not a real comparison and is removed; genuine
    comparatives (``celerius`` ≠ ``celeriter``) keep distinct surfaces and
    survive.
    """
    bare_or_pos = {
        (f.upos, f.form)
        for f in forms
        if "Degree=Cmp" not in f.feats and "Degree=Sup" not in f.feats
    }
    out = []
    for f in forms:
        is_cmp_sup = "Degree=Cmp" in f.feats or "Degree=Sup" in f.feats
        if is_cmp_sup and (f.upos, f.form) in bare_or_pos:
            continue
        out.append(f)
    return out


@dataclass
class Form:
    """A single generated inflected form.

    ``alternate`` marks a form that is real Latin but not part of the
    canonical textbook paradigm — Plautine sigmatic forms (``amasso``),
    archaic infinitives (``amarier``), wrong-stem homonym artifacts, and
    similar. ``generate()`` drops these by default; pass
    ``include_variants=True`` for the exhaustive set (NLP coverage).
    """
    form: str
    lemma: str
    upos: str
    feats: str
    alternate: bool = False


# ---------------------------------------------------------------------------
# Pedagogical paradigm sort order
# ---------------------------------------------------------------------------

# Traditional Latin paradigm orderings — used when ``Generator.generate(...)``
# is called with ``sort="paradigm"`` to produce human-readable output rather
# than the inflection-rule traversal order that comes out by default.

_CASE_ORDER = {"Nom": 0, "Gen": 1, "Dat": 2, "Acc": 3, "Abl": 4, "Voc": 5, "Loc": 6}
_NUMBER_ORDER = {"Sing": 0, "Plur": 1}
_GENDER_ORDER = {"Masc": 0, "Fem": 1, "Neut": 2, "Com": 3}
_DEGREE_ORDER = {"Pos": 0, "Cmp": 1, "Sup": 2}
_TENSE_ORDER = {
    "Pres": 0, "Imp": 1, "Fut": 2, "Past": 3, "Pqp": 4, "FutPerf": 5,
}
_MOOD_ORDER = {"Ind": 0, "Sub": 1, "Imp": 2, "Inf": 3, "Part": 4}
_VOICE_ORDER = {"Act": 0, "Pass": 1, "Mid": 2}
_PERSON_ORDER = {"1": 0, "2": 1, "3": 2, "0": 3}
_VERBFORM_ORDER = {"Fin": 0, "Inf": 1, "Part": 2, "Sup": 3, "Ger": 4, "Gdv": 5}

_NOUN_UPOS = {"NOUN", "PROPN"}
_ADJECTIVAL_UPOS = {"ADJ", "PRON", "DET", "NUM"}
_VERBAL_UPOS = {"VERB", "AUX"}


def _paradigm_sort_key(form: "Form") -> tuple:
    """Return a sort key that orders forms in pedagogical paradigm order.

    For **nouns** (NOUN, PROPN): number → case → gender. Nouns have one
    inherent gender, so sorting by gender first would split a single
    paradigm into multiple gender-tagged sub-blocks (a WW data-tagging
    artifact where some rules emit Gender=Masc and others emit Gender=Com
    for the same lemma). Sorting by number+case keeps the textbook reading
    sequence nom→gen→dat→acc→abl→voc, sing first then plur, with gender
    only as a tiebreaker for genuinely-ambiguous forms.

    For **adjectivals** (ADJ, PRON, DET, NUM): degree → gender → number
    → case. Gender IS the primary axis here because adjective paradigms
    are traditionally presented as masculine paradigm, then feminine
    paradigm, then neuter paradigm.

    For **verbals** (VERB, AUX): verbform → mood → voice → tense → number
    → person → case/gender (for participles). Standard textbook order
    1sg/2sg/3sg/1pl/2pl/3pl reads sing-before-plur with person inner.

    Unknown features sort to the end (sentinel value 9).
    """
    feats = _parse_ud_morph(form.feats)
    upos = form.upos

    if upos in _NOUN_UPOS:
        return (
            0,  # nominals before verbals
            _NUMBER_ORDER.get(feats.get("Number", ""), 9),
            _CASE_ORDER.get(feats.get("Case", ""), 9),
            _GENDER_ORDER.get(feats.get("Gender", ""), 9),
            form.form,
        )
    if upos in _ADJECTIVAL_UPOS:
        return (
            0,  # nominals before verbals
            _DEGREE_ORDER.get(feats.get("Degree", "Pos"), 9),
            _GENDER_ORDER.get(feats.get("Gender", ""), 9),
            _NUMBER_ORDER.get(feats.get("Number", ""), 9),
            _CASE_ORDER.get(feats.get("Case", ""), 9),
            form.form,
        )
    if upos in _VERBAL_UPOS:
        return (
            1,
            _VERBFORM_ORDER.get(feats.get("VerbForm", ""), 9),
            _MOOD_ORDER.get(feats.get("Mood", ""), 9),
            _VOICE_ORDER.get(feats.get("Voice", ""), 9),
            _TENSE_ORDER.get(feats.get("Tense", ""), 9),
            # Number outer, Person inner: traditional Latin reading order is
            # 1sg, 2sg, 3sg, 1pl, 2pl, 3pl (sing column completes before plur).
            _NUMBER_ORDER.get(feats.get("Number", ""), 9),
            _PERSON_ORDER.get(feats.get("Person", ""), 9),
            _CASE_ORDER.get(feats.get("Case", ""), 9),
            _GENDER_ORDER.get(feats.get("Gender", ""), 9),
            form.form,
        )
    return (2, form.form)


class Generator:
    """Generate all inflected forms of a Latin lemma.

    Uses the same DICTLINE + INFLECTS data as the Analyzer, but in reverse:
    look up lemma → get stems → apply matching inflection rules → emit forms.

    Load from JSON (same file as Analyzer)::

        gen = Generator.from_json("data/json/analyzer.json")
        forms = gen.generate("amo")
    """

    def __init__(
        self,
        entries: list[dict],
        inflections: list[dict],
        uniques: list[dict],
        headwords: dict[int, str],
    ) -> None:
        self._entries = entries
        self._inflections = inflections
        self._uniques = uniques
        self._headwords = headwords
        self._build_caches()

    @classmethod
    def from_json(cls, path: str | Path) -> "Generator":
        """Load generator from analyzer.json."""
        with open(path) as f:
            return cls.from_payload(json.load(f))

    @classmethod
    def from_payload(cls, data: dict) -> "Generator":
        """Build from an analyzer payload (``analyzer.json`` content, or the
        in-memory payload :func:`~latincy_lexicon.build.build_generator` uses)."""
        return cls(
            entries=data["entries"],
            inflections=data["inflections"],
            uniques=data["uniques"],
            headwords={int(k): v for k, v in data["headwords"].items()},
        )

    # Manual overrides for UNIQUE forms where prefix-based resolution
    # picks the wrong (or too narrow) source lemma, or where the form is
    # an orphan idiom that should not be sprayed across the fallback class.
    # Each entry maps a (form, pos, decl_which, decl_var) tuple to the set
    # of lemma headwords that should claim the unique; an empty list means
    # "drop this unique entirely". Resolved to entry IDs at load time.
    _UNIQUE_LEMMA_OVERRIDES: dict[tuple, list[str]] = {
        # vult/vultis are the standard 3sg/2pl present indicative of volo,
        # but the prefix matcher prefers the rare same-class alt vulo (stem
        # 'vul') over volo (stems 'vol', 'vel', 'volu'). Attach to both.
        ("vult", "V", 6, 2): ["volo", "vulo"],
        ("vultis", "V", 6, 2): ["volo", "vulo"],
        # vis (2sg present indicative of volo) shares no 2-char prefix with
        # any V 6 2 stem, so it would otherwise fall through unrestricted.
        ("vis", "V", 6, 2): ["volo"],
        # Orphan idioms: drop entirely rather than spraying across the class.
        # ``necessest`` is a contraction of ``necesse est`` (it is necessary),
        # not a true form of any single esse compound. Without this override
        # it appears as a 3sg present in sum, absum, possum, prosum, etc.
        ("necessest", "V", 5, 1): [],
        # ``memento``/``mementote`` are future imperatives of ``memini``
        # (perfect-only defective; its DICTLINE entry has a ``zzz`` present
        # stem). Stored under V 0 0, they would cascade to every verb's paradigm
        # via the fallback, so bind them explicitly to ``memini`` (POS-matched;
        # the by-source index attaches them to memini's entry despite the V 0 0
        # vs V 2 1 class mismatch).
        ("memento", "V", 0, 0): ["memini"],
        ("mementote", "V", 0, 0): ["memini"],
        # ``iusiurandum`` (an oath) declines BOTH halves — nom iusiurandum,
        # gen iurisiurandi, abl iureiurando — so its forms share no usable
        # stem prefix and prefix resolution orphans them, cascading into every
        # N 2 1 noun (``deus``, ``amicus``, …). They are stored N 2 1 but the
        # DICTLINE entry ``jusjurand`` is N 2 2, so bind them explicitly to the
        # ``iusiurandum`` lemma (POS-matched across the class mismatch).
        ("iusiurandum", "N", 2, 1): ["iusiurandum"],
        ("iurisiurandi", "N", 2, 1): ["iusiurandum"],
        ("iureiurando", "N", 2, 1): ["iusiurandum"],
        # Pronoun uniques. Prefix matching bound these to every `qu` stem, so
        # `qui`, `quis` and `aliquis` listed `quemquem`, `quippiam`,
        # `unusquisque`. Each goes to its own lemma; `quisquis` and
        # `unusquisque` have no DICTLINE entry and are generated from their
        # uniques alone (see ``_unique_only_forms``).
        ("quisquis", "PRON", 1, 2): ["quisquis"],
        ("quidquid", "PRON", 1, 6): ["quisquis"],
        ("quicquid", "PRON", 1, 6): ["quisquis"],
        ("quodquod", "PRON", 1, 7): ["quisquis"],
        ("quemquem", "PRON", 1, 0): ["quisquis"],
        ("quoquo", "PRON", 1, 0): ["quisquis"],
        ("quicquam", "PRON", 1, 6): ["quisquam"],
        ("quippiam", "PRON", 1, 0): ["quispiam"],
        ("unusquisque", "PRON", 1, 0): ["unusquisque"],
        ("uniuscuiusque", "PRON", 1, 0): ["unusquisque"],
        ("unicuique", "PRON", 1, 0): ["unusquisque"],
        # `chodchod` (Vulgate, Ezek. 27:16, a gem) is coded PRON 1 7 "whatever".
        ("chodchod", "PRON", 1, 7): [],
        # `ec` "(h)(a)ec" belongs to hic, not to every PRON 3 1 entry (istic).
        ("ec", "PRON", 3, 1): ["hic"],
    }

    #: Uniques that are not generated: UNIQUES.LAT codes `uniuscuiusque` as
    #: ACC S M as well as GEN (the accusative is `unumquemque`).
    _UNIQUE_DROPS: frozenset[tuple[str, str, str]] = frozenset({
        ("uniuscuiusque", "PRON", "ACC"),
    })
    #: Uniques that are alternates: UNIQUES.LAT marks `ec` age E (early).
    _UNIQUE_ALTERNATES: frozenset[tuple[str, str]] = frozenset({("ec", "PRON")})

    def _build_caches(self) -> None:
        """Build lookup structures for generation."""
        # Lemma → list of DICTLINE entries
        self._lemma_index: dict[str, list[dict]] = {}
        for entry in self._entries:
            eid = entry["id"]
            hw = self._headwords.get(eid)
            if hw:
                self._lemma_index.setdefault(normalize_latin(hw), []).append(entry)

        # (pos, decl_which, decl_var) → list of inflection rules
        self._rules: dict[tuple, list[dict]] = {}
        for rule in self._inflections:
            key = (rule["pos"], rule["decl_which"], rule["decl_var"])
            self._rules.setdefault(key, []).append(rule)

        # (pos, decl_which, decl_var) → list of DICTLINE entries (for UNIQUES resolution)
        entries_by_class: dict[tuple, list[dict]] = {}
        for entry in self._entries:
            k = (entry["pos"], entry["decl_which"], entry["decl_var"])
            entries_by_class.setdefault(k, []).append(entry)

        # (pos, decl_which, decl_var) → list of UNIQUES dicts, plus a
        # supplementary entry_id → UNIQUES index. The class index is how a
        # lemma's own-class uniques are found; the by-source index lets a unique
        # attach to the entry it *resolved* to even when its declared class
        # differs — e.g. ``iusiurandum`` is stored ``N 2 1`` but binds to
        # ``jusjurand`` (``N 2 2``), so generating that entry must still surface
        # the unique despite the class mismatch.
        self._uniques_index: dict[tuple, list[dict]] = {}
        self._uniques_by_source: dict[int, list[dict]] = {}
        # normalized lemma → uniques of a lemma with no DICTLINE entry
        self._unique_only: dict[str, list[dict]] = {}
        for u in self._uniques:
            if (u["form"], u["pos"], u.get("case_val")) in self._UNIQUE_DROPS:
                continue
            key = (u["pos"], u.get("decl_which", 0), u.get("decl_var", 0))
            self._uniques_index.setdefault(key, []).append(u)
            # Resolve which DICTLINE entry/entries this UNIQUE belongs to.
            # Manual overrides take precedence; otherwise fall back to prefix
            # matching against same-class stems.
            override_key = (u["form"], *key)
            override_lemmas = self._UNIQUE_LEMMA_OVERRIDES.get(override_key)
            if override_lemmas is not None:
                # Match named lemma(s) by POS only, not the unique's declared
                # class — the override exists precisely for uniques whose stored
                # class is wrong (e.g. ``iusiurandum`` is stored N 2 1 but its
                # entry ``jusjurand`` is N 2 2). The lemma headword is the real
                # selector; the lemma_index lookup already pins the exact entry.
                # When the named lemma has entries in the unique's own class,
                # bind to those only: ``vult`` (V 6 2) belongs to volo "wish",
                # not to its homograph volo "fly" (V 1 1).
                named = [
                    e
                    for lemma in override_lemmas
                    for e in self._lemma_index.get(normalize_latin(lemma), [])
                    if e["pos"] == key[0]
                ]
                same_class = [
                    e for e in named
                    if (e["decl_which"], e["decl_var"]) == (key[1], key[2])
                ]
                u["_source_entry_ids"] = {e["id"] for e in (same_class or named)}
                if not named:
                    for lemma in override_lemmas:
                        self._unique_only.setdefault(
                            normalize_latin(lemma), []
                        ).append(u)
            else:
                u["_source_entry_ids"] = self._resolve_unique_source(u, entries_by_class)
            # Index by resolved source entry id (skip orphans with None).
            for eid in (u["_source_entry_ids"] or ()):
                self._uniques_by_source.setdefault(eid, []).append(u)

    @staticmethod
    def _resolve_unique_source(
        unique: dict, entries_by_class: dict[tuple, list[dict]],
    ) -> set[int] | None:
        """Find DICTLINE entries that a UNIQUE form most likely belongs to.

        Uses common-prefix matching between the unique's surface form and each
        candidate entry's stems. Returns the set of entry IDs whose stems share
        at least one character of prefix with the form (within the most
        specific class that has any matches), or ``None`` if no entry shares
        any prefix (orphan forms like ``necessest`` then fall through to all
        matching classes — preserving legacy behavior).

        Permissive multi-attach matters because a unique form like ``vult``
        could be the inflection of multiple semantically-overlapping lemmas
        in the same morphological class (here ``volo`` and the rare alt
        ``vulo``). Attaching to *all* entries with any prefix overlap keeps
        common forms attached to common lemmas while still excluding
        unrelated lemmas like ``malo``/``nolo`` which share no prefix at all.
        """
        form = unique["form"]
        u_pos = unique["pos"]
        u_dw = unique.get("decl_which", 0)
        u_dv = unique.get("decl_var", 0)

        matched_ids: set[int] = set()

        # Require a 2-char prefix overlap to claim a unique. 1-char is too
        # permissive (every 'r-' word matches every other 'r-' word) and
        # full longest-match is too strict (loses common forms like ``vult``
        # to obscure same-class lemmas like ``vulo``). Two characters is the
        # sweet spot: ``bo`` separates ``bos`` from ``bestia``, ``vo``/``vu``
        # both attach ``vult`` to volo and vulo, but ``ru`` keeps ``rusi``
        # away from ``rex``.
        min_prefix = 2

        for cls_key in [(u_pos, u_dw, u_dv), (u_pos, u_dw, 0), (u_pos, 0, 0)]:
            for entry in entries_by_class.get(cls_key, []):
                for si in (1, 2, 3, 4):
                    stem = entry.get(f"stem{si}", "")
                    if not stem or stem == "zzz":
                        continue
                    # For stems shorter than min_prefix, require the whole
                    # stem to be a prefix of the form (covers single-letter
                    # stems like sum's "s").
                    target = min(min_prefix, len(stem))
                    if (
                        len(form) >= target
                        and len(stem) >= target
                        and stem[:target] == form[:target]
                    ):
                        matched_ids.add(entry["id"])
                        break
            if matched_ids:
                break  # Stop cascading once we have matches in a more specific class

        return matched_ids if matched_ids else None

    def lookup(self, lemma: str) -> list[dict]:
        """Look up DICTLINE entries for a lemma.

        Args:
            lemma: Citation form (e.g. "amo", "rex", "sum").

        Returns:
            List of matching DICTLINE entry dicts.
        """
        return list(self._lemma_index.get(normalize_latin(lemma), []))

    # ------------------------------------------------------------------
    # Generation
    # ------------------------------------------------------------------

    def generate(
        self,
        lemma: str,
        *,
        pos: str | None = None,
        sort: str = "ud",
        include_variants: bool = False,
        attested: str | None = None,
        proper: bool | None = None,
    ) -> list[Form]:
        """Generate all inflected forms of *lemma*.

        Looks up the lemma in DICTLINE, then applies every matching
        INFLECTS rule to produce Form objects with UD features.

        Args:
            lemma: Citation form (e.g. "amo", "rex", "sum").
            pos: Optional WW POS filter ("V", "N", "ADJ", etc.).
            sort: Output ordering. ``"ud"`` (default) preserves the
                inflection-rule traversal order — best for downstream NLP
                code that filters by feats. ``"paradigm"`` re-orders forms
                by traditional Latin pedagogical sequence (nom→gen→dat
                →acc→abl→voc for nouns, present→imperfect→future for
                verbs, etc.) — best for human-readable display.
            include_variants: When ``False`` (default) the clean textbook
                paradigm is returned — forms flagged ``Form.alternate`` are
                filtered out. These are real Latin but not part of the
                canonical paradigm: archaic/rare nominal forms (``puellabus``),
                redundant frequency siblings (``regium``), proper-noun-sense
                artifacts (deity ``Deus`` under common ``deus``), and verb
                alternates (Plautine ``amasso``, archaic infinitive ``amarier``).
                Set ``True`` to recover the full exhaustive set — best for NLP
                consumers (form→lemma coverage) that want every attested form.
                Within a cell, non-alternate forms are always listed first.
            attested: Optional surface form seen in a text. When given, only
                the entries of *lemma* that generate it are used — this picks
                one homograph (``pario`` "bear" vs "settle a debt") by its
                attested form. Matching is case-, i/j- and u/v-insensitive. If
                no entry generates it as a clean form (an alternate such as
                ``capso`` belongs to the whole lemma), all entries are used.
            proper: ``True`` uses only the lemma's capitalized entries (proper
                names and adjectives: ``Lucius`` praenomen), ``False`` only its
                lowercase ones (``lucius`` "pike"); ``None`` (default) uses
                both. If no entry of the requested kind exists, all entries
                are used. ``deus`` (stem ``De``) counts as lowercase.

        Returns:
            List of Form dataclass instances, one per inflected form.
        """
        if sort not in ("ud", "paradigm"):
            raise ValueError(f"sort must be 'ud' or 'paradigm', got {sort!r}")

        entries = self.lookup(lemma)
        if not entries:
            return self._finish(
                self._unique_only_forms(lemma, pos), sort, include_variants,
            )
        if pos:
            entries = [e for e in entries if _entry_has_pos(e, pos)]
        if proper is not None:
            kept = [e for e in entries if _is_proper_entry(e) is proper]
            if kept:
                entries = kept
        cache: dict[int, list[Form]] = {}
        if attested is not None:
            target = normalize_latin(attested)
            hits = [
                e for e in entries
                if any(
                    normalize_latin(f.form) == target and not f.alternate
                    for f in self._generate_entries([e], lemma, cache)
                )
            ]
            # An entry stands for its lexeme: keep the same-sense siblings it
            # duplicates or is duplicated by (adsto's archaic entry, which alone
            # supplies adstaturus, with the classical one).
            if hits:
                entries = [
                    e for e in entries
                    if any(
                        e is h or (e["pos"] == h["pos"]
                                   and _first_sense(e) == _first_sense(h))
                        for h in hits
                    )
                ]
        return self._finish(
            self._generate_entries(entries, lemma, cache), sort, include_variants,
        )

    def generate_entry(
        self,
        entry: dict,
        lemma: str,
        *,
        sort: str = "ud",
        include_variants: bool = False,
    ) -> list[Form]:
        """Generate the forms of one DICTLINE *entry* (from :meth:`lookup`).

        Use this to keep homographs apart — :meth:`generate` merges every entry
        of a lemma. Output is post-processed exactly as in :meth:`generate`
        (UNIQUES attached, ``alternate`` filtering, ``sort``). An entry's
        ``alternate`` status is judged against the lemma's other entries, so a
        rare duplicate entry (``eo`` V 1 1) still yields only alternates.
        """
        if sort not in ("ud", "paradigm"):
            raise ValueError(f"sort must be 'ud' or 'paradigm', got {sort!r}")
        return self._finish(
            self._generate_entries([entry], lemma), sort, include_variants,
        )

    def _shadowed_entry_ids(self, lemma: str) -> dict[int, list[dict]]:
        """Ids of *lemma*'s entries that duplicate a more frequent sibling.

        An entry is shadowed when it is period-specific (``age`` not ``X``) and
        a sibling of the same POS with the same first sense (meaning text up to
        the first ``;``) has a higher frequency code: WW's medieval ``eo`` V 1 1
        (freq F, age F → ``eat``, ``eare``) behind the classical V 6 1 (freq A),
        or archaic ``arfuit`` beside ``adfuit``. A noun in a Greek declension
        and one in a Latin declension never shadow each other: both are good
        Latin (``aspides`` / ``aspidas``), and WW's freq code does not choose
        between them. An entry an override marks ``shadowed`` is shadowed by
        its unmarked same-POS, same-first-sense siblings whatever its age and
        freq (``deguno`` V 1 1 behind V 3 1, OVR-008). Returns
        ``{id: shadowing siblings}``; a shadowed entry's form is an alternate
        in the cells those siblings fill (see :meth:`_generate_entries`).
        """
        entries = self._lemma_index.get(normalize_latin(lemma), [])
        out: dict[int, list[dict]] = {}
        for e in entries:
            if e.get("shadowed"):
                sense = _first_sense(e)
                over = [
                    s for s in entries
                    if s is not e and not s.get("shadowed")
                    and s["pos"] == e["pos"] and _first_sense(s) == sense
                ]
                if over:
                    out[e["id"]] = over
                continue
            if e.get("age", "X") == "X":
                continue
            sense = _first_sense(e)
            over = [
                s for s in entries
                if s is not e
                and s["pos"] == e["pos"]
                and _first_sense(s) == sense
                and _freq_rank(s) < _freq_rank(e)
                and _is_greek_noun(s) == _is_greek_noun(e)
            ]
            if over:
                out[e["id"]] = over
        return out

    def _entry_forms(
        self, entry: dict, lemma: str, cache: dict[int, list[Form]],
    ) -> list[Form]:
        """Non-empty forms of *entry*, memoized in *cache* by entry id."""
        forms = cache.get(entry["id"])
        if forms is None:
            forms = [
                f for f in self._generate_entry(entry, lemma)
                if f.form  # drop empty-surface forms (indeclinables)
            ]
            if _is_dem_entry(entry):
                forms = [replace(f, form=f.form + "dem") for f in forms]
            tackon = _pack_tackon(entry)
            if tackon:
                variant = tackon in _VARIANT_TACKONS
                forms = [
                    replace(
                        f, form=_join_tackon(f.form, tackon),
                        alternate=f.alternate or variant,
                    )
                    for f in forms
                ]
            cache[entry["id"]] = forms
        return forms

    def _generate_entries(
        self,
        entries: list[dict],
        lemma: str,
        cache: dict[int, list[Form]] | None = None,
    ) -> list[Form]:
        """Forms of *entries* (plus their UNIQUES), deduplicated by (form, feats).

        A duplicate that is canonical in any entry is canonical: the merged form
        keeps ``alternate=False`` if any contributing entry produced it clean.
        A shadowed entry's form is an alternate where a shadowing sibling has a
        clean form for the same cell; cells only it fills stay as generated
        (``adsto``'s archaic entry supplies ``adstaturus``, the classical one
        has no supine stem). *cache* memoizes per-entry forms across calls.
        """
        if cache is None:
            cache = {}
        shadowed = self._shadowed_entry_ids(lemma)
        all_forms: list[Form] = []
        index: dict[tuple[str, str], int] = {}

        def add(f: Form) -> None:
            # Copy on write: forms may come from *cache*, so never mutate one.
            key = (f.form, f.feats)
            i = index.get(key)
            if i is None:
                index[key] = len(all_forms)
                all_forms.append(f)
            elif all_forms[i].alternate and not f.alternate:
                all_forms[i] = replace(all_forms[i], alternate=False)

        for entry in entries:
            over = shadowed.get(entry["id"])
            filled = {
                f.feats
                for s in over or ()
                for f in self._entry_forms(s, lemma, cache)
                if not f.alternate
            }
            for f in self._entry_forms(entry, lemma, cache):
                if not f.alternate and f.feats in filled:
                    f = replace(f, alternate=True)
                add(f)

        # Add matching UNIQUES (irregular forms sharing POS + decl class)
        # Track which class keys to search plus the entry for UPOS resolution
        matched_classes: dict[tuple, dict] = {}
        for entry in entries:
            epos = entry["pos"]
            dw = entry["decl_which"]
            dv = entry["decl_var"]
            # Collect all class keys that could match (same cascade as rules)
            # Keep the first entry per key for verb_kind resolution
            for k in [(epos, dw, dv), (epos, dw, 0), (epos, 0, 0)]:
                if k not in matched_classes:
                    matched_classes[k] = entry

        # Build set of entry IDs for this lemma to filter UNIQUES against
        lemma_entry_ids = {e["id"] for e in entries}

        for cls_key, ref_entry in matched_classes.items():
            for u in self._uniques_index.get(cls_key, []):
                # Skip if this UNIQUE is bound to specific source entries
                # and none of them are in the current lemma's entries.
                # ``_source_entry_ids`` is None for unresolved/orphan uniques
                # which fall through to all matching classes (legacy behavior).
                source_ids = u.get("_source_entry_ids")
                if source_ids is not None and not (source_ids & lemma_entry_ids):
                    continue
                upos = _ud_pos(ref_entry)
                if not u["form"]:
                    continue
                add(self._unique_form(u, lemma, upos))

        # Attach UNIQUES bound to this lemma's entries by resolved source id,
        # regardless of their declared class. Covers cross-class-labelled
        # uniques (e.g. ``iusiurandum`` stored N 2 1 but bound to ``jusjurand``
        # N 2 2) that the class-keyed loop above cannot reach.
        for entry in entries:
            for u in self._uniques_by_source.get(entry["id"], []):
                if not u["form"]:
                    continue
                add(self._unique_form(u, lemma, _ud_pos(entry)))

        return all_forms

    def _unique_form(self, unique: dict, lemma: str, upos: str) -> Form:
        """The Form of one UNIQUES line."""
        return Form(
            form=unique["form"], lemma=lemma, upos=upos,
            feats=_build_feats(unique, unique["pos"]),
            alternate=(unique["form"], unique["pos"]) in self._UNIQUE_ALTERNATES,
        )

    def _unique_only_forms(self, lemma: str, pos: str | None) -> list[Form]:
        """Forms of a lemma that exists only in UNIQUES.LAT (``quisquis``,
        ``unusquisque``): its uniques, bound by ``_UNIQUE_LEMMA_OVERRIDES``."""
        forms: list[Form] = []
        seen: set[tuple[str, str]] = set()
        for u in self._unique_only.get(normalize_latin(lemma), []):
            if pos and u["pos"] != pos:
                continue
            f = self._unique_form(u, lemma, _ud_pos({"pos": u["pos"]}))
            if f.form and (f.form, f.feats) not in seen:
                seen.add((f.form, f.feats))
                forms.append(f)
        return forms

    @staticmethod
    def _finish(
        forms: list[Form], sort: str, include_variants: bool,
    ) -> list[Form]:
        """Shared post-processing: drop fake comparatives, filter, sort."""
        forms = _drop_fake_comparatives(forms)
        if not include_variants:
            forms = [f for f in forms if not f.alternate]
        if sort == "paradigm":
            forms.sort(key=_paradigm_sort_key)
        return _clean_first(forms)

    def _generate_entry(self, entry: dict, lemma: str) -> list[Form]:
        """Generate all forms for a single DICTLINE entry.

        For verbs, this includes:
        - V rules (class-specific + generic V 0.0)
        - VPAR rules (class-specific + generic VPAR 0.0 for PPP)
        - SUPINE rules (always generic SUPINE 0.0)
        """
        if entry["pos"] == "PACK":
            # A compound pronoun's PACK entry (stems `qu` / `cu`) inflects by the
            # PRON 1 x rules; ``_entry_forms`` adds the tackon.
            if not _pack_tackon(entry):
                return []
            entry = {**entry, "pos": "PRON"}
        elif _is_compound_stub(entry):
            return []
        pos = entry["pos"]
        upos = _ud_pos(entry)
        forms: list[Form] = []

        # Get the stems as a dict keyed by stem_key (1-4)
        stems = {
            1: entry.get("stem1", ""),
            2: entry.get("stem2", ""),
            3: entry.get("stem3", ""),
            4: entry.get("stem4", ""),
        }

        if pos == "V":
            # Reconstruct the entry's canonical stems once, from its WW class,
            # to flag wrong-stem and wrong-ending forms as alternates.
            pres_stem, perf_stem, conj, has_ppp, sup_stem, third_io = (
                entry_verb_stems(entry)
            )
            # Class 8 is WW's parallel sigmatic paradigm (amasso, capso): all
            # of its forms are alternates.
            sigmatic = entry.get("decl_which") == SIGMATIC_CLASS
            # possum (V 5 2) has no future infinitive: the class-5 rule
            # `fore` on stem2 gives `potfore`.
            no_fut_inf = (entry.get("decl_which"), entry.get("decl_var")) == (5, 2)
            # facio and its compounds that keep -facio (patefacio, calefacio)
            # take their present-system passive from fio (fit, patefieri); the
            # regular 3rd-io passive (facitur, faci) is an alternate. The
            # perfect passive (factus) and gerundive (faciendus) are not
            # affected; prefix compounds in -ficio (conficior) are untouched.
            fio_passive = (
                (entry.get("stem1") or "").endswith("faci")
                and (entry.get("decl_which"), entry.get("decl_var")) == (3, 1)
                and entry.get("verb_kind") != "SEMIDEP"
            )

            def has_stem(rule: dict) -> bool:
                stem = stems.get(rule["stem_key"], "")
                return stem is not None and stem != "zzz"

            # Only rules that yield a form for this entry: a missing stem
            # (None, ``zzz``) or a verb kind that rejects the rule gives none.
            v_rules = [
                r for r in self._matching_rules(entry)
                if has_stem(r) and _verb_kind_allows(entry, r)
            ]
            vpar_rules = [
                r for r in self._matching_vpar_rules(entry) if has_stem(r)
            ]
            # A period-specific or less frequent rule (age != 'X' or
            # freq != 'A') is an alternate when its cell also has a standard
            # rule that yields a form: fio ``fiere`` (age B, freq C) beside
            # ``fieri``, eo ``ientis`` (age E) beside ``euntis``. Unlike
            # nominals, age alone does not flag: WW codes the 3rd-conj
            # gerundive ``-endus`` D and ``-undus`` B, with no standard rule
            # beside them.
            covered_cells = {
                _verb_cell(r) for r in (*v_rules, *vpar_rules)
                if r.get("freq") == "A" and r.get("age", "X") == "X"
            }

            def by_codes(rule: dict) -> bool:
                return (
                    rule.get("age", "X") != "X" or rule.get("freq") != "A"
                ) and _verb_cell(rule) in covered_cells

            # Class-specific V rules + generic V 0.0
            for rule in v_rules:
                surface = stems.get(rule["stem_key"], "") + rule.get("ending", "")
                feats = _build_feats(rule, "V", entry)
                alt = (
                    sigmatic or by_codes(rule)
                    or (no_fut_inf and rule.get("mood") == "INF"
                        and rule.get("tense") == "FUT")
                    or (fio_passive and rule.get("voice") == "PASSIVE"
                        and rule.get("tense") in ("PRES", "IMPF", "FUT"))
                    or is_verb_form_alternate(
                        surface, rule, pres_stem, perf_stem, conj, third_io
                    )
                )
                forms.append(Form(
                    form=surface, lemma=lemma, upos=upos, feats=feats,
                    alternate=alt,
                ))

            # VPAR rules (participles)
            for rule in vpar_rules:
                surface = stems.get(rule["stem_key"], "") + rule.get("ending", "")
                feats = _build_feats(rule, "VPAR", entry)
                alt = sigmatic or by_codes(rule) or is_participle_alternate(
                    surface, rule, pres_stem, sup_stem, conj, has_ppp
                )
                forms.append(Form(
                    form=surface, lemma=lemma, upos=upos, feats=feats,
                    alternate=alt,
                ))

            # SUPINE rules
            for rule in self._matching_supine_rules(entry):
                stem = stems.get(rule["stem_key"], "")
                if stem is None or stem == "zzz":
                    continue
                ending = rule.get("ending", "")
                surface = stem + ending
                feats = _build_feats(rule, "SUPINE", entry)
                forms.append(Form(
                    form=surface, lemma=lemma, upos=upos, feats=feats,
                    alternate=sigmatic,
                ))
        else:
            # Non-verb POS: apply class-specific + generic rules
            allow_locative = self._entry_allows_locative(entry)
            matching = self._matching_rules(entry)
            # Pre-scan: which (case, number, stem_key) slots have a freq='A'
            # rule? We use this to flag redundant alternate forms (freq B/C/D)
            # as ``alternate`` when the standard form is already present —
            # e.g. ``regium`` (N 3 1 GEN P -ium freq=B) is a redundant alternate
            # to ``regum`` (-um freq=A) for consonant-stem 3rd-decl nouns.
            # Orphan forms without an A-frequency sibling stay ``alternate=False``
            # via the freq check unless their age code marks them archaic.
            covered_slots = {
                (r.get("case_val"), r.get("number"), r["stem_key"])
                for r in matching
                if r.get("freq") == "A" and r.get("age", "X") == "X"
            }
            ius_ending = ius_genitive_ending(entry) if pos == "N" else None
            for rule in matching:
                # Suppress locative case rules unless this entry's noun_kind
                # marks it as a place name (L) or "where" noun (W). WW's
                # INFLECTS table emits LOC endings for every declension,
                # which produces semantically nonsensical output like
                # ``Case=Loc`` rex/rege/regibus on common nouns.
                if not allow_locative and rule.get("case_val") == "LOC":
                    continue
                # Non-standard forms are EMITTED but flagged ``alternate=True``
                # so the default clean paradigm can hide them while
                # ``include_variants=True`` recovers them (see ``generate``).
                # Two rule-level classes flag as alternate:
                alternate = False
                # (a) period-specific rules (age != 'X') — archaic/early/late
                #     variants like ``rege`` as DAT singular (age='B', really
                #     the ablative) or the 1st-decl dat/abl pl ``puellabus``
                #     (-abus, age='D'). These pollute the textbook paradigm but
                #     are real Latin worth recovering on request.
                if rule.get("age", "X") != "X":
                    alternate = True
                # (b) redundant alternate forms (freq != 'A') when the same slot
                #     already has a standard freq='A' rule — e.g. ``regium`` (gen
                #     pl -ium freq=B) shadowed by ``regum`` (-um freq=A).
                if rule.get("freq") != "A":
                    slot = (rule.get("case_val"), rule.get("number"), rule["stem_key"])
                    if slot in covered_slots:
                        alternate = True
                # (b2) qu- pronouns (PRON 1 x): dat./abl. pl. `quis` beside
                #     `quibus` (both freq A in INFLECTS; A&G 150c), and the
                #     plural of a compound DICTLINE marks "(no pl.)"
                #     (`quisquam`).
                #     Also the indefinite `qua` (`si qua`: nom. sg. fem.
                #     PRON 1 3, nom./acc. pl. neut. 1 8) under `qui` / `quis`,
                #     beside `quae`; `aliqua` is the standard form of aliquis.
                if pos == "PRON" and entry.get("decl_which") == 1:
                    if rule.get("number") == "P" and (
                        (rule.get("case_val") in ("DAT", "ABL")
                         and rule.get("ending") == "is")
                        or "(no pl.)" in (entry.get("meaning") or "")
                    ):
                        alternate = True
                    if (
                        entry.get("stem1") == "qu"
                        and entry.get("decl_var") in (3, 8)
                        and rule.get("decl_var") == entry.get("decl_var")
                        and rule.get("case_val") in ("NOM", "ACC")
                    ):
                        alternate = True
                # (c) -ius/-ium genitive singular (N 2 4, N 2 5): WW tags the
                #     contracted -i and the full -ii by period, which leaves
                #     ``consilium`` with no standard genitive at all. One spelling
                #     is canonical, matching the citation form: -ii for common
                #     nouns (``filius, filii``), -i for personal names
                #     (``Claudius, Claudi``). See ``ius_genitive_ending``.
                if (
                    ius_ending is not None
                    and rule.get("case_val") == "GEN"
                    and rule.get("number") == "S"
                ):
                    alternate = rule.get("ending", "") != ius_ending
                # Suppress rules whose gender conflicts with a noun's inherent
                # gender — e.g. common-gender ``-es`` plural rules on neuter
                # ``carmen`` would otherwise emit a spurious ``carmines``.
                # Adjectives/pronouns/numerals legitimately inflect for all
                # genders, so this applies to nouns only. (Hard drop: these are
                # nonsensical, not real-but-nonstandard.)
                if pos == "N" and not _gender_compatible(
                    rule.get("gender", "X"), entry.get("gender", "X")
                ):
                    continue
                stem = stems.get(rule["stem_key"], "")
                # An empty stem is a missing one here (no comparative or
                # superlative for ``abactus``, no ordinal for ``ambo``): only
                # adjective and numeral stems are ever empty, and every form
                # built on one is a bare ending (``or``, ``mus``).
                if not stem or stem == "zzz":
                    continue
                ending = rule.get("ending", "")
                surface = stem + ending
                feats = _build_feats(rule, pos, entry)
                # (d) proper-noun-sense artifact: a capitalized surface under a
                #     lowercase (common-noun) lemma. WW stores ``deus`` as a
                #     single capitalized entry (``De``→``Deus``) that conflates
                #     the Christian-God proper sense with the common "god". For
                #     the common noun's paradigm the lowercase form is standard
                #     and the capitalized form is a proper/deity variant, so we
                #     emit BOTH: lowercase (inheriting any age/freq alternate
                #     status) plus the capitalized surface as alternate. Only the
                #     curated false capitals qualify: a genuine proper noun keeps
                #     its capital under a lowercase lemma (``claudius`` →
                #     ``Claudi``, not ``claudi`` + alternate ``Claudi``).
                if (
                    surface[:1].isupper()
                    and not lemma[:1].isupper()
                    and (entry.get("stem1"), pos) in LOWERCASE_DISPLAY_HEADWORDS
                ):
                    forms.append(Form(
                        form=surface.lower(), lemma=lemma, upos=upos,
                        feats=feats, alternate=alternate,
                    ))
                    forms.append(Form(
                        form=surface, lemma=lemma, upos=upos, feats=feats,
                        alternate=True,
                    ))
                else:
                    forms.append(Form(
                        form=surface, lemma=lemma, upos=upos, feats=feats,
                        alternate=alternate,
                    ))

        return forms

    # Common nouns that classically take a locative form despite being tagged
    # as ``noun_kind='T'`` (thing) or ``'A'`` (abstract) in DICTLINE. Whitaker
    # didn't carry the locative-bearing common nouns into noun_kind='W', so
    # we maintain a small allowlist for the canonical Latin set.
    _LOCATIVE_COMMON_NOUNS: frozenset[str] = frozenset({
        "humus",     # humi — on the ground
        "militia",   # militiae — on campaign
        "bellum",    # belli — in/at war (adverbial)
        "focus",     # foci — at the hearth
    })

    def _entry_allows_locative(self, entry: dict) -> bool:
        """Return True if this entry should emit locative case forms.

        Locative is morphologically real for every Latin noun (and equal to
        ablative in most declensions), but semantically meaningful only for
        place names and a small set of common nouns. Suppressing it elsewhere
        cleans up paradigms without losing any actual usage.
        """
        if entry["pos"] != "N":
            # Adjectives and pronouns don't take locative in classical usage.
            return False
        kind = entry.get("noun_kind", "")
        if kind in ("L", "W"):
            return True
        # Common-noun allowlist (lookup via headword)
        hw = self._headwords.get(entry["id"], "")
        return normalize_latin(hw) in self._LOCATIVE_COMMON_NOUNS

    def _matching_rules(self, entry: dict) -> list[dict]:
        """Return INFLECTS rules matching an entry's POS and class.

        Collects:
        - Exact match: (pos, decl_which, decl_var)
        - Variant-generic: (pos, decl_which, 0) if decl_var != 0
        - Fully generic: (pos, 0, 0) if decl_which != 0
        """
        pos = entry["pos"]
        dw = entry["decl_which"]
        dv = entry["decl_var"]

        rules = list(self._rules.get((pos, dw, dv), []))
        if dv != 0:
            rules.extend(self._rules.get((pos, dw, 0), []))
        if dw != 0:
            rules.extend(self._rules.get((pos, 0, 0), []))
        return rules

    def _matching_vpar_rules(self, entry: dict) -> list[dict]:
        """Return VPAR (participle) rules matching a verb entry.

        For a verb with decl_which=W, decl_var=V:
        - Class-specific: (VPAR, W, 0) — present active participle
        - Variant-specific: (VPAR, W, V) — the irregular classes keep their
          present participle and gerundive here (eo ``iens, euntis``, volo
          ``volens``)
        - Generic: (VPAR, 0, 0) — PPP and future participles (stem4)
        """
        dw = entry["decl_which"]
        dv = entry.get("decl_var", 0)

        rules = list(self._rules.get(("VPAR", dw, 0), []))
        if dv and dw in _VPAR_VARIANT_CLASSES:
            rules.extend(self._rules.get(("VPAR", dw, dv), []))
        if dw != 0:
            rules.extend(self._rules.get(("VPAR", 0, 0), []))
        return rules

    def _matching_supine_rules(self, entry: dict) -> list[dict]:
        """Return SUPINE rules (always generic SUPINE 0.0)."""
        return list(self._rules.get(("SUPINE", 0, 0), []))

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def to_lookup_dict(
        self,
        lemmas: list[str],
        *,
        pos: str | None = None,
        lowercase_keys: bool | None = None,
    ) -> dict[str, str]:
        """Generate a flat form→lemma lookup dictionary.

        For each lemma, generates all inflected forms and maps each surface
        form to its lemma, as given. The table is built in two tiers:

        1. **Exact forms.** Every form :meth:`generate` returns. First lemma
           wins: if two lemmas produce the same surface form, the first lemma
           in *lemmas* keeps the mapping.
        2. **Lowercase twins.** A form with a capital (``Achillem``, ``SPQR``)
           also offers its lowercase spelling (``achillem``, ``spqr``) for the
           same lemma. A twin never replaces an exact form of any lemma in
           *lemmas*, whatever the order: with ``["marius", "mare"]``, ``Mari``
           maps to ``marius`` and ``mari`` to ``mare``. Among twins, first
           lemma wins.

        Uses ``include_variants=True`` so the lookup table stays exhaustive —
        archaic/rare/alternate surfaces are exactly what a form→lemma
        lemmatizer supplement needs to cover, even though they are hidden from
        the default clean paradigm.

        Args:
            lemmas: List of citation forms to generate.
            pos: Optional WW POS filter passed to :meth:`generate`.
            lowercase_keys: Which lemmas contribute lowercase twins. ``None``
                (default) follows the lemma as given: a lemma given in
                lowercase (``achilles``) does, a capitalized one
                (``Achilles``) does not. ``True``: every lemma. ``False``:
                none (exact forms only).

        Returns:
            Dict mapping surface form strings to lemma strings.
        """
        result: dict[str, str] = {}
        twins: dict[str, str] = {}
        for lemma in lemmas:
            fold = (
                not lemma[:1].isupper() if lowercase_keys is None
                else lowercase_keys
            )
            for f in self.generate(lemma, pos=pos, include_variants=True):
                result.setdefault(f.form, f.lemma)
                if fold:
                    low = f.form.lower()
                    if low != f.form:
                        twins.setdefault(low, f.lemma)
        # Twins fill only the keys no listed lemma generates exactly.
        for low, lemma in twins.items():
            result.setdefault(low, lemma)
        return result
