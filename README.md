<img src="https://raw.githubusercontent.com/latincy/latincy-lexicon/main/assets/latincy-lexicon-logo.jpg" alt="LatinCy Lexicon" width="400">

[![PyPI version](https://img.shields.io/badge/pypi-v0.14.0-orange.svg)](https://pypi.org/project/latincy-lexicon/)
[![Python versions](https://img.shields.io/pypi/pyversions/latincy-lexicon.svg)](https://pypi.org/project/latincy-lexicon/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://github.com/latincy/latincy-lexicon/blob/main/LICENSE)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

**Whitaker's Words as LatinCy pipeline components for Latin NLP.**

`latincy-lexicon` makes lexical data and morphological analysis available as spaCy pipeline components, designed for use with [LatinCy](https://huggingface.co/latincy) language models. It is based on [Whitaker's Words](https://mk270.github.io/whitakers-words/) and the Perseus Project's [Lewis & Short](https://www.perseus.tufts.edu/hopper/text?doc=Perseus:text:1999.04.0059) dictionary, though with LatinCy-specific corrections and modifications; see [LICENSE](#license) below.

## Quick Start

```python
import spacy

nlp = spacy.load("la_core_web_lg")
nlp.add_pipe("whitakers_words")   # zero-config: bundled lexicon, no data files to build

doc = nlp("Poeta bonus carmina pulchra scribit.")

# Dictionary glosses — work out of the box
for token in doc:
    if token._.gloss:
        print(f"{token.text:12} {token._.gloss}")
# Poeta        poet
# bonus        good, honest, brave, noble, kind, pleasant, right, useful
# carmina      song/music
# pulchra      pretty
# scribit      write
```

<<PJB: CHECK>> Morphological analysis (`token._.ww`) also works out of the box. Reinflection and paradigms (`paradigm_generator`) need an `analyzer.json`, which you build once from the bundled data (`latincy-lexicon build` — see [Data Setup](#data-setup)):

```python
nlp.add_pipe("paradigm_generator", config={"analyzer_path": "data/json/analyzer.json"})

# Reinflection: change morphological features, get the right Latin form
scribit = nlp("Poeta bonus carmina pulchra scribit.")[4]
print(scribit._.reinflect(Number="Plur"))    # scribunt
print(scribit._.reinflect(Tense="Imp"))      # scribebat
print(scribit._.reinflect(Voice="Pass"))     # scribitur
```

## Features

- **`whitakers_words`** — Single pipeline component providing dictionary glosses (`token._.lexicon`), rule-based morphological analysis (`token._.ww`), and short definitions (`token._.gloss`)
- **`paradigm_generator`** — Generates complete inflectional paradigms for any lemma, with reinflection support (`token._.paradigm`, `token._.reinflect`)
- **Standalone `Generator` API** — Produce all inflected forms for a lemma, or build form-to-lemma lookup tables, without requiring spaCy
- **POS-aware ranking** — Uses upstream tagger/morphologizer output to rank ambiguous entries and parses
- **Multi-signal disambiguation** — Scores candidates using lemma match, morphological features, dependency labels, NER context, and dictionary frequency
- **Clean glosses, originals preserved** — dictionary glosses are stripped of Whitaker's inline formatting (pipe markers, `- ` prefixes) and syntactic usage notes (`(w/DAT)`, `(ne + SUB = …)`, `=>` cross-references); bibliographic citations are surfaced in a `source_refs` field, and the verbatim original senses are kept in `gloss_orig` on any entry the cleanup changed

## Installation

```bash
pip install latincy-lexicon
```

Or for development:

```bash
git clone https://github.com/latincy/latincy-lexicon.git
cd latincy-lexicon
uv venv && source .venv/bin/activate
uv pip install -e ".[dev,spacy]"
```

## Data Setup

<<PJB: CHECK>> Dictionary glosses and morphological analysis (`token._.ww`) need **no setup** — `whitakers_words` loads the bundled lexicon and analyzer on first use (see [Quick Start](#quick-start)).

<<PJB: CHECK>> Reinflection and paradigm generation (`paradigm_generator`) need an `analyzer.json`, which you build once from the bundled data:

```bash
latincy-lexicon build
```

This parses the bundled DICTLINE, INFLECTS, UNIQUES, and ADDONS files, applies patches (sum/esse, pronoun endings), reconstructs headwords, and writes `analyzer.json` and `lexicon.json` to `data/json/`. <<PJB: CHECK>> Pass `analyzer_path="data/json/analyzer.json"` to `paradigm_generator`; `whitakers_words` also accepts it, to use the prebuilt file instead of its in-memory build.

## Usage

```python
import spacy

nlp = spacy.load("la_core_web_lg")
nlp.add_pipe("whitakers_words")   # bundled lexicon + analyzer, no data files needed

doc = nlp("Gallia est omnis divisa in partes tres.")

for token in doc:
    print(f"{token.text:12} {token._.gloss}")
```

## Pipeline Components

### `whitakers_words`

A single component that provides three token extensions:

- `token._.lexicon` — list of dictionary entries matching the token's lemma, with glosses, part of speech, principal parts, and age/frequency metadata. Each entry's `glosses` are cleaned (and sometimes corrected) glosses from Whitaker's inline formatting and syntactic notes; an entry may also carry `source_refs` (bibliographic citations such as *L+S* or *Souter*, extracted from the gloss text) and `gloss_orig` (the verbatim original Whitaker senses, present only when the cleanup changed them)
- `token._.ww` — full morphological parse list from the Words stem+ending engine, ranked by POS match, morphological features, dependency labels, NER context, and frequency
- `token._.gloss` — short definition from the top-ranked parse, with Whitaker's inline usage notes and citations removed

With no configuration the component loads **both** bundled data sources — no data files required:

- the **bundled lexicon** (`build_lexicon()`) for glosses + citation forms, keyed by the token's lemma, and
- the **bundled analyzer** (`build_analyzer()`, `use_bundled_analyzer=True` by default) — the WW stem+ending engine, built in memory from the same bundled data. Both are built on first use (~5 s each) and cached to `~/.cache/latincy-lexicon`; nothing large ships in the wheel.

The analyzer matters even when you only want glosses: the lexicon is lemma-keyed, so when an upstream lemmatizer misses a form (e.g. `contemplemur` left as its own lemma), a lemma-only lookup finds nothing and the token would be dropped. The analyzer segments the surface form, the component looks the entry up by headword, and `token._.gloss` is recovered. `token.lemma_` is never overwritten — the lemmatizer owns it; the corrected citation form surfaces via `token._.lexicon[0]["headword"]` and `token._.ww[0]["lemma"]`.

Pass `use_bundled_analyzer=False` to restore the lighter lexicon-only mode (skips the analyzer build and its resident indexes, at the cost of dropping glosses on lemmatizer misses). Pass an explicit `analyzer_path` (from `latincy-lexicon build`) to use a prebuilt `analyzer.json` instead of the in-memory build, or `lexicon_path` to override the bundled lexicon. Best results when placed after all LatinCy pipeline components.

**Macron filter (optional):** pass `macron_path` pointing to a kaikki-derived macronized-form → UD morph index (built by `latincy-words`). When a macronized form is analyzed, the index constrains which parses are returned — e.g. `puellā` → ABL only. Falls back gracefully when a form is not in the index.

### `lewis_short`

A dictionary-article overlay: looks the token's lemma up in the bundled Lewis & Short index and attaches ranked entry handles.

```python
nlp.add_pipe("lewis_short")

doc = nlp("agit")
doc[0]._.lewis_short
# [{"id": "n1605"}]
```

<<PJB: CHECK>> (also the two example outputs and the code blocks below) The wheel ships the L&S index and sense store, not the entry store, so with no configuration a handle is the entry id only. For entry fields, POS ranking of homographs, and article text, build the entry store from the Perseus TEI ([`lat.ls.perseus-eng2.xml`](https://github.com/PerseusDL/lexica/blob/master/CTS_XML_TEI/perseus/pdllex/lat/ls/lat.ls.perseus-eng2.xml)) and pass its path:

```bash
latincy-lexicon build-ls --tei lat.ls.perseus-eng2.xml --output-dir ls_data --no-senses
```

```python
nlp.add_pipe("lewis_short", config={"ls_store_path": "ls_data/lewis_short.json"})
# [{"id": "n1605", "key": "ago", "orth": "ăgo", "pos": "v. a.", "gen": "", "itype": "ēgi, actum, 3"}]
```

Token extensions:

- <<PJB: CHECK>> `token._.lewis_short` — list of L&S entry handles for the token's lemma. With the entry store, homographs are ranked best-first by POS compatibility and handles carry `id`, `key`, `orth`, `pos`, `gen`, `itype`; pass `config={"include_text": True}` to inline the full article text, or fetch it on demand via `nlp.get_pipe("lewis_short").get_entry(id)`. Without it, handles are `{"id": ...}` in index order and `get_entry` returns `None`.
- `token._.lewis_short_senses` — `None` by default. Pass `config={"attach_senses": True}` to populate it with the **top-ranked** entry's structured senses as a lean list of `{"level", "n", "display_gloss"}` dicts. Opt-in because the sense store is ~154 MB once loaded (17 MB gzipped; loaded lazily on first use). Full sense detail — raw `gloss`, `citations`, `sameAs` linked-data ids — stays available via `nlp.get_pipe("lewis_short").get_senses(id)`.

No sense *selection* is performed — all senses of the top-ranked entry are attached in dictionary order; picking the contextually right one is future WSD work.

### `paradigm_generator`

Generates complete inflectional paradigms for Latin words. The inverse of the analyzer: given a lemma, it produces all inflected forms with UD morphological features.

```python
nlp.add_pipe("paradigm_generator", config={
    "analyzer_path": "data/json/analyzer.json",
})

doc = nlp("Amat puellam.")
for token in doc:
    if token._.paradigm:
        print(f"{token.text}: {len(token._.paradigm)} forms")
```

Token extensions:

- `token._.paradigm` — list of inflected forms for the token's lemma, each with `form`, `lemma`, `upos`, `feats` (dict of UD features), and `alternate` (bool). `None` for punctuation or unknown lemmas. By default only the clean paradigm is exposed; pass `config={"include_variants": True}` to `add_pipe` to include alternate forms.
- `token._.reinflect(**overrides)` — returns a surface form matching the token's current morphology merged with the provided UD feature overrides, or `None` if no match exists.

```python
doc = nlp("amat")
doc[0]._.reinflect(Number="Plur")           # "amant"
doc[0]._.reinflect(Tense="Imp")             # "amabat"
doc[0]._.reinflect(Tense="Imp", Number="Plur")  # "amabant"
```

### Standalone Generator API

The `Generator` class can be used independently of spaCy:

```python
from latincy_lexicon import build_generator

gen = build_generator()  # bundled data; or Generator.from_json("analyzer.json")

# Generate all forms of a lemma. sort="paradigm" gives traditional
# pedagogical order (present → imperfect → future, …); the default
# sort="ud" preserves rule-traversal order for downstream NLP.
forms = gen.generate("amo", sort="paradigm")
rex_forms = gen.generate("rex", pos="N")     # nouns only (POS filter)

for f in forms[:5]:
    print(f"{f.form:15} {f.upos:6} {f.feats}")
# amo             VERB   Aspect=Imp|Mood=Ind|Number=Sing|Person=1|Tense=Pres|VerbForm=Fin|Voice=Act
# amas            VERB   Aspect=Imp|Mood=Ind|Number=Sing|Person=2|Tense=Pres|VerbForm=Fin|Voice=Act
# amat            VERB   Aspect=Imp|Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act
# amamus          VERB   Aspect=Imp|Mood=Ind|Number=Plur|Person=1|Tense=Pres|VerbForm=Fin|Voice=Act
# amatis          VERB   Aspect=Imp|Mood=Ind|Number=Plur|Person=2|Tense=Pres|VerbForm=Fin|Voice=Act

# Build form→lemma lookup tables for batch processing
lookup = gen.to_lookup_dict(["rex", "puella"])
# {"rex": "rex", "regis": "rex", "regi": "rex", ..., "puella": "puella", ...}
```

Each `Form` has five fields: `form` (surface), `lemma` (citation), `upos` (UD POS), `feats` (UD feature string), and `alternate` (bool).

### Canonical vs. alternate forms

By default `generate()` returns the **clean textbook paradigm**. Forms outside the standard paradigm — archaic/rare nominal forms (`puellabus`, `puellai`), redundant frequency siblings (`regium`), and proper-sense capitalizations (`Deus` under the common noun `deus`) — are flagged `alternate=True` and filtered out. Pass `include_variants=True` for the exhaustive set:

```python
clean = gen.generate("puella")                         # textbook paradigm
full  = gen.generate("puella", include_variants=True)  # + puellabus, puellai, …

servo = gen.generate("servo")                          # no servassit, servasso
bear  = gen.generate("pario", attested="peperit")      # one homograph's entries
for entry in gen.lookup("pario"):
    forms = gen.generate_entry(entry, "pario")         # per-entry paradigm
```

Every `Form` still carries the `alternate` flag, so a consumer can inspect or re-filter as needed. `to_lookup_dict()` uses the exhaustive set automatically, so form→lemma coverage stays maximal for NLP. A capitalized form also gets its lowercase spelling as a key when the lemma is given in lowercase (`achilles` → `Achillem` and `achillem`); pass `lowercase_keys=True` or `False` to apply that to every lemma or to none. A lowercase spelling never replaces a form another listed lemma generates: with `["marius", "mare"]`, `mari` maps to `mare`.

## Acknowledgments

This project is built on [**Whitaker's Words**](https://mk270.github.io/whitakers-words/), a Latin dictionary and morphological analysis program created by Colonel William A. Whitaker (USAF, Retired). The WORDS system — including its lexicon (DICTLINE), inflection tables (INFLECTS), and morphological analysis logic — is the foundation of `latincy-lexicon`. Whitaker made all parts of the WORDS system freely available for any purpose ("Permission is hereby freely given for any and all use of program and data.", cf. [here](https://mk270.github.io/whitakers-words/introduction.html)); this project exists because of that generosity. 

The WORDS data files used by this project are maintained at [mk270/whitakers-words](https://github.com/mk270/whitakers-words). Thank you to [Martin Keegan](https://mk270.github.io/whitakers-words/plan.html) for continuing Whitaker's work and sharing that work in the same spirit.

Sense data has also been drawn from the Perseus Project's digitized version of Lewis & Short. Many thanks to Gregory Crane and the Perseus team for making that resource available for reuse.

## License

The original Python code in this project is released under the [MIT License](https://github.com/latincy/latincy-lexicon/blob/main/LICENSE).

The Whitaker's Words data and analysis logic incorporated in this project are copyright William A. Whitaker (1936–2010) and distributed under his original permissive license (see [LICENSE](https://github.com/latincy/latincy-lexicon/blob/main/LICENSE) for full text).

Perseus Project's [Lewis & Short](https://www.perseus.tufts.edu/hopper/text?doc=Perseus:text:1999.04.0059) dictionary is [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
