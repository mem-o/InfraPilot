# Local JTG knowledge retrieval (T13)

## Scope and evidence boundary

`services.mas.knowledge.KnowledgeService` indexes explicitly supplied local material. It never opens a business database, calls an LLM, performs OCR, or downloads models. `infra_standards` uses the existing infrastructure table definition inside a separate knowledge SQLite file; this is a registry replica, not an implicit business-data write.

The supplied JTG material is a manually verified **selected excerpt corpus**, not the whole standard. A document opening successfully does not establish text quality. Scanned/empty PDF pages fail ingestion. Formula/table transcriptions require source review and retain their printed/PDF page, section, content type, verification record, original PDF hash, and transcription hash. A `verified` flag is an operator attestation; software cannot independently authenticate that a human checked a source image.

Arithmetic fixtures, model cards, implementation settings and evaluation answers must not be ingested as standard evidence. Synthetic development tests set `is_fixture=true`. Retrieval consumers should set `is_fixture=false` when requesting real normative evidence and keep commentary distinct from normative text.

## Prepare dependencies and models explicitly

Use a dedicated Python 3.12 environment. The verified direct dependency versions are in `requirements-mas.txt`; the CPU PyTorch wheel is installed from its official index first:

```sh
python -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.8.0+cpu
python -m pip install -r requirements-mas.txt
python -m pip check
python tools/prepare_mas_models.py --model-root /path/to/mas-models
```

Only the two fixed official revisions are accepted:

- BAAI/bge-small-zh-v1.5: `7999e1d3359715c523056ef9478215996d62a620`, 512-dimensional CLS embedding, L2 normalized
- BAAI/bge-reranker-base: `2cfc18c9415c912f9d8155881c133215df768a70`, raw sequence-classification logit

The helper only downloads its compiled-in allowlist. It verifies byte counts, every LFS content SHA256, every non-LFS Git blob SHA1, and additional recorded SHA256 values. An optional `--lock path.json` verifies compatibility with the research lock rather than changing these pins. Model directories reject extra files and symlinks. Staged downloads become visible only after verification and an atomic `ready.json` marker. To verify already downloaded files, with **no network access**:

```sh
python tools/prepare_mas_models.py --model-root /path/to/mas-models --verify-only
```

Keep the models under `mas-models/bge-small-zh-v1.5/` and `mas-models/bge-reranker-base/`. Runtime rechecks pinned file hashes and the marker before tokenizer/model loading. Loading uses native Transformers, CPU FP32, `local_files_only=True`, `trust_remote_code=False`, and `use_safetensors=True`. No model repository Python or pickle weights are executed. Default CPU threads are 2, embedding batch 4, reranker batch 1. The model-card MIT declaration and source links are preserved; redistribution must include the applicable copyright/license text. Model weights are not committed or bundled by this task. Model licensing does not grant redistribution rights to JTG documents.

A service probes model availability lazily and retains that result. After installing or repairing model files, construct a new service/backend. Runtime inference resource failures produce explicit degradation; a transient missing embedding index is retried from saved text on subsequent searches.

## API

```python
from pathlib import Path
from services.mas.knowledge import KnowledgeService

service = KnowledgeService(Path('knowledge-index'), model_root=Path('mas-models'))
receipt = service.ingest(Path('verified-excerpts.json'), metadata=metadata)
results = service.search(
    '...', filters={'standard_id': 'JTG 5210-2018', 'edition': '2018',
                    'asset_type': 'road', 'component_type': 'pavement',
                    'jurisdiction': 'CN', 'is_fixture': False}, top_k=5)
trace = service.last_diagnostics
# Passage discovery is a separate, explicitly non-answering contract:
candidates = service.lookup_candidates('IRI', filters={'edition': '2018'})
service.close()
```

`search` and `lookup_candidates` both retain strict metadata/version filters and the same BM25/dense/RRF/reranker pipeline. `lookup_candidates` returns ranked passage locations without the relevance/answer-evidence gates; each row has `evidence_check.status=candidate_only` and the trace says `result_contract=relevance_candidates_only`. An unrelated or low-score passage may therefore appear in this discovery API. It must never be passed to an answer generator as verified answer evidence.

`search` uses `result_contract=bounded_source_evidence`: unchanged relevance thresholds plus the finite request/source-witness checks described below. It is not a natural-language entailment oracle. Broad topic/reference queries without an extracted concrete request retain `general_relevance_only`; this identifies locating material, not proving an answer. Concrete numeric and recognized interrogative operation forms cannot silently fall back to that general status when their target is unresolved.

`top_k` must be an integer from 1 through 5; larger requests raise `ValueError`. Queries must be nonempty, fit the 96-token budget under both available tokenizers, and are never silently truncated. Callers must shorten an overlong query explicitly.

Exact filters: `document_id`, `standard_id`, `code`, `edition`, `is_fixture`, `source_kind`, plus flat `jurisdiction`, `asset_type`, `component_type` matching the document's `applicability` dictionary. Missing requested applicability values do not match. Unknown, null or empty filter values fail. Multiple editions of the same code require disambiguation; there is no fallback to another edition. Recognizable explicit `CODE-YYYY` references in query text further narrow the scope. Arbitrary natural-language version/applicability requirements must still be provided as structured filters by the caller.

Required metadata:

- `document_id`: stable logical document identity; use the same identity to replace it
- `standard_id`, `code`, `edition`, `title`, `source_uri`, `source_kind`
- `is_fixture`: explicit boolean
- `verified_at`: required for real standard evidence
- `effective_date` and `applicability` (dictionary with exact text values): preserved in registry and citations
- Controlled manual transcription additionally requires `source_document_hash` (original PDF SHA256) and source kind `official_pdf_manual_transcription`

TXT/MD use `metadata.page` and `metadata.section` if supplied. Text PDF retains one-based physical PDF pages and requires `extraction_verified=true` for non-fixture material. Any unextractable/blank PDF page currently rejects the entire ingestion, including intentionally blank pages; use a reviewed controlled transcription rather than claiming partial extraction is complete.

Controlled UTF-8 JSON schema:

```json
{
  "schema_version": 1,
  "pages": [{
    "page": 24,
    "printed_page": "18",
    "section": "7.4.5",
    "text": "The exact reviewed transcription",
    "text_sha256": "SHA256 of this text encoded as UTF-8",
    "verified": true,
    "content_kind": "formula",
    "verification": {
      "reviewer": "review identifier",
      "method": "visual_against_official_pdf",
      "page_image_sha256": "SHA256 of the reviewed source page image"
    }
  }]
}
```

Multiple sections may reference the same PDF page. Content kinds are `normative`, `formula`, `table`, `commentary`. Table content must retain full column labels, category, manual/automatic distinction, units and notes. Optional `context_prefix` is repeated on every subchunk, with the prefix included in the token budget. Long tables require that context and newline-delimited complete rows; an oversized row or formula is rejected for finer structured transcription rather than split into misleading fragments.

## Index lifecycle and citation integrity

SQLite holds the registry, immutable input-page snapshots and chunk metadata. Normalized vectors live in local immutable JSON files with recorded hashes; no vector server is required. New vector files are completed before the SQLite transaction points at them. An update atomically replaces the old document and chunks, then deletes the retired vector generation. A failure before commit preserves old records. An interrupted write can leave an unreferenced vector file; it is never searched. Cross-file and SQLite storage are not claimed to be a single transaction.

Same-content, same-standard, same-provenance copies are deduplicated even under a different pathname or proposed document ID. The authoritative duplicate check and replacement run under the same BEGIN IMMEDIATE transaction. When an existing ID is updated into a duplicate of another document, its old record/chunks/vector are removed after the merge commits; the receipt names the canonical document_id and replaced_document_id. Different editions are distinct. Source content and its hash are computed from the same captured bytes. Missing/corrupt vector files rebuild from saved text; model/tokenizer/chunker/source/metadata signature changes rebuild the affected document. Reranker changes also invalidate the stored index signature. Rebuild writes compare a complete committed-row fingerprint, including metadata, provenance, signatures and vector generation; a concurrent metadata/source replacement or deletion cannot be overwritten by an old rebuild snapshot. Unknown/incomplete SQLite schemas are rejected without modification.

Every result includes document and standard IDs, edition/code, source URI/kind, PDF and printed page, section, content kind, applicability/effective date, original-document hash, source-file hash, full-transcription text hash, chunk text hash (`hash`), `is_fixture`, and index signature. `offset_start`/`offset_end` are Python Unicode character offsets into the original page/section text, not bytes or PDF glyph positions. `source_text` is that exact slice; `text` may additionally contain a repeated `context_prefix`. Concatenating source slices in ordinal order reconstructs each full transcription with no gaps.

## Retrieval and abstention

1. Apply strict version/applicability/source filters.
2. BM25 using Chinese overlapping bigrams and Latin words/numbers: at most 20 candidates.
3. Normalized semantic dot product: at most 20 candidates.
4. RRF with `k=60`: union of both lists, at most 40 candidates.
5. Rerank every fused candidate with the local cross-encoder, check requested evidence properties, return at most 5 remaining evidence candidates.

Passages are capped at 384 tokens under both actual tokenizers. Query+passage pairs are checked again against 512 tokens immediately before model inference; no `truncation=True` is used. Paragraph/newline boundaries are preferred while exact page-relative spans are retained.

The unchanged numeric relevance gate requires reranker logit ≥0 and either at least two shared lexical terms covering ≥18% of query terms or dense similarity ≥0.75. BM25-only and no-reranker modes require the literal lexical gate. These thresholds are a conservative small-corpus relevance policy, **not calibrated probabilities**. An independently reproduced near-domain missing-parameter question showed why relevance is insufficient. A separate requested-property guard now runs after relevance filtering in every retrieval mode:

- Explicit measurable attributes and operations are extracted with documented, general synonym groups (such as tolerance/calibration, retention, sampling, retirement, interpolation and approval). Query clauses determine whether a number or a rule is being requested.
- The evidence must name each extracted property. Scalar values must be locally bound to that property's label. Existing post-label forms remain supported; for length, width and thickness, a preposed quantity with a compatible length unit and a short noun modifier also qualifies. This finite form excludes identifier prefixes, dimensionally incompatible units and intervening clause/functional-word boundaries. Decimal-place counts retain their typed form. Clause/type/formula numbers and digits in identifiers are not value witnesses. Speed and acceleration are distinct, and those quantitative requests require the corresponding physical unit. An unresolved concrete numeric target is recorded in `request_coverage.uncovered` and rejected.
- Coordinated requests are split only when both sides have their own interrogative predicate; shared lists such as 轻度、重度权重 stay intact. Property and operation extraction share these boundaries. Functional particles after a recognized property head do not create a duplicate literal property.
- Interrogative operation tails after supported forms such as 如何/怎样/是否/能否 and modal “…吗” are kept as independent requests. Known background fields cannot hide an unhandled action. A finite set of structural operators accepts explicit source witnesses for calculation/conversion, single counting, partition, combination and disposition. Other targets require literal source operation text; permission questions additionally require rule-bearing language. Unrecognized paraphrases may be rejected; they are not declared supported just because a topic is similar.
- Recognized property-head spans take precedence over suffix-based category guesses: physical properties ending in 度 are not severity selectors. Conjunctive degree selectors modify the shared property head. Light/moderate/heavy use the standard equivalents 轻/轻度, 中/中度 and 重/重度; unknown degrees are not silently mapped. An explicit labelled table field can provide its associated comma/semicolon-separated row values.
- Unknown explicit nominal targets in `...的<property>是多少/是什么` and supported bare-property forms require literal evidence; compound targets are checked separately instead of allowing one known attribute to hide an unknown one.
- A general dimensional exception recognizes area = length × a length-valued factor as a width witness. It requires area/m² context and a one-dimensional unit on the multiplier; a unitless coefficient or m³ context does not qualify. Witness text is returned explicitly.

The trace keeps all raw relevance candidates, extracted requested_evidence, request_coverage and evidence_rejections. Accepted rows also carry exact source_witnesses for the bounded checks; no answer text is generated by this layer. Empty output caused by a missing dimension has reason=missing_requested_evidence. Result evidence_check.status distinguishes requested_properties_present from general_relevance_only; neither means machine-certified entailment or authorizes an engineering answer without examining the citation. Property checks establish local explicit support, not universal natural-language comprehension, condition/subject binding, unit conversion or complete answer synthesis. Unrecognized paraphrases and evidence spread across different chunks may be conservatively rejected. The fixed synonym/grammar vocabulary and dimensional pattern are inspectable and tested; they are not a second semantic model. The known missing-calibration-error counterexample is now rejected with real models, while separately constructed explicit-evidence counterparts remain retrievable.

Modes are always explicit:

- `hybrid_reranked`: all three stages ran successfully
- `hybrid_no_reranker`: dense+BM25+RRF, reranker unavailable
- `bm25_only`: semantic model/index unavailable or unusable

An empty result carries the reason in `last_diagnostics`: no matching documents, conflicting editions, unavailable query version, insufficient relevance, or missing requested evidence properties. The trace exposes filtered chunk count, index/model signatures, page/section/hash-bearing BM25/dense/RRF/rerank rankings, Top5 IDs, backend errors and degradation reasons. A high RRF score does not itself establish evidence.

## Verification

```sh
python -m unittest discover -s tests -p 'test_mas_knowledge.py' -v
python -m unittest discover -s tests -p 'test_mas_*.py' -v
```

The knowledge unit suite uses deterministic doubles for model boundaries and real temporary SQLite/vector files. It does not stand in for actual semantic validation. `evidence/t13-real-development-smoke.json` separately records real fixed-model CPU inference with network connections disabled, synthetic long-text token coverage, a full pipeline positive, an out-of-domain empty result, and long-query rejection. The parent-owned independent JTG question evaluation is a separate artifact and must be rerun against the final code hash.

TDD evidence is under `evidence/t13-red-*` and `evidence/t13-green-*`. The first clean full-project run at the 23-knowledge-test snapshot executed 413 tests, with 11 Tk display errors and 1 explicit display skip; it was not a green whole-project run. Final GUI-wide regression belongs to the enclosing integration stage. See the implementation report for exact failing test names and evidence hashes.

## Independent review repair, round 1

The first independent review found three lifecycle races/merge defects and one real-model near-domain missing-parameter false positive. All four have implementation fixes and regression evidence in `evidence/t13-fix-round1/`; independent re-review decides closure. The final repair suite has 42 knowledge tests. Original failures and intermediate verification failures remain archived, including a conservative grammar regression on a formula question that was fixed by decomposing the conjunctive subject rather than changing any score threshold. The 17+4 fixed JTG questions remain parent-owned evaluation, not threshold training data.

## Independent review repair, round 2

Round 1 correctly closed the three lifecycle findings, but further real-model review showed that numbered clauses could satisfy an unbound numeric test, unseen operation requests could hide behind known background attributes, and a degree modifier could be mistaken for a separate property. Round 2 keeps lifecycle code unchanged and separates candidate discovery from bounded source-witness checks. That frozen implementation had 52 knowledge tests; original assertions were retained. Evidence is under `evidence/t13-fix-round2/`.

The disclosed reviewer boundary set has 8/9 expected results on the final round-2 code: all five negatives are empty, the previously regressed light/heavy weight table is restored, and the other two supported grade/formula questions remain found. The remaining short question “IRI的计量单位是什么？” still fails the unchanged relevance gate, as it also did before the fixes. This is an explicit existing short-query boundary, not a claimed success. `lookup_candidates` is available for transparent passage discovery; it does not convert that `search` failure into an answerable-evidence pass. The parent owns the fixed 17+4 standard evaluation and final independent closure.

The bounded grammar is deliberately finite. It does not promise arbitrary paraphrase understanding, multi-clause logical entailment, all condition/subject bindings, full table answer extraction or mathematical unit conversion. Expanding that contract requires a separately reviewed evidence representation or verifier, rather than silently adding permissive score thresholds. Current results preserve references and raw source strings so callers can review what a check actually established.


## Escalated structural repair, round 3

The complete round-2 parent evaluation was **18/21**: P05, P13 and P14 were false rejections. The corresponding failure JSON/log remain in `evidence/t13-real-acceptance-fix2.*`. Independent review closed RV-T13-001–005 within their bounded contracts and opened RV-T13-006–008. An escalated independent review supplied the three structural corrections documented above; it did not authorize a universal language verifier, a new property vocabulary, changed thresholds or different source facts.

The added paired tests exercise compatible preposed/postposed length quantities versus references, identifiers, incompatible dimensions and neighboring properties; independently predicated conversion/numeric requests versus missing or unknown sibling requests; property spans versus severity selectors. Existing missing-parameter/operation, unknown-degree, dimensional, lifecycle and degradation assertions remain. Final evidence and exact frozen hashes are in `evidence/t13-fix-round3/`; independent final closure is recorded separately. The old short IRI-unit retrieval miss remains outside these targeted corrections and must not be counted as a passing query.
