"""Rule-based morphological analyzer replicating Whitaker's Words logic.

Given an inflected Latin form, decompose it into all possible
stem + ending combinations, look up stems in DICTLINE, and return
full grammatical parses.

This is the core Words engine: INFLECTS × DICTLINE matching.

At runtime, loads from JSON (no sqlite3 dependency). The JSON is
exported from the SQLite build database by the CLI ``export-analyzer``
command.
"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from latincy_lexicon.align.normalize import normalize_latin

_MACRON_CHARS = frozenset("āēīōūȳĀĒĪŌŪȲ")


def _has_macrons(s: str) -> bool:
    return any(c in _MACRON_CHARS for c in s)


def _strip_macrons(s: str) -> str:
    nfd = unicodedata.normalize("NFD", s)
    return unicodedata.normalize("NFC", "".join(
        c for c in nfd if unicodedata.category(c) != "Mn"
    ))


def _parse_ud_morph(morph: str) -> dict[str, str]:
    """UD feature string ``A=x|B=y`` → ``{"A": "x", "B": "y"}``; ``""`` → ``{}``.

    Shared by the analyzer, :mod:`latincy_lexicon.generator` and the spaCy
    ``paradigm_generator``. A part without ``=`` is skipped.
    """
    if not morph:
        return {}
    return dict(p.split("=", 1) for p in morph.split("|") if "=" in p)


# Mapping from Parse attribute name → (UD key, {WW value → UD value})
_WW_UD: dict[str, tuple[str, dict[str, str]]] = {
    "case":   ("Case",   {"NOM": "Nom", "GEN": "Gen", "DAT": "Dat",
                          "ACC": "Acc", "ABL": "Abl", "VOC": "Voc", "LOC": "Loc"}),
    "number": ("Number", {"S": "Sing", "P": "Plur"}),
    "gender": ("Gender", {"M": "Masc", "F": "Fem", "N": "Neut", "C": "Com"}),
    "mood":   ("Mood",   {"IND": "Ind", "SUB": "Sub", "IMP": "Imp", "INF": "Inf"}),
    "person": ("Person", {"1": "1", "2": "2", "3": "3"}),
    "voice":  ("Voice",  {"ACTIVE": "Act", "PASSIVE": "Pass"}),
    "tense":  ("Tense",  {"PRES": "Pres", "IMPF": "Past", "FUT": "Fut",
                          "PLUP": "Pqp", "FUTP": "Fut"}),
}


@dataclass
class Parse:
    """A single morphological parse of a Latin form."""
    form: str
    lemma: str
    headword: str
    pos: str
    # Declension/conjugation
    decl_which: int = 0
    decl_var: int = 0
    # Grammatical features
    case: str = "X"
    number: str = "X"
    gender: str = "X"
    tense: str = "X"
    voice: str = "X"
    mood: str = "X"
    person: str = "0"
    comparison: str = "X"
    # Lexical info
    verb_kind: str = "X"
    noun_kind: str = "X"
    pronoun_kind: str = "X"
    age: str = "X"
    freq: str = "X"
    meaning: str = ""
    # How we got here
    stem_key: int = 0
    ending: str = ""
    stem_used: str = ""
    # Dictionary word behind the parse: the id of the DICTLINE entry, or of its
    # main entry for a continuation line (meaning starting with "|"). ``None``
    # for UNIQUES. Internal: keeps same-spelled words apart when deduplicating.
    word_id: int | None = None

    def to_dict(self) -> dict:
        d = {
            "form": self.form,
            "lemma": self.lemma,
            "headword": self.headword,
            "pos": self.pos,
            "decl": f"{self.decl_which}.{self.decl_var}",
            "meaning": self.meaning,
            "stem": self.stem_used,
            "ending": self.ending,
        }
        # Only include non-default grammatical features
        if self.case != "X":
            d["case"] = self.case
        if self.number != "X":
            d["number"] = self.number
        if self.gender != "X":
            d["gender"] = self.gender
        if self.tense != "X":
            d["tense"] = self.tense
        if self.voice != "X":
            d["voice"] = self.voice
        if self.mood != "X":
            d["mood"] = self.mood
        if self.person != "0":
            d["person"] = self.person
        if self.comparison != "X":
            d["comparison"] = self.comparison
        if self.verb_kind != "X":
            d["verb_kind"] = self.verb_kind
        if self.noun_kind != "X":
            d["noun_kind"] = self.noun_kind
        if self.pronoun_kind != "X":
            d["pronoun_kind"] = self.pronoun_kind
        d["age"] = self.age
        d["freq"] = self.freq
        return d


# PACKONs (ADDONS.LAT): tackons that make a new pronoun of a qu- pronoun form.
# fix (normalized) → lemma of the compound, as LatinCy lemmatizes it and as
# build._PACKON_PRONOUNS adds it to the lexicon. `-que` also stays the enclitic
# "and" (`quaeque` "and which"); the others never stand alone on a pronoun, so
# the plain `qui` parse of the base is replaced (`quidam` is not `qui` + `-dam`).
# Not here: `-cum` (`quocum` "with whom") keeps the base lemma `qui`.
_PACKON_LEMMAS = {
    "cumque": "quicumque", "cunque": "quicumque",
    "que": "quisque",
    "piam": "quispiam",
    "quam": "quisquam",
    "dam": "quidam",
    "uis": "quiuis",
    "libet": "quilibet", "lubet": "quilibet",
    "nam": "quisnam",
}
# `-nam` has two DICTLINE PACK entries, one per base pronoun, which the build
# names as it names the qu- pronouns: INTERR "who then?" → `quisnam`, ADJECT
# "which, I insist" → `quinam`. The compound follows the lemma of the base parse.
_PACKON_LEMMAS_BY_BASE = {"nam": {"quis": "quisnam", "qui": "quinam"}}
_PACKON_KEEPS_BASE = {"que"}
# Stems of the qu- pronoun entries (PRON 1 x) a PACKON attaches to.
_QU_STEMS = {"qu", "cu"}
# ADDONS.LAT: TACKON `dem` attaches to PRON 4 2 only (`idem` = `i` + `-dem`), and
# WORDS (Try_Tackons) drops every other parse of the base, so `eadem` is not
# `ea` (is). DICTLINE marks the PRON 4 2 entry "(w/-dem ONLY, ...)": it is not
# parsed without the tackon (`eius` is not `idem`).
_DEM_TACKON = "dem"
_DEM_CLASS = ("PRON", 4, 2)
# Tie-break among one lemma's pronoun parses: the commonest use first.
_PRONOUN_KIND_ORDER = {"REL": 0, "INTERR": 1, "ADJECT": 3, "INDEF": 4}


class Analyzer:
    """Rule-based Latin morphological analyzer using Whitaker's Words data.

    Replicates the core Words algorithm:
    1. For each possible split point in the form, extract (candidate_stem, candidate_ending)
    2. Look up candidate_ending in INFLECTS to get POS + grammatical features + stem_key
    3. Look up candidate_stem in DICTLINE where POS and decl match, using the right stem slot
    4. If match found, emit a Parse

    Also handles:
    - Unique/irregular forms (UNIQUES table)
    - Enclitic stripping (-que, -ne, -ve)

    Load from JSON (preferred, no sqlite3 dependency)::

        analyzer = Analyzer.from_json("data/json/analyzer.json")

    Load from SQLite (build-time only)::

        import sqlite3
        conn = sqlite3.connect("data/db/whitakers.db")
        conn.row_factory = sqlite3.Row
        analyzer = Analyzer.from_db(conn)
    """

    def __init__(
        self,
        inflections: list[dict],
        uniques: list[dict],
        tackons: list[str],
        entries: list[dict],
        headwords: dict[int, str],
        plural_mappings: dict[str, str],
        macron_path: str | Path | None = None,
    ) -> None:
        self.plural_to_singular: dict[str, str] = {v: k for k, v in plural_mappings.items()}
        self.singular_to_plural: dict[str, str] = plural_mappings
        self._macron_index: dict[str, list[dict]] | None = None
        if macron_path is not None:
            with open(macron_path) as f:
                self._macron_index = json.load(f)
        self._build_caches(inflections, uniques, tackons, entries, headwords)

    @classmethod
    def from_json(cls, path: str | Path, macron_path: str | Path | None = None) -> "Analyzer":
        """Load analyzer from a JSON file (no sqlite3 dependency)."""
        with open(path) as f:
            data = json.load(f)
        headwords = {int(k): v for k, v in data["headwords"].items()}
        return cls(
            inflections=data["inflections"],
            uniques=data["uniques"],
            tackons=data["tackons"],
            entries=data["entries"],
            headwords=headwords,
            plural_mappings=data["plural_mappings"],
            macron_path=macron_path,
        )

    @classmethod
    def from_db(cls, conn) -> "Analyzer":
        """Load analyzer from a SQLite database (build-time)."""
        inflections = [dict(r) for r in conn.execute(
            """SELECT pos, decl_which, decl_var, stem_key, ending,
                      case_val, number, gender, tense, voice, mood,
                      person, comparison, numeral_sort, age, freq
               FROM inflections"""
        ).fetchall()]

        uniques = [dict(r) for r in conn.execute(
            """SELECT form, pos, decl_which, decl_var,
                      case_val, number, gender, tense, voice, mood,
                      person, comparison, meaning
               FROM uniques"""
        ).fetchall()]

        tackons = [r["fix"].lower() for r in conn.execute(
            "SELECT fix FROM addons WHERE addon_type = 'TACKON' ORDER BY length(fix) DESC"
        ).fetchall()]

        entries = [dict(r) for r in conn.execute(
            """SELECT id, stem1, stem2, stem3, stem4,
                      pos, decl_which, decl_var,
                      gender, noun_kind, verb_kind, pronoun_kind,
                      comparison, numeral_sort,
                      age, area, geo, freq, source, meaning
               FROM dict_entries"""
        ).fetchall()]

        headwords: dict[int, str] = {}
        for r in conn.execute("SELECT dict_entry_id, normalized FROM headwords").fetchall():
            headwords[r["dict_entry_id"]] = r["normalized"]

        from latincy_lexicon.align.pluralia import build_plural_mappings
        plural_mappings = build_plural_mappings(conn)

        return cls(inflections, uniques, tackons, entries, headwords, plural_mappings)

    def _build_caches(
        self,
        inflections: list[dict],
        uniques: list[dict],
        tackons: list[str],
        entries: list[dict],
        headwords: dict[int, str],
    ) -> None:
        """Build in-memory lookup structures from raw data."""
        # Cache: ending → list of inflection dicts.
        # `ending` is lowercased at the build-time trust boundary
        # (build.py::_export_analyzer, db/loader.py consumes pre-lowercased
        # parser output), so no per-row .lower() is needed here.
        #
        # Every lookup key (ending, unique form, enclitic, stem) is stored in
        # normalized spelling (v→u, j→i, lowercase) and looked up with the
        # normalized form, so `uenus`, `venus`, `VENVS` and `iam`, `jam` reach
        # the same entries whatever convention the text uses.
        self._endings: dict[str, list[dict]] = {}
        for r in inflections:
            self._endings.setdefault(normalize_latin(r["ending"]), []).append(r)

        if "" not in self._endings:
            self._endings[""] = []

        # Cache: form → list of unique dicts. `form` is pre-lowercased
        # for the same reason as `ending` above.
        self._uniques: dict[str, list[dict]] = {}
        for r in uniques:
            self._uniques.setdefault(normalize_latin(r["form"]), []).append(r)

        # Tackons for enclitic stripping (order kept, repeats dropped)
        self._tackons = list(dict.fromkeys(normalize_latin(t) for t in tackons))

        # Stem index: (pos, decl_which, decl_var, stem_key) → stem_value → list[entry]
        self._stems: dict[tuple, dict[str, list[dict]]] = {}
        self._word_ids = self._group_continuations(entries)
        # Sense of each dictionary word: the meaning of its main line. Two
        # parses of one lemma with the same features and sense read the same
        # to a consumer, whichever DICTLINE line they came from.
        self._word_senses: dict[int, str] = {
            e["id"]: e.get("meaning") or "" for e in entries
            if self._word_ids[e["id"]] == e["id"]
        }
        # Words reached only through the `-dem` tackon (`idem`).
        self._dem_only_words: set[int] = {
            self._word_ids[e["id"]] for e in entries
            if (e["pos"], e["decl_which"], e["decl_var"]) == _DEM_CLASS
        }
        for entry in entries:
            pos = entry["pos"]
            dw = entry["decl_which"]
            dv = entry["decl_var"]
            stems = {1: entry["stem1"], 2: entry["stem2"],
                     3: entry["stem3"], 4: entry["stem4"]}
            for sk, sv in stems.items():
                if sv and sv != "zzz":
                    sv_lower = normalize_latin(sv)
                    seen_keys: set[tuple] = set()
                    for p in self._pos_variants(pos, sk):
                        for d_which in (dw, 0):
                            for d_var in (dv, 0):
                                key = (p, d_which, d_var, sk)
                                if key not in seen_keys:
                                    seen_keys.add(key)
                                    self._stems.setdefault(key, {}).setdefault(sv_lower, []).append(entry)

        # Index empty-stem entries (V 5.1 sum/esse: stem2 is intentionally "")
        for entry in entries:
            if entry["pos"] == "V" and entry["decl_which"] == 5 and entry["stem2"] == "":
                for d_var in (entry["decl_var"], 0):
                    key = ("V", 5, d_var, 2)
                    self._stems.setdefault(key, {}).setdefault("", []).append(entry)

        # Headword cache: entry_id → normalized headword
        self._headwords = headwords

        # PACKON compounds: lemma → its lexicon entry (from build's PACKON patch).
        # Absent when the payload predates the patch; PACKON parsing is then off.
        wanted = set(_PACKON_LEMMAS.values()) | {
            lemma for by_base in _PACKON_LEMMAS_BY_BASE.values()
            for lemma in by_base.values()
        }
        # A PRON entry (build's patch) is preferred; DICTLINE's PACK entry is
        # the fallback (`quisnam`, `quinam` have only that one).
        self._packon_entries: dict[str, dict] = {}
        for pos in ("PRON", "PACK"):
            for entry in entries:
                hw = headwords.get(entry["id"])
                if entry["pos"] == pos and hw in wanted:
                    self._packon_entries.setdefault(hw, entry)

    @staticmethod
    def _group_continuations(entries: list[dict]) -> dict[int, int]:
        """Map each entry id to the id of the dictionary word it belongs to.

        DICTLINE continues a long meaning on further lines that repeat the
        stems and start the meaning with ``|``. Such a line is the same word
        as the nearest main line before it with the same stems and class; any
        other entry is its own word, however it is spelled (``caelum`` "sky"
        and ``caelum`` "chisel" are two). A continuation with no main line
        before it starts a word that later continuations join.
        """
        word_ids: dict[int, int] = {}
        latest: dict[tuple, int] = {}
        for e in entries:
            signature = (e["stem1"], e["stem2"], e["stem3"], e["stem4"],
                         e["pos"], e["decl_which"], e["decl_var"])
            if (e.get("meaning") or "").startswith("|") and signature in latest:
                word_ids[e["id"]] = latest[signature]
            else:
                word_ids[e["id"]] = latest[signature] = e["id"]
        return word_ids

    def _lookup_stem(self, pos: str, dw: int, dv: int, sk: int, stem: str) -> list[dict]:
        """Look up a stem (normalized spelling) under its key, then variant 0."""
        for d_var in (dv, 0):
            entries = self._stems.get((pos, dw, d_var, sk), {}).get(stem, [])
            if entries:
                return entries
        return []

    def lemmas_equivalent(self, lemma_a: str, lemma_b: str) -> bool:
        """Check if two lemmas refer to the same word, accounting for pluralia tantum.

        Handles cases like arma≈armum, castra≈castrum, divitiae≈divitia.
        """
        a = lemma_a.lower().replace("v", "u").replace("j", "i")
        b = lemma_b.lower().replace("v", "u").replace("j", "i")

        if a == b:
            return True

        # Check pluralia tantum: a is plural of b, or b is plural of a
        if self.singular_to_plural.get(a) == b:
            return True
        if self.singular_to_plural.get(b) == a:
            return True
        if self.plural_to_singular.get(a) == b:
            return True
        if self.plural_to_singular.get(b) == a:
            return True

        return False

    @staticmethod
    def _pos_variants(pos: str, stem_key: int) -> list[str]:
        """Return POS values to index a stem under.

        Verb entries (V) are also findable under VPAR (participles, gerundive)
        for every stem key: INFLECTS builds the present participle and the
        gerundive from stem 1 (``amans``, ``legendus``; class 5 from stem 2),
        the perfect passive and future active participles from stem 4. SUPINE
        rules use stem 4 only.
        """
        variants = [pos]
        if pos == "V":
            variants.append("VPAR")
            if stem_key == 4:
                variants.append("SUPINE")
        return variants

    def analyze(self, form: str) -> list[Parse]:
        """Analyze a Latin form and return all possible parses.

        Args:
            form: An inflected Latin word, with or without macrons (e.g., "puellā").
                  If macrons are present and a macron index is loaded, results are
                  post-filtered to the features indicated by the macronized spelling.

        Returns:
            List of Parse objects, sorted by frequency (most common first).
        """
        has_macr = _has_macrons(form)
        form_base = _strip_macrons(form) if has_macr else form
        form_lower = form_base.lower()
        form_key = normalize_latin(form_base)

        parses: list[Parse] = []

        # 1. Check uniques first
        if form_key in self._uniques:
            for u in self._uniques[form_key]:
                parses.append(Parse(
                    form=form,
                    lemma=form_lower,
                    headword=form_lower,
                    pos=u["pos"],
                    case=u.get("case_val", "X"),
                    number=u.get("number", "X"),
                    gender=u.get("gender", "X"),
                    tense=u.get("tense", "X"),
                    voice=u.get("voice", "X"),
                    mood=u.get("mood", "X"),
                    person=u.get("person", "0"),
                    meaning=u.get("meaning", ""),
                ))

        # 2. Try all stem+ending splits
        parses.extend(self._tackon_filter("", self._try_splits(form, form_lower)))

        # 3. Try after stripping enclitics
        for tackon in self._tackons:
            # The base needs two letters, except `idem` = `i` + `-dem`.
            min_base = 1 if tackon == "dem" else 2
            if form_key.endswith(tackon) and len(form_lower) >= len(tackon) + min_base:
                base = form_lower[:-len(tackon)]
                splits = self._tackon_filter(tackon, self._try_splits(form, base))
                parses.extend(self._packon_parses(tackon, splits))
                # `-dam` assimilates a final m: quendam, quandam, quorundam.
                if tackon == "dam" and base.endswith("n"):
                    base_m = base[:-1] + "m"
                    for p in self._packon_parses(tackon, [
                        q for q in self._try_splits(form, base_m) if q.pos == "PRON"
                    ]):
                        if p.ending.endswith("mdam"):  # report the form as typed
                            p.ending = p.ending[:-4] + "ndam"
                        parses.append(p)

        # Deduplicate and sort by frequency
        freq_order = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4, "F": 5, "X": 9}
        seen: dict[tuple, int] = {}
        unique_parses: list[Parse] = []
        for p in parses:
            # The sense keeps same-spelled words apart (`caelum` "chisel" /
            # `caelum` "sky"); a `|` continuation line has its main line's
            # sense. Lines that differ only in class variant (WW splits `qu`
            # over PRON 1 0 .. 1 9) give one parse per kind and sense.
            sense = (self._word_senses.get(p.word_id, p.meaning)
                     if p.word_id is not None else p.meaning)
            key = (p.lemma, p.pos, p.case, p.number, p.gender, p.tense,
                   p.voice, p.mood, p.person, p.pronoun_kind, sense)
            i = seen.get(key)
            if i is None:
                seen[key] = len(unique_parses)
                unique_parses.append(p)
            elif (freq_order.get(p.freq, 8) < freq_order.get(unique_parses[i].freq, 8)
                  and not p.meaning.startswith("|")):
                # Same reading from two lines (`absum` freq A and D): keep the
                # commoner, which the sort below ranks by.
                unique_parses[i] = p

        # Sort: freq A > B > C > ... > X. Ties keep the order lemmas first
        # appear in; within one lemma, a pronoun's kind (relative before
        # interrogative before indefinite: `qua` "which" before "any"), then
        # DICTLINE order (word id), which lists a word's main sense first.
        first_seen: dict[str, int] = {}
        for p in unique_parses:
            first_seen.setdefault(p.lemma, len(first_seen))
        unique_parses.sort(key=lambda p: (
            freq_order.get(p.freq, 8),
            first_seen[p.lemma],
            _PRONOUN_KIND_ORDER.get(p.pronoun_kind, 2),
            p.word_id if p.word_id is not None else -1,
        ))

        if has_macr and self._macron_index is not None:
            unique_parses = self._filter_by_macrons(unique_parses, form)

        return unique_parses

    def _tackon_filter(self, tackon: str, base_parses: list[Parse]) -> list[Parse]:
        """Keep the base parses a tackon (``""`` for none) can attach to.

        `-dem` takes only the PRON 4 2 word (`idem`), and that word takes only
        `-dem`: `eadem` is `idem`, not `ea` (is) or `ea` "go!" (eo); `eius`
        is `is`, not `idem`.
        """
        if tackon == _DEM_TACKON:
            return [p for p in base_parses if p.word_id in self._dem_only_words]
        return [p for p in base_parses if p.word_id not in self._dem_only_words]

    def _packon_parses(self, tackon: str, base_parses: list[Parse]) -> list[Parse]:
        """Turn qu- pronoun parses of a base into the PACKON compound's parses.

        `quidam` → base `qui` (PRON, stem `qu`) + `-dam` → `quidam`, same case,
        number and gender; `cuiusdam` → `cuius` + `-dam`. Other parses of the
        base pass through unchanged.
        """
        default = _PACKON_LEMMAS.get(tackon)
        by_base = _PACKON_LEMMAS_BY_BASE.get(tackon, {})
        if default is None or default not in self._packon_entries:
            return base_parses
        out: list[Parse] = []
        for p in base_parses:
            if p.pos != "PRON" or p.decl_which != 1 or normalize_latin(p.stem_used) not in _QU_STEMS:
                out.append(p)
                continue
            lemma = by_base.get(p.lemma, default)
            entry = self._packon_entries.get(lemma)
            if entry is None:
                lemma, entry = default, self._packon_entries[default]
            out.append(Parse(
                form=p.form, lemma=lemma, headword=lemma, pos="PRON",
                decl_which=p.decl_which, decl_var=p.decl_var,
                case=p.case, number=p.number, gender=p.gender,
                tense=p.tense, voice=p.voice, mood=p.mood, person=p.person,
                comparison=p.comparison, pronoun_kind=entry.get("pronoun_kind") or "X",
                age=entry.get("age", "X"), freq=entry.get("freq", "X"),
                meaning=entry.get("meaning", ""),
                stem_key=p.stem_key, ending=p.ending + tackon, stem_used=p.stem_used,
                word_id=self._word_ids.get(entry["id"], entry["id"]),
            ))
            if tackon in _PACKON_KEEPS_BASE:
                out.append(p)
        return out

    def _filter_by_macrons(self, parses: list[Parse], macronized_form: str) -> list[Parse]:
        """Post-filter parses using kaikki macron index features.

        Looks up the macronized form, intersects UD features across all kaikki
        candidates (handles genuinely ambiguous macronized forms), and retains only
        parses consistent with the intersection. Falls back to returning all parses
        if the form is not in the index or the filter would eliminate everything.
        """
        candidates = self._macron_index.get(macronized_form)  # type: ignore[union-attr]
        if not candidates:
            return parses

        shared = _parse_ud_morph(candidates[0]["morph"])
        for cand in candidates[1:]:
            feats = _parse_ud_morph(cand["morph"])
            shared = {k: v for k, v in shared.items() if feats.get(k) == v}

        if not shared:
            return parses

        filtered = [p for p in parses if self._parse_matches_ud(p, shared)]
        return filtered if filtered else parses

    def _parse_matches_ud(self, p: Parse, ud_feats: dict[str, str]) -> bool:
        """Return True if parse p is consistent with all features in ud_feats.

        WW values of "X" or "0" are treated as wildcards and always pass.
        WW gender "C" (common = M or F) also passes any gender filter, since
        DICTLINE marks first-declension nouns as common rather than feminine.
        WW values with no UD mapping are skipped (not considered a mismatch).
        """
        for attr, (ud_key, ww_to_ud) in _WW_UD.items():
            if ud_key not in ud_feats:
                continue
            ww_val = getattr(p, attr)
            if ww_val in ("X", "0"):
                continue
            if attr == "gender" and ww_val == "C":
                continue
            mapped = ww_to_ud.get(ww_val)
            if mapped is None:
                continue
            if mapped != ud_feats[ud_key]:
                return False
        return True

    def _try_splits(self, original_form: str, form_lower: str) -> list[Parse]:
        """Try all possible stem+ending splits of a form."""
        parses: list[Parse] = []
        # Lookups use the normalized spelling; `stem_used` and `ending` report
        # the form as typed. Normalization is one character for one, so the
        # split points line up.
        form_key = normalize_latin(form_lower)

        # Try every split point: ending can be 0 to len(form) characters
        for i in range(len(form_lower), -1, -1):
            candidate_stem = form_lower[:i]
            candidate_ending = form_lower[i:]
            stem_key_norm = form_key[:i]
            ending_key = form_key[i:]

            if not candidate_stem:
                # Empty stems only valid for V 5.1 (sum/esse)
                # Skip unless the full form is a known V 5.1 ending
                if not any(infl["pos"] == "V" and infl["decl_which"] == 5
                           for infl in self._endings.get(ending_key, [])):
                    continue

            # Look up the ending in inflections
            infl_matches = self._endings.get(ending_key, [])
            if not infl_matches and candidate_ending != "":
                continue

            # For empty ending, use indeclinable inflections
            if candidate_ending == "":
                infl_matches = self._endings.get("", [])

            for infl in infl_matches:
                pos = infl["pos"]
                dw = infl["decl_which"]
                dv = infl["decl_var"]
                sk = infl["stem_key"]

                # Look up stem in dict_entries, trying both u-space and v-space
                stem_entries = self._lookup_stem(pos, dw, dv, sk, stem_key_norm)

                for entry in stem_entries:
                    lemma = self._headwords.get(entry["id"], candidate_stem)
                    headword = lemma

                    # For NUM ordinals (stem_key=2), reconstruct the ordinal
                    # lemma from stem2 instead of returning the cardinal headword.
                    # e.g. tres (stem2=terti) + us → tertius, not tres
                    if pos == "NUM" and sk == 2:
                        num_sort = infl.get("numeral_sort", "X")
                        if num_sort == "ORD":
                            lemma = normalize_latin(candidate_stem + "us")
                            headword = lemma
                        elif num_sort == "DIST":
                            lemma = normalize_latin(candidate_stem + "i")
                            headword = lemma

                    parses.append(Parse(
                        form=original_form,
                        lemma=lemma,
                        headword=headword,
                        pos=pos,
                        decl_which=dw,
                        decl_var=dv,
                        case=infl.get("case_val", "X"),
                        number=infl.get("number", "X"),
                        gender=infl.get("gender", "X") if pos != "V" else "X",
                        tense=infl.get("tense", "X"),
                        voice=infl.get("voice", "X"),
                        mood=infl.get("mood", "X"),
                        person=infl.get("person", "0"),
                        comparison=infl.get("comparison", "X"),
                        verb_kind=entry.get("verb_kind") or "X",
                        noun_kind=entry.get("noun_kind") or "X",
                        pronoun_kind=entry.get("pronoun_kind") or "X",
                        # Both from the dictionary entry, not the inflection row.
                        age=entry.get("age", "X"),
                        freq=entry.get("freq", "X"),
                        meaning=entry.get("meaning", ""),
                        stem_key=sk,
                        ending=candidate_ending,
                        stem_used=candidate_stem,
                        word_id=self._word_ids.get(entry["id"], entry["id"]),
                    ))

        return parses
