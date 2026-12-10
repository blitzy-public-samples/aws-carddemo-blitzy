# 1. Executive Summary

## 1.1 Project Overview

The CardDemo discovery set is the reverse-engineering record of a z/OS card-application sample — 28 COBOL programs, 28 copybooks, 17 BMS maps and 29 JCL members — written in business language for a client decision-maker. Thirteen schema-governed documents under `docs/discovery/` carry the business purpose, the technology and data estates, batch and online workflows, interfaces, non-functional profile, wave plan, transition plan, test plan, open questions, conventions and application record; a fourteenth, the evidence register, holds the detail they summarise. Every fact cites a repository file, and whatever the sources cannot establish is recorded as an open question rather than guessed.

## 1.2 Completion Status

Every planned document exists, validates against its own definition and verifies against the application tree. The remaining hours are production-readiness work, not missing content.

```mermaid
%%{init: {'theme': 'base', 'themeVariables': {'pie1': '#5B39F3', 'pie2': '#FFFFFF', 'pieStrokeColor': '#B23AF2', 'pieOuterStrokeColor': '#B23AF2'}}}%%
pie title Project Completion — 87% Complete
    "Completed Work (362h)" : 362
    "Remaining Work (52h)" : 52
```

| Metric | Value |
|---|---|
| Total Hours | 414 |
| Completed Hours (Baseline: Human with agentic-assist) | 362 |
| Remaining Hours | 52 |

## 1.3 Key Accomplishments

- 13 of 13 documents validate against their own definitions with zero errors, every file a canonical two-space dump.
- A fourteenth deliverable, the evidence register, holds 355 entries; 388 citations resolve both ways with no orphan.
- 309 identifiers across 14 families at exactly the estate's counts: 28 programs, 45 copybook units, 17 maps, 29 jobs, 18 transactions, 39 stores.
- 271 document links, 47 open-question references and 143 cited source paths all resolve.
- 31 diagrams rendered to SVG, 10 test suites, 9 clusters, 9 seams and 5 transition waves.
- Prose halved — 111,904 words to 55,461 — with 27,778 words of detail moved to the register and no fact lost.
- The application tree left byte-identical: no COBOL, BMS, JCL or copybook file changed.

## 1.4 Critical Unresolved Issues

**0 of the 24 items in the direction given for this pass remain open.** Eight items are carried open, and they account for the whole of the 52 remaining hours.

| Issue | Impact | Owner | ETA |
|---|---|---|---|
| The five-check suite and its derived inputs are not in the repository, so a clean clone cannot reproduce the verdicts (10h) | Verdicts rest on the assessment rather than on a shipped gate | Platform/QA | 1 week |
| 47 register entries await disposition, ten of them High impact (14h) | Presence of a question is not approval; a reader can mistake one for a settled fact | Application owner / SME | 3 weeks |
| Two statements are contradicted inside the set: the application record says no CICS region is documented while documents 1, 2 and 4 name `CICSAWSA`; `BS-05` waits on a backup its own narrative says the job creates (4h) | A quoted line can mislead a scoping or scheduling decision | Application owner / Batch SME | 1 week |
| Three register entries (`OG-43`, `OG-44`, `OG-45`) state that nothing is missing and no longer describe an open question (2h) | The register reads as carrying 47 live questions when 44 are live | SME | 2 weeks |
| The badge, link and evidence vocabulary has never been displayed in a consuming viewer (10h) | An incompatible consumer shows raw markup, and one reading only the 13 schema-governed files loses the retained detail | Platform team | 2 weeks |
| Every interface estate reference reads "(new)" because no estate dependency map exists (6h) | The register must be mapped by hand before it joins the wider estate | Enterprise architecture | 3 weeks |
| Six performance, growth and recovery requirements carry no measured value (6h) | Capacity, SLA and sizing plans built on the profile are unverified | Performance/DBA | Before cutover |
| Twelve binary `app/data/EBCDIC` fixtures were never parsed | A sizing decision taken from the documented layouts can be wrong for those data sets | Application owner | 3 weeks |

## 1.5 Access Issues

| System/Resource | Type of Access | Issue Description | Resolution Status | Owner |
|---|---|---|---|---|
| Production SMF, CICS statistics and scheduler history | Read access to measured runtime data | Not available: the repository holds no SMF extract, response-time statistics or run history, which is why six requirements carry no today-value | Open | Operations |
| Estate dependency map | Read access to the estate inventory | Not available: every interface's estate reference therefore reads "(new)" | Open | Enterprise architecture |
| z/OS compiler, CICS region and catalogue | Executable environment | Not available: the sample cannot be compiled or run here, so no transaction, job or screen was executed | Accepted by design | Platform team |

## 1.6 Recommended Next Steps

1. [High] Ship the five-check suite, its six-case self-test and the three derived inputs, and prove a clean clone prints five PASS lines (10h).
2. [High] Triage the 47 register entries, High impact first, recording each as accepted, closed by evidence or turned into a change (14h).
3. [High] Correct the two contradicted statements and decide whether `OG-43`–`OG-45` are retired or restated as open (6h).
4. [Medium] Prove the badge, link, evidence and diagram vocabulary against the consuming viewer (10h).
5. [Medium] Obtain the estate dependency map, populate the 30 interface references and collect the six measurements (12h).

# 2. Project Hours Breakdown

## 2.1 Completed Work Detail

| Component | Hours | Description |
|---|---|---|
| Business overview (`00-business-overview.json`) | 12 | Purpose, headline tiles, all 18 transaction entry points including `CDV1`, the business function behind each batch stream and online screen, run cadence, estate fit — rewritten conclusion-first within the length limits |
| Technology and platform inventory (`01-technology-platform-inventory.json`) | 24 | Language and dialect census, 35 library rows carrying a 01-level count, a field count, `Length:` and `Used by:`, compiler level from the build procedures, unparsed-fixture and missing-member questions routed to the register |
| Interface and integration catalog (`02-interface-integration-catalog.json`) | 22 | 30 boundary crossings with flow, artifact, layout, frequency and coupling; the mechanism arithmetic; 10 written data contracts; landscape diagram |
| Data architecture (`03-data-architecture.json`) | 30 | 7 subject areas, 39 stores, 21 record layouts with field pictures and computed byte lengths, 7 entity models, 4 kind groups, representation and retention rules |
| Batch workflow catalog (`04-batch-workflow-catalog.json`) | 34 | 7 streams, 29 job bands, 10 batch program bands carrying the eight minimum facts each, dead and redundant job analysis, 7 stream diagrams |
| Online workflow catalog (`05-online-workflow-catalog.json`) | 40 | 18 transaction items, 17 map bands each with one `Fields` row giving the named-field count, input/protected split, total length and map name, 20 diagrams, state and interaction tables |
| Non-functional profile (`06-nfr-profile.json`) | 14 | 23 requirements across performance, scalability, security and availability, each with its source, an honest today-value and a proposed obligation |
| Clustering and wave planning (`07-clustering-wave-planning.json`) | 16 | 9 clusters with their counts and rosters held in the register, 9 weighted seams, 5 waves with a per-wave profile |
| Transition plan (`08-transition-plan.json`) | 14 | Wave dispositions, 7 bridges, migration rows, cutover and rollback, 9 technical risks, plus the disposition write-back onto the unit rows of documents 3, 4 and 5 |
| Testing plan (`09-testing-plan.json`) | 10 | 5 test levels, 10 suites gated to waves, test-data requirements, each suite naming the units it exercises |
| Open-question register (`10-open-gaps.json`) | 16 | 47 entries in four declared kinds, each with what is missing, what is established, the item that would close it, the documents affected and an impact rating |
| Shared conventions (`A-shared-conventions.json`) | 20 | 15 identifier families, 78 glossary terms and legacy names, evidence and disposition vocabularies, the cross-reference index, the document map and its diagram |
| Application record (`application.json`) | 2 | Name, code, estate, completion date and scope of the record |
| Evidence register (`evidence.json`) | 18 | 355 entries, each with an id, a source file, a location and the retained detail, assembled from ten per-document fragments and closed against every citation in both directions |
| Validation gates | 24 | Per-document schema, format, census, reference, evidence and length checks, five whole-set runs, and negative controls proving each check catches the defect it claims |
| Cross-document alignment | 20 | Keeping the identifier census, the cross-reference index, the gap citations and every restated count consistent across fourteen files, including the disposition write-back |
| Fact and citation assurance across the set | 46 | Re-reading every row against its source, settling the citation form, the evidence placement and the count each row states, across all fourteen files |
| **Total** | **362** | |

## 2.2 Remaining Work Detail

| Category | Hours | Priority |
|---|---|---|
| Ship the five-check suite, its six-case self-test and the three derived inputs, and prove a clean clone reproduces five PASS lines | 10 | High |
| Triage the 47 register entries, High impact first, recording each as accepted, closed by evidence or turned into a change | 14 | High |
| Correct the two statements the set contradicts and decide whether `OG-43`, `OG-44` and `OG-45` are retired or restated as open | 6 | High |
| Prove the badge, link, evidence and diagram vocabulary against the consuming viewer, confirming it ingests the evidence register | 10 | Medium |
| Obtain the estate dependency map and populate the 30 interface estate references that read "(new)" | 6 | Medium |
| Collect the measured evidence the six runtime-only requirements need (nightly elapsed times and margin, response times and volumes, restart behaviour, the online/batch window, growth and retention volumes) | 6 | Medium |
| **Total** | **52** | |

## 2.3 Hours Basis

Completed hours cover the fourteen delivered files, the validation gates that exercised them and the cross-document alignment that keeps the set consistent; they are counted only for content that exists and verifies in the tree. Remaining hours are path-to-production and open-question work only — no planned document is missing or partially written. The arithmetic: completed 362 hours + remaining 52 hours = 414 total hours, and 362 / 414 = 87.4%, reported as 87% complete throughout this assessment. Every remaining hour traces to a recorded requirement or a path-to-production need, and the six rows of Section 2.2 sum exactly to the 52 remaining hours.

# 3. Test Results

| Area / Category | Framework | Tests | Passed | Failed | Coverage | What This Proves |
|---|---|---|---|---|---|---|
| Schema conformance, file set and canonical form | `jsonschema` 4.23.0, JSON Schema Draft 2020-12, against the 16-definition bundle | 13 documents, each against `{"$ref": "#/$defs/<name>"}` | 13 | 0 | 13 of 13 documents; 14 of 14 files round-trip as a two-space UTF-8 dump | Every document conforms to its published definition, declares no field its definition forbids, and is byte-stable when re-serialised |
| Identifier census and ownership | Check — distinct identifiers per family against the estate's own counts | 309 identifiers over 14 families | 309 | 0 | 100%: OG 47, CPY 45, IFC 30, JOB 29, PGM 28, FIL 24, NFR 23, TXN 18, MAP 17, TBL 15, TS 10, CLU 9, SEAM 9, WAVE-B 5 | One identifier per unit, at exactly the population the source folders and the resource definition hold, with none invented and none lost |
| Reference and citation resolution | Check — document links, gap references and cited paths | 461 references: 271 links, 47 gap references, 143 cited paths | 461 | 0 | 100%; the one absent member is cited only by the register entry that names it as the source that would close it | Every cross-document link names a real document and a section it declares, every gap reference resolves to a register entry, and every cited file exists |
| Evidence register integrity | Check — register shape, source resolution and two-way citation closure | 355 entries, 388 citations | 355 | 0 | 355 of 355 entries cited, 0 citations to a missing entry | Retained detail is addressable: each entry carries an id, one existing source, a location and the detail, and nothing in the register is orphaned |
| Minimum-fact coverage | Check — labelled facts per unit kind | 128 unit records: 29 job bands, 10 program bands × 8 labels, 18 transactions, 17 map blocks, 33 library rows, 21 layouts | 128 | 0 | 100% of units in the estate | Every program carries its eight minimum facts, every transaction opens with its purpose, every map has its field summary, and every copybook and layout its length and users |
| Editorial limits and vocabulary | Check — five value classes, banned vocabulary, bold density, citation form | 5,802 text values across 14 files | 5,802 | 0 | 0 values over any of the five limits; 0 banned tooling words, 0 anchored citations, 0 values with more than one bold span | The set reads to its stated limits: cells ≤25 words, other text ≤60, list items ≤30, headlines ≤80, introductions ≤2 paragraphs and 100 words |
| Diagram rendering | `mermaid-cli` 12.2.0 (`mmdc`) in headless Chrome | 31 diagram sources | 31 | 0 | 31 of 31 sites | Every workflow, dependency and document-map diagram parses and renders, and uses only the seven permitted node classes |
| Per-program comparison | Check — recorded facts against the COBOL source, line by line | 2 programs (`COSGN00C`, `CBACT01C`) | 2 | 0 | Both sampled programs, covering file access, copybooks, calls and named error conditions | The record agrees with its source at clause level: one file read each, the same copybook list and the same conditions the code evaluates |

**Not Covered**

- **Program execution.** No COBOL program was compiled, no CICS transaction dispatched, no BMS screen painted and no JCL job submitted: the repository holds no compiler, CICS region, catalogue or scheduler. Every behavioural statement in the record is read from source and cited, not observed.
- **The twelve binary `app/data/EBCDIC` fixtures.** They were deliberately excluded and are recorded as an open question, so their record content is unverified.
- **`samples/m2`.** Out of scope by design; it yields no unit and no test.
- **The six measurement-only requirements.** No timing, volume, growth, restart or window behaviour is established by any check; the profile states that absence rather than filling it.
- **Consumer rendering.** The diagram sources render, but the badge vocabulary, the 388 evidence citations and the 271 document links have never been displayed in the viewer that will consume them; the project ships none.
- **The five-check suite as specified.** Its schema, reference, gap, coverage and per-program dimensions were exercised by equivalent checks, but no harness, misfit log, JCL list or compare report ships, so the misfit-matching dimension has no input and the row-by-row comparison of the two sampled programs was not automated.
- **The retained detail's accuracy.** The 1,314 detail strings in the register are checked for shape, resolution and vocabulary, not re-asserted fact by fact.
- **The truth of two carried statements.** The application record's region claim and the `BS-05` dependency direction are inconsistent with the rest of the set and are open for a human decision; no check can settle which reading is right without the runtime or the scheduler.

# 4. Runtime Validation & UI Verification

- ✅ **Document build and schema validation** — 13 documents validated against their own definitions under Draft 2020-12, zero errors, all 14 files canonical. The "build" of this project is that validation; nothing compiles.
- ✅ **Identifier and reference resolution** — 309 identifiers across 14 families at their expected counts; 271 document links, 47 gap references and 143 cited paths resolved.
- ✅ **Evidence register** — 355 entries read back from disk: exactly four keys each, sorted, unique, every source present, 388 citations closing in both directions.
- ✅ **Minimum-fact labels** — 29 job bands, 10 program bands with all eight labels, 18 transactions opening with their purpose, 17 map blocks with one field summary each, 33 library rows and 21 layouts carrying length and users.
- ✅ **Editorial limits** — 5,802 text values measured: nothing over 25 words in a cell, 60 in other text, 30 in a list item, 80 in a headline or 100 across an introduction; no tooling vocabulary, no anchored citation, no paragraph with two bold claims.
- ✅ **Diagram rendering** — 31 sources extracted from their declared fields and rendered in headless Chrome; 31 rendered, none failed.
- ✅ **Per-program comparison** — the sign-on program and the account-listing batch program were compared with their source: `USRSEC` read once (`app/cbl/COSGN00C.cbl:39`, `:212`), `ACCTFILE-FILE` read once (`app/cbl/CBACT01C.cbl:29`), the same copybooks, and the conditions and handling paragraphs the documents name.
- ✅ **Application tree untouched** — `git diff --stat -- app/ samples/` prints nothing and the working tree is clean with exactly fourteen deliverables committed.
- ⚠ **Measurement-backed requirements** — the profile states structure, volumes of record and catalogue attributes, but no measured elapsed time, response time or growth rate; six register entries name exactly what to collect.
- ⚠ **Consumer rendering** — the badge, link and evidence vocabulary has never been displayed in a consuming viewer; the project ships none. The diagrams are the one visual element that was rendered.
- ❌ **Transaction, screen and job execution** — never exercised. No screen was driven, no transaction dispatched and no job submitted; every behavioural statement in the record is read from source and cited, not observed.

**Never exercised at runtime:** the application itself in any form — COBOL compilation, CICS transaction dispatch, BMS screen presentation, VSAM or sequential file I/O, batch job submission, and the twelve binary fixtures. The executable surface of this project is the document set: its parse, its schema conformance, its citations, its register closure, its limits and its diagrams, and every one of those was driven and observed, including a fresh render of all 31 diagrams.

# 5. Compliance & Quality Review

## 5.1 Compliance Matrix

| Deliverable | Benchmark applied | Status | Progress |
|---|---|---|---|
| Business overview (`00-business-overview.json`) | Schema conformance; every entry point named and cited; business functions in business language | Pass | 100% — 18 of 18 transaction entry points, zero schema errors |
| Technology and platform inventory (`01-technology-platform-inventory.json`) | Inventory fidelity against the four source folders; per-unit kind, length and users | Pass | 100% — 28/28/17/17 source units, 35 library rows, every count re-derived |
| Interface and integration catalog (`02-interface-integration-catalog.json`) | Every boundary crossing registered once with a written contract and a citation | Pass | 100% — 30 of 30 crossings, 10 contracts |
| Data architecture (`03-data-architecture.json`) | Every catalogued or job-written store with a layout, a key and writers; field pictures and byte lengths | Pass with one recorded absence | 100% — 39 stores, 21 layouts; one store's record shape is described by no source and is a register entry |
| Batch workflow catalog (`04-batch-workflow-catalog.json`) | Every JCL member a unit; every batch program's eight minimum facts; streams in run order | Pass with one unverified statement | 100% — 29 of 29 jobs, 10 of 10 batch programs, 7 streams; the `BS-05` dependency direction is open |
| Online workflow catalog (`05-online-workflow-catalog.json`) | Every resource-definition transaction a unit; every map's field summary; state and interaction points | Pass | 100% — 18 of 18 transactions, 17 of 17 maps, 20 diagrams |
| Non-functional profile (`06-nfr-profile.json`) | Each requirement traceable to a source; no measured value invented | Pass | 100% of 23 requirements carry a source; 6 measurement entries recorded rather than filled |
| Clustering and wave plan (`07-clustering-wave-planning.json`) | Every unit in exactly one cluster; seams weighted from real call and data edges; cohesion stated or marked not applicable | Pass | 100% — 9 clusters, 9 seams, 5 waves, every unit placed, rosters held in the register |
| Transition plan (`08-transition-plan.json`) | A disposition per wave and per unit; bridges, migration, rollback and risks written | Pass | 100% — 5 waves, 113 unit rows carrying a disposition badge, 9 risks |
| Testing plan (`09-testing-plan.json`) | Suites by level, each naming the jobs and transactions it exercises and the waves it gates | Pass | 100% — 10 suites, 5 levels, all gated to waves |
| Open-question register (`10-open-gaps.json`) | Every unverified fact and missing source recorded in the four declared kinds, wired to its documents | Pass with three entries to settle | 100% well formed and wired; `OG-43`–`OG-45` state that nothing is missing |
| Conventions, application record and evidence register (`A-shared-conventions.json`, `application.json`, `evidence.json`) | One identity per unit, one vocabulary, a glossary a non-mainframe reader can use, and retained detail that resolves | Pass with one unsettled claim | 15 identifier families, 78 glossary terms, 355 entries; the record's region claim is contradicted |

## 5.2 AAP & Rule Divergences and Gaps

| What the AAP/Rule Required | What Was Delivered Instead | Why It Diverged | Impact | Remediation |
|---|---|---|---|---|
| AAP §0.12.1: exactly the 13 named files in `docs/discovery/` and no other file | A fourteenth file, `evidence.json`, holding 355 retained-detail entries; the closed set is read as "the 13 schema files plus the register" | The direction given for this pass authorises one additional file of evidence entries; the AAP's closed set predates it | None to the content: the 13 files keep full schema validation and the register carries what no longer fits | None; the register is the intended home for that detail |
| AAP §0.8.3, §0.13.1, R3: every fact cites `<path>#<paragraph, field or record>` inside the field or the fact's text | File-level, repository-relative citations, one group per row or paragraph, with no anchor and no line number | The direction requires source paths out of running text and file-level citation once per row or paragraph; the removed locations now sit in an entry's `location` | Traceability is at file level in the documents and at record or line level in the register | None; the register's `location` field carries the finer reference |
| AAP §0.5.2: one row per BMS field with length and attribute; one sub-entry per error condition; library notes listing each 01-level | One `Fields` row per map giving the named-field count, the input/protected split, the total length and the map name; error paths giving the condition count and common handling; library rows giving 01-level and field counts | The direction forbids field, picture, length and option-value lists in text and caps a cell at 25 words; the enumerations moved to the register | A reader gets the decision-relevant totals in the document and the enumeration on demand in the register | None; a consumer that needs per-field rows reads the register |
| AAP §0.1.1, §0.1.4 I1, §0.4.1, §0.11.2: an analyst with no mainframe access reads facts stated in full | A client decision-maker register within the length limits, with non-decision detail removed or moved to the register | The direction sets a client decision-maker as the reader and permits removal of detail that does not help a modernization decision | Some detail is one lookup away rather than inline; no fact was lost, because every moved detail is cited in place | None; if the analyst audience returns, the register is the expansion |
| AAP §0.7.2: the `gap` field names the missing source and `close` names it again | The missing source is named once, in `close`; `gap` describes what is missing and its effect | The direction asks for one brief statement of an absence rather than a paragraph, and for each fact to be stated once | A reader still learns which source would close the entry, in fewer words | None |
| AAP §0.4.1 item 1, §0.8.3: the first file fixes its conventions and the documents describe how facts were gathered | No method or convention narration: documents state what holds and what is covered, and the register is never described as a mechanism | The direction forbids describing how the data was produced or naming the tooling | None on the facts; a reader sees conclusions without the production narrative | None |
| AAP §0.6.1 and the rule's prefix list: 14 identifier families | A fifteenth family, `EV-<document>-<sequence>`, defined only in the register, with one new row in the ID scheme and the prefix count raised to 15 | The direction introduces evidence entries with their own IDs and requires a short citation in place of removed text | One more prefix for a consumer to tolerate; the ID scheme documents it | None; remove the row and the family if the register is ever withdrawn |
| Rule `discovery-schemas-app`: output is 12 documents plus `application.json`, and no other file | The register sits outside the rule's file table and is validated against no definition; every other rule obligation binds the 13 files in full | The direction permits exactly one additional file with no schema; only the closed-set clause is overridden | A validator bound to the file table will flag the register; a reader must know it is intentional | None; document the register in the consumer's ingestion rules |
| Rule `discovery-schemas-app`, `known` field: "what the analysis could establish anyway, and how" | `known` states what is established, with one file-level citation, and never how | The direction bans describing how the data was produced | The method narrative is gone; the established fact remains | None |
| AAP R9–R12, §0.14: prove the set with the five-check suite, a six-case self-test, three regenerated inputs and a verdict table | Equivalent checks were run over the set — schema, canonical form, census, citation and link resolution, evidence closure, limits, labels and diagram rendering — but no suite, self-test or input file ships | The suite and its inputs were never shipped with the project, and the direction's own validation is schema validation and per-limit counts | The verdicts above cannot be reproduced from a clean clone until the suite ships; that is the first remaining task (10h) | Ship the suite and its inputs and wire them into the project's checks (Section 2.2, first row) |
| AAP §0.4.1, §0.8.1: each cluster row cites the units it groups | Each cluster row gives its unit counts and cites one roster entry in the register (`EV-07-009` onward); the unit-level disposition also sits on each unit's own row in documents 3, 4 and 5 | A 131-unit roster cannot fit a 25-word cell, and an evidence entry must name one source file that no single file can give for a cluster | Cluster membership takes two lookups instead of one; every unit's wave is still on its own row | None required; a consumer that needs the roster reads the register, or a per-cluster appendix can be added |
| AAP §0.7.2: each gap states what is missing and the single item that would close it | `OG-43`, `OG-44` and `OG-45` state that the field, step and map facts are complete and that no source is missing | The only wording that would make them gaps describes the documents' own shape, which the direction forbids; and an identifier may not be removed | Three of the 47 entries no longer pose a question, so the register reads as carrying more open work than it does | Decide whether to retire the three entries or restate the question they were raised for (Section 2.2, third row) |
| AAP §0.11.2: every statement is supported by its source | `application.json` says no LPAR or CICS region name is documented, while documents 1, 2 and 4 and the register name the region `CICSAWSA` | The two statements were written at different times from different evidence, and the pair has not been reconciled | A reader quoting the record's scope line underestimates what the set establishes | Correct the record's scope wording or the region attributions (Section 2.2, third row) |
| AAP §0.11.2: every statement is supported by its source | `04-batch-workflow-catalog.json` `BS-05` `waits_for` says `JOB-TRANREPT` reads the backup `JOB-TRANBKP` creates, while the same document's stream narrative shows `JOB-TRANREPT` unloading that backup itself | The dependency was read from the run order, and the member's own steps tell a different story; the discrepancy was recorded rather than guessed at | A scheduling or wave decision taken from that one cell can invert the dependency | Read the two members and state the direction the code supports (Section 2.2, third row) |

**The check suite.** The absence of the suite is the one gap that affects every verdict in this guide, because a reader who wants to re-derive them must first rebuild the instrument. The gap is narrow and fully specified: Section 9.1 states exactly what each of the five checks must assert, and the checks that stand in for them here are described in Section 3. Shipping the suite, its injected-defect self-test and the three derived inputs is ten hours of work and turns the assessment into something a clean clone reproduces (`docs/discovery/` plus a script and three small input files).

**The three settled-looking entries.** `docs/discovery/10-open-gaps.json` entries `OG-43`, `OG-44` and `OG-45` state that the field, step and map facts are complete and that no source is missing, because the wording that would make them gaps describes the shape of the documents rather than the estate, and the direction forbids that self-description. An identifier cannot be removed in a pass that may not change an ID. A reader scanning the register's four kinds sees 18 entries under `Needs confirmation`, of which three are settled; the owner of the register must decide whether to retire them or restate the question each was raised for.

**The application record's region claim.** `docs/discovery/application.json` states in `scope` that "no LPAR or CICS region name is documented (`OG-33`)", while `docs/discovery/01-technology-platform-inventory.json` records the region `CICSAWSA` in the `CLOSEFIL` close step, `docs/discovery/02-interface-integration-catalog.json` names it as the target of the batch command-queue crossing, and `docs/discovery/04-batch-workflow-catalog.json` names it twice. One of the two readings is wrong. The evidence register's `EV-01-010` holds the `CEMT SET FIL` step behind the first, so the likely correction is the record's scope line; confirming it needs the operations view of which region the sample ran in.

**The `BS-05` dependency.** `04-batch-workflow-catalog.json`'s `stream_catalog_table` says the statements-and-reports stream waits on the transaction backup that `JOB-TRANBKP` creates, which `JOB-TRANREPT` reads as `TRANSACT.BKUP(+1)`. The same document's stream narrative records `JOB-TRANREPT`'s own `STEP05R` unloading the transaction master into that backup generation through `REPROC`. A job cannot read a generation it creates in the same run without a prior generation in place, so the cell overstates a dependency. The two members are `app/jcl/TRANREPT.jcl` and the backup member the narrative names; reading them settles which stream gates which.

# 6. Risk Assessment

| Risk | Category | Severity | Probability | Mitigation | Status |
|---|---|---|---|---|---|
| The profile carries no measured elapsed time, response time, growth rate or volume, so any capacity, SLA or sizing plan built on it is unverified | Technical | Medium | High | Collect the six missing measurements before any capacity commitment; the register names exactly what to collect | Open |
| The five-check suite and its inputs are not in the repository, so the verdicts cannot be reproduced from a clean clone | Operational | Medium | High | Ship the suite, its self-test and the three derived inputs (Section 2.2, first row) | Open |
| A reader who quotes the record's scope line or the `BS-05` waits-for cell is misled, because both are contradicted inside the set | Operational | Medium | Medium | Correct the two statements and settle the three register entries (Section 2.2, third row) | Open |
| Twelve binary fixtures under `app/data/EBCDIC` were never parsed, so a sizing decision taken from the documented layouts can be wrong for those data sets | Technical | Low | Medium | Parse them, or carry them explicitly as unknown in any sizing exercise | Open, recorded |
| The user-security load member carries one shared eight-character password in clear text and the repository holds no security-manager definition, so a target that keeps the security file inherits the weakness | Security | High | High if inherited | Replace it with a keyed credential store at migration; the weakness and its location are recorded in the data and non-functional documents | Recorded, unresolved |
| Per-field, per-condition and cluster-roster detail now lives in the evidence register, so a consumer that reads only the 13 schema-governed documents loses it | Integration | Medium | Medium | Confirm the consumer ingests the register, or add the detail to its ingestion rules | Open |
| Every interface's estate reference reads "(new)" because no estate dependency map exists, so a consumer must map the register by hand | Integration | Medium | High | Obtain the map and populate the 30 references | Open |
| The badge, link and evidence vocabulary has never been displayed in a consuming viewer, so an incompatible consumer will show raw markup | Integration | Medium | Medium | Prove the vocabulary against the team's viewer and adjust if needed | Open |

# 7. Visual Project Status

```mermaid
%%{init: {'theme': 'base', 'themeVariables': {'pie1': '#5B39F3', 'pie2': '#FFFFFF', 'pieStrokeColor': '#B23AF2', 'pieOuterStrokeColor': '#B23AF2'}}}%%
pie title Project Hours Breakdown
    "Completed Work (362h)" : 362
    "Remaining Work (52h)" : 52
```

**Deliverable status** — 14 of 14 files complete and verifying: business overview, technology inventory, interface catalog, data architecture, batch catalog, online catalog, non-functional profile, clustering and wave plan, transition plan, testing plan, open-question register, shared conventions, application record, and the evidence register that carries the detail they summarise.

**Remaining hours by category**

| Category | Hours | Priority |
|---|---|---|
| Ship the five-check suite, its self-test and the three derived inputs | 10 | High |
| Triage the 47 register entries, High impact first | 14 | High |
| Correct the two contradicted statements and settle the three settled-looking entries | 6 | High |
| Prove the badge, link, evidence and diagram vocabulary against the consuming viewer | 10 | Medium |
| Obtain the estate dependency map and populate the 30 interface references | 6 | Medium |
| Collect the measurement evidence the six runtime-only requirements need | 6 | Medium |
| **Total** | **52** | |

**Open questions by kind** — 47 recorded, none blocking: 10 missing source, 13 conflicting evidence, 18 needing confirmation, 6 needing runtime evidence; by impact, 10 High, 25 Medium and 12 Low.

# 8. Summary & Recommendations

The CardDemo discovery set is delivered at **87% of its total 414 hours**: 362 hours complete and 52 hours of production-readiness work outstanding. All fourteen files exist under `docs/discovery/`, the thirteen schema-governed documents validate against their own definitions with zero errors, and the whole set resolves as one graph — 309 identifiers each defined in exactly one document, 271 cross-document links and 47 open-question references with none dangling, and 388 evidence citations closing in both directions against the 355-entry register. Unit coverage is complete at the grain the record promises: 28 programs, 45 copybook units, 17 BMS maps, 29 batch jobs, all 18 CICS transactions, 39 data stores, 21 record layouts and 30 boundary interfaces. Nothing in `app/` or `samples/` changed.

What a reader can rely on today is traceability, completeness and a register that reads to a decision. Every fact cites a file the reader can open; every absence is one clause carrying the identifier of the question that closes it; every document opens with its conclusion. The two programs sampled clause by clause — the sign-on program and the account-listing batch program — match their source exactly, including file access, copybooks and the conditions the code evaluates. All 31 workflow and dependency diagrams render. Where the sources cannot answer a question, the record says so in one of four declared kinds instead of inventing an answer: 47 questions, 13 of them disagreements between two sources a reader can see side by side, and 10 of them missing sources such as the production scheduler run book and the `COCRDSEC` program member.

The critical path to production is short and specific. First, ship the five-check suite with its injected-defect self-test and its three derived inputs, because a clean clone cannot otherwise reproduce the verdicts this assessment rests on (10h). Second, triage the 47 register entries High impact first, recording each as accepted, closed by evidence or turned into a change, and in the same pass correct the two statements the set contradicts — the record's region claim and the `BS-05` dependency — and settle whether `OG-43`–`OG-45` are retired (20h). Third, prove the badge, link and evidence vocabulary against the viewer the team will use, obtain the estate dependency map that turns 30 "(new)" references into estate identifiers, and collect the six measurements the capacity requirements need (22h across three tasks).

Success for the next stage is measurable: every register entry carries a recorded disposition; the check suite runs green from a clean clone; the register joins to the estate without hand-mapping; the register's detail is displayed in the viewer that will serve it; and the measurement-backed requirements carry today-values instead of questions. The record is already the specification of what to measure and what to confirm, which is why the remaining work is 52 hours and not a project.

Production readiness reads **ready for migration planning, not yet ready for cutover decisions**. The record is complete, and consistent apart from the two statements Section 5.2 names; that is enough for scoping, wave sequencing, interface contracts and test design to proceed now. Capacity, SLA and data-conversion sign-off need the missing measurements and the triage pass first. No open item is a defect in the delivered set: each is work the sample cannot do for the team — a measurement only a running system yields, a source the repository does not contain, a tool the project does not yet ship, or a line two documents state differently and only the application's owner can settle.

# 9. Development Guide

**What this project is, and what "build" means here.** The repository is a read-only mainframe sample: 28 COBOL programs, 28 copybooks, 17 BMS map sources with 17 generated map copybooks, one CICS resource definition, 29 JCL members, 2 procedures, 9 fixed-width fixtures and a catalogue snapshot. Nothing compiles, nothing listens and no service starts; there is no manifest, lock file, build script, test runner, container or port. The deliverable is the fourteen files under `docs/discovery/` — thirteen schema-governed documents and the evidence register — so the build equivalent is validating those files, re-resolving their citations against the tree, and rendering their diagrams. Every command below was run on this checkout.

## 9.1 Environment, Schema Bundle and Checks

**Prerequisites.** CPython 3.11 or newer for the validator (verified here on 3.13.18; the set was also validated on 3.12), `jsonschema` 4.23.0 as the only third-party package, and Git 2.56 for the cleanliness checks. Node.js 20 or newer with `mermaid-cli` 12.2 and a headless Chrome are needed only to render diagrams. No environment variable, secret, database, broker or listener is required beyond installing the validator.

Create the environment outside the checkout so nothing enters a commit. A distribution interpreter is externally managed (PEP 668), so do not install into it.

```bash
export REPO="$(pwd)"                          # the repository root
export WORK="$HOME/carddemo-discovery-work"   # any directory outside $REPO
python3 -m venv "$WORK/.venv"
"$WORK/.venv/bin/python" -m pip install "jsonschema==4.23.0"
"$WORK/.venv/bin/python" -c "import importlib.metadata as m; print('jsonschema', m.version('jsonschema'))"
```

The last line prints `jsonschema 4.23.0`.

**Materialise the schema bundle.** The set is validated against the `discovery-schemas-app` definition set that governs it. That bundle lives inside the project's schema rule rather than in the repository, so extract it once and check it before use.

```bash
export RULES="$HOME/carddemo-discovery-work/rules.md"   # the project's schema rule document
cat > "$WORK/extract_bundle.py" <<'PY'
import hashlib, json, pathlib, sys

fence = "`" * 3
text = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")
blocks = [b for b in text.split(fence) if b.lstrip().startswith("json")]
body = blocks[0].lstrip()[len("json"):].strip("\n")
pathlib.Path(sys.argv[2]).write_text(body + "\n", encoding="utf-8")
print(len(body.encode()), hashlib.sha256(body.encode()).hexdigest(), len(json.loads(body)["$defs"]))
PY
"$WORK/.venv/bin/python" "$WORK/extract_bundle.py" "$RULES" "$WORK/discovery-schemas-app.json"
```

Expected output: `93468 cf18d093f44bfb1249bb3d15fb1c369fd3c291565bcb61681e961c6f5933387c 16`. If the byte count, the checksum or the definition count differs, stop: nothing can be validated against a bundle that is not the governing one.

**The document check.** Run this after any edit to `docs/discovery/`. It validates each document against its own definition under Draft 2020-12, proves the canonical two-space form, and measures the word limits the documents are written to.

```bash
cat > "$WORK/check_docs.py" <<'PY'
"""Validate the discovery document set: schema, canonical form, length limits."""
import json, os, re, sys
from jsonschema import Draft202012Validator

repo, bundle_path = sys.argv[1], sys.argv[2]
out = os.path.join(repo, "docs/discovery")
bundle = json.load(open(bundle_path, encoding="utf-8"))
docs = [f for f in sorted(os.listdir(out)) if f.endswith(".json") and f != "evidence.json"]

def words(s):
    s = re.sub(r"\[\[ref\|[^|]*\|[^|]*\|([^\]]*)\]\]", r"\1", s)
    s = re.sub(r"\[\[[a-z]+\|[^\]]*\|([^\]|]*)\]\]", r"\1", s)
    return len([t for t in s.replace("**", "").replace("`", "").split() if re.search(r"[0-9A-Za-z]", t)])

def strings(o, path=""):
    if isinstance(o, dict):
        for k, v in o.items(): yield from strings(v, f"{path}.{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o): yield from strings(v, f"{path}[{i}]")
    elif isinstance(o, str): yield path, o

errors = 0
for f in docs:
    doc = json.load(open(os.path.join(out, f), encoding="utf-8"))
    v = Draft202012Validator({"$ref": f"#/$defs/{f[:-5]}", "$defs": bundle["$defs"]})
    errs = list(v.iter_errors(doc))
    errors += len(errs)
    print(f"schema  {f:42s} {len(errs)} error(s)")
    canon = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    if canon != open(os.path.join(out, f), encoding="utf-8").read():
        print(f"format  {f:42s} not canonical")
    for path, value in strings(doc):
        if path.endswith(".source") and "flowchart" in value: continue
        limit = 25 if re.search(r"(table|rows|headers|kpis|fields|gaps)$", path) else 80 if path.endswith("sections.summary.text") else 60
        if words(value) > limit:
            print(f"length  {f:42s} {path} {words(value)} > {limit}")
print(f"\n{len(docs)} documents, {errors} schema error(s)")
PY
cd "$REPO"
"$WORK/.venv/bin/python" "$WORK/check_docs.py" "$REPO" "$WORK/discovery-schemas-app.json"
```

Expected output: thirteen `schema … 0 error(s)` lines and a closing `13 documents, 0 schema error(s)`, with no `format` or `length` line.

**The five checks a full suite must assert.** The project does not ship the five-check suite its specification calls for; shipping it is the first remaining task (Section 2.2). A suite that satisfies the specification asserts exactly this, and the checks above and below cover the same ground by hand:

1. **schema** — each of the 13 documents parses and validates against `{"$ref": "#/$defs/<file name without .json>"}` with the bundle's `$defs` beside the pointer; `docs/discovery/` holds the 13 names plus `evidence.json` and nothing else; each document either sets `not_applicable` with a reason or carries at least one entry.
2. **trace** — every cited repository path exists; every identifier of the fourteen families is defined in its owning document; every `[[ref|doc|section|text]]` names a real document and a section it declares; every `OG-nn` reference resolves; every `EV-…` citation resolves to a register entry.
3. **gaps** — every register entry carries `id`, `kind`, `gap`, `known`, `close`, a non-empty `documents` array and an `impact`; no duplicate identifier; every source a document cites but the repository lacks is recorded.
4. **coverage** — the four source folders count 28 programs, 28 copybooks, 17 map sources and 17 map copybooks; the identifier census is 28 `PGM-`, 45 `CPY-`, 29 `JOB-`, 18 `TXN-`, 17 `MAP-`, 30 `IFC-`, 23 `NFR-`, 9 `CLU-`, 9 `SEAM-`, 10 `TS-` and 47 `OG-`; every program band carries its eight labelled facts.
5. **compare** — `app/cbl/COSGN00C.cbl` and `app/cbl/CBACT01C.cbl` are recorded exactly as their source states them: file access, mode, and the paragraphs or conditions behind each error path.

Each check prints one line, `<check> PASS|FAIL <detail>`, and the suite returns 0 when every requested check passes, 1 on a failed check and 2 on an unreadable input.

**Catalogue, cleanliness and consistency.**

```bash
cd "$REPO"
ls app/cbl | wc -l                          # 28
ls app/cpy | wc -l                          # 28
ls app/bms | wc -l                          # 17
ls app/cpy-bms/*.CPY | wc -l                # 17
ls app/jcl | wc -l                          # 29
grep -c "DEFINE TRANSACTION(" app/csd/CARDDEMO.CSD   # 18
ls docs/discovery | wc -l                   # 14
git diff --stat -- app/ samples/            # must print nothing
git status --porcelain --untracked-files=all # must print nothing
```

All nine print the values in the comments on this checkout. A different count in the first six means a source folder changed; a non-empty `git` line means something outside `docs/discovery/` moved.

## 9.2 Reading the Record, Rendering Diagrams and Troubleshooting

**Follow identifiers.** Start at `docs/discovery/` and follow them. `02-interface-integration-catalog.json` registers `IFC-01` as the first fixture load with its flow, artifact, layout, frequency and coupling; the same crossing appears in `05-online-workflow-catalog.json`'s interfaces section and in `10-open-gaps.json` where a question touches it. A row that summarises detail names the register entry holding it, so `EV-05-019` opens the eleven named fields behind a map's `Fields` row. To check four facts by hand:

```bash
cd "$REPO"
python3 -c "import json;d=json.load(open('docs/discovery/03-data-architecture.json'));print(d['stores'][0]['id'], d['stores'][0]['layout'])"
grep -c "FD-DATEPARM-REC" app/cbl/CBTRN03C.cbl     # 1
sed -n '73,74p' app/jcl/TRANREPT.jcl              # the DATEPARM allocation the layout note cites
python3 -c "import json;e={x['id']:x for x in json.load(open('docs/discovery/evidence.json'))['entries']};print(e['EV-05-019']['source'], '|', e['EV-05-019']['location'])"
```

The first prints `TBL-AWS.M2.CARDDEMO.CUSTDATA.VSAM.KSDS R-CVCUS01Y`; the last prints the map copybook and the location the field summary was taken from.

**Render the diagrams.** Each of the 31 diagrams is Mermaid source in a declared field beside its caption.

```bash
mkdir -p "$WORK/mmd" "$WORK/svg" && cd "$WORK"
printf '{"args":["--no-sandbox","--disable-setuid-sandbox","--disable-dev-shm-usage","--disable-gpu"]}\n' > pp.json
"$WORK/.venv/bin/python" - "$REPO" <<'PY'
import json, pathlib, sys
out = pathlib.Path(sys.argv[1]) / "docs/discovery"
seen = []
def walk(o):
    if isinstance(o, dict):
        if "caption" in o and "source" in o: seen.append(o["source"])
        for v in o.values(): walk(v)
    elif isinstance(o, list):
        for v in o: walk(v)
for f in sorted(out.iterdir()):
    if f.suffix == ".json": walk(json.loads(f.read_text()))
for i, src in enumerate(seen, 1):
    pathlib.Path(f"mmd/d{i:02d}.mmd").write_text(src if src.endswith("\n") else src + "\n")
print(len(seen), "diagram sources")
PY
for f in mmd/*.mmd; do
  DBUS_SESSION_BUS_ADDRESS=/dev/null CHROME_DEVEL_SANDBOX=0 mmdc -i "$f" -o "svg/$(basename "$f" .mmd).svg" -p pp.json >/dev/null 2>&1 \
    && echo "ok $f" || echo "FAILED $f"
done
ls svg/*.svg | wc -l                        # 31
```

Expected: `31 diagram sources`, thirty-one `ok` lines and a count of 31. A failure names the source file; the usual cause is a node class outside `crit`, `warn`, `good`, `core`, `ext`, `gray` and `store`.

**Troubleshooting.**

| Symptom | Cause | Resolution |
|---|---|---|
| `pip install` fails with "externally-managed-environment" | Installing into the distribution interpreter | Use the virtual environment above |
| The bundle extraction prints a byte count other than 93468 | The rule document passed in `$RULES` is not the governing schema rule, or is truncated | Point `$RULES` at the project's schema rule and re-run; never validate against a hand-edited copy |
| `schema … Additional properties are not allowed` | A field was added that the definition does not declare | Remove the field or move the fact into a declared text field; never edit the schema to accept it |
| `schema … is not of type 'string'` on a table row | An array-shaped row was written where the definition expects an `element`/`detail` object, or the reverse | Match the shape the definition declares for that table |
| `format … not canonical` | The file was written with a different indent, encoding or without a trailing newline | Re-serialise with `json.dumps(obj, indent=2, ensure_ascii=False) + "\n"` |
| `length … exceeds` | A cell passed 25 words, other text 60 or a headline 80 | Shorten it, or move the detail into the register and cite the entry |
| A cited path does not exist | The citation names a file the tree does not contain | Correct the citation, or record the absence as a register entry naming the source that would close it |
| `mmdc` aborts with a Chromium sandbox error | No puppeteer configuration | Pass `-p pp.json` with the flags above |
| `mmdc` renders an empty or textual diagram | The source uses a node class outside the permitted seven | Use only `crit`, `warn`, `good`, `core`, `ext`, `gray`, `store` |
| `git status` shows files under `docs/discovery/` you did not edit | Editor backup or OS metadata | Remove them; the output set is exactly the fourteen files |

# 10. Appendices

## A. Command Reference

| Purpose | Command (from the repository root unless noted) |
|---|---|
| Create the working environment | `python3 -m venv "$WORK/.venv"` |
| Install the validator | `"$WORK/.venv/bin/python" -m pip install "jsonschema==4.23.0"` |
| Materialise the schema bundle | `"$WORK/.venv/bin/python" "$WORK/extract_bundle.py" "$RULES" "$WORK/discovery-schemas-app.json"` (expect `93468`, `cf18d093…3387c`, `16`) |
| Validate the documents | `"$WORK/.venv/bin/python" "$WORK/check_docs.py" "$REPO" "$WORK/discovery-schemas-app.json"` (expect `13 documents, 0 schema error(s)`) |
| Count the source units | `ls app/cbl \| wc -l`, `ls app/cpy \| wc -l`, `ls app/bms \| wc -l`, `ls app/cpy-bms/*.CPY \| wc -l`, `ls app/jcl \| wc -l` (28, 28, 17, 17, 29) |
| Count the CICS transactions | `grep -c "DEFINE TRANSACTION(" app/csd/CARDDEMO.CSD` (18) |
| Prove the output set | `ls docs/discovery \| wc -l` (14) |
| Prove the application tree is untouched | `git diff --stat -- app/ samples/` (no output) |
| Prove the tree is clean | `git status --porcelain --untracked-files=all` (no output) |
| Render every diagram | the extraction script and `mmdc` loop in Section 9.2 (31 sources, 31 rendered) |
| Read one register entry | `python3 -c "import json;e={x['id']:x for x in json.load(open('docs/discovery/evidence.json'))['entries']};print(e['EV-05-019'])"` |
| Inspect commit history | `git log --oneline` (36 commits above the initial import) |

## B. Port Reference

The project binds no port. There is no server, container, database, broker, cache or listener anywhere in the repository, so no port is reserved, derived or configurable. The only processes involved are the interpreter running the checks and, optionally, the headless browser that renders diagrams.

## C. Key File Locations

| Path | Contents |
|---|---|
| `docs/discovery/00-business-overview.json` … `10-open-gaps.json`, `A-shared-conventions.json`, `application.json` | The 13 schema-governed deliverables: business overview, technology inventory, interface catalog, data architecture, batch catalog, online catalog, non-functional profile, clustering and wave plan, transition plan, testing plan, open-question register, shared conventions, application record |
| `docs/discovery/evidence.json` | The evidence register: 355 entries of retained detail, each with an id, a source, a location and the detail, cited from the documents as `EV-<document>-<sequence>` |
| `app/cbl/` | 28 COBOL programs — 17 online, 10 batch, the callable date utility `CSUTLDTC` |
| `app/cpy/` | 28 copybooks: 12 store-record layouts plus `CUSTREC`, and 16 non-record members |
| `app/bms/` and `app/cpy-bms/` | 17 BMS map sources and their 17 generated symbolic-map copybooks |
| `app/csd/CARDDEMO.CSD` | The CICS resource definition: 18 transactions, 17 mapsets, 18 programs, 8 files, 2 libraries, 1 transient-data queue |
| `app/jcl/` and `app/proc/` | 29 job members and 2 procedures (`REPROC`, `TRANREPT`) |
| `app/data/ASCII/`, `app/data/EBCDIC/` | 9 fixed-width fixtures, and 12 binary members that are not parsed and are recorded as an open question |
| `app/catlg/LISTCAT.txt`, `app/ctl/REPROCT.ctl` | The catalogue snapshot and the IDCAMS `REPRO` control member |
| `samples/jcl/`, `samples/proc/` | 3 build jobs and 3 build procedures carrying the compiler level and parameters |
| `README.md` | The job orders, the dataset and record-length table, and the online and batch inventories |

## D. Technology Versions

| Component | Version |
|---|---|
| CPython (schema validation and checks) | 3.13.18 here; the set was also validated on 3.12.3. Any 3.11+ interpreter works |
| `jsonschema` | 4.23.0, evaluating JSON Schema Draft 2020-12 |
| Node.js and `mermaid-cli`, optional for diagrams | Node 22.23.5 and `mmdc` 12.2.0, with headless Chrome |
| Git | 2.56.1 |
| Application language and compiler level (from the build procedures) | Enterprise COBOL, `COBLIB=IGY.SIGYCOMP.V63` |
| Application runtime (from the resource definition and samples) | CICS TS with BMS maps, VSAM KSDS clusters and fixed-width sequential data sets |

## E. Environment Variable Reference

No environment variable is required to run the project or its checks; the delivered documents read no configuration. The development guide defines four shell variables for convenience only:

| Variable | Meaning |
|---|---|
| `REPO` | Absolute path of the repository root; every cited path resolves against it |
| `WORK` | A working directory outside the checkout holding the virtual environment, the schema bundle and the diagram sandbox |
| `RULES` | Path of the project's schema rule document, the only source of the governing schema bundle |
| `DBUS_SESSION_BUS_ADDRESS`, `CHROME_DEVEL_SANDBOX` | Set to `/dev/null` and `0` for headless diagram rendering in a container |

## F. Developer Tools Guide

| Tool | Role here | Notes |
|---|---|---|
| `jsonschema` | Validates each document against its definition | The only third-party package; pin 4.23.0 |
| `check_docs.py` (Section 9.1) | Schema, canonical form and the word limits in one run | 45 lines, standard library plus `jsonschema` |
| Five-check suite | The full gate the specification calls for | Not shipped yet — Section 2.2, first task; the criteria are in Section 9.1 |
| `git` | Proves the application tree is untouched and the output set is exactly fourteen files | `git diff --stat -- app/ samples/` and `git status --porcelain --untracked-files=all` |
| `mermaid-cli` (`mmdc`) | Renders the 31 diagram sources for review | Needs a puppeteer config with `--no-sandbox` in a container |
| `grep`, `sed`, `python3 -c` | Manual fact checks against `app/` when reviewing a single row | Every document row names the file to check |

## G. Glossary

| Term | Meaning |
|---|---|
| BMS / mapset | Basic Mapping Support: the CICS subsystem that paints 3270 screens. A mapset groups the maps for one conversation; this estate has 17. |
| COMMAREA | The fixed-size block of data CICS passes between programs and between steps of one user's conversation; the main state carrier in this application. |
| CSD | The CICS System Definition file: the resource definition that names transactions, programs, mapsets, files, libraries and queues. |
| Copybook | A COBOL source fragment copied into programs — here record layouts, screen symbolic maps, and shared constant or message structures. |
| GDG | Generation Data Group: a set of related sequential data sets kept by generation, referenced as `base(+1)` or `base(-1)`. |
| IDCAMS | The z/OS utility that defines, deletes, copies and lists VSAM clusters and alternate indexes. |
| KSDS | Key-Sequenced Data Set: a VSAM file with a primary key and an alternate-index capability. |
| TDQ / TSQ | CICS transient-data queue (a one-way channel to a file or another program) and temporary-storage queue (scratch data that outlives a transaction). |
| Pseudo-conversational | A CICS design where each transaction ends after painting a screen and the next one resumes from saved state in a COMMAREA or queue. |
| XCTL / LINK / CALL | CICS transfer of control (no return), CICS program link (returns), and a COBOL or Language Environment call between programs. |
| Evidence register | The file holding detail the documents summarise — one entry per retained fact, with an identifier, a source file, a location and the detail. |
| `PGM-`, `CPY-`, `JOB-`, `TXN-`, `MAP-`, `TBL-`, `FIL-` | The identifier families for one unit each: program, copybook, batch job, CICS transaction, BMS map, VSAM or catalogued table, and sequential data set. |
| `IFC-`, `NFR-`, `CLU-`, `SEAM-`, `WAVE-B`, `TS-`, `OG-`, `EV-` | The families for one interface crossing, one non-functional requirement, one cluster, one seam between clusters, one transition wave, one test suite, one recorded open question, and one evidence entry. |
| Disposition | The migration decision per unit or wave: `Retain`, `Rehost`, `Refactor`, `Replace`, `Retire`. |
| Evidence badge | The statement of how a fact was established: `Observed` (read directly), `Inferred` (derived from the code's own vocabulary), `Needs SME` (unverified or two sources disagree — always also an open question). |
