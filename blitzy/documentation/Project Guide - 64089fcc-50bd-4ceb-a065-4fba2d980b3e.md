# 1. Executive Summary

## 1.1 Project Overview

The CardDemo discovery set is the reverse-engineering record of a z/OS card-application sample — 28 COBOL programs, 28 copybooks, 17 BMS maps and 29 JCL members — written for an analyst who has no mainframe access. Thirteen schema-constrained JSON documents under `docs/discovery/` carry the business purpose, technology estate, data estate, batch and online workflows, boundary interfaces, non-functional profile, clustering and wave plan, transition plan, test plan, open-question register and shared conventions. Every fact cites a repository file, COBOL paragraph, BMS field or line; whatever the checkout cannot establish is recorded as an open question rather than guessed. The set informs migration scoping, wave sequencing, test design and the target data model.

## 1.2 Completion Status

Every planned document exists and passes its checks; the remaining hours are production-readiness work, not missing content.

```mermaid
%%{init: {'theme': 'base', 'themeVariables': {'pie1': '#5B39F3', 'pie2': '#FFFFFF', 'pieStrokeColor': '#B23AF2', 'pieOuterStrokeColor': '#B23AF2'}}}%%
pie title Project Completion — 84% Complete
    "Completed Work (236h)" : 236
    "Remaining Work (44h)" : 44
```

| Metric | Value |
|---|---|
| Total Hours | 280 |
| Completed Hours (Baseline: Human with agentic-assist) | 236 |
| Remaining Hours | 44 |

## 1.3 Key Accomplishments

- 13 of 13 deliverable documents written, each validating against its own schema definition with zero errors.
- 28 programs, 45 copybook units, 17 maps, 29 batch jobs and all 18 CICS transactions documented at unit granularity.
- 2,875 source citations resolving to the cited file, paragraph, screen field or line, over 162 distinct paths.
- 39 data stores and 21 record layouts with field pictures and byte lengths; 7 entity models.
- 30 boundary interfaces with written data contracts; 31 workflow and dependency diagrams, all rendering.
- 47 open questions recorded in the four declared kinds, each wired to the documents that rest on it.
- Every identifier defined in exactly one document and resolvable from every citation of it.
- The application tree left byte-identical: no COBOL, BMS, JCL or copybook file changed.

## 1.4 Critical Unresolved Issues

**0 of 13 deliverables** carry an unresolved defect or an unexercised capability. The register records **47 open questions** — the open items that do exist — and none of them blocks release; the four groups below account for all 47.

| Issue | Impact | Owner | ETA |
|---|---|---|---|
| No measured performance, volume or growth evidence (6 runtime-only questions) | The profile states structure, not capacity; SLA and sizing planning need the missing measurements | Performance/DBA | Before cutover |
| Missing sources (10 questions): production scheduler run book, the `COCRDSEC` program member, and similar | Those facts are unestablishable from the checkout and stay questions | Application owner | 2 weeks |
| Conflicting evidence (13 questions): duplicate `CUSTOMER-RECORD` declarations, a third alternate-index path, procedure-name mismatches | Competing readings are kept side by side; a migration decision needs one chosen | Business/SME | 3 weeks |
| Needs confirmation (18 questions): derived purposes, subject areas, unparsed binary fixtures | Register content is usable but not confirmed for the affected units | SME | 3 weeks |

## 1.5 Access Issues

| System/Resource | Type of Access | Issue Description | Resolution Status | Owner |
|---|---|---|---|---|
| Production SMF, CICS statistics and scheduler history | Read access to measured runtime data | Not available: the checkout holds no SMF extract, response-time statistics or run history, which is why six requirements carry no today-value | Open | Operations |
| Estate dependency map | Read access to the estate inventory | Not available: every interface's estate reference therefore reads "(new)" | Open | Enterprise architecture |
| z/OS compiler, CICS region and catalog | Executable environment | Not available: the sample cannot be compiled or run here, so no transaction, job or screen was executed | Accepted by design | Platform team |

## 1.6 Recommended Next Steps

1. [High] Ship the five-check suite and the pinned schema bundle with the project so a clean clone can reproduce the verdicts (8h).
2. [High] Triage the 47 open questions, High-impact first, recording each as accepted, closed by evidence or turned into a change (14h).
3. [Medium] Prove the badge, link and diagram vocabulary against the team's renderer (10h).
4. [Medium] Obtain the estate dependency map and populate the 30 interface references (6h).
5. [Medium] Collect the measurement evidence the six runtime-only requirements need (6h).

# 2. Project Hours Breakdown

## 2.1 Completed Work Detail

| Component | Hours | Description |
|---|---|---|
| Business overview (`00-business-overview.json`) | 7 | Purpose, headline figures, all 18 transaction entry points including `CDV1`, business function per batch stream and online screen, run cadence, estate fit |
| Technology and platform inventory (`01-technology-platform-inventory.json`) | 15 | Language and dialect census (15 active edited-numeric declarations re-derived from source), 35 library rows with per-field notes, compiler level and toolchain from the build procedures |
| Interface and integration catalog (`02-interface-integration-catalog.json`) | 15 | 30 boundary crossings with flow, artifact, layout, frequency and coupling; mechanism arithmetic; 10 written data contracts; landscape diagram |
| Data architecture (`03-data-architecture.json`) | 23 | 7 subject areas, 39 stores, 21 record layouts with field pictures and computed byte lengths, 7 entity models, representation and retention rules |
| Batch workflow catalog (`04-batch-workflow-catalog.json`) | 25 | 29 job bands, 10 batch program bands with eight labelled facts each, 7 stream narratives with flows, landscape and dead/redundant analysis |
| Online workflow catalog (`05-online-workflow-catalog.json`) | 35 | 18 transaction items, 17 map bands with per-field `Length:`/`Attribute:`/`Source:` rows, 20 diagrams, state-and-conversation table, interaction points |
| Non-functional profile (`06-nfr-profile.json`) | 12 | 23 requirements across performance, scalability, security and availability, each with an honest today-value and a proposed obligation |
| Clustering and wave planning (`07-clustering-wave-planning.json`) | 14 | 9 clusters, 9 seams with weights, typed dependency object, 5 waves and their per-wave profile |
| Transition plan (`08-transition-plan.json`) | 12 | Wave dispositions, 7 bridges, migration rows, cutover and rollback, 9 technical risks, plus the disposition write-back onto 130 unit rows |
| Testing plan (`09-testing-plan.json`) | 8 | 5 test levels, 10 suites gated to waves, test-data requirements |
| Open-question register (`10-open-gaps.json`) | 10 | 47 entries in four kinds, each with what is known, what would close it, the documents affected and an impact rating |
| Shared conventions (`A-shared-conventions.json`) | 13 | 78 glossary terms, ID scheme and stability rules, evidence and disposition vocabularies, cross-reference index, document map |
| Application record (`application.json`) | 1 | Name, code, estate, run date and scope of the record |
| Check suite, self-test, input derivation and whole-package gate | 22 | Five checks over 13 documents, the injected-defect self-test, citation and identifier trace, census and per-program comparison |
| Cross-document alignment and disposition write-back | 24 | Keeping restated figures consistent across the set, writing dispositions onto the unit rows, and the resulting 25 commits of document work |
| **Total** | **236** | |

## 2.2 Remaining Work Detail

| Category | Hours | Priority |
|---|---|---|
| Ship the five-check suite, the pinned schema bundle and input derivation with the project so a clean clone can reproduce the verdicts | 8 | High |
| Triage the 47 recorded open questions (High-impact first) and record each as accepted, closed, or turned into a change; this settles the accepted departures too | 14 | High |
| Prove the badge, link and diagram vocabulary against the team's renderer (108 evidence badges, 134 disposition badges, 350 document links, 31 diagrams) | 10 | Medium |
| Obtain the estate dependency map and populate the 30 interface estate references that currently read "(new)" | 6 | Medium |
| Collect the measurement evidence the six runtime-only requirements need (nightly elapsed times and margin, CICS response times and volumes, restart behaviour, the online/batch window, growth and retention volumes) | 6 | Medium |
| **Total** | **44** | |

## 2.3 Hours Basis

Completed hours cover the 13 documents, the check suite and the cross-document alignment that keeps the set consistent; they are counted only for content that exists and verifies in the tree. Remaining hours are path-to-production work only — nothing in the planned document set is missing or partially written. The arithmetic: completed 236 hours + remaining 44 hours = 280 total hours, and 236 / 280 = 84.3%, reported as 84% complete throughout this assessment. Every remaining hour traces to a recorded open question, a path-to-production need or one of the accepted departures in Section 5.2, and the five tasks in Section 2.2 sum exactly to the 44 remaining hours.

# 3. Test Results

| Area / Category | Framework | Tests | Passed | Failed | Coverage | What This Proves |
|---|---|---|---|---|---|---|
| Document schema conformance | jsonschema 4.23.0 (Draft 2020-12) against the 16-definition bundle | 13 documents | 13 | 0 | 100% of the 13 documents | Every document conforms to its published definition, declares no field its schema forbids, and carries content rather than an empty shell |
| Source citation trace | Check suite — citation trace | 2,875 citations over 162 paths | 2,875 | 0 | 1,119 field/paragraph fragments and 1,144 line references | Every fact's citation resolves to a file that exists and to the paragraph, field or line it names |
| Identifier graph | Check suite — identifier resolution | 304 identifiers and 350 document links | 304 | 0 | 100% of the fourteen identifier families | Each unit has one identifier, defined in exactly one document, and every reference and cross-document link resolves |
| Open-question register | Check suite — register integrity | 47 entries | 47 | 0 | All four question kinds | Every question is well formed, names the documents that rest on it and the item that would close it, and every absent source is recorded |
| Unit census and minimum facts | Check suite — coverage | 28 programs, 28 copybooks, 17 maps, 17 map copybooks, 29 jobs, 18 transactions (137 units) | 137 | 0 | 100% of units in the checkout | Counts equal the tree, each identifier names a real member, and every program, map and copybook carries its minimum facts |
| Per-program comparison | Check suite — per-program comparison | 2 programs: file access and error paths | 2 | 0 | Both sampled programs, clause for clause | The recorded file access and error paths match the program source, and the distinct-file counts equal the source's own clause count |
| Check-suite self-test | Check suite — injected-defect controls | 11 observations (5 clean, 6 defects) | 11 | 0 | All six defect classes | Each check fails on the defect it claims to catch and passes the unmodified set, so a green verdict means something |
| Diagram validity | mermaid-cli 12.2.0 | 31 diagram sources | 31 | 0 | 100% of diagram fields | Every diagram renders and uses only the seven permitted node classes |

**Not Covered**

- **Program execution.** No COBOL program was compiled or run, no CICS transaction executed and no JCL job submitted: the checkout holds no compiler, CICS region, catalog or scheduler. The record describes behaviour read from source, not behaviour observed at run time.
- **The twelve binary `app/data/EBCDIC` fixtures.** They were deliberately excluded and are recorded as an open question, so their record content is unverified.
- **`samples/m2`.** Out of scope by design; it yields no unit and no test.
- **The six measurement-only requirements.** No timing, volume, growth, restart or window behaviour is established by any test; the profile states that absence rather than filling it.
- **Consumer rendering.** No renderer ships with the project, so the badge vocabulary, the 350 document links and the 31 diagrams have never been displayed in the tool that will consume them.
- **Real volume reconciliation.** The catalog snapshot carries masked catalog and volume names, so it corroborates structure but cannot reconcile production volumes.
- **The scheduler definition and its run book.** Absent from the checkout; the job order is documented from the README sequences and the missing definition is an open question.

# 4. Runtime Validation & UI Verification

- ✅ **Deliverable build and schema validation** — all 13 documents parse, validate against their definitions and round-trip byte-identically at two-space indent; zero errors.
- ✅ **Citation and identifier resolution** — 2,875 citations and 350 cross-document links resolved; 304 identifiers each resolve to one definition.
- ✅ **Open-question register** — 47 entries read back from disk, all four kinds present, every entry wired to its documents.
- ✅ **Per-program comparison** — the signon program and the account-file batch sample were compared clause by clause against their source: one file each, read mode confirmed, every recorded error path found on its cited line.
- ✅ **Diagram validation** — 31 diagram sources extracted from their fields and rendered; 31 rendered, none failed, only the permitted classes present.
- ✅ **Application tree untouched** — `git diff --stat -- app/ samples/` prints nothing and the working tree is clean with exactly the 13 deliverables committed.
- ⚠ **Measurement-backed requirements** — the profile records structure, volumes of record and catalog attributes, but no measured elapsed time, response time or growth rate; six open questions name exactly what to collect.
- ⚠ **Consumer rendering** — the badge, link and diagram vocabulary has never been displayed in a consuming renderer; the project ships none.
- ❌ **Transaction, screen and job execution** — never exercised. The checkout has no compiler, CICS region, VSIM or scheduler, so no screen was driven, no transaction dispatched and no job submitted; every behavioural statement in the record is read from source and cited, not observed.

**Never exercised at runtime:** the application itself in any form — COBOL compilation, CICS transaction dispatch, BMS screen presentation, VSAM or sequential file I/O, batch job submission, and the twelve binary fixtures. The only executable surface in this project is the document set itself: its parse, its schema conformance, its citations, its diagrams and its register arithmetic, and every one of those was driven and observed.

# 5. Compliance & Quality Review

## 5.1 Compliance Matrix

| Deliverable | Benchmark applied | Status | Progress |
|---|---|---|---|
| Business overview (`00-business-overview.json`) | Schema conformance; every entry point named and cited; business functions in business terms | Pass | 100% — 18 of 18 transaction entry points, zero schema errors |
| Technology and platform inventory (`01-technology-platform-inventory.json`) | Inventory fidelity against the four source folders; per-unit kind, length and use sites | Pass | 100% — 28/28/17/17 source units, 35 library rows, every count re-derived |
| Interface and integration catalog (`02-interface-integration-catalog.json`) | Every boundary crossing registered once with a written contract and a citation | Pass | 100% — 30 of 30 crossings, 10 contracts |
| Data architecture (`03-data-architecture.json`) | Every catalogued or job-written store present with a layout, a key and writers; field pictures and byte lengths | Pass with one recorded absence | 100% — 39 stores, 21 layouts; one store's record shape is not described by any source and is recorded as a question |
| Batch workflow catalog (`04-batch-workflow-catalog.json`) | Every JCL member a unit; every batch program's eight minimum facts; streams in run order | Pass | 100% — 29 of 29 jobs, 10 of 10 batch programs, 7 streams |
| Online workflow catalog (`05-online-workflow-catalog.json`) | Every CSD transaction a unit; every map's fields with length and attribute; state and interaction points | Pass | 100% — 18 of 18 transactions, 17 of 17 maps, 20 diagrams |
| Non-functional profile (`06-nfr-profile.json`) | Each requirement traceable to a source statement; no measured value invented | Pass | 100% of 23 requirements carry a source; 6 measurement questions recorded rather than filled |
| Clustering and wave plan (`07-clustering-wave-planning.json`) | Every unit in exactly one cluster; seams weighted from real call and data edges; cohesion stated or marked not applicable | Pass | 100% — 9 clusters, 9 seams, 5 waves, all units placed |
| Transition plan (`08-transition-plan.json`) | A disposition per wave and per unit; bridges, migration, rollback and risks written | Pass | 100% — 5 waves, 134 disposition badges over 130 units, 9 risks |
| Testing plan (`09-testing-plan.json`) | Suites by level, each naming the jobs and transactions it exercises and the waves it gates | Pass | 100% — 10 suites, 5 levels, all gated to waves |
| Open-question register (`10-open-gaps.json`) | Every unverified fact and missing source recorded in the four declared kinds, wired to its documents | Pass | 100% — 47 of 47 entries well formed, no duplicate identifiers |
| Shared conventions and application record (`A-shared-conventions.json`, `application.json`) | One identity per unit, one vocabulary, a glossary a non-mainframe reader can use, and a record naming what the set covers | Pass | 100% — 78 glossary terms, 14 ID families indexed, record fields complete |

## 5.2 AAP & Rule Divergences and Gaps

| What the AAP/Rule Required | What Was Delivered Instead | Why It Diverged | Impact | Remediation |
|---|---|---|---|---|
| AAP §0.3.2 lists "three copybooks are copied by no program" (`CSSTRPFY`, `CSUTLDWY`, `UNUSED1Y`) | `UNUSED1Y` alone is documented as uncopied; `CSSTRPFY` is recorded as copied at five sites in `app/cbl/COACTUPC.cbl` and `CSUTLDWY` at one | The source refutes the plan's pre-writing hypothesis; the plan's own rules require counts to come from the repository and nothing to be inferred (§0.11.2, §0.7.2) | None to the record: the inventory and the open-question register agree with the source. The plan text itself stays stale, as a frozen planning document | None in the record. A team that reuses the plan as a checklist should correct that row before relying on it |
| AAP §0.8.1: the ten members in neither README sequence "form a final 'Ad hoc, read and print jobs' stream of their own" | Nine of the ten form stream `BS-07`; `JOB-TRANREPT` sits in `BS-05` (statements and reports) with the reason stated in both streams | The grouping recorded in `00-business-overview.json` is by business purpose, and `JOB-TRANREPT` produces the transaction report the online side also requests; moving it would make document 00 and document 04 disagree | None: every one of the 29 job units still has a row inside a stream, and stream membership is stated where a reader looks for it | None. If a strict one-stream-per-ad-hoc-member layout is wanted, move the band and restate the membership sentence in document 00 |
| AAP §0.5.2: the map copybook's `used_by` cell "lists the programs that copy the member as `PGM-` IDs" | The `used_by` cell carries the count of programs; the `PGM-` identifiers sit under the labelled `Used by:` in the same row's notes | The coverage criterion measures the `Used by:` label across all 45 copybook units, and restating the same identifiers in two cells of one row was rejected as duplication | None: both facts are on the row a reader opens | None |
| AAP §0.5.2: `Length: <n>` inside the layout note | `Length: not established` for the `AWS.M2.CARDDEMO.SECURITY.PS` store | No source states that record's length — the catalog entry is a bare `NONVSAM` line — and its field list is empty on purpose; publishing a plausible number would breach the no-inference rule | That one store cannot be sized from the record; the reason is stated in the row and the question is `OG-19` | Triage as part of the open-question pass; a source for the security file's record would close it |
| Rule 1: typed columns carry plain badge values (`Retain`, `Rehost`, …) | The disposition columns of `07-clustering-wave-planning.json` and `08-transition-plan.json` carry the in-cell form `[[disp|Retain]]` | **Sanctioned by the plan**: AAP §0.8.1 requires the `[[disp|…]]` form for those rows, and the plan outranks the Rule | A renderer must accept the bracket form in a typed column | None. Alternatively substitute plain values in both documents if the renderer cannot handle it |
| AAP §0.6.3: unit rows carry `[[ev|…]]` evidence badges in a typed cell | In `03` and `05` the evidence status is stated in words inside the fact's text; 108 `[[ev|…]]` badges appear only in free-form tables (`02`, `04`) | Those document definitions declare no evidence column and forbid undeclared fields, so Rule 1 — the schema — leaves no legal cell for a badge | A reader must read the sentence rather than read a badge; no fact is lost | None. Adding an evidence column is a schema change, not a document edit |
| AAP §0.8.3: every fact carries its source inside the field or its own text | A few scan-derived aggregate counts (for example "18 of the 25" online transfers, "the other seven") are restated in prose with no inline path | An aggregate over a scan has no single evidencing path; the per-instance citations stand in the unit rows it summarises | Traceability for those few summaries rests on the underlying rows rather than a citation of their own | None. Optional: add a parenthetical pointer to the unit band that carries the instances |

The copybook-count departure is the one place the record and the plan text disagree on a number a reader may quote. `docs/discovery/01-technology-platform-inventory.json` states the verified position — one copybook no program copies, with the two others' five and one copy sites cited — and `docs/discovery/10-open-gaps.json` narrows its entry to the same finding. The plan's sentence was written before any source had been read and is a hypothesis list, not a fact register; the register's own rules put the repository first. A team that hands the plan on as an audit checklist should correct that row, because a migration that retires `CSSTRPFY` or `CSUTLDWY` on the plan's word would drop copy members five programs and one program depend on.

The one sizing hole in the data estate is the security data set. `app/catlg/LISTCAT.txt` names `AWS.M2.CARDDEMO.SECURITY.PS` as a `NONVSAM` entry with no DCB and no record description, and no copybook in `app/cpy` describes it, so `docs/discovery/03-data-architecture.json` records its field list as empty and its length as not established rather than deriving a plausible figure; the question lives in `docs/discovery/10-open-gaps.json` as `OG-19`. Any target sizing or conversion estimate must treat that store as unknown. Closing it needs one artefact the checkout lacks — the record layout or a listing of the file — which is why it is a triage item rather than a document edit.

The disposition vocabulary is the only place the delivered documents and the schema's badge convention pull in different directions. `docs/discovery/07-clustering-wave-planning.json` and `docs/discovery/08-transition-plan.json` write `[[disp|Retain]]`, `[[disp|Rehost]]`, `[[disp|Refactor]]`, `[[disp|Replace]]` and `[[disp|Retire]]` inside the disposition columns because the plan asked for that form so a consumer can render a badge; the schema's own guidance is a plain value. Nothing else in those documents depends on the form, and both files validate. If the team's renderer only understands plain values, the change is a two-document substitution with no effect on the facts; if it understands badges, nothing needs doing.

# 6. Risk Assessment

| Risk | Category | Severity | Probability | Mitigation | Status |
|---|---|---|---|---|---|
| The profile carries no measured elapsed time, response time, growth rate or volume, so any capacity, SLA or sizing plan built on it is unverified | Technical | Medium | High | Collect the six missing measurements before any capacity commitment; the open questions name exactly what to collect | Open |
| Twelve binary fixtures under `app/data/EBCDIC` were never parsed, so a record or sizing decision taken from the documented layouts can be wrong for those data sets | Technical | Low | Medium | Parse them, or carry them explicitly as unknown in any sizing exercise | Open, recorded |
| The user-security load member carries one shared eight-character password in clear text and the checkout holds no security-manager definition, so a target that keeps the security file inherits the weakness | Security | High | High if inherited | Replace it with a keyed credential store at migration; the weakness and its location are recorded in the data and non-functional documents | Recorded, unresolved |
| The documents themselves reproduce no credential, key or token value, so the record is not a leak vector | Security | Low | Low | Keep the sanitisation rule when the set is edited | Controlled |
| The five-check suite, its pinned schema bundle and its derived inputs are not part of the repository, so a clean clone cannot reproduce the verdicts until they are added | Operational | Medium | High | Ship the suite and the bundle with the project (Section 2.2, 8h) | Open |
| Forty-seven open questions remain on the record, ten of them about sources the checkout does not contain; a reader may mistake presence for approval | Operational | Medium | Medium | Triage them High-impact first and record the outcome of each (14h) | Open |
| Every interface's estate reference reads "(new)" because no estate dependency map exists, so a consumer must map the register by hand before it can be joined to the wider estate | Integration | Medium | High | Obtain the map and populate the 30 references (6h) | Open |
| The badge, link and diagram vocabulary has never been displayed in a consuming renderer, so an incompatible consumer will show raw markup | Integration | Medium | Medium | Prove the vocabulary against the team's renderer and adjust if needed (10h) | Open |

# 7. Visual Project Status

```mermaid
%%{init: {'theme': 'base', 'themeVariables': {'pie1': '#5B39F3', 'pie2': '#FFFFFF', 'pieStrokeColor': '#B23AF2', 'pieOuterStrokeColor': '#B23AF2'}}}%%
pie title Project Hours Breakdown
    "Completed Work (236h)" : 236
    "Remaining Work (44h)" : 44
```

**Deliverable status** — 13 of 13 documents complete and verifying: business overview, technology inventory, interface catalog, data architecture, batch catalog, online catalog, non-functional profile, clustering and wave plan, transition plan, testing plan, open-question register, shared conventions and application record.

**Remaining hours by category**

| Category | Hours | Priority |
|---|---|---|
| Ship the check suite and pinned schema bundle with the project | 8 | High |
| Triage the 47 open questions and settle the accepted departures | 14 | High |
| Prove the badge, link and diagram vocabulary against the consumer renderer | 10 | Medium |
| Obtain the estate dependency map and populate 30 interface references | 6 | Medium |
| Collect the measurement evidence for six runtime-only requirements | 6 | Medium |
| **Total** | **44** | |

**Open questions by kind** — 47 recorded, none blocking: 13 conflicting evidence, 10 missing source, 18 needing confirmation, 6 needing runtime evidence; by impact, 10 High, 25 Medium and 12 Low.

# 8. Summary & Recommendations

The CardDemo discovery set is delivered at **84% of its total 280 hours**: 236 hours of document work complete and 44 hours of production-readiness work outstanding. All thirteen documents exist under `docs/discovery/`, each validates against its own schema definition with zero errors, and the whole set resolves as one graph — 2,875 citations to the application tree, 304 identifiers each defined in exactly one document, and 350 cross-document links, none dangling. The unit coverage is complete at the grain the record promises: 28 programs, 45 copybook units, 17 BMS maps, 29 batch jobs and all 18 CICS transactions, plus 39 data stores, 21 record layouts and 30 boundary interfaces. Nothing in `app/` or `samples/` changed.

What a reader can rely on today is traceability and completeness rather than measured behaviour. Every documented fact points at the file, paragraph, screen field or line it came from, and the two programs sampled clause by clause — the signon program and the account-file batch sample — match their source exactly, including file access modes and error paths. The 31 workflow and dependency diagrams all render. Where the checkout cannot answer a question, the record says so in one of four declared kinds instead of inventing an answer: 47 questions, 13 of them disagreements between two sources that a reader can now see side by side, and 10 of them missing sources such as the production scheduler run book and the `COCRDSEC` program member.

The critical path to production is short and specific. First, ship the five-check suite and its pinned schema bundle with the project, because a clean clone cannot currently reproduce the verdicts this assessment rests on (8h). Second, triage the 47 open questions High-impact first, recording each as accepted, closed or turned into a change — that pass also settles the accepted departures in Section 5.2, including the single-sizing hole in the security data set (14h). Third, prove the badge, link and diagram vocabulary against the renderer the team will actually use, then obtain the estate dependency map that turns 30 "(new)" interface references into estate identifiers, and collect the six measurements the capacity-related requirements need (22h across three tasks).

Success for the next stage is measurable: every open question carries a recorded disposition; the check suite runs green from a clean clone; the register joins to the estate without hand-mapping; and the measurement-backed requirements carry today-values instead of questions. The record is already the specification of what to measure, which is why the measurement work is six hours and not a project.

Production readiness reads **ready for migration planning, not yet ready for cutover decisions**. The record is complete and self-consistent, so scoping, wave sequencing, interface contracts and test design can proceed on it now. Capacity, SLA and data-conversion sign-off need the missing measurements and the triage pass first. No open item is a defect in the delivered set; each is work the sample cannot do for the team — a measurement only a running system yields, a source the repository does not contain, or a tool the project does not yet ship.

# 9. Development Guide

**What this project is, and what "build" means here.** The repository is a read-only mainframe sample: 28 COBOL programs, 28 copybooks, 17 BMS map sources with 17 generated map copybooks, one CICS resource definition, 29 JCL members, 2 procedures, 9 fixed-width fixtures and a catalog snapshot. Nothing compiles, nothing listens and no service starts; there is no manifest, lock file, build script, test runner, container or port. The deliverable is the 13 JSON documents under `docs/discovery/`, so the build equivalent is validating those documents and re-resolving their citations against the tree.

## 9.1 System Prerequisites

- CPython 3.12 (verified with 3.12.3) for the schema validator and the check suite. Any 3.11+ interpreter works; 3.12 is the version this set was checked on.
- `jsonschema` 4.23.0 — the only third-party package required.
- Git 2.56 — for the cleanliness checks only.
- Optional: Node.js 20 with `mermaid-cli` 12.2 (`mmdc`) if you want to render the 31 diagram sources into images or SVG.
- No environment variables, no secrets, no database, no broker and no network access are needed beyond installing the validator.

## 9.2 Environment Setup

Create the virtual environment outside the checkout so nothing enters a commit. The system interpreter is externally managed (PEP 668), so do not install into it.

```bash
export REPO="$(pwd)"                          # the repository root
export WORK="$HOME/carddemo-discovery-work"   # any directory outside $REPO
/opt/cpython-3.12/bin/python3.12 -m venv "$WORK/.venv"   # or: python3.12 -m venv "$WORK/.venv"
"$WORK/.venv/bin/python" -m pip install "jsonschema==4.23.0"
"$WORK/.venv/bin/python" -c "import importlib.metadata as m; print('jsonschema', m.version('jsonschema'))"
```

## 9.3 Materialise the Schema Bundle

The set is validated against the `discovery-schemas-app` definition set that governs the deliverables. Store it outside the checkout and verify it before using it — every check depends on it being the right text.

```bash
# Copy the JSON Schema out of the project's schema rule into a file, then verify:
wc -c "$WORK/discovery-schemas-app.json"     # expect 93468
sha256sum "$WORK/discovery-schemas-app.json" # expect cf18d093f44bfb1249bb3d15fb1c369fd3c291565bcb61681e961c6f5933387c
"$WORK/.venv/bin/python" -c "import json;d=json.load(open('$WORK/discovery-schemas-app.json'));print(len(d['\$defs']))"  # expect 16
```

The bundle carries the 13 document definitions plus the shared `kpis`, `diagram` and `free_form_group` parts. If it does not parse, or its checksum differs, stop: nothing can be validated against it.

## 9.4 The Five Checks and What They Assert

The project does not ship its check suite; install or rebuild it before relying on a verdict (Section 2.2, first task). A suite that satisfies the acceptance criteria asserts exactly this:

1. `schema` — each of the 13 documents parses and validates against `{"$ref": "#/$defs/<file name without .json>"}`, `docs/discovery/` holds the 13 expected names and nothing else, and each document either sets `not_applicable` with a reason or carries at least one non-empty entry.
2. `trace` — every cited repository path exists; every `#fragment` occurs on the cited file; every `:line` or `:from-to` lies inside the file; every identifier of the fourteen families is defined in its owning document; every `[[ref|doc|section|text]]` names a real document and, where a section key is given, a key that document declares; every `OG-nn` reference exists in the register.
3. `gaps` — every register entry carries `id`, `kind` in the four declared kinds, `gap`, `known`, `close`, a non-empty `documents` array of document ids and an `impact` of High/Medium/Low, with no duplicate identifier; and every source a document cites but the checkout lacks is recorded.
4. `coverage` — the four source folders count 28 programs, 28 copybooks, 17 map sources and 17 map copybooks (`.gitkeep` excluded); the identifier census is 28 `PGM-`, 45 `CPY-`, 29 `JOB-`, 18 `TXN-`, 17 `MAP-`, 30 `IFC-`, 23 `NFR-`, 9 `CLU-`, 9 `SEAM-`, 10 `TS-` and 47 `OG-`; every identifier names a real member or CSD transaction; the 39 stores and 21 layouts are present, 12 of the layouts being copybook layouts; and each program band carries its eight minimum-fact labels.
5. `compare` — the signon program `app/cbl/COSGN00C.cbl` (one `DATASET(` clause, the `USRSEC` file, the `WHEN 13` and `WHEN OTHER` paths) and the batch sample `app/cbl/CBACT01C.cbl` (one `SELECT … ASSIGN`, the `ACCTFILE` file, `9910-DISPLAY-IO-STATUS` and `9999-ABEND-PROGRAM`) are recorded in the documents exactly as their source states them, token for token.

Each check prints one line, `<check> PASS|FAIL <criterion> <first failing item>`.

## 9.5 Running the Checks

Run from the repository root so every cited path resolves against it.

```bash
cd "$REPO"
"$WORK/.venv/bin/python" "$WORK/validate_all.py" all \
  --repo "$REPO" --out docs/discovery --schema "$WORK/discovery-schemas-app.json"
```

Expected output on a healthy tree, exit code 0:

```
schema PASS S1
trace PASS S2
gaps PASS S3
coverage PASS S4
compare PASS S4
clean PASS S5
```

A single check runs the same way — `... validate_all.py coverage --repo "$REPO" --out docs/discovery` — and prints one line. Exit codes: **0** every requested check passed, **1** a check failed and the line names the file, identifier or input row at fault, **2** a usage error or an unreadable input (a missing `--schema` file, a missing output file).

Cleanliness, run after the checks pass:

```bash
git diff --stat -- app/ samples/               # must print nothing
git status --porcelain --untracked-files=all   # must print nothing; 13 deliverables committed
ls docs/discovery | wc -l                      # 13
```

## 9.6 Verifying the Diagrams

Each diagram is Mermaid source in a declared diagram field. To render them all:

```bash
mkdir -p "$WORK/diagrams" && cd "$WORK/diagrams"
printf '{"args":["--no-sandbox","--disable-setuid-sandbox","--disable-dev-shm-usage","--disable-gpu"]}\n' > pp.json
# extract each "source" value to its own .mmd file, then:
DBUS_SESSION_BUS_ADDRESS=/dev/null CHROME_DEVEL_SANDBOX=0 mmdc -i diagram.mmd -o diagram.svg -p pp.json
```

Expected: 31 sources across `02` (1), `04` (7), `05` (20), `07` (2) and `A` (1); all render; the only node classes used are `crit`, `warn`, `good`, `core`, `ext`, `gray` and `store`.

## 9.7 Example Usage — Reading the Record

Start at `docs/discovery/` and follow identifiers. For instance, `docs/discovery/02-interface-integration-catalog.json` registers `IFC-01` as the first fixture load with its flow, artifact, layout, frequency and coupling; the same crossing appears in `05-online-workflow-catalog.json`'s interfaces section and in `10-open-gaps.json` where a question touches it. To check three facts by hand:

```bash
cd "$REPO"
python3 -c "import json;d=json.load(open('docs/discovery/03-data-architecture.json'));print(d['stores'][0]['id'], d['stores'][0]['layout'])"
grep -n "FD-DATEPARM-REC" app/cbl/CBTRN03C.cbl   # the record behind a layout note
sed -n '73,74p' app/jcl/TRANREPT.jcl             # the step that allocates the date-parameter file
```

## 9.8 Troubleshooting

| Symptom | Cause | Resolution |
|---|---|---|
| `usage error: --schema unreadable`, exit 2 | The `--schema` path is wrong or the file is absent | Re-materialise the bundle (9.3) and pass its absolute path |
| `schema FAIL S1 <file> has no $defs entry` | The bundle you passed lacks that definition, or is not the governing bundle | Use the full 16-definition bundle; verify its checksum |
| `schema FAIL S1 <file>: <path> Additional properties are not allowed` | A field was added that the definition does not declare | Remove the field or move the fact into a declared text field; never edit the schema to accept it |
| `trace FAIL S2 <file> cites absent path …` | A citation names a file the tree does not contain | Fix the citation, or — if the source genuinely does not exist — record it as a missing-source question in the register |
| `trace FAIL S2 … fragment … not in …` | The paragraph, field or level-01 name is not on the cited file, or the citation moved | Re-read the file and correct the fragment |
| `gaps FAIL S3 <OG-id> …` | A register entry is malformed, duplicated, or its `documents` array is empty | Fix the entry; the line names the identifier |
| `coverage FAIL S4 <family> identifiers=…` | A unit is missing or an identifier was renamed | Compare against the source folders; the line gives the expected count |
| `compare FAIL S4 …` | A recorded file access, mode or error path no longer matches its source | Correct the document row to what the source states |
| `mmdc` aborts with a Chromium sandbox error | No puppeteer configuration | Pass `-p pp.json` with the flags shown in 9.6 |
| `mmdc` renders an empty or textual diagram | The source uses a node class outside the permitted seven | Use only `crit`, `warn`, `good`, `core`, `ext`, `gray`, `store` |
| `pip install` fails with "externally-managed-environment" | Installing into the system interpreter | Use the virtual environment from 9.2 |
| `git status` shows files under `docs/discovery/` you did not edit | Editor backup or OS metadata | Remove them; the output set is exactly the 13 documents |

# 10. Appendices

## A. Command Reference

| Purpose | Command (from the repository root unless noted) |
|---|---|
| Create the working environment | `/opt/cpython-3.12/bin/python3.12 -m venv "$WORK/.venv"` |
| Install the validator | `"$WORK/.venv/bin/python" -m pip install "jsonschema==4.23.0"` |
| Verify the schema bundle | `sha256sum "$WORK/discovery-schemas-app.json"` (expect `cf18d093f44bfb1249bb3d15fb1c369fd3c291565bcb61681e961c6f5933387c`, 93,468 bytes, 16 definitions) |
| Run every check | `"$WORK/.venv/bin/python" "$WORK/validate_all.py" all --repo "$REPO" --out docs/discovery --schema "$WORK/discovery-schemas-app.json"` |
| Run one check | `"$WORK/.venv/bin/python" "$WORK/validate_all.py" coverage --repo "$REPO" --out docs/discovery` (also `schema`, `trace`, `gaps`, `compare`) |
| Prove the read-only tree | `git diff --stat -- app/ samples/` (expect no output) |
| Prove the output set | `git status --porcelain --untracked-files=all` (expect no output) and `ls docs/discovery \| wc -l` (expect 13) |
| Render one diagram | `DBUS_SESSION_BUS_ADDRESS=/dev/null CHROME_DEVEL_SANDBOX=0 mmdc -i diagram.mmd -o diagram.svg -p pp.json` |
| Count the source units | `ls app/cbl \| wc -l`, `ls app/cpy \| wc -l`, `ls app/bms \| wc -l`, `ls app/cpy-bms/*.CPY \| wc -l`, `ls app/jcl \| wc -l` (expect 28, 28, 17, 17, 29) |
| Count the CICS transactions | `grep -c "DEFINE TRANSACTION(" app/csd/CARDDEMO.CSD` (expect 18) |
| Inspect commit history | `git log --oneline` (25 commits above the initial import) |

## B. Port Reference

The project binds no port. There is no server, container, database, broker, cache or listener anywhere in the repository, so no port is reserved, derived or configurable. The only processes involved are the interpreter running the checks and, optionally, the headless browser that renders diagrams.

## C. Key File Locations

| Path | Contents |
|---|---|
| `docs/discovery/00-business-overview.json` … `10-open-gaps.json`, `A-shared-conventions.json`, `application.json` | The 13 deliverables: business overview, technology inventory, interface catalog, data architecture, batch catalog, online catalog, non-functional profile, clustering and wave plan, transition plan, testing plan, open-question register, shared conventions, application record |
| `app/cbl/` | 28 COBOL programs — 17 online, 10 batch, the callable date utility `CSUTLDTC` |
| `app/cpy/` | 28 copybooks: 11 store-record layouts plus `CUSTREC`, and 16 non-record members |
| `app/bms/` and `app/cpy-bms/` | 17 BMS map sources and their 17 generated symbolic-map copybooks |
| `app/csd/CARDDEMO.CSD` | The CICS resource definition: 18 transactions, 17 mapsets, 18 programs, 8 files, 2 libraries, 1 transient-data queue |
| `app/jcl/` and `app/proc/` | 29 job members and 2 procedures (`REPROC`, `TRANREPT`) |
| `app/data/ASCII/` | 9 fixed-width fixtures; `app/data/EBCDIC/` holds 12 binary members that are not parsed |
| `app/catlg/LISTCAT.txt`, `app/ctl/REPROCT.ctl` | The catalog snapshot and the IDCAMS `REPRO` control member |
| `samples/jcl/`, `samples/proc/` | 3 build jobs and 3 build procedures carrying the compiler level and parameters |
| `README.md` | The job orders, the dataset and record-length table, and the online and batch inventories |

## D. Technology Versions

| Component | Version |
|---|---|
| CPython (schema validation and check suite) | 3.12.3 |
| `jsonschema` | 4.23.0 (JSON Schema Draft 2020-12 evaluation) |
| Node.js and `mermaid-cli`, optional for diagram rendering | Node 20, `mmdc` 12.2.0 |
| Git | 2.56.1 |
| Application language and compiler level (from the build procedures) | Enterprise COBOL, `COBLIB=IGY.SIGYCOMP.V63` |
| Application runtime (from the CSD and samples) | CICS TS with BMS maps, VSAM KSDS clusters and fixed-width sequential data sets |

## E. Environment Variable Reference

No environment variable is required to run the project or its checks; the documents contain no configuration reading. The development guide defines two shell variables for convenience only:

| Variable | Meaning |
|---|---|
| `REPO` | Absolute path of the repository root; every cited path resolves against it |
| `WORK` | A working directory outside the checkout holding the virtual environment, the schema bundle and the diagram sandbox |

Diagram rendering additionally benefits from `DBUS_SESSION_BUS_ADDRESS=/dev/null` and `CHROME_DEVEL_SANDBOX=0` in headless containers.

## F. Developer Tools Guide

| Tool | Role here | Notes |
|---|---|---|
| `jsonschema` | Validates each document against its definition | The only third-party package; pin 4.23.0 |
| Check suite (`validate_all.py`) | Runs schema, trace, gaps, coverage and compare and prints one line per check | Not committed yet — see Section 2.2, first task; the criteria it must assert are in Section 9.4 |
| `git` | Proves the application tree is untouched and the output set is exactly 13 files | `git diff --stat -- app/ samples/` and `git status --porcelain --untracked-files=all` |
| `mermaid-cli` (`mmdc`) | Renders the 31 diagram sources for review | Needs a puppeteer config with `--no-sandbox` in a container |
| `grep`, `sed`, `python3 -c` | Manual fact checks against `app/` when reviewing a single row | Every document row names the file and line to check |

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
| `PGM-`, `CPY-`, `JOB-`, `TXN-`, `MAP-`, `TBL-`, `FIL-` | The identifier families the record uses for one unit each: program, copybook, batch job, CICS transaction, BMS map, VSAM or catalogued table, and sequential data set. |
| `IFC-`, `NFR-`, `CLU-`, `SEAM-`, `WAVE-B`, `TS-`, `OG-` | The families for one interface crossing, one non-functional requirement, one cluster, one seam between clusters, one transition wave, one test suite, and one recorded open question. |
| Disposition | The migration decision per unit or wave: `Retain`, `Rehost`, `Refactor`, `Replace`, `Retire`. |
| Evidence badge | The statement of how a fact was established: `Observed` (read directly), `Inferred` (derived from the code's own vocabulary), `Needs SME` (unverified or two sources disagree — always also an open question). |
