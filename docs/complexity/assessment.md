# CardDemo complexity assessment

**Assessment parts**

- [1. Summary](#1-summary)
- [2. Languages and adapters](#2-languages-and-adapters)
- [3. Control flow](#3-control-flow)
- [4. Dimension ratings](#4-dimension-ratings)
- [5. Complexity concentration](#5-complexity-concentration)
- [6. Complexity profile](#6-complexity-profile)
- [7. Internal structure](#7-internal-structure)
- [8. Workflow analysis](#8-workflow-analysis)
- [9. Integrations](#9-integrations)
- [10. Dead code](#10-dead-code)
- [11. Coupling to OUTSIDE](#11-coupling-to-outside)
- [12. Size basis](#12-size-basis)
- [13. Representation](#13-representation)
- [14. Readiness](#14-readiness)
- [15. Gaps and validation backlog](#15-gaps-and-validation-backlog)
- [16. Ambiguities](#16-ambiguities)

**Registers and report**

- [Units](units.csv)
- [Paragraphs](paragraphs.csv)
- [Call edges](call-edges.csv)
- [Dead code](dead-code.csv)
- [Integrations](integrations.csv)
- [Workflows](workflows.csv)
- [Gaps](gaps.csv)
- [Backlog](backlog.csv)
- [Dimensions](dimensions.csv)
- [Score](score.csv)
- [Offline visual report](report.html)

## 1. Summary

CardDemo's source shows a stateful online application tied to batch processing and shared record files, but leaves the scheduled workload and parts of the application boundary unresolved.

**Model v2.2:** **42.50–93.75 / 100** · width **51.25** · **PROVISIONAL** · evidence assessed **30.0%**. Readiness: **0.0% · Low** (FINAL). Both figures from [score.csv](score.csv) are `script` / **REQUIRES-SME**; see [dimension evidence](dimensions.csv) and the [readiness inputs](#14-readiness). The score estimates modernization complexity, not business priority; readiness measures visibility of the information needed to schedule the work.

No baseline supplied; the score is absolute and not comparable to other applications.

No owner-fixed facts were supplied.

Five facts explain the score and its width:

1. **Branching already sets a high floor (D2, [GAP-0162](gaps.csv)).** The [confirmed-root roll-up](#3-control-flow), based on provable branch decisions (`vg_floor`), puts the control-flow floor in band 3. The script cannot verify all control paths, so the upper rating remains 4.
2. **Record representation reaches the top band (D3).** Virtual Storage Access Method (VSAM) indexed files and five representation flags are visible (`script` / **INFERRED**), including layouts that share the same storage (`REDEFINES`) and offsets into records [app/jcl/ACCTFILE.jcl:36-49], [app/jcl/TRANREPT.jcl:41-42].
3. **Online work carries state across screens (D4).** Customer Information Control System (CICS) programs return to a transaction with a communication area (`COMMAREA`, a block of data passed to the next interaction) and can take different paths from a menu [app/cbl/COMEN01C.cbl:107-110], [app/cbl/COMEN01C.cbl:153].
4. **Manual ordering is visible, scheduled workload is not (D6).** The run lists and queue write do not establish a scheduler or processing calendar (GAP-0160, GAP-0161) [README.md:86-98], [README.md:167-183], [app/cbl/CORPT00C.cbl:515-535].
5. **Matching dataset names establish high coupling; missing source keeps other boundaries open (D7–D10).** The registers identify 73 shared literal dataset names (`script` / **INFERRED**); the enabled `CDV1` definition names a missing program `COCRDSEC` (GAP-0115), which could contain further calls, endpoints, or database references [app/jcl/POSTTRAN.jcl:30-31], [samples/m2/mf/CardDemo_runtime.zip!catalog/jcl/POSTTRAN.jcl:30-31], [app/csd/CARDDEMO.CSD:388-390].

## 2. Languages and adapters

The evidence confirms the languages and formats that make up the application, but it does not establish the deployed compiler ([GAP-0165](gaps.csv)), operating system release ([GAP-0240](gaps.csv)) or scheduler ([GAP-0160](gaps.csv)).

The script measures Common Business-Oriented Language (COBOL), Job Control Language (JCL), Basic Mapping Support (BMS) for the 3270 screen layouts, and CICS System Definition (CSD) resources. Control statements include those for Access Method Services (`IDCAMS`), `SORT` and the CICS definition utility `DFHCSDUP`. [Unit lines](units.csv), [support counts (D1)](dimensions.csv) and [dead-line basis](dead-code.csv) reconcile the rows below. From the repository root, the unit command is [`python3 -B docs/complexity/tools/compute_metrics.py metrics --pass 2 --evidence "$E" --write units.csv`](tools/compute_metrics.py). Part 12 gives the inventory, the guards that run this command independently for each output, and the score command that counts distinct supporting members. Active line totals are `script` / **INFERRED**. The dead-code ledger supplies net lines: COBOL and JCL are `script` / **INFERRED**; BMS, CICS definitions and control statements are `script` / **CONFIRMED**, with a line basis and no findings. Active and dead columns are separate measures, not complements; unreachable text can be inside an active unit.

| Language | Active own lines | Active support lines | Active total | Dead net lines | Adapter | Rule |
| --- | --- | --- | --- | --- | --- | --- |
| BMS | 0 | 4113 | 4113 | 0 | script | Count map members and nonblank, non-comment macro lines |
| CICS definitions | 0 | 505 | 505 | 0 | script | Read DEFINE statements; omit comments |
| COBOL | 13885 | 7492 | 21377 | 1291 | script | Fixed-format columns 8–72; count before the `COPY` statement inserts shared source from a copybook |
| Control statements | 0 | 1 | 1 | 0 | script | Read control decks; instream content remains with its job |
| JCL | 842 | 0 | 842 | 278 | script | Nonblank, no //* or control comments; expand jobs for step counts only |

The standard-library adapters here were run with Python **3.13.18**, and retain source locations. The COBOL adapter reads program and procedure-copy text, but no parser with a complete compiler control-flow graph was established for the CICS and `COPY` syntax in this run. The technology counts below come from [D5](dimensions.csv) (`script` / **INFERRED**), using case-insensitive Python regular expressions on comment-filtered logical source (statement continuations count together). For the six technologies that can prove a D3 store or a D5 layer (relational SQL, IMS, CICS commands, BMS maps, VSAM, and a generator or 4GL), a base match counts only in a statement that uses the technology: a command, macro, definition or named program to run. The same word in a literal, an input data record or a data name does not count; the base has no such match to leave out. **Base** is `app/{bms,cbl,cpy,cpy-bms,csd,ctl,jcl,proc}`; **Catalogue** is `app/catlg/LISTCAT.txt`; **OUTSIDE** is readable text in the rest of the evidence set, including archive members. Binary records and compiled modules are not searchable as source. Examples locate matches rather than proving deployment; numeric zero means no counted match to that expression in that scope. The CEE definition lookup uses the named `PROGRAM-ID` prefix; the scoped missing-program lookups are in [gaps.csv](gaps.csv).

| Technology | Python re.I query | Base | Catalogue | OUTSIDE | Example evidence | Reading |
| --- | --- | --- | --- | --- | --- | --- |
| Relational SQL (Structured Query Language, used to read and change data in tables) | `EXEC\s+SQL\|DCLGEN\|CREATE\s+TABLE\|DB2(CONN\|ENTRY\|TRAN)` | 0 | 0 | 0 | No hit (query and scopes at left) | No hit in the searched base or OUTSIDE text; an opaque variant library is not base SQL. |
| Information Management System (IMS) | `EXEC\s+DLI\|CBLTDLI\|AIBTDLI\|\bPSB\b\|\bDBD\b` | 0 | 0 | 0 | No hit (query and scopes at left) | No hit. The diagram page named IMS is a lead, not a program or database definition [diagrams/CARDDEMO-DataModel.drawio:1]. |
| IBM MQ messaging | `\bMQ(PUT1?\|GET\|OPEN\|CONN\|CLOSE)\b\|\bCMQ[A-Z]*V\b` | 0 | 0 | 0 | No hit (query and scopes at left) | No hit in these scopes. |
| CICS commands | `EXEC\s+CICS` | 170 | 0 | 170 | [app/cbl/COACTUPC.cbl:862], [samples/m2/unikix/UniKix_CardDemo_runtime_v1.zip!migrated_app/cbl/COACTUPC.cl2:862] | The commands establish the transaction-monitor layer. A library name suggests a release [app/jcl/CBADMCDJ.jcl:29] but does not establish the deployed CICS runtime version ([GAP-0240](gaps.csv)). |
| CICS LINK or START | `EXEC\s+CICS\s+(LINK\|START)\b` | 0 | 0 | 0 | No hit (query and scopes at left) | Not found. `XCTL` transfers control to another program without returning to the caller; the source also uses `RETURN`. |
| CICS HANDLE CONDITION | `EXEC\s+CICS\s+HANDLE\s+CONDITION` | 0 | 0 | 0 | No hit (query and scopes at left) | Not found. `HANDLE ABEND` is distinct: it tells CICS what code to run on an abnormal end of the task [app/cbl/COACTUPC.cbl:862-864]. |
| BMS maps | `DFHMSD\|DFHMDI` | 51 | 0 | 51 | [app/bms/COACTUP.bms:20], [samples/m2/unikix/UniKix_CardDemo_runtime_v1.zip!migrated_app/bms/COACTUP.bms:20] | The screen-map layer is present. |
| 3270 terminal | `DFHPF\d+\|DFHENTER\|DFHMDF` | 977 | 0 | 975 | [app/bms/COACTUP.bms:29], [samples/m2/unikix/UniKix_CardDemo_runtime_v1.zip!migrated_app/bms/COACTUP.bms:29] | Map fields, layout and terminal attention keys support the 3270 interface [app/bms/COSGN00.bms:26-28], [app/cbl/COSGN00C.cbl:85-88]. |
| VSAM | `DEFINE\s+CLUSTER\|ORGANIZATION\s+IS\s+INDEXED` | 37 | 0 | 60 | [app/cbl/CBACT01C.cbl:30], [samples/m2/mf/CardDemo_runtime.zip!catalog/jcl/ACCTFILE.jcl:36] | Indexed datasets and their definitions establish the store. |
| Sequential files | `ORGANIZATION\s+IS\s+SEQUENTIAL` | 7 | 0 | 7 | [app/cbl/CBACT04C.cbl:54], [samples/m2/unikix/UniKix_CardDemo_runtime_v1.zip!migrated_app/cbl/CBACT04C.cbl:54] | Sequential organization is declared. |
| Generation data groups (GDGs) | `GENERATIONDATAGROUP` | 8 | 0 | 22 | [app/jcl/DALYREJS.jcl:24], [samples/m2/mf/CardDemo_runtime.zip!catalog/jcl/DALYREJS.jcl:24] | Definitions establish schemes for retaining successive dataset versions. |
| Vendor routines | `CALL\s+["\']CEE[A-Z0-9]+` | 10 | 0 | 10 | [app/cbl/CBACT01C.cbl:173], [samples/m2/unikix/UniKix_CardDemo_runtime_v1.zip!migrated_app/cbl/CBACT01C.cbl:173] | Calls to CEEDAYS and CEE3ABD are present; attribution to Language Environment is inferred from their names. |
| CEE program definitions | `PROGRAM-ID\.?\s*["\']?CEE` | 0 | 0 | 0 | No hit (query and scopes at left) | No matching source definitions in any scope. |
| Internal reader / Job Entry Subsystem (JES) | `INTRDR\|INREADER` | 5 | 0 | 18 | [app/csd/CARDDEMO.CSD:499-503], [app/cbl/CORPT00C.cbl:515-535]; OUTSIDE: [samples/m2/mf/CardDemo_runtime.zip!catalog/jcl/MFCATLG2.JCL:11] | Base source binds the `JOBS` queue to the `INREADER` data definition (`DD`) and shows `CORPT00C` writing to the queue and checking the response; deployed JES binding and actual execution are not shown ([GAP-0168](gaps.csv)). |
| Enterprise COBOL compiler | `IGYCRCTL\|SIGYCOMP` | 0 | 0 | 4 | [samples/proc/BUILDBAT.prc:24-30] | COBOL is confirmed by source. Only OUTSIDE compile procs (reusable JCL procedures) name a compiler; the deployed base compiler product, level and numeric options are not established ([GAP-0165](gaps.csv)). |
| z/OS | `\bz/?OS\b\|DFSMS\|SMSDATA` | 0 | 164 | 0 | [app/catlg/LISTCAT.txt:13] | Catalogue storage-management attributes suggest a platform but do not establish the deployed operating system or release ([GAP-0240](gaps.csv)). |
| Web and sockets | `\b(WEB\|INVOKE\|WEBSERVICE\|SOCKET\|EZASOKET\|URIMAP\|PIPELINE)\b` | 0 | 0 | 0 | No hit (query and scopes at left) | No hit in these scopes. |
| File transfer | `\b(FTP\|SFTP\|NDM\|DMBATCH\|CONNECT:DIRECT)\b` | 0 | 0 | 2 | [README.md:294] | Documentation leads only outside the base; no base protocol command found. |
| Resource Access Control Facility (RACF) | `\bRACF\b\|RACROUTE\|VERIFY\s+(PASSWORD\|USERID)` | 0 | 42 | 1 | [app/catlg/LISTCAT.txt:43], [README.md:37] | The catalogue attributes are negative; the README lists RACF, but no deployed security manager is established ([GAP-0166](gaps.csv)). |
| Scheduler product | `\b(CONTROL-?M\|CTM[A-Z]*\|CA-?7\|OPC\|TWS\|ZEKE\|AUTOSYS\|JOBTRAC\|SCHEDULE\|CALENDAR)\b` | 0 | 0 | 0 | No hit (query and scopes at left) | No hit; external schedule/calendar remain unknown (GAP-0160, GAP-0161). |
| Generator or fourth-generation language (4GL) | `\b(NATURAL\|ADABAS\|IDMS\|TELON\|EASYTRIEVE\|EZTPA00\|FOCUS\|IKJEFT01\|IRXJCL)\b` | 0 | 0 | 2 | [CONTRIBUTING.md:33] | OUTSIDE text matches do not establish a product. None found in the base. |
| Code page / coded character set identifier (CCSID) | `\b(CCSID\|CODEPAGE\|CODE\s+PAGE)\b` | 0 | 0 | 0 | No hit (query and scopes at left) | The base data code page is not specified ([GAP-0164](gaps.csv)). Extended Binary Coded Decimal Interchange Code (EBCDIC) is an encoding family, not a specific code page. |

## 3. Control flow

A large share of active source sits in programs with many branching paths, even under a conservative reading of those paths.

[Units](units.csv), [paragraphs](paragraphs.csv) and [D2](dimensions.csv): **10** median, **106** nearest-rank p90 (90th percentile) and **662** maximum over 45 documented-active units. Units above 10 hold **93.5%** of their lines (13,771/14,727); above 20, **89.7%** (13,206/14,727). V(G) is cyclomatic complexity, the base path plus counted decisions; ev(G) is essential complexity, the flow left after structured regions are reduced. Active line denominators include batch and online languages, and generated job text counts in its host. The [metric script](tools/compute_metrics.py) counts fixed-format nonblank, non-comment physical lines and expands procedure copybooks for flow only. For COBOL it counts decisions such as `IF`, non-default `WHEN`, looping `PERFORM` and computed jump targets; for JCL it counts `IF` and `COND` (a test that can skip a step based on earlier steps' return codes). Reachability tracks paragraph fall-through, called ranges and exits; the keyword graph does not certify every branch. The control-flow totals above and the scenario estimates and floor below are `script` / **INFERRED**. A jump to the end of its own performed range can inflate ev(G).

The following estimates use each scenario's active lines as denominator ([D2](dimensions.csv)); they are not score bounds.

| Activation scenario | A: ev(G) > 1 | B: V(G) > 10 |
| --- | --- | --- |
| Confirmed roots only | 62.4% | 99.0% |
| Documented | 57.7% | 93.5% |
| Every runnable job | 54.6% | 92.1% |

The D2 rating floor uses **separate** inputs. A has a mathematical floor of 0 because the ev(G) approximation proves no unit irreducible, not because unstructured flow is absent. For B, start with confirmed roots (`root_evidence` in [units.csv](units.csv)) and add units reached through literal `CALL`, `EXEC PGM=` and `EXEC PROC=` links in [call-edges.csv](call-edges.csv). Sum `active_lines` for units in that set with `vg_floor > 10`, then divide by the lines of all INSIDE units: 11,109/15,953, or 69.6%. The mean of the two bounds is 34.8%, band 3. An unreadable INSIDE unit would leave the denominator unbounded and the lower rating at 0.

For COBOL, `vg_floor` starts at 1 and adds one for each reachable `IF`, looping `PERFORM` or non-default `EVALUATE` branch body with a variable-dependent test. Adjacent `WHEN` clauses that share a body count as one decision [app/cbl/COACTUPC.cbl:979-981]. The floor excludes unreachable code, constant-only conditions, separate increments for `AND` and `OR`, and handler phrases and registrations. The CICS `HANDLE ABEND` label registration [app/cbl/COACTUPC.cbl:862-864] adds one to estimated V(G) only. No parser covers the COBOL units, so the upper rating stays at 4 ([GAP-0162](gaps.csv)).

## 4. Dimension ratings

Volume, data representation, execution and dataset sharing close their score bands, while the remaining dimensions contribute uncertainty rather than a single-point estimate.

[Dimensions](dimensions.csv) holds the raw measures, complete evidence and GAP IDs; [gaps](gaps.csv) explains each limiting item. The table shows selected raw metrics. List entries use separate numbered keys. Rating endpoints are inclusive. A numeric band 0 is not a claim that a feature is absent. The two score bounds are the sums of weight times the corresponding rating divided by four. Evidence assessed is the weight of exact dimensions out of the full model.

In D3, `redefines` counts layouts that share storage and `occurs` counts repeated-field declarations. With `OCCURS DEPENDING ON`, another field determines how many entries are in use. The `byte_offsets` flag covers fixed byte ranges in `SORT` and COBOL reference modification, which selects part of a field by starting position and, optionally, length.

| D | Dimension | Weight | Rating | Raw metrics | Method / label | Evidence | Why open |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Active non-blank, non-comment lines in ACTIVE units, all languages | 5 | [1,1] | inside_files=148; outside_files=19; unattributed_files=0; unreadable_inside=0; all_unit_lines=15953; documented_with_support_lines=26838; documented_unit_band=1; documented_with_support_band=2; confirmed_units=18; confirmed_lines=11223; documented_units=45; documented_lines=14727; every_job_units=59; every_job_lines=15538; variant_added_member_1=samples/m2/mf/CardDemo_runtime.zip!catalog/jcl/MFCATLG1.JCL | script / INFERRED | Sum of `active_lines` in [units.csv](units.csv) by activation closure; distinct supporting members counted once by fixed-format readers. Roots: enabled CSD mappings [app/csd/CARDDEMO.CSD:306-488], manual run lists [README.md:86-98], [README.md:167-183] and generated job text [app/cbl/CORPT00C.cbl:83-125]. Replay `metrics 2` and `score` with the evidence inventory and completed registers in [part 12](#12-size-basis). | Exact band |
| 2 | Control flow | 10 | [3,4] | a_floor=0.0; b_floor=69.6; b_floor_numerator=11109; b_floor_denominator=15953; confirmed_a=62.4; confirmed_b=99.0; documented_a=57.7; documented_b=93.5; every_job_a=54.6; every_job_b=92.1 | script / INFERRED | In [units.csv](units.csv), floor B uses `active_lines` of units active from confirmed roots with `vg_floor > 10`, over all INSIDE unit lines. The scenario estimates use `evg`, `vg` and each scenario's `active_lines`. [Part 3](#3-control-flow) separates eligible floor decisions from estimate-only handler registrations; replay `metrics 2` and `score` in [part 12](#12-size-basis). | No parser covers the COBOL units, so the upper rating stays at 4; essential complexity is an estimate; GAP-0162 |
| 3 | Data | 10 | [4,4] | stores_1=vsam; store_count=1; flags_1=packed_binary; flags_2=redefines; flags_3=undefined_or_mixed_code_page; flags_4=unkeyed_tables; flags_5=byte_offsets; flag_count=5; tables=0; packed_fields=545; redefines=554; occurs=29; unkeyed_tables=29; filler_fields=1605; fields=7331; filler_share=21.9; indexed_keys_1=FD-ACCT-ID; indexed_keys_2=FD-CARD-NUM; indexed_keys_3=FD-CUST-ID; indexed_keys_4=FD-DISCGRP-KEY; indexed_keys_5=FD-TRAN-CAT-KEY; indexed_keys_6=FD-TRAN-TYPE; indexed_keys_7=FD-TRANS-ID; indexed_keys_8=FD-TRNXS-ID; indexed_keys_9=FD-XREF-ACCT-ID; indexed_keys_10=FD-XREF-CARD-NUM; alternate_indexes=3 | script / INFERRED | INSIDE fixed-format declarations, EBCDIC paths and SORT operands;  technology commands and definitions checked with DEFINE\s+CLUSTER\|ORGANIZATION\s+IS\s+INDEXED / EXEC\s+SQL\|DCLGEN\|CREATE\s+TABLE\|DB2(CONN\|ENTRY\|TRAN) / EXEC\s+DLI\|CBLTDLI\|AIBTDLI\|\bPSB\b\|\bDBD\b | Exact band |
| 4 | Execution model | 5 | [4,4] | online_units=18; batch_units=27; online_lines=11223; batch_lines=3504; online_unit_share=40.0; online_line_share=76.2; batch_unit_share=60.0; batch_line_share=23.8; stateful=yes; multi_path=yes; confirmed_online_handlers≥17 | script / INFERRED | Enabled base transaction entries [app/csd/CARDDEMO.CSD:306-488]; `RETURN` with `TRANSID` and `COMMAREA` [app/cbl/COMEN01C.cbl:107-110]; menu dispatch and alternative `XCTL` paths [app/cbl/COMEN01C.cbl:149-178], [app/cbl/COSGN00C.cbl:230-239]; daily job roots [README.md:167-183]. Unit and line shares use documented-active [units.csv](units.csv) rows. | Exact band; open items do not change it; GAP-0115, GAP-0151–GAP-0159, GAP-0416–GAP-0423 |
| 5 | Proprietary and platform layers beyond the base language | 10 | [2,3] | CICS commands, BMS maps; vendor layer uncertain. All scoped query counts and expressions are in part 2. | script / INFERRED | Actual scoped queries and hits in part 2 | Source-less vendor routines may be part of the base language runtime; unreadable source, if any, limits coverage; GAP-0163 |
| 6 | Scheduled units / steps / gates | 10 | [0,4] | scheduled_units=unknown; scheduled_steps=unknown; scheduled_gates=unknown; scheduled_known_gate_floor=unknown; scheduled_conditional_steps=unknown; scheduled_unknown_wait_or_day_rows=unknown; documented_batch_units=24; documented_batch_steps=104; documented_batch_gates=unknown; documented_batch_known_gate_floor=5; documented_batch_conditional_steps=5; documented_batch_unknown_wait_or_day_rows=104; submitted_batch_units=4; submitted_batch_steps=3; submitted_batch_gates=unknown; submitted_batch_known_gate_floor=0; submitted_batch_conditional_steps=0; submitted_batch_unknown_wait_or_day_rows=3; single_job_units=16; single_job_steps=15; single_job_gates=unknown; single_job_known_gate_floor=0; single_job_conditional_steps=0; single_job_unknown_wait_or_day_rows=15 | script / REQUIRES-SME | workflows.csv grouped by wf_kind and job occurrence;  scheduler query \b(CONTROL-?M\|CTM[A-Z]*\|CA-?7\|OPC\|TWS\|ZEKE\|AUTOSYS\|JOBTRAC\|SCHEDULE\|CALENDAR)\b over evidence | No confirmed scheduled workflow was found, and the schedule and calendar are not supplied; GAP-0005, GAP-0010, GAP-0012, GAP-0017, GAP-0019, GAP-0021, GAP-0023, GAP-0025–GAP-0026, GAP-0030, GAP-0160–GAP-0161 |
| 7 | Distinct external endpoints | 10 | [0,4] | confirmed_endpoints=1; candidate_endpoints=1 | script / REQUIRES-SME | The CSD defines the `JOBS` queue [app/csd/CARDDEMO.CSD:499-503], and the handler writes to it [app/cbl/CORPT00C.cbl:515-535]. Batch operator commands name a CICS instance but do not establish its ownership [app/jcl/CLOSEFIL.jcl:26-30]. Count distinct allowed endpoints with `d7_scope=confirmed` in [integrations.csv](integrations.csv); see [gaps.csv](gaps.csv) for D7 limits. | A missing integration input, source, or dataset producer/consumer can hide further endpoints; GAP-0007–GAP-0008, GAP-0011, GAP-0115, GAP-0167, GAP-0175–GAP-0190, GAP-0375 |
| 8 | OUTSIDE calls | 15 | [1,4] | neighbours=1; established_crossings=1; possible_crossings=56; crossing_cycles=0; possible_crossing_cycles=0; opaque_outside_evidence=yes; estate_coverage=standalone | script / REQUIRES-SME | The enabled `CDV1` mapping names the missing handler [app/csd/CARDDEMO.CSD:388-390]; the separate definition deck supplies candidate mappings [app/jcl/CBADMCDJ.jcl:147-157]; variant JCL supplies candidate submissions [samples/m2/mf/CardDemo_runtime.zip!catalog/jcl/MFCATLG2.JCL:10-131]. Deduplicate directed crossing pairs in [call-edges.csv](call-edges.csv); literal/resolved sites establish a pair, and strongly connected groups are checked across both sides. | Unreadable compiled and binary archive members, possible crossings and a live target with no source can change the band; GAP-0035–GAP-0042, GAP-0045–GAP-0046, GAP-0048–GAP-0050, GAP-0053, GAP-0055, GAP-0058–GAP-0061, GAP-0068–GAP-0069, GAP-0071, GAP-0073–GAP-0074, GAP-0077, GAP-0080–GAP-0081, GAP-0084–GAP-0086, GAP-0091–GAP-0092, GAP-0095, GAP-0099, GAP-0103, GAP-0105, GAP-0107, GAP-0109, GAP-0111, GAP-0115–GAP-0132, GAP-0139, GAP-0146–GAP-0159, GAP-0376–GAP-0393, GAP-0400–GAP-0415, GAP-0422–GAP-0425, GAP-0488 |
| 9 | Tables and IMS segments shared with OUTSIDE | 15 | [0,4] | shared_database_objects=0; relational_sql_source_hits=0; ims_source_hits=0 | script / REQUIRES-SME | INSIDE regexes EXEC\s+SQL\|DCLGEN\|CREATE\s+TABLE\|DB2(CONN\|ENTRY\|TRAN) / EXEC\s+DLI\|CBLTDLI\|AIBTDLI\|\bPSB\b\|\bDBD\b;  integrations.csv shared-database-object;  gaps.csv D9 limits | Missing source or unresolved database objects can change the band; GAP-0115 |
| 10 | Dataset names shared with OUTSIDE | 10 | [4,4] | shared_dataset_names=73; unit_dataset_names=73; definition_only_names=142; dataset_names=215; fragile_handoff=unproved; definition_only_literal_1=AWS.M2.CARDDEMO.BIND | script / INFERRED | Compare literal names in the base and variant: [app/jcl/POSTTRAN.jcl:30-31], [samples/m2/mf/CardDemo_runtime.zip!catalog/jcl/POSTTRAN.jcl:30-31]. The inventory also scans INSIDE catalogue entries [app/catlg/LISTCAT.txt:7-20] and CICS `DSNAME` definitions [app/csd/CARDDEMO.CSD:13-26]. Reconcile [integrations.csv](integrations.csv) `shared-dataset` rows and [units.csv](units.csv) `dsn_refs`. | Exact band; open items do not change it; GAP-0004, GAP-0011, GAP-0191–GAP-0192 |

## 5. Complexity concentration

The three largest shares of measured branching complexity belong to ONLINE-ACCOUNT, ONLINE-CARD and ONLINE-TRANSACTION; together they account for 68.3% (1,451/2,124).

In this unscored table, **All units** counts every component row in [units.csv](units.csv); **Active units** and **Active own lines** count rows and sum `active_lines`, respectively, where `active=yes` under the documented entry points. Both complexity shares use script measurements and include inactive units. For V(G), divide each component's sum of nonblank `vg` by the sum across all components. For ev(G) > 1, divide the number of units above 1 by the number of units in that component with nonblank `evg`. Blank metrics are excluded, not counted as zero; a share without a denominator is N/A.

Each [integration register](integrations.csv) endpoint, shared dataset or shared table/segment is counted once per component with a recorded owning unit, including inactive units. Multiple uses within a component count once; the same object can count in more than one component. The unit, line and complexity totals (including the combined share above) and the integration counts joined by component are `script` / **INFERRED**: even a confirmed endpoint takes its component from the inferred unit assignment.

| Component | All units | Active units | Active own lines | Share of total measured V(G) | Share of measured units with ev(G) > 1 | Endpoints | Shared datasets | Shared tables/segments |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| BATCH-DAILY | 20 | 20 | 2741 | 188/2124 (8.9%) | 2/20 (10.0%) | 1 | 58 | 0 |
| BATCH-SETUP | 3 | 3 | 158 | 3/2124 (0.1%) | 0/3 (0.0%) | 1 | 18 | 0 |
| BATCH-UNLISTED | 15 | 0 | 0 | 104/2124 (4.9%) | 0/15 (0.0%) | 0 | 20 | 0 |
| ONLINE-ACCOUNT | 2 | 2 | 4071 | 741/2124 (34.9%) | 2/2 (100.0%) | 0 | 3 | 0 |
| ONLINE-CARD | 3 | 3 | 2929 | 463/2124 (21.8%) | 3/3 (100.0%) | 0 | 2 | 0 |
| ONLINE-NAV | 3 | 3 | 534 | 67/2124 (3.2%) | 0/3 (0.0%) | 0 | 1 | 0 |
| ONLINE-REPORT | 4 | 4 | 1093 | 108/2124 (5.1%) | 1/4 (25.0%) | 1 | 8 | 0 |
| ONLINE-TRANSACTION | 4 | 4 | 1794 | 247/2124 (11.6%) | 0/4 (0.0%) | 0 | 4 | 0 |
| ONLINE-USER | 4 | 4 | 1283 | 192/2124 (9.0%) | 0/4 (0.0%) | 0 | 1 | 0 |
| SHARED | 2 | 2 | 124 | 11/2124 (0.5%) | 0/2 (0.0%) | 0 | 0 | 0 |

## 6. Complexity profile

The ranking separates units with many paths, deep or cognitively demanding branches, and unusually dense decision logic from the rest of the application.

The fixed V(G) tiers are Low 1–10, Medium 11–20, High 21–50 and Very high above 50. [units.csv](units.csv) supplies the tier counts and documented-active line shares. All totals and selections in this part are `script` / **INFERRED**, including the paragraph selection from [paragraphs.csv](paragraphs.csv), the friction counts and the component shares.

| Tier | Units | Active units | Active lines | Share of active lines |
| --- | --- | --- | --- | --- |
| Low | 33 | 23 | 956 | 6.5% |
| Medium | 7 | 3 | 565 | 3.8% |
| High | 10 | 9 | 3415 | 23.2% |
| Very high | 10 | 10 | 9791 | 66.5% |

**Top ten by V(G)** ([units.csv](units.csv)).

| Rank | Unit | Value | V(G) | Own lines |
| --- | --- | --- | --- | --- |
| 1 | COACTUPC (UNIT-0011) | 662 | 662 | 3368 |
| 2 | COCRDUPC (UNIT-0017) | 209 | 209 | 1194 |
| 3 | COCRDLIC (UNIT-0015) | 162 | 162 | 1093 |
| 4 | COUSR00C (UNIT-0025) | 107 | 107 | 531 |
| 5 | COTRN00C (UNIT-0022) | 106 | 106 | 529 |
| 6 | COCRDSLC (UNIT-0016) | 92 | 92 | 642 |
| 7 | COTRN02C (UNIT-0024) | 82 | 82 | 614 |
| 8 | COACTVWC (UNIT-0012) | 79 | 79 | 703 |
| 9 | CORPT00C (UNIT-0019) | 57 | 57 | 498 |
| 10 | CBTRN02C (UNIT-0009) | 56 | 56 | 619 |

**Top ten by cognitive complexity** ([units.csv](units.csv)). This metric counts branching, nesting, changes in logical operators and non-structured transfers. The mapping of `EVALUATE` and looping `PERFORM` is local to this assessment (part 16).

| Rank | Unit | Value | V(G) | Own lines |
| --- | --- | --- | --- | --- |
| 1 | COACTUPC (UNIT-0011) | 742 | 662 | 3368 |
| 2 | COCRDUPC (UNIT-0017) | 198 | 209 | 1194 |
| 3 | COCRDLIC (UNIT-0015) | 196 | 162 | 1093 |
| 4 | COTRN00C (UNIT-0022) | 105 | 106 | 529 |
| 5 | COUSR00C (UNIT-0025) | 104 | 107 | 531 |
| 6 | CBTRN02C (UNIT-0009) | 104 | 56 | 619 |
| 7 | CBACT04C (UNIT-0004) | 99 | 50 | 552 |
| 8 | CBTRN03C (UNIT-0010) | 89 | 49 | 545 |
| 9 | COCRDSLC (UNIT-0016) | 87 | 92 | 642 |
| 10 | COACTVWC (UNIT-0012) | 73 | 79 | 703 |

**Top ten by density** ([units.csv](units.csv)): V(G) per 100 own lines. The generated job's density is not applicable; its lines are counted in its host.

| Rank | Unit | Value | V(G) | Own lines |
| --- | --- | --- | --- | --- |
| 1 | COUSR00C (UNIT-0025) | 20.1507 | 107 | 531 |
| 2 | COTRN00C (UNIT-0022) | 20.0378 | 106 | 529 |
| 3 | COACTUPC (UNIT-0011) | 19.6556 | 662 | 3368 |
| 4 | COCRDUPC (UNIT-0017) | 17.5042 | 209 | 1194 |
| 5 | COMEN01C (UNIT-0018) | 15.4255 | 29 | 188 |
| 6 | COCRDLIC (UNIT-0015) | 14.8216 | 162 | 1093 |
| 7 | COADM01C (UNIT-0013) | 14.3678 | 25 | 174 |
| 8 | COCRDSLC (UNIT-0016) | 14.3302 | 92 | 642 |
| 9 | COTRN02C (UNIT-0024) | 13.3550 | 82 | 614 |
| 10 | COUSR02C (UNIT-0027) | 12.5413 | 38 | 303 |

Each list breaks ties by V(G), then own lines, then UNIT ID ascending; no missing value is ranked. **Flagged units** have nesting above 4 or cognitive complexity above 15 ([units.csv](units.csv)).

| Unit ID | Unit | Max nesting | Cognitive | Nesting > 4 | Cognitive > 15 |
| --- | --- | --- | --- | --- | --- |
| UNIT-0001 | CBACT01C | 3 | 23 | no | yes |
| UNIT-0002 | CBACT02C | 3 | 23 | no | yes |
| UNIT-0003 | CBACT03C | 3 | 23 | no | yes |
| UNIT-0004 | CBACT04C | 5 | 99 | yes | yes |
| UNIT-0005 | CBCUS01C | 3 | 23 | no | yes |
| UNIT-0006 | CBSTM03A | 3 | 72 | no | yes |
| UNIT-0007 | CBSTM03B | 1 | 26 | no | yes |
| UNIT-0008 | CBTRN01C | 4 | 73 | no | yes |
| UNIT-0009 | CBTRN02C | 4 | 104 | no | yes |
| UNIT-0010 | CBTRN03C | 5 | 89 | yes | yes |
| UNIT-0011 | COACTUPC | 3 | 742 | no | yes |
| UNIT-0012 | COACTVWC | 2 | 73 | no | yes |
| UNIT-0013 | COADM01C | 3 | 20 | no | yes |
| UNIT-0014 | COBIL00C | 4 | 39 | no | yes |
| UNIT-0015 | COCRDLIC | 5 | 196 | yes | yes |
| UNIT-0016 | COCRDSLC | 2 | 87 | no | yes |
| UNIT-0017 | COCRDUPC | 3 | 198 | no | yes |
| UNIT-0018 | COMEN01C | 3 | 22 | no | yes |
| UNIT-0019 | CORPT00C | 3 | 67 | no | yes |
| UNIT-0021 | COSGN00C | 3 | 16 | no | yes |
| UNIT-0022 | COTRN00C | 4 | 105 | no | yes |
| UNIT-0023 | COTRN01C | 4 | 25 | no | yes |
| UNIT-0024 | COTRN02C | 4 | 57 | no | yes |
| UNIT-0025 | COUSR00C | 4 | 104 | no | yes |
| UNIT-0026 | COUSR01C | 3 | 18 | no | yes |
| UNIT-0027 | COUSR02C | 4 | 44 | no | yes |
| UNIT-0028 | COUSR03C | 4 | 29 | no | yes |

**Flagged paragraphs** are above V(G) 10 or 100 lines, drawn from [paragraphs.csv](paragraphs.csv) for units above V(G) 10. Included code carries both its source and the calling site.

| Unit ID | Paragraph | V(G) | Nesting | Lines | Source | Included from |
| --- | --- | --- | --- | --- | --- | --- |
| UNIT-0006 | 5200-WRITE-HTML-NMADBS | 1 | 0 | 109 | [app/cbl/CBSTM03A.CBL:558-669] | — |
| UNIT-0011 | 0000-MAIN | 23 | 2 | 95 | [app/cbl/COACTUPC.cbl:859-1005] | — |
| UNIT-0011 | 1100-RECEIVE-MAP | 93 | 2 | 302 | [app/cbl/COACTUPC.cbl:1039-1425] | — |
| UNIT-0011 | 1200-EDIT-MAP-INPUTS | 12 | 2 | 201 | [app/cbl/COACTUPC.cbl:1429-1676] | — |
| UNIT-0011 | 1205-COMPARE-OLD-NEW | 34 | 1 | 91 | [app/cbl/COACTUPC.cbl:1681-1775] | — |
| UNIT-0011 | 2000-DECIDE-ACTION | 18 | 3 | 55 | [app/cbl/COACTUPC.cbl:2562-2642] | — |
| UNIT-0011 | 3300-SETUP-SCREEN-ATTRS | 248 | 2 | 548 | [app/cbl/COACTUPC.cbl:2986-3436]; [app/cpy/CSSETATY.cpy:18-27] (inline definition) | [app/cbl/COACTUPC.cbl:3208-3211], [app/cbl/COACTUPC.cbl:3214-3217], [app/cbl/COACTUPC.cbl:3220-3223], [app/cbl/COACTUPC.cbl:3226-3229], [app/cbl/COACTUPC.cbl:3232-3235], [app/cbl/COACTUPC.cbl:3238-3241], [app/cbl/COACTUPC.cbl:3244-3247], [app/cbl/COACTUPC.cbl:3250-3253], [app/cbl/COACTUPC.cbl:3256-3259], [app/cbl/COACTUPC.cbl:3262-3265], [app/cbl/COACTUPC.cbl:3268-3271], [app/cbl/COACTUPC.cbl:3274-3277], [app/cbl/COACTUPC.cbl:3280-3283], [app/cbl/COACTUPC.cbl:3286-3289], [app/cbl/COACTUPC.cbl:3292-3295], [app/cbl/COACTUPC.cbl:3298-3301], [app/cbl/COACTUPC.cbl:3304-3307], [app/cbl/COACTUPC.cbl:3310-3313], [app/cbl/COACTUPC.cbl:3316-3319], [app/cbl/COACTUPC.cbl:3322-3325], [app/cbl/COACTUPC.cbl:3328-3331], [app/cbl/COACTUPC.cbl:3334-3337], [app/cbl/COACTUPC.cbl:3340-3343], [app/cbl/COACTUPC.cbl:3346-3349], [app/cbl/COACTUPC.cbl:3352-3355], [app/cbl/COACTUPC.cbl:3358-3361], [app/cbl/COACTUPC.cbl:3364-3367], [app/cbl/COACTUPC.cbl:3370-3373], [app/cbl/COACTUPC.cbl:3376-3379], [app/cbl/COACTUPC.cbl:3382-3385], [app/cbl/COACTUPC.cbl:3388-3391], [app/cbl/COACTUPC.cbl:3394-3397], [app/cbl/COACTUPC.cbl:3400-3403], [app/cbl/COACTUPC.cbl:3405-3408], [app/cbl/COACTUPC.cbl:3411-3414], [app/cbl/COACTUPC.cbl:3417-3420], [app/cbl/COACTUPC.cbl:3422-3425], [app/cbl/COACTUPC.cbl:3427-3430], [app/cbl/COACTUPC.cbl:3432-3435] |
| UNIT-0011 | 9600-WRITE-PROCESSING | 8 | 2 | 156 | [app/cbl/COACTUPC.cbl:3888-4104] | — |
| UNIT-0011 | 9700-CHECK-CHANGE-IN-REC | 36 | 1 | 63 | [app/cbl/COACTUPC.cbl:4109-4192] | — |
| UNIT-0011 | YYYY-STORE-PFKEY | 29 | 1 | 60 | [app/cpy/CSSTRPFY.cpy:17-79] | [app/cbl/COACTUPC.cbl:4199-4200] |
| UNIT-0011 | EDIT-DAY-MONTH-YEAR | 13 | 3 | 63 | [app/cpy/CSUTLDPY.cpy:209-279] | [app/cbl/COACTUPC.cbl:4232-4233] |
| UNIT-0012 | 0000-MAIN | 17 | 2 | 89 | [app/cbl/COACTVWC.cbl:262-393] | — |
| UNIT-0012 | YYYY-STORE-PFKEY | 29 | 1 | 60 | [app/cpy/CSSTRPFY.cpy:17-79] | [app/cbl/COACTVWC.cbl:913-914] |
| UNIT-0013 | BUILD-MENU-OPTIONS | 12 | 2 | 33 | [app/cbl/COADM01C.cbl:226-263] | — |
| UNIT-0014 | PROCESS-ENTER-KEY | 16 | 2 | 81 | [app/cbl/COBIL00C.cbl:154-244] | — |
| UNIT-0015 | 0000-MAIN | 35 | 2 | 202 | [app/cbl/COCRDLIC.cbl:298-602] | — |
| UNIT-0015 | 1250-SETUP-ARRAY-ATTRIBS | 24 | 3 | 75 | [app/cbl/COCRDLIC.cbl:748-832] | — |
| UNIT-0015 | 1300-SETUP-SCREEN-ATTRS | 13 | 2 | 42 | [app/cbl/COCRDLIC.cbl:837-889] | — |
| UNIT-0015 | 1400-SETUP-MESSAGE | 16 | 2 | 34 | [app/cbl/COCRDLIC.cbl:895-932] | — |
| UNIT-0015 | 9000-READ-FORWARD | 16 | 5 | 112 | [app/cbl/COCRDLIC.cbl:1123-1260] | — |
| UNIT-0015 | YYYY-STORE-PFKEY | 29 | 1 | 60 | [app/cpy/CSSTRPFY.cpy:17-79] | [app/cbl/COCRDLIC.cbl:1416-1417] |
| UNIT-0016 | 0000-MAIN | 19 | 2 | 99 | [app/cbl/COCRDSLC.cbl:248-392] | — |
| UNIT-0016 | 1300-SETUP-SCREEN-ATTRS | 16 | 1 | 46 | [app/cbl/COCRDSLC.cbl:502-558] | — |
| UNIT-0016 | YYYY-STORE-PFKEY | 29 | 1 | 60 | [app/cpy/CSSTRPFY.cpy:17-79] | [app/cbl/COCRDSLC.cbl:855-856] |
| UNIT-0017 | 0000-MAIN | 32 | 2 | 120 | [app/cbl/COCRDUPC.cbl:367-544] | — |
| UNIT-0017 | 1100-RECEIVE-MAP | 13 | 1 | 50 | [app/cbl/COCRDUPC.cbl:578-636] | — |
| UNIT-0017 | 2000-DECIDE-ACTION | 19 | 3 | 55 | [app/cbl/COCRDUPC.cbl:948-1028] | — |
| UNIT-0017 | 3300-SETUP-SCREEN-ATTRS | 45 | 1 | 124 | [app/cbl/COCRDUPC.cbl:1168-1318] | — |
| UNIT-0017 | YYYY-STORE-PFKEY | 29 | 1 | 60 | [app/cpy/CSSTRPFY.cpy:17-79] | [app/cbl/COCRDUPC.cbl:1528-1529] |
| UNIT-0018 | BUILD-MENU-OPTIONS | 14 | 2 | 37 | [app/cbl/COMEN01C.cbl:236-277] | — |
| UNIT-0019 | PROCESS-ENTER-KEY | 36 | 3 | 215 | [app/cbl/CORPT00C.cbl:208-456] | — |
| UNIT-0019 | SUBMIT-JOB-TO-INTRDR | 14 | 3 | 42 | [app/cbl/CORPT00C.cbl:462-510] | — |
| UNIT-0022 | PROCESS-ENTER-KEY | 31 | 2 | 76 | [app/cbl/COTRN00C.cbl:146-229] | — |
| UNIT-0022 | PROCESS-PAGE-FORWARD | 18 | 3 | 40 | [app/cbl/COTRN00C.cbl:279-328] | — |
| UNIT-0022 | PROCESS-PAGE-BACKWARD | 18 | 4 | 34 | [app/cbl/COTRN00C.cbl:333-376] | — |
| UNIT-0022 | POPULATE-TRAN-DATA | 11 | 1 | 63 | [app/cbl/COTRN00C.cbl:381-445] | — |
| UNIT-0022 | INITIALIZE-TRAN-DATA | 11 | 1 | 55 | [app/cbl/COTRN00C.cbl:450-505] | — |
| UNIT-0023 | MAIN-PARA | 11 | 4 | 50 | [app/cbl/COTRN01C.cbl:86-139] | — |
| UNIT-0024 | MAIN-PARA | 11 | 4 | 49 | [app/cbl/COTRN02C.cbl:107-159] | — |
| UNIT-0024 | VALIDATE-INPUT-DATA-FIELDS | 46 | 2 | 187 | [app/cbl/COTRN02C.cbl:235-437] | — |
| UNIT-0025 | PROCESS-ENTER-KEY | 32 | 2 | 77 | [app/cbl/COUSR00C.cbl:149-232] | — |
| UNIT-0025 | PROCESS-PAGE-FORWARD | 18 | 3 | 40 | [app/cbl/COUSR00C.cbl:282-331] | — |
| UNIT-0025 | PROCESS-PAGE-BACKWARD | 18 | 4 | 34 | [app/cbl/COUSR00C.cbl:336-379] | — |
| UNIT-0025 | POPULATE-USER-DATA | 11 | 1 | 57 | [app/cbl/COUSR00C.cbl:384-441] | — |
| UNIT-0025 | INITIALIZE-USER-DATA | 11 | 1 | 55 | [app/cbl/COUSR00C.cbl:446-501] | — |
| UNIT-0026 | PROCESS-ENTER-KEY | 12 | 1 | 44 | [app/cbl/COUSR01C.cbl:115-160] | — |
| UNIT-0027 | MAIN-PARA | 12 | 4 | 53 | [app/cbl/COUSR02C.cbl:82-138] | — |
| UNIT-0027 | UPDATE-USER-INFO | 17 | 2 | 64 | [app/cbl/COUSR02C.cbl:177-245] | — |
| UNIT-0028 | MAIN-PARA | 12 | 4 | 52 | [app/cbl/COUSR03C.cbl:82-137] | — |

**Translation friction:** 775 occurrences, unweighted and unscored ([units.csv](units.csv), `fr_*`). Procedure-copy expansion counts in the invoking program; shared data-copybook declarations do not count per consumer. A variable-based CICS transfer is an edge, not a dynamic `CALL` count.

| Construct | Occurrences |
| --- | --- |
| GO TO (jump to another part of the program) | 149 |
| ALTER (change where a `GO TO` jumps) | 4 |
| PERFORM THRU (run a range of named blocks, then return) | 158 |
| REDEFINES (give the same storage another layout) | 80 |
| Packed or binary usage | 102 |
| OCCURS DEPENDING ON (let another field set the number of entries) | 19 |
| INSPECT (count, replace or convert characters in a field) | 11 |
| STRING (join text into one field) | 84 |
| UNSTRING (split text into separate fields) | 0 |
| Reference modification (select part of a field by position and optional length) | 164 |
| Dynamic CALL | 0 |
| Registered CICS handler | 4 |

**Top five by translation friction** ([units.csv](units.csv)).

| Rank | Unit | Value | V(G) | Own lines |
| --- | --- | --- | --- | --- |
| 1 | COACTUPC (UNIT-0011) | 304 | 662 | 3368 |
| 2 | COCRDUPC (UNIT-0017) | 76 | 209 | 1194 |
| 3 | COCRDLIC (UNIT-0015) | 63 | 162 | 1093 |
| 4 | COACTVWC (UNIT-0012) | 44 | 79 | 703 |
| 5 | COCRDSLC (UNIT-0016) | 42 | 92 | 642 |

**Hotspot quadrant**, scaled to the largest unit line count and V(G) in [units.csv](units.csv) (same hotspot order as part 7 and [report view 3](report.html#view-3)). Coordinates are fractions of those maxima; quadrants are not rating bands.

The diagrams can be rendered as separate SVG images. To embed them inline instead, give each Mermaid render a unique SVG ID (with the CLI, render each block with a distinct `--svgId`) so its accessible title, description and markers resolve within that diagram.

```mermaid
---
config:
  themeVariables:
    quadrantPointFill: '#24292f'
  quadrantChart:
    useMaxWidth: false
    pointLabelFontSize: 0
---
quadrantChart
    title Essential complexity hotspots
    accTitle: Hotspot quadrant by lines and V(G)
    accDescr: COACTUPC is at the maximum on both axes. The other nine hotspots are below half of both maxima. The point key gives each unit's coordinates.
    x-axis 0 lines --> 3368 lines
    y-axis "0 V(G)" --> "662 V(G)"
    quadrant-1 Long and branch-heavy
    quadrant-2 Short and branch-heavy
    quadrant-3 Short with fewer branches
    quadrant-4 Long with fewer branches
    COACTUPC: [1, 1]
    COCRDUPC: [0.35451, 0.31571]
    COCRDLIC: [0.32452, 0.24471]
    COCRDSLC: [0.19062, 0.13897]
    CBSTM03B: [0.04810, 0.02568]
    COACTVWC: [0.20873, 0.11934]
    CBSTM03A: [0.23278, 0.06798]
    CBTRN03C: [0.16182, 0.07402]
    COUSR00C: [0.15766, 0.16163]
    COTRN00C: [0.15707, 0.16012]
```

**Point key:** COACTUPC is at the upper-right maximum (3,368 lines and V(G) 662); the other nine points are in the lower left. Points share the same scale and are unlabelled in the plot so the cluster stays readable. In particular, COUSR00C and COTRN00C nearly coincide.

| Hotspot | Lines / 3368 (x) | V(G) / 662 (y) |
| --- | ---: | ---: |
| COACTUPC | 1 | 1 |
| COCRDUPC | 0.35451 | 0.31571 |
| COCRDLIC | 0.32452 | 0.24471 |
| COCRDSLC | 0.19062 | 0.13897 |
| CBSTM03B | 0.04810 | 0.02568 |
| COACTVWC | 0.20873 | 0.11934 |
| CBSTM03A | 0.23278 | 0.06798 |
| CBTRN03C | 0.16182 | 0.07402 |
| COUSR00C | 0.15766 | 0.16163 |
| COTRN00C | 0.15707 | 0.16012 |

**Within each component** ([units.csv](units.csv)): include every unit with a nonblank `vg`, whether documented-active or not. Divide the sum for the two highest-V(G) units by the component's total measured V(G). If only two units are measured, use the highest-V(G) unit alone because the pair would always account for 100%. Break ties by own lines (`active_lines`) descending, then UNIT ID ascending. With fewer than two measured units, the comparison is N/A.

The even-split share is the number of leading units divided by the number of measured units. Label the profile **Concentrated** if the leading share exceeds the even-split share by at least 10 percentage points, using unrounded shares; otherwise it is **Balanced** by this measure, not necessarily equal across units. This comparison is unscored and does not show whether any unit runs.

| Component | Measured units | Leading units by V(G) | Leading share of V(G) | Even-split share | Distribution |
| --- | --- | --- | --- | --- | --- |
| BATCH-DAILY | 20 | CBTRN02C (UNIT-0009), CBACT04C (UNIT-0004) | 106/188 (56.4%) | 2/20 (10.0%) | Concentrated |
| BATCH-SETUP | 3 | TRANFILE (UNIT-0054), DEFGDGB (UNIT-0039) | 2/3 (66.7%) | 2/3 (66.7%) | Balanced |
| BATCH-UNLISTED | 15 | CBTRN01C (UNIT-0008), CBACT01C (UNIT-0001) | 52/104 (50.0%) | 2/15 (13.3%) | Concentrated |
| ONLINE-ACCOUNT | 2 | COACTUPC (UNIT-0011) | 662/741 (89.3%) | 1/2 (50.0%) | Concentrated |
| ONLINE-CARD | 3 | COCRDUPC (UNIT-0017), COCRDLIC (UNIT-0015) | 371/463 (80.1%) | 2/3 (66.7%) | Concentrated |
| ONLINE-NAV | 3 | COMEN01C (UNIT-0018), COADM01C (UNIT-0013) | 54/67 (80.6%) | 2/3 (66.7%) | Concentrated |
| ONLINE-REPORT | 4 | CORPT00C (UNIT-0019), CBTRN03C (UNIT-0010) | 106/108 (98.1%) | 2/4 (50.0%) | Concentrated |
| ONLINE-TRANSACTION | 4 | COTRN00C (UNIT-0022), COTRN02C (UNIT-0024) | 188/247 (76.1%) | 2/4 (50.0%) | Concentrated |
| ONLINE-USER | 4 | COUSR00C (UNIT-0025), COUSR02C (UNIT-0027) | 145/192 (75.5%) | 2/4 (50.0%) | Concentrated |
| SHARED | 2 | CSUTLDTC (UNIT-0029) | 10/11 (90.9%) | 1/2 (50.0%) | Concentrated |

## 7. Internal structure

Confirmed transaction definitions and documented manual jobs provide the starting points, while variable targets account for an additional layer of possible reachability.

[Call edges](call-edges.csv) has **512 endpoint/kind rows** and **699 statement sites counting all aligned entries** (`script` / **INFERRED**); some sites appear on several candidate rows. The activation scenarios, cycle summaries, fan counts and hotspot ranks in this part also use `script` / **INFERRED** rows. Entry-point counts from the unit and edge rows are also `script` / **INFERRED**; the table separately labels the root evidence itself. An established edge has at least one literal or resolved site, whereas a possible edge has only candidate sites. The documented live set follows literal calls and job steps, not variable-only targets. A step written in a JCL procedure (proc) contributes only when a recorded top-level invocation root is live; the proc's own live status is not enough. The generated job is a root in the documented scenario because the report program constructs and writes it to a queue; the JES receiver and actual execution are not established ([GAP-0168](gaps.csv)). The confirmed-root scenario does not assume that submission.

| Root evidence | Count and interpretation |
| --- | --- |
| Enabled CICS transactions | 18 mappings, 17 handlers with source; one target missing (GAP-0115). CONFIRMED as definitions, not observed invocations. |
| Manual job lists | 19 distinct base job members, INFERRED from manual run instructions, not observed runs: 16 in the daily list (ACCTFILE, CARDFILE, CLOSEFIL, COMBTRAN, CREASTMT, CUSTFILE, DISCGRP, DUSRSECJ, INTCALC, OPENFIL, POSTTRAN, TCATBALF, TRANBKP, TRANIDX, TRANTYPE, XREFFILE) and 3 found only in the setup list (DEFGDGB, TRANCATG, TRANFILE) [README.md:86-98], [README.md:167-183]. |
| Active program submission | One generated job, `TRNRPT00`, INFERRED [app/cbl/CORPT00C.cbl:83-125], [app/cbl/CORPT00C.cbl:515-535]. |
| Variant submission | `MFCATLG2` names 13 JCL library members for submission to the internal reader: CLOSEFIL, ACCTFILE, CARDFILE, XREFFILE, CUSTFILE, TRANFILE, DISCGRP, TCATBALF, TRANCATG, TRANTYPE, DUSRSECJ, OPENFIL, DEFGDGB [samples/m2/mf/CardDemo_runtime.zip!catalog/jcl/MFCATLG2.JCL:10-131]. These match the names in the README setup list [README.md:86-98]. INFERRED and `candidate` as base-root evidence: the JCL does not establish which build supplies the members, so the same-named base jobs remain possible targets (GAP-0402–GAP-0414). For example, [call-edges.csv](call-edges.csv) lists three candidates for `CLOSEFIL`: base (GAP-0404), Micro Focus (GAP-0445), and UniKix (GAP-0459). This adds no confirmed base roots and does not show that any of the jobs ran. |
| Scheduler | Not found in repository by the scoped search in part 2; number of scheduled jobs unknown (GAP-0160, GAP-0161). |
| Unlisted jobs | 10 base job members absent from both README run lists: CBADMCDJ, DALYREJS, DEFCUST, PRTCATBL, READACCT, READCARD, READCUST, READXREF, REPTFILE, TRANREPT. INFERRED: no qualifying base root was found; whether these jobs run is unknown (GAP-0160). `TRANREPT` in `CORPT00C` names the proc member, not the job [app/cbl/CORPT00C.cbl:94], [app/proc/TRANREPT.prc:1]. `DALYREJS` in `POSTTRAN` is a DD (file allocation) and dataset name, not a job reference [app/jcl/POSTTRAN.jcl:34-38]. The README's “DFHCSDUP JCL” names no member; it is a lead for `CBADMCDJ`, the only base job with an execution step for that utility, not a member reference [README.md:113], [app/jcl/CBADMCDJ.jcl:27]. |

**Enabled transactions** ([call-edges.csv](call-edges.csv), base CSD entry rows).

| Transaction | Handler or gap | Definition |
| --- | --- | --- |
| CA00 | COADM01C (UNIT-0013) | [app/csd/CARDDEMO.CSD:327-328] |
| CAUP | COACTUPC (UNIT-0011) | [app/csd/CARDDEMO.CSD:306-308] |
| CAVW | COACTVWC (UNIT-0012) | [app/csd/CARDDEMO.CSD:317-318] |
| CB00 | COBIL00C (UNIT-0014) | [app/csd/CARDDEMO.CSD:337-338] |
| CC00 | COSGN00C (UNIT-0021) | [app/csd/CARDDEMO.CSD:378-379] |
| CCDL | COCRDSLC (UNIT-0016) | [app/csd/CARDDEMO.CSD:347-348] |
| CCLI | COCRDLIC (UNIT-0015) | [app/csd/CARDDEMO.CSD:357-358] |
| CCUP | COCRDUPC (UNIT-0017) | [app/csd/CARDDEMO.CSD:367-369] |
| CDV1 | GAP-0115 | [app/csd/CARDDEMO.CSD:388-390] |
| CM00 | COMEN01C (UNIT-0018) | [app/csd/CARDDEMO.CSD:399-400] |
| CR00 | CORPT00C (UNIT-0019) | [app/csd/CARDDEMO.CSD:409-410] |
| CT00 | COTRN00C (UNIT-0022) | [app/csd/CARDDEMO.CSD:419-420] |
| CT01 | COTRN01C (UNIT-0023) | [app/csd/CARDDEMO.CSD:429-430] |
| CT02 | COTRN02C (UNIT-0024) | [app/csd/CARDDEMO.CSD:439-440] |
| CU00 | COUSR00C (UNIT-0025) | [app/csd/CARDDEMO.CSD:449-450] |
| CU01 | COUSR01C (UNIT-0026) | [app/csd/CARDDEMO.CSD:459-460] |
| CU02 | COUSR02C (UNIT-0027) | [app/csd/CARDDEMO.CSD:469-470] |
| CU03 | COUSR03C (UNIT-0028) | [app/csd/CARDDEMO.CSD:479-480] |

**Activation sensitivity** ([D1](dimensions.csv)). These scenarios are alternative starting assumptions, not rating intervals.

| Activation scenario | Units | Counted own lines |
| --- | --- | --- |
| Confirmed roots only | 18 | 11,223 |
| Documented | 45 | 14,727 |
| Every runnable job | 59 | 15,538 |

**Top-level call graph** ([units.csv](units.csv), [call-edges.csv](call-edges.csv)): solid arrows show established relationships from definitions, documented manual entry points or source statements, not observed runs. The panels share component names; they omit same-component edges and return-to-transaction edges. Possible transfers are listed separately below.

**Entry points.** Enabled transaction definitions map to six ONLINE components and to a missing handler for CDV1. The manual job lists name jobs in BATCH-DAILY and BATCH-SETUP.

```mermaid
---
config:
  look: classic
  htmlLabels: false
  themeVariables:
    fontSize: 16px
  flowchart:
    wrappingWidth: 200
    nodeSpacing: 16
    rankSpacing: 14
    padding: 10
---
flowchart LR
  accTitle: CardDemo entry point mappings
  accDescr: Enabled transactions lead to six online components and to CDV1's missing handler. The manual lists name daily and setup jobs.
  Entry["Enabled<br/>transactions"]
  Manual["Manual<br/>job lists"]
  Missing["CDV1:<br/>handler missing"]
  Entry --> ONLINE_ACCOUNT["ONLINE-ACCOUNT"]
  Entry --> ONLINE_CARD["ONLINE-CARD"]
  Entry --> ONLINE_NAV["ONLINE-NAV"]
  Entry --> ONLINE_REPORT["ONLINE-REPORT"]
  Entry --> ONLINE_TRANSACTION["ONLINE-TRANSACTION"]
  Entry --> ONLINE_USER["ONLINE-USER"]
  Entry --> Missing
  Manual --> BATCH_DAILY["BATCH-DAILY"]
  Manual --> BATCH_SETUP["BATCH-SETUP"]
```

**XCTL from navigation.** `XCTL` transfers control to another program without a normal return, unlike a COBOL `CALL`. ONLINE-NAV can transfer to ONLINE-ACCOUNT, ONLINE-CARD, ONLINE-REPORT, ONLINE-TRANSACTION and ONLINE-USER.

```mermaid
---
config:
  look: classic
  htmlLabels: false
  themeVariables:
    fontSize: 16px
  flowchart:
    wrappingWidth: 200
    nodeSpacing: 16
    rankSpacing: 14
    padding: 10
---
flowchart LR
  accTitle: Established transfers from online navigation
  accDescr: ONLINE-NAV transfers control to account, card, report, transaction and user components without a normal return.
  ONLINE_NAV["ONLINE-NAV"] --> ONLINE_ACCOUNT["ONLINE-ACCOUNT"]
  ONLINE_NAV --> ONLINE_CARD["ONLINE-CARD"]
  ONLINE_NAV --> ONLINE_REPORT["ONLINE-REPORT"]
  ONLINE_NAV --> ONLINE_TRANSACTION["ONLINE-TRANSACTION"]
  ONLINE_NAV --> ONLINE_USER["ONLINE-USER"]
```

**XCTL into navigation.** Established transfers into ONLINE-NAV come from ONLINE-CARD, ONLINE-REPORT, ONLINE-TRANSACTION and ONLINE-USER. These do not establish every return target within those components.

```mermaid
---
config:
  look: classic
  htmlLabels: false
  themeVariables:
    fontSize: 16px
  flowchart:
    wrappingWidth: 200
    nodeSpacing: 16
    rankSpacing: 14
    padding: 10
---
flowchart LR
  accTitle: Established transfers into online navigation
  accDescr: Card, report, transaction and user components transfer control into ONLINE-NAV. Candidate-only transfers are listed separately.
  ONLINE_CARD["ONLINE-CARD"] --> ONLINE_NAV["ONLINE-NAV<br/>transfer<br/>target"]
  ONLINE_REPORT["ONLINE-REPORT"] --> ONLINE_NAV
  ONLINE_TRANSACTION["ONLINE-TRANSACTION"] --> ONLINE_NAV
  ONLINE_USER["ONLINE-USER"] --> ONLINE_NAV
```

**Program and procedure invocations.** BATCH-DAILY and BATCH-UNLISTED invoke procedures in SHARED. ONLINE-ACCOUNT, ONLINE-REPORT and ONLINE-TRANSACTION call programs in SHARED; ONLINE-REPORT also invokes a SHARED procedure. BATCH-UNLISTED runs a program in ONLINE-REPORT. The operation appears under the source component; repeated names denote the same component.

```mermaid
---
config:
  look: classic
  htmlLabels: false
  themeVariables:
    fontSize: 16px
  flowchart:
    wrappingWidth: 200
    nodeSpacing: 16
    rankSpacing: 14
    padding: 10
---
flowchart LR
  accTitle: Established program calls and job step invocations
  accDescr: Daily and unlisted batch jobs and account, report and transaction programs invoke SHARED. Unlisted batch also runs a program in ONLINE-REPORT.
  BATCH_PROGRAM["BATCH-UNLISTED<br/>EXEC PGM"] --> REPORT_TARGET["ONLINE-REPORT"]
  BATCH_UNLISTED["BATCH-UNLISTED<br/>EXEC PROC"] --> SHARED["SHARED<br/>target for<br/>program and<br/>procedure calls"]
  BATCH_DAILY["BATCH-DAILY<br/>EXEC PROC"] --> SHARED
  ONLINE_ACCOUNT["ONLINE-ACCOUNT<br/>CALL"] --> SHARED
  ONLINE_REPORT["ONLINE-REPORT<br/>CALL and EXEC PROC"] --> SHARED
  ONLINE_TRANSACTION["ONLINE-TRANSACTION<br/>CALL"] --> SHARED
```

**Possible XCTL into ONLINE-NAV (not established).** Each row keys candidate-only transfers in [call-edges.csv](call-edges.csv) by source component. Each listed source can target each handler listed with it; no candidate establishes a transfer or adds a live root. ONLINE-CARD, ONLINE-TRANSACTION and ONLINE-USER have both established and possible transfers into ONLINE-NAV, but at different unit pairs.

| Source component | Possible source programs → ONLINE-NAV handlers |
| --- | --- |
| ONLINE-ACCOUNT | COACTUPC, COACTVWC → COMEN01C |
| ONLINE-CARD | COCRDSLC, COCRDUPC → COMEN01C |
| ONLINE-TRANSACTION | COBIL00C, COTRN01C, COTRN02C → COMEN01C, COSGN00C |
| ONLINE-USER | COUSR02C, COUSR03C → COADM01C, COSGN00C |

**Cycles** ([call-edges.csv](call-edges.csv)): strongly connected groups can reach one another in both directions. Possible groups below require candidate sites to exist or to expand an established group; boundary groups are considered separately in part 11.

| Transfers examined | Basis | Cyclic groups |
| --- | --- | --- |
| CALL | Established | None found |
| CALL | Requires possible edges | None found |
| XCTL | Established | COADM01C (UNIT-0013); COCRDLIC (UNIT-0015); COMEN01C (UNIT-0018); CORPT00C (UNIT-0019); COSGN00C (UNIT-0021); COTRN00C (UNIT-0022); COUSR00C (UNIT-0025); COUSR01C (UNIT-0026) |
| XCTL | Requires possible edges | COACTUPC (UNIT-0011); COACTVWC (UNIT-0012); COADM01C (UNIT-0013); COBIL00C (UNIT-0014); COCRDLIC (UNIT-0015); COCRDSLC (UNIT-0016); COCRDUPC (UNIT-0017); COMEN01C (UNIT-0018); CORPT00C (UNIT-0019); COSGN00C (UNIT-0021); COTRN00C (UNIT-0022); COTRN01C (UNIT-0023); COTRN02C (UNIT-0024); COUSR00C (UNIT-0025); COUSR01C (UNIT-0026); COUSR02C (UNIT-0027); COUSR03C (UNIT-0028) |
| All invocations | Established | COADM01C (UNIT-0013); COCRDLIC (UNIT-0015); COMEN01C (UNIT-0018); CORPT00C (UNIT-0019); COSGN00C (UNIT-0021); COTRN00C (UNIT-0022); COUSR00C (UNIT-0025); COUSR01C (UNIT-0026) |
| All invocations | Requires possible edges | COACTUPC (UNIT-0011); COACTVWC (UNIT-0012); COADM01C (UNIT-0013); COBIL00C (UNIT-0014); COCRDLIC (UNIT-0015); COCRDSLC (UNIT-0016); COCRDUPC (UNIT-0017); COMEN01C (UNIT-0018); CORPT00C (UNIT-0019); COSGN00C (UNIT-0021); COTRN00C (UNIT-0022); COTRN01C (UNIT-0023); COTRN02C (UNIT-0024); COUSR00C (UNIT-0025); COUSR01C (UNIT-0026); COUSR02C (UNIT-0027); COUSR03C (UNIT-0028) |

**Fan-in and fan-out** count distinct established unit and missing or OUTSIDE targets; platform services, entry mappings and return-to-transaction edges are excluded. The table covers either fan count of at least five; instability is fan-out divided by their sum ([units.csv](units.csv), [call-edges.csv](call-edges.csv)).

| Unit | Fan-in | Fan-out | Instability |
| --- | --- | --- | --- |
| COMEN01C (UNIT-0018) | 4 | 10 | 71.4% |

**Orphans** (no incoming edge and no root): CBTRN01C (UNIT-0008), CBADMCDJ (UNIT-0032), DALYREJS (UNIT-0037), DEFCUST (UNIT-0038), PRTCATBL (UNIT-0045), READACCT (UNIT-0046), READCARD (UNIT-0047), READCUST (UNIT-0048), READXREF (UNIT-0049), REPTFILE (UNIT-0050), TRANREPT (UNIT-0056). **Missing targets:** `CDV1` names `COCRDSEC` (GAP-0115); the five separate `CBADMCDJ` entry mappings have missing targets but are only candidates (GAP-0116–GAP-0120), and five other missing program resources in that deck are in GAP-0170–GAP-0174. The absence check was a case-insensitive whole-name comparison of `DEFINE PROGRAM` and `PROGRAM(...)` targets against `PROGRAM-ID` declarations and member stems across all readable source and both archives ([gaps.csv](gaps.csv); [app/jcl/CBADMCDJ.jcl:101-157]). A definition is not proof it is installed.

**Hotspots**, ranked by ev(G), then V(G), own lines and UNIT ID ([units.csv](units.csv)).

| Rank | Unit | Language | Own lines | ev(G) | V(G) |
| --- | --- | --- | --- | --- | --- |
| 1 | COACTUPC (UNIT-0011) | COBOL | 3368 | 173 | 662 |
| 2 | COCRDUPC (UNIT-0017) | COBOL | 1194 | 53 | 209 |
| 3 | COCRDLIC (UNIT-0015) | COBOL | 1093 | 35 | 162 |
| 4 | COCRDSLC (UNIT-0016) | COBOL | 642 | 17 | 92 |
| 5 | CBSTM03B (UNIT-0007) | COBOL | 162 | 17 | 17 |
| 6 | COACTVWC (UNIT-0012) | COBOL | 703 | 14 | 79 |
| 7 | CBSTM03A (UNIT-0006) | COBOL | 784 | 11 | 45 |
| 8 | CBTRN03C (UNIT-0010) | COBOL | 545 | 5 | 49 |
| 9 | COUSR00C (UNIT-0025) | COBOL | 531 | 1 | 107 |
| 10 | COTRN00C (UNIT-0022) | COBOL | 529 | 1 | 106 |

## 8. Workflow analysis

The files expose job order, step guards and screen transitions, but not the calendar, cross-day dependencies or external waits of a deployed schedule.

The two documented chains are manual sequences ([README.md:167-183], [README.md:86-98]); the submitted chain has a source-defined queue write, not verified JES execution ([GAP-0168](gaps.csv)). The isolated chains have no documented predecessor or successor. None of these establishes a confirmed scheduled chain ([D6](dimensions.csv); GAP-0160, GAP-0161). A procedure (`PROC`) is reusable JCL; each step below is a program execution after expanding procedures and applying data definition (`DD`) overrides. **INSIDE units** uses `manual` + `script`: start with the INSIDE job, procedure and program IDs recorded in [workflows.csv](workflows.csv) (`entry`, `unit`, `invokes` and `proc_path`). Follow literal `call` edges between INSIDE units in [call-edges.csv](call-edges.csv) until no new units are found, and count each unit once. Known chain length counts job runs, including both `TRANBKP` occurrences, not distinct names. The workflow register also gives procedure step locators, input/output bindings and any successors. Step counts (including diagram step counts), gate counts and other totals drawn only from workflow rows are `manual` for all three batch kinds. All these totals are **INFERRED** from static evidence, not observed runs. Unknown cross-day order and waits are not measured zeros.

| WF | Basis | First job | Job order (repeats retained) | INSIDE units | Expanded steps | Known gates | Conditional steps | Known chain jobs | Restart sites found | Cross-day order | External waits |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| WF-001 | documented-batch | CLOSEFIL (UNIT-0033) | CLOSEFIL; ACCTFILE; CARDFILE; XREFFILE; CUSTFILE; TRANBKP; DISCGRP; TCATBALF; TRANTYPE; DUSRSECJ; POSTTRAN; INTCALC; TRANBKP; COMBTRAN; CREASTMT; TRANIDX; OPENFIL | 21 | 55 | 5 | 5 | 17 | 0 | Unknown | Unknown |
| WF-002 | documented-batch | DUSRSECJ (UNIT-0041) | DUSRSECJ; CLOSEFIL; ACCTFILE; CARDFILE; CUSTFILE; XREFFILE; TRANFILE; DISCGRP; TCATBALF; TRANCATG; TRANTYPE; OPENFIL; DEFGDGB | 13 | 49 | 0 | 0 | 13 | 0 | Unknown | Unknown |
| WF-003 | submitted-batch | TRNRPT00 (UNIT-0020) | TRNRPT00 | 4 | 3 | 0 | 0 | 1 | 0 | Unknown | Unknown |
| WF-004 | single-job | CBADMCDJ (UNIT-0032) | CBADMCDJ | 1 | 1 | 0 | 0 | 1 | 0 | Unknown | Unknown |
| WF-005 | single-job | DALYREJS (UNIT-0037) | DALYREJS | 1 | 1 | 0 | 0 | 1 | 0 | Unknown | Unknown |
| WF-006 | single-job | DEFCUST (UNIT-0038) | DEFCUST | 1 | 2 | 0 | 0 | 1 | 0 | Unknown | Unknown |
| WF-007 | single-job | PRTCATBL (UNIT-0045) | PRTCATBL | 2 | 3 | 0 | 0 | 1 | 0 | Unknown | Unknown |
| WF-008 | single-job | READACCT (UNIT-0046) | READACCT | 2 | 1 | 0 | 0 | 1 | 0 | Unknown | Unknown |
| WF-009 | single-job | READCARD (UNIT-0047) | READCARD | 2 | 1 | 0 | 0 | 1 | 0 | Unknown | Unknown |
| WF-010 | single-job | READCUST (UNIT-0048) | READCUST | 2 | 1 | 0 | 0 | 1 | 0 | Unknown | Unknown |
| WF-011 | single-job | READXREF (UNIT-0049) | READXREF | 2 | 1 | 0 | 0 | 1 | 0 | Unknown | Unknown |
| WF-012 | single-job | REPTFILE (UNIT-0050) | REPTFILE | 1 | 1 | 0 | 0 | 1 | 0 | Unknown | Unknown |
| WF-013 | single-job | TRANREPT (UNIT-0056) | TRANREPT | 3 | 3 | 0 | 0 | 1 | 0 | Unknown | Unknown |

**Step guards** ([workflows.csv](workflows.csv)): a `COND` test can bypass an execution based on earlier return codes. `IF MAXCC` in an `IDCAMS` deck and `SORT INCLUDE COND` act within an already running step, not as JCL gates [app/jcl/ACCTFILE.jcl:24-27], [app/jcl/TRANREPT.jcl:41-47]. No restart parameter or checkpoint restart site was found in the batch rows; unknown waits and day offsets stay blank in the register rather than becoming zero.

| Step locator | Job | Occurrence | Step | Gate | Bypass condition | Source key |
| --- | --- | --- | --- | --- | --- | --- |
| WF-001/26 | TRANBKP | 1 | STEP10 | COND | `(4,LT)` | [app/jcl/TRANBKP.jcl:51] |
| WF-001/44 | TRANBKP | 2 | STEP10 | COND | `(4,LT)` | [app/jcl/TRANBKP.jcl:51] |
| WF-001/49 | CREASTMT | 1 | STEP020 | COND | `(0,NE)` | [app/jcl/CREASTMT.JCL:56] |
| WF-001/50 | CREASTMT | 1 | STEP030 | COND | `(0,NE)` | [app/jcl/CREASTMT.JCL:66] |
| WF-001/51 | CREASTMT | 1 | STEP040 | COND | `(0,NE)` | [app/jcl/CREASTMT.JCL:79] |

**Five largest batch chains** ([workflows.csv](workflows.csv)), selected by expanded step count and then workflow ID, as in [report view 7](report.html#view-7). These diagrams show known within-chain order; no cross-day arrows are inferred. In the manual chains, rounded nodes mark the start of each job run; only numbered nodes count as expanded steps.

The jobs use System Display and Search Facility (`SDSF`) to send operator commands to CICS. `IEFBR14` does no processing itself; its step lets JCL allocate or delete datasets. `IEBGENER` copies sequential records.

**WF-001 — CLOSEFIL (55 expanded steps).** The manual daily chain starts at CLOSEFIL and ends at OPENFIL. The two TRANBKP runs bracket posting and interest calculation. The five `bypass test` labels correspond to the guarded steps at 26, 44 and 49–51 in the preceding table.

```mermaid
---
config:
  flowchart:
    useMaxWidth: false
---
flowchart TB
  accTitle: WF-001 daily manual chain from CLOSEFIL to OPENFIL
  accDescr: WF-001 has 17 job runs and 55 steps. TRANBKP runs before and after posting and interest calculation. Five labels identify steps with a bypass test.
  J1(["CLOSEFIL · run 1"])
  N1["1 CLCIFIL → SDSF"]
  J2(["ACCTFILE · run 1"])
  N2["2 STEP05 → IDCAMS"]
  N3["3 STEP10 → IDCAMS"]
  N4["4 STEP15 → IDCAMS"]
  J3(["CARDFILE · run 1"])
  N5["5 CLCIFIL → SDSF"]
  N6["6 STEP05 → IDCAMS"]
  N7["7 STEP10 → IDCAMS"]
  N8["8 STEP15 → IDCAMS"]
  N9["9 STEP40 → IDCAMS"]
  N10["10 STEP50 → IDCAMS"]
  N11["11 STEP60 → IDCAMS"]
  N12["12 OPCIFIL → SDSF"]
  J4(["XREFFILE · run 1"])
  N13["13 STEP05 → IDCAMS"]
  N14["14 STEP10 → IDCAMS"]
  N15["15 STEP15 → IDCAMS"]
  N16["16 STEP20 → IDCAMS"]
  N17["17 STEP25 → IDCAMS"]
  N18["18 STEP30 → IDCAMS"]
  J5(["CUSTFILE · run 1"])
  N19["19 CLCIFIL → SDSF"]
  N20["20 STEP05 → IDCAMS"]
  N21["21 STEP10 → IDCAMS"]
  N22["22 STEP15 → IDCAMS"]
  N23["23 OPCIFIL → SDSF"]
  J6(["TRANBKP · run 1"])
  N24["24 PRC001 → IDCAMS"]
  N25["25 STEP05 → IDCAMS"]
  N26["26 STEP10 → IDCAMS · bypass test"]
  J7(["DISCGRP · run 1"])
  N27["27 STEP05 → IDCAMS"]
  N28["28 STEP10 → IDCAMS"]
  N29["29 STEP15 → IDCAMS"]
  J8(["TCATBALF · run 1"])
  N30["30 STEP05 → IDCAMS"]
  N31["31 STEP10 → IDCAMS"]
  N32["32 STEP15 → IDCAMS"]
  J9(["TRANTYPE · run 1"])
  N33["33 STEP05 → IDCAMS"]
  N34["34 STEP10 → IDCAMS"]
  N35["35 STEP15 → IDCAMS"]
  J10(["DUSRSECJ · run 1"])
  N36["36 PREDEL → IEFBR14"]
  N37["37 STEP01 → IEBGENER"]
  N38["38 STEP02 → IDCAMS"]
  N39["39 STEP03 → IDCAMS"]
  J11(["POSTTRAN · run 1"])
  N40["40 STEP15 → CBTRN02C"]
  J12(["INTCALC · run 1"])
  N41["41 STEP15 → CBACT04C"]
  J13(["TRANBKP · run 2"])
  N42["42 PRC001 → IDCAMS"]
  N43["43 STEP05 → IDCAMS"]
  N44["44 STEP10 → IDCAMS · bypass test"]
  J14(["COMBTRAN · run 1"])
  N45["45 STEP05R → SORT"]
  N46["46 STEP10 → IDCAMS"]
  J15(["CREASTMT · run 1"])
  N47["47 DELDEF01 → IDCAMS"]
  N48["48 STEP010 → SORT"]
  N49["49 STEP020 → IDCAMS · bypass test"]
  N50["50 STEP030 → IEFBR14 · bypass test"]
  N51["51 STEP040 → CBSTM03A · bypass test"]
  J16(["TRANIDX · run 1"])
  N52["52 STEP20 → IDCAMS"]
  N53["53 STEP25 → IDCAMS"]
  N54["54 STEP30 → IDCAMS"]
  J17(["OPENFIL · run 1"])
  N55["55 OPCIFIL → SDSF"]

  J1 --> N1 --> J2
  J2 --> N2 --> N3 --> N4 --> J3
  J3 --> N5 --> N6 --> N7 --> N8 --> N9 --> N10 --> N11 --> N12 --> J4
  J4 --> N13 --> N14 --> N15 --> N16 --> N17 --> N18 --> J5
  J5 --> N19 --> N20 --> N21 --> N22 --> N23 --> J6
  J6 --> N24 --> N25 --> N26 --> J7
  J7 --> N27 --> N28 --> N29 --> J8
  J8 --> N30 --> N31 --> N32 --> J9
  J9 --> N33 --> N34 --> N35 --> J10
  J10 --> N36 --> N37 --> N38 --> N39 --> J11
  J11 --> N40 --> J12
  J12 --> N41 --> J13
  J13 --> N42 --> N43 --> N44 --> J14
  J14 --> N45 --> N46 --> J15
  J15 --> N47 --> N48 --> N49 --> N50 --> N51 --> J16
  J16 --> N52 --> N53 --> N54 --> J17
  J17 --> N55
```

**WF-002 — DUSRSECJ (49 expanded steps).** The manual setup chain starts with DUSRSECJ and CLOSEFIL; OPENFIL precedes the final DEFGDGB run. No JCL step guards were found in this chain.

```mermaid
---
config:
  flowchart:
    useMaxWidth: false
---
flowchart TB
  accTitle: WF-002 manual setup chain from DUSRSECJ to DEFGDGB
  accDescr: WF-002 has 13 job runs and 49 steps. DUSRSECJ precedes CLOSEFIL, and OPENFIL precedes DEFGDGB. No step guards were found.
  J1(["DUSRSECJ · run 1"])
  N1["1 PREDEL → IEFBR14"]
  N2["2 STEP01 → IEBGENER"]
  N3["3 STEP02 → IDCAMS"]
  N4["4 STEP03 → IDCAMS"]
  J2(["CLOSEFIL · run 1"])
  N5["5 CLCIFIL → SDSF"]
  J3(["ACCTFILE · run 1"])
  N6["6 STEP05 → IDCAMS"]
  N7["7 STEP10 → IDCAMS"]
  N8["8 STEP15 → IDCAMS"]
  J4(["CARDFILE · run 1"])
  N9["9 CLCIFIL → SDSF"]
  N10["10 STEP05 → IDCAMS"]
  N11["11 STEP10 → IDCAMS"]
  N12["12 STEP15 → IDCAMS"]
  N13["13 STEP40 → IDCAMS"]
  N14["14 STEP50 → IDCAMS"]
  N15["15 STEP60 → IDCAMS"]
  N16["16 OPCIFIL → SDSF"]
  J5(["CUSTFILE · run 1"])
  N17["17 CLCIFIL → SDSF"]
  N18["18 STEP05 → IDCAMS"]
  N19["19 STEP10 → IDCAMS"]
  N20["20 STEP15 → IDCAMS"]
  N21["21 OPCIFIL → SDSF"]
  J6(["XREFFILE · run 1"])
  N22["22 STEP05 → IDCAMS"]
  N23["23 STEP10 → IDCAMS"]
  N24["24 STEP15 → IDCAMS"]
  N25["25 STEP20 → IDCAMS"]
  N26["26 STEP25 → IDCAMS"]
  N27["27 STEP30 → IDCAMS"]
  J7(["TRANFILE · run 1"])
  N28["28 CLCIFIL → SDSF"]
  N29["29 STEP05 → IDCAMS"]
  N30["30 STEP10 → IDCAMS"]
  N31["31 STEP15 → IDCAMS"]
  N32["32 STEP20 → IDCAMS"]
  N33["33 STEP25 → IDCAMS"]
  N34["34 STEP30 → IDCAMS"]
  N35["35 OPCIFIL → SDSF"]
  J8(["DISCGRP · run 1"])
  N36["36 STEP05 → IDCAMS"]
  N37["37 STEP10 → IDCAMS"]
  N38["38 STEP15 → IDCAMS"]
  J9(["TCATBALF · run 1"])
  N39["39 STEP05 → IDCAMS"]
  N40["40 STEP10 → IDCAMS"]
  N41["41 STEP15 → IDCAMS"]
  J10(["TRANCATG · run 1"])
  N42["42 STEP05 → IDCAMS"]
  N43["43 STEP10 → IDCAMS"]
  N44["44 STEP15 → IDCAMS"]
  J11(["TRANTYPE · run 1"])
  N45["45 STEP05 → IDCAMS"]
  N46["46 STEP10 → IDCAMS"]
  N47["47 STEP15 → IDCAMS"]
  J12(["OPENFIL · run 1"])
  N48["48 OPCIFIL → SDSF"]
  J13(["DEFGDGB · run 1"])
  N49["49 STEP05 → IDCAMS"]

  J1 --> N1 --> N2 --> N3 --> N4 --> J2
  J2 --> N5 --> J3
  J3 --> N6 --> N7 --> N8 --> J4
  J4 --> N9 --> N10 --> N11 --> N12 --> N13 --> N14 --> N15 --> N16 --> J5
  J5 --> N17 --> N18 --> N19 --> N20 --> N21 --> J6
  J6 --> N22 --> N23 --> N24 --> N25 --> N26 --> N27 --> J7
  J7 --> N28 --> N29 --> N30 --> N31 --> N32 --> N33 --> N34 --> N35 --> J8
  J8 --> N36 --> N37 --> N38 --> J9
  J9 --> N39 --> N40 --> N41 --> J10
  J10 --> N42 --> N43 --> N44 --> J11
  J11 --> N45 --> N46 --> N47 --> J12
  J12 --> N48 --> J13
  J13 --> N49
```

**WF-003 — TRNRPT00 (3 expanded steps).** In the generated job, the nested `REPROC` unload precedes `SORT`, then the report program `CBTRN03C`. The job passes the date input inline, unlike the member job and proc defaults (GAP-0175) [app/cbl/CORPT00C.cbl:94-124], [app/proc/TRANREPT.prc:21-78].

```mermaid
flowchart TB
  accTitle: WF-003 generated TRNRPT00 job
  accDescr: WF-003 unloads data through IDCAMS in REPROC, sorts it, and runs CBTRN03C with an inline date input.
  subgraph J1["TRNRPT00 · run 1"]
    N1["1 PRC001 → IDCAMS"]
    N2["2 STEP05R → SORT"]
    N3["3 STEP10R → CBTRN03C"]
  end
  N1 --> N2
  N2 --> N3
```

**WF-007 — PRTCATBL (3 expanded steps).** This standalone job runs IEFBR14, then IDCAMS, then SORT.

```mermaid
flowchart TB
  accTitle: WF-007 standalone PRTCATBL job
  accDescr: In WF-007, DELDEF runs IEFBR14 before PRC001 runs IDCAMS. STEP10R then runs SORT.
  subgraph J1["PRTCATBL · run 1"]
    N1["1 DELDEF → IEFBR14"]
    N2["2 PRC001 → IDCAMS"]
    N3["3 STEP10R → SORT"]
  end
  N1 --> N2
  N2 --> N3
```

**WF-013 — TRANREPT (3 expanded steps).** The standalone member job runs IDCAMS, then SORT, then CBTRN03C. Its date input is not supplied inline as in WF-003 (GAP-0175).

```mermaid
flowchart TB
  accTitle: WF-013 standalone TRANREPT member job
  accDescr: In WF-013, IDCAMS unloads the data, SORT orders it, and CBTRN03C produces the report. Unlike the generated job, this member does not pass the date input inline.
  subgraph J1["TRANREPT · run 1"]
    N1["1 PRC001 → IDCAMS"]
    N2["2 STEP05R → SORT"]
    N3["3 STEP10R → CBTRN03C"]
  end
  N1 --> N2
  N2 --> N3
```

**Online chains** ([workflows.csv](workflows.csv)) are separate. The summary uses `manual` rows: the weakest label is **REQUIRES-SME** across all online chains and for each chain except WF-018, whose rows are all **INFERRED**. Shortest depth starts at sign-on `CC00` at 0. A screen re-entry is a distinct transition even if it returns to the same state; it does not increase shortest depth. `XCTL` hands off to another program; a CICS `RETURN TRANSID` can pass state for the next interaction. State usually includes the shared communication area (`COMMAREA`), sometimes extended with program-specific fields; for instance, account update returns 2,000 bytes [app/cbl/COACTUPC.cbl:850], [app/cbl/COACTUPC.cbl:1010-1018]. `END` ends interaction; GAP IDs indicate unresolved successors. The missing `CDV1` handler has no established depth (GAP-0115).

| WF | Component | Transactions | States | Transitions | Maximum known depth | Rows of unknown depth |
| --- | --- | --- | --- | --- | --- | --- |
| WF-014 | ONLINE-NAV | CA00, CC00, CM00 | 3 | 24 | 1 | 0 |
| WF-015 | ONLINE-ACCOUNT | CAUP, CAVW | 2 | 9 | 2 | 0 |
| WF-016 | ONLINE-CARD | CCDL, CCLI, CCUP, CDV1 | 4 | 16 | 2 | 1 |
| WF-017 | ONLINE-TRANSACTION | CB00, CT00, CT01, CT02 | 4 | 17 | 2 | 0 |
| WF-018 | ONLINE-REPORT | CR00 | 1 | 4 | 2 | 0 |
| WF-019 | ONLINE-USER | CU00, CU01, CU02, CU03 | 4 | 18 | 2 | 0 |

**Transition map by state** ([workflows.csv](workflows.csv)). Each row is one transition, keyed within its workflow. The register retains source sites and exact binding evidence.

| State | Transaction | Handler | Screen | Depth | Transition key | Successor | Passed state |
| --- | --- | --- | --- | --- | --- | --- | --- |
| WF-014/S-01 | CC00 | COSGN00C | COSGN00/COSGN0A | 0 | 1 | WF-014/S-03 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-01 | CC00 | COSGN00C | COSGN00/COSGN0A | 0 | 2 | WF-014/S-02 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-01 | CC00 | COSGN00C | COSGN00/COSGN0A | 0 | 3 | WF-014/S-01 | RETURN: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-01 | CC00 | COSGN00C | COSGN00/COSGN0A | 0 | 4 | END | No next transaction or communication area specified |
| WF-014/S-02 | CM00 | COMEN01C | COMEN01/COMEN1A | 1 | 5 | WF-014/S-01 | XCTL: no communication area passed |
| WF-014/S-02 | CM00 | COMEN01C | COMEN01/COMEN1A | 1 | 6 | WF-015/S-01 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-02 | CM00 | COMEN01C | COMEN01/COMEN1A | 1 | 7 | WF-015/S-02 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-02 | CM00 | COMEN01C | COMEN01/COMEN1A | 1 | 8 | WF-016/S-01 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-02 | CM00 | COMEN01C | COMEN01/COMEN1A | 1 | 9 | WF-016/S-02 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-02 | CM00 | COMEN01C | COMEN01/COMEN1A | 1 | 10 | WF-016/S-03 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-02 | CM00 | COMEN01C | COMEN01/COMEN1A | 1 | 11 | WF-017/S-01 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-02 | CM00 | COMEN01C | COMEN01/COMEN1A | 1 | 12 | WF-017/S-02 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-02 | CM00 | COMEN01C | COMEN01/COMEN1A | 1 | 13 | WF-017/S-03 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-02 | CM00 | COMEN01C | COMEN01/COMEN1A | 1 | 14 | WF-018/S-01 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-02 | CM00 | COMEN01C | COMEN01/COMEN1A | 1 | 15 | WF-017/S-04 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-02 | CM00 | COMEN01C | COMEN01/COMEN1A | 1 | 16 | WF-014/S-02 | RETURN: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-02 | CM00 | COMEN01C | COMEN01/COMEN1A | 1 | 23 | GAP-0423 | XCTL: no communication area passed |
| WF-014/S-03 | CA00 | COADM01C | COADM01/COADM1A | 1 | 17 | WF-014/S-01 | XCTL: no communication area passed |
| WF-014/S-03 | CA00 | COADM01C | COADM01/COADM1A | 1 | 18 | WF-019/S-01 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-03 | CA00 | COADM01C | COADM01/COADM1A | 1 | 19 | WF-019/S-02 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-03 | CA00 | COADM01C | COADM01/COADM1A | 1 | 20 | WF-019/S-03 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-03 | CA00 | COADM01C | COADM01/COADM1A | 1 | 21 | WF-019/S-04 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-03 | CA00 | COADM01C | COADM01/COADM1A | 1 | 22 | WF-014/S-03 | RETURN: CARDDEMO-COMMAREA (160 bytes) |
| WF-014/S-03 | CA00 | COADM01C | COADM01/COADM1A | 1 | 24 | GAP-0422 | XCTL: no communication area passed |
| WF-015/S-01 | CAVW | COACTVWC | COACTVW/CACTVWA | 2 | 1 | WF-014/S-02 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-015/S-01 | CAVW | COACTVWC | COACTVW/CACTVWA | 2 | 2 | GAP-0152 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-015/S-01 | CAVW | COACTVWC | COACTVW/CACTVWA | 2 | 3 | WF-015/S-01 | RETURN: WS-COMMAREA (2000 bytes) |
| WF-015/S-01 | CAVW | COACTVWC | COACTVW/CACTVWA | 2 | 4 | END | No next transaction or communication area specified |
| WF-015/S-01 | CAVW | COACTVWC | COACTVW/CACTVWA | 2 | 6 | END | No next transaction or communication area specified |
| WF-015/S-02 | CAUP | COACTUPC | COACTUP/CACTUPA | 2 | 7 | WF-014/S-02 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-015/S-02 | CAUP | COACTUPC | COACTUP/CACTUPA | 2 | 8 | GAP-0151 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-015/S-02 | CAUP | COACTUPC | COACTUP/CACTUPA | 2 | 9 | WF-015/S-02 | RETURN: WS-COMMAREA (2000 bytes) |
| WF-015/S-02 | CAUP | COACTUPC | COACTUP/CACTUPA | 2 | 10 | END | No next transaction or communication area specified |
| WF-016/S-01 | CCLI | COCRDLIC | COCRDLI/CCRDLIA | 2 | 1 | WF-014/S-02 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-016/S-01 | CCLI | COCRDLIC | COCRDLI/CCRDLIA | 2 | 2 | WF-016/S-02 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-016/S-01 | CCLI | COCRDLIC | COCRDLI/CCRDLIA | 2 | 3 | WF-016/S-03 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-016/S-01 | CCLI | COCRDLIC | COCRDLI/CCRDLIA | 2 | 4 | WF-016/S-01 | RETURN: WS-COMMAREA (2000 bytes) |
| WF-016/S-02 | CCDL | COCRDSLC | COCRDSL/CCRDSLA | 2 | 7 | WF-014/S-02 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-016/S-02 | CCDL | COCRDSLC | COCRDSL/CCRDSLA | 2 | 8 | WF-016/S-01 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-016/S-02 | CCDL | COCRDSLC | COCRDSL/CCRDSLA | 2 | 9 | GAP-0154 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-016/S-02 | CCDL | COCRDSLC | COCRDSL/CCRDSLA | 2 | 10 | WF-016/S-02 | RETURN: WS-COMMAREA (2000 bytes) |
| WF-016/S-02 | CCDL | COCRDSLC | COCRDSL/CCRDSLA | 2 | 12 | END | No next transaction or communication area specified |
| WF-016/S-02 | CCDL | COCRDSLC | COCRDSL/CCRDSLA | 2 | 13 | END | No next transaction or communication area specified |
| WF-016/S-03 | CCUP | COCRDUPC | COCRDUP/CCRDUPA | 2 | 14 | WF-014/S-02 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-016/S-03 | CCUP | COCRDUPC | COCRDUP/CCRDUPA | 2 | 15 | WF-016/S-01 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-016/S-03 | CCUP | COCRDUPC | COCRDUP/CCRDUPA | 2 | 16 | GAP-0155 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-016/S-03 | CCUP | COCRDUPC | COCRDUP/CCRDUPA | 2 | 17 | WF-016/S-03 | RETURN: WS-COMMAREA (2000 bytes) |
| WF-016/S-03 | CCUP | COCRDUPC | COCRDUP/CCRDUPA | 2 | 18 | END | No next transaction or communication area specified |
| WF-016/S-04 | CDV1 | GAP-0115 | Unknown | Unknown | 19 | GAP-0115 | Unknown |
| WF-017/S-01 | CT00 | COTRN00C | COTRN00/COTRN0A | 2 | 1 | WF-017/S-02 | XCTL: CARDDEMO-COMMAREA (218 bytes) |
| WF-017/S-01 | CT00 | COTRN00C | COTRN00/COTRN0A | 2 | 2 | WF-014/S-02 | XCTL: CARDDEMO-COMMAREA (218 bytes) |
| WF-017/S-01 | CT00 | COTRN00C | COTRN00/COTRN0A | 2 | 3 | WF-014/S-01 | XCTL: CARDDEMO-COMMAREA (218 bytes) |
| WF-017/S-01 | CT00 | COTRN00C | COTRN00/COTRN0A | 2 | 4 | WF-017/S-01 | RETURN: CARDDEMO-COMMAREA (218 bytes) |
| WF-017/S-02 | CT01 | COTRN01C | COTRN01/COTRN1A | 2 | 5 | WF-014/S-02 | XCTL: CARDDEMO-COMMAREA (218 bytes) |
| WF-017/S-02 | CT01 | COTRN01C | COTRN01/COTRN1A | 2 | 6 | WF-017/S-01 | XCTL: CARDDEMO-COMMAREA (218 bytes) |
| WF-017/S-02 | CT01 | COTRN01C | COTRN01/COTRN1A | 2 | 7 | WF-014/S-01 | XCTL: CARDDEMO-COMMAREA (218 bytes) |
| WF-017/S-02 | CT01 | COTRN01C | COTRN01/COTRN1A | 2 | 8 | GAP-0156 | XCTL: CARDDEMO-COMMAREA (218 bytes) |
| WF-017/S-02 | CT01 | COTRN01C | COTRN01/COTRN1A | 2 | 9 | WF-017/S-02 | RETURN: CARDDEMO-COMMAREA (218 bytes) |
| WF-017/S-03 | CT02 | COTRN02C | COTRN02/COTRN2A | 2 | 10 | WF-014/S-02 | XCTL: CARDDEMO-COMMAREA (218 bytes) |
| WF-017/S-03 | CT02 | COTRN02C | COTRN02/COTRN2A | 2 | 11 | WF-014/S-01 | XCTL: CARDDEMO-COMMAREA (218 bytes) |
| WF-017/S-03 | CT02 | COTRN02C | COTRN02/COTRN2A | 2 | 12 | GAP-0157 | XCTL: CARDDEMO-COMMAREA (218 bytes) |
| WF-017/S-03 | CT02 | COTRN02C | COTRN02/COTRN2A | 2 | 13 | WF-017/S-03 | RETURN: CARDDEMO-COMMAREA (218 bytes) |
| WF-017/S-04 | CB00 | COBIL00C | COBIL00/COBIL0A | 2 | 14 | WF-014/S-02 | XCTL: CARDDEMO-COMMAREA (218 bytes) |
| WF-017/S-04 | CB00 | COBIL00C | COBIL00/COBIL0A | 2 | 15 | WF-014/S-01 | XCTL: CARDDEMO-COMMAREA (218 bytes) |
| WF-017/S-04 | CB00 | COBIL00C | COBIL00/COBIL0A | 2 | 16 | GAP-0153 | XCTL: CARDDEMO-COMMAREA (218 bytes) |
| WF-017/S-04 | CB00 | COBIL00C | COBIL00/COBIL0A | 2 | 17 | WF-017/S-04 | RETURN: CARDDEMO-COMMAREA (218 bytes) |
| WF-018/S-01 | CR00 | CORPT00C | CORPT00/CORPT0A | 2 | 1 | WF-014/S-02 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-018/S-01 | CR00 | CORPT00C | CORPT00/CORPT0A | 2 | 2 | WF-014/S-01 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-018/S-01 | CR00 | CORPT00C | CORPT00/CORPT0A | 2 | 3 | WF-018/S-01 | RETURN: CARDDEMO-COMMAREA (160 bytes) |
| WF-018/S-01 | CR00 | CORPT00C | CORPT00/CORPT0A | 2 | 4 | WF-018/S-01 | RETURN: CARDDEMO-COMMAREA (160 bytes) |
| WF-019/S-01 | CU00 | COUSR00C | COUSR00/COUSR0A | 2 | 1 | WF-019/S-03 | XCTL: CARDDEMO-COMMAREA (194 bytes) |
| WF-019/S-01 | CU00 | COUSR00C | COUSR00/COUSR0A | 2 | 2 | WF-019/S-04 | XCTL: CARDDEMO-COMMAREA (194 bytes) |
| WF-019/S-01 | CU00 | COUSR00C | COUSR00/COUSR0A | 2 | 3 | WF-014/S-03 | XCTL: CARDDEMO-COMMAREA (194 bytes) |
| WF-019/S-01 | CU00 | COUSR00C | COUSR00/COUSR0A | 2 | 4 | WF-014/S-01 | XCTL: CARDDEMO-COMMAREA (194 bytes) |
| WF-019/S-01 | CU00 | COUSR00C | COUSR00/COUSR0A | 2 | 5 | WF-019/S-01 | RETURN: CARDDEMO-COMMAREA (194 bytes) |
| WF-019/S-02 | CU01 | COUSR01C | COUSR01/COUSR1A | 2 | 6 | WF-014/S-03 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-019/S-02 | CU01 | COUSR01C | COUSR01/COUSR1A | 2 | 7 | WF-014/S-01 | XCTL: CARDDEMO-COMMAREA (160 bytes) |
| WF-019/S-02 | CU01 | COUSR01C | COUSR01/COUSR1A | 2 | 8 | WF-019/S-02 | RETURN: CARDDEMO-COMMAREA (160 bytes) |
| WF-019/S-03 | CU02 | COUSR02C | COUSR02/COUSR2A | 2 | 9 | WF-014/S-03 | XCTL: CARDDEMO-COMMAREA (194 bytes) |
| WF-019/S-03 | CU02 | COUSR02C | COUSR02/COUSR2A | 2 | 10 | WF-019/S-01 | XCTL: CARDDEMO-COMMAREA (194 bytes) |
| WF-019/S-03 | CU02 | COUSR02C | COUSR02/COUSR2A | 2 | 11 | WF-014/S-01 | XCTL: CARDDEMO-COMMAREA (194 bytes) |
| WF-019/S-03 | CU02 | COUSR02C | COUSR02/COUSR2A | 2 | 12 | GAP-0158 | XCTL: CARDDEMO-COMMAREA (194 bytes) |
| WF-019/S-03 | CU02 | COUSR02C | COUSR02/COUSR2A | 2 | 13 | WF-019/S-03 | RETURN: CARDDEMO-COMMAREA (194 bytes) |
| WF-019/S-04 | CU03 | COUSR03C | COUSR03/COUSR3A | 2 | 14 | WF-014/S-03 | XCTL: CARDDEMO-COMMAREA (194 bytes) |
| WF-019/S-04 | CU03 | COUSR03C | COUSR03/COUSR3A | 2 | 15 | WF-019/S-01 | XCTL: CARDDEMO-COMMAREA (194 bytes) |
| WF-019/S-04 | CU03 | COUSR03C | COUSR03/COUSR3A | 2 | 16 | WF-014/S-01 | XCTL: CARDDEMO-COMMAREA (194 bytes) |
| WF-019/S-04 | CU03 | COUSR03C | COUSR03/COUSR3A | 2 | 17 | GAP-0159 | XCTL: CARDDEMO-COMMAREA (194 bytes) |
| WF-019/S-04 | CU03 | COUSR03C | COUSR03/COUSR3A | 2 | 18 | WF-019/S-04 | RETURN: CARDDEMO-COMMAREA (194 bytes) |

## 9. Integrations

The source confirms one queue for report jobs and shows that batch jobs address operator commands to a named instance of the CICS runtime, but it does not establish whether that instance is deployed or who owns it.

[Integrations](integrations.csv) separates endpoints (queue, system, transfer, application programming interface, messaging manager or partner) from shared datasets and database objects. `CORPT00C` writes one JCL record at a time to the confirmed `JOBS` queue and checks each response, handling write errors; the receiving owner, deployed JES binding and actual execution are not shown ([GAP-0168](gaps.csv)). `CICSAWSA` is an operator command destination through System Display and Search Facility (SDSF); source does not show a checked reply. Those are the 1 confirmed endpoint and the candidate used by D7, respectively—not file allocations counted as systems.

| Integration | Endpoint | Scope | Direction / mechanism | Handling | Schedule evidence | Source / gap |
| --- | --- | --- | --- | --- | --- | --- |
| INT-0001 | JOBS (queue) | confirmed | outbound / CICS transient-data `WRITEQ` (writes a record to a queue) | wired | on report request | [app/cbl/CORPT00C.cbl:462-535], [app/csd/CARDDEMO.CSD:499-503]; [GAP-0168](gaps.csv) |
| INT-0075 | CICSAWSA (system) | candidate | outbound / SDSF operator command | unknown | unknown | [app/jcl/CARDFILE.jcl:22], [app/jcl/CARDFILE.jcl:26-27]; GAP-0160, GAP-0167 |

**Mechanism and direction** (aligned per-use fields in [integrations.csv](integrations.csv), including dataset uses). The endpoint and use counts are `script` / **CONFIRMED** for the `JOBS` queue and its transient-data write, and `script` / **INFERRED** for the candidate endpoint and all other mechanisms. For each object, a use is counted once per owning unit, mechanism and OUTSIDE peer. A slash joins directions recorded for the same use. Static bindings are resolved from proc expansion, symbol/default substitution and DD overrides, then tied to utility operands, COBOL input/output operations (including called programs) or CICS file resources. `DISP=SHR` shows shared allocation, not a read. An unknown direction is not proof against a reader or writer. Failure handling is `wired` only if the code checks and takes a defined path, `fail-closed` if it terminates, and otherwise `unknown`. Source evidence does not give a deployed schedule for shared uses.

| Mechanism | Recorded use directions |
| --- | --- |
| CICS file command | read: 14; read/delete: 1; read/update: 5; read/write: 2; write: 1 |
| CICS transient-data WRITEQ | outbound: 1 |
| COBOL DD binding | read: 37; read/update: 2; read/write/update: 1; write: 1; write/create: 9 |
| DFHCSDUP definition update | update: 2 |
| `IDCAMS BLDINDEX` (builds an alternate index from existing file records) | read: 8; write: 8 |
| `IDCAMS REPRO` (copies records between files) | read: 55; write: 24; write/create: 13 |
| IDCAMS definition | create: 172 |
| IDCAMS definition relation | not a record operation: 16 |
| IDCAMS delete | delete: 36 |
| JCL IEBGENER | write/create: 2 |
| JCL SORT | read: 17; write/create: 15 |
| JCL allocation | unknown: 47 |
| JCL disposition | create: 6; delete: 6; delete/create: 2 |
| SDSF operator command | outbound: 5 |
| UniKix deployment copy | write: 10 |

## 10. Dead code

Static searches distinguish known unreachable material from items that may still be used by a missing program, scheduler or dataset participant.

[Dead-code register](dead-code.csv): **60 finding rows**, **122 items**, **1,569 net lines**, and **4 live-set passes** (new active units: **37/7/1/0**, including the final no-add pass). These totals and all class/classification subtotals use `script` / **INFERRED** finding or run rows; `DEAD-CONFIRMED` is a classification, not the evidence label. The `run` row gives the replay: start from documented roots, then advance one breadth pass at a time using only the preceding pass's newly marked units. A proc step with explicit `none` has no base invocation root; missing or malformed invocation context is recorded in [gaps.csv](gaps.csv) and leaves the replay incomplete. Each finding records its query, exact result, contrary reference when present and uncertainty. Micro Focus job and procedure definitions show dataset allocations, but the available evidence does not establish whether the compiled programs read or write those datasets. These unresolved record operations are gaps, not dead-code findings (GAP-0007, GAP-0008, GAP-0175, GAP-0187, GAP-0189). No conclusion about runtime execution follows from a negative search.

| Class | Classification | Finding rows | Items | Net lines |
| --- | --- | --- | --- | --- |
| dataset written and never read | DEAD-LIKELY | 2 | 2 | 0 |
| unit reachable only from dead units | DEAD-LIKELY | 4 | 4 | 533 |
| unreachable paragraph or section | DEAD-LIKELY | 24 | 24 | 199 |
| unreferenced copybook | DEAD-LIKELY | 1 | 1 | 7 |
| unreferenced data item | DEAD-CONFIRMED | 13 | 75 | 129 |
| unreferenced data item | DEAD-LIKELY | 5 | 5 | 8 |
| unreferenced job | DEAD-LIKELY | 10 | 10 | 278 |
| unreferenced program | DEAD-LIKELY | 1 | 1 | 415 |

The 7 basis rows in [dead-code.csv](dead-code.csv) count physical INSIDE source before copy expansion. Net counts remove overlaps with prior findings and exclude comments, blank lines and dataset-only findings. The same basis gives language totals and unit-class shares. Basis lines alone are `script` / **CONFIRMED**. Net lines and shares are `script` / **INFERRED** for COBOL, JCL, copybooks, programs and jobs because they include finding rows. BMS, CICS definitions, control statements and their corresponding classes, plus procs, are `script` / **CONFIRMED** because they have a basis but no findings in those groups.

| Language | Basis lines | Dead net lines | Share |
| --- | --- | --- | --- |
| BMS | 4113 | 0 | 0.0% |
| CICS definitions | 505 | 0 | 0.0% |
| COBOL | 22332 | 1291 | 5.8% |
| Control statements | 1 | 0 | 0.0% |
| JCL | 1120 | 278 | 24.8% |

| Language | Unit class | Basis lines | Dead net lines | Share |
| --- | --- | --- | --- | --- |
| BMS | map | 4113 | 0 | 0.0% |
| CICS definitions | CICS definition | 505 | 0 | 0.0% |
| COBOL | copybook | 7499 | 9 | 0.1% |
| COBOL | program | 14833 | 1282 | 8.6% |
| Control statements | control member | 1 | 0 | 0.0% |
| JCL | job | 1060 | 278 | 26.2% |
| JCL | proc | 60 | 0 | 0.0% |

A unit named only by dead code is DEAD-LIKELY, not DEAD-CONFIRMED; `READACCT` names `CBACT01C` [app/jcl/READACCT.jcl:22]. A missing scheduler limits job findings (GAP-0160), and the missing `COCRDSEC` source limits findings about programs, procedures, control members and copybooks (GAP-0115). For one-direction datasets, neither a technical allocation nor creating an index component proves a record write. A still-unbound direction belongs in [gaps.csv](gaps.csv), not in a dead finding.

## 11. Coupling to OUTSIDE

Most established cross-boundary coupling in the evidence comes from reused dataset names, not from direct calls to another application.

The supplied **standalone** estate assumption is that no other application exists beyond this checkout. Everything in the checkout outside the base build is classified OUTSIDE, except the assessment outputs, which are not evidence. Missing source or ambiguous deployment within the checkout leaves individual references unresolved; it does not make estate coverage partial. [D8](dimensions.csv) and [call-edges.csv](call-edges.csv) show **1 established directed crossing** to **1 neighbour** (`CDV1` → GAP-0115), and **56 possible-only directed crossings** across **42 distinct possible peer endpoints**. Repeated kinds or sites on one ordered pair count once. There are 0 established and 0 additional possible cross-boundary cycles. The measured crossing, cycle and compiled-target counts use `script` / **INFERRED** edge rows; the D8 rating retains the broader coverage limit (**REQUIRES-SME**). A `TRAN:` identity includes its defining member, and an OUTSIDE module includes the archive path where applicable. A local library proven by variant configuration does not cross; ambiguous same-named definitions remain candidate edges toward their respective builds. Opaque compiled modules still limit D8 (for example, GAP-0035–GAP-0042). The 36 call-edge rows that target one of 27 compiled Micro Focus programs give the target state as `missing`, because the name is known but the program has no readable source; none of these rows is a crossing.

**Shared datasets** ([integrations.csv](integrations.csv), D10): 73 distinct literal names (`script` / **INFERRED**). The table uses archive prefixes **MF** and **UK** defined below; every name has at least one readable OUTSIDE peer, and every aligned use is retained in the register. A cluster, an alternate index, the access path to that index, and physical components remain distinct names. Relative generations such as `(+1)` do not create separate shared names. GAP-0191 and GAP-0192 flag unproved hand-offs: evidence does not establish append, ordered read/reset and schedule-only protection across builds together. The positive dataset-name count already reaches band 4. The base job and proc read the catalogued `DATEPARM`, and no readable source in the base or either archive writes it. Micro Focus members allocate it to a compiled program whose operation is unknown, so it is a gap and not a dead-dataset finding. The generated job overrides that input inline (INT-0033, GAP-0175). The UniKix member job comments out the same dataset reference and uses inline data instead, so that comment is not an operation or a live whole-name hit [samples/m2/unikix/UniKix_CardDemo_runtime_v1.zip!migrated_app/jcl/TRANREPT:79-81].

| ID | Literal dataset | Type | OUTSIDE peers | Other side missing | Fragile hand-off | Example evidence |
| --- | --- | --- | --- | --- | --- | --- |
| INT-0002 | `AWS.CCDA.CUSTDATA.CLUSTER` | VSAM cluster | MF!catalog/jcl/DEFCUST.jcl, UK!migrated_app/jcl/DEFCUST | no | Not established as a hand-off | [app/jcl/DEFCUST.jcl:22], [app/jcl/DEFCUST.jcl:25-26] |
| INT-0003 | `AWS.CUSTDATA.CLUSTER` | VSAM cluster | MF!catalog/jcl/DEFCUST.jcl, UK!migrated_app/jcl/DEFCUST | no | Not established as a hand-off | [app/jcl/DEFCUST.jcl:32], [app/jcl/DEFCUST.jcl:35-46] |
| INT-0004 | `AWS.CUSTDATA.CLUSTER.DATA` | VSAM data component | MF!catalog/jcl/DEFCUST.jcl, UK!migrated_app/jcl/DEFCUST | no | Not established as a hand-off | [app/jcl/DEFCUST.jcl:32], [app/jcl/DEFCUST.jcl:35-46] |
| INT-0005 | `AWS.CUSTDATA.CLUSTER.INDEX` | VSAM index component | MF!catalog/jcl/DEFCUST.jcl, UK!migrated_app/jcl/DEFCUST | no | Not established as a hand-off | [app/jcl/DEFCUST.jcl:32], [app/jcl/DEFCUST.jcl:35-46] |
| INT-0006 | `AWS.M2.CARDDEMO.ACCTDATA.PS` | sequential dataset | MF!catalog/jcl/ACCTFILE.jcl, MF!catalog/jcl/MFCATLG1.JCL, UK!bin/deploy_app, UK!migrated_app/jcl/ACCTFILE, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/ACCTFILE.jcl:54], [app/jcl/ACCTFILE.jcl:56-57] |
| INT-0007 | `AWS.M2.CARDDEMO.ACCTDATA.VSAM.KSDS` | VSAM cluster | MF!catalog/jcl/ACCTFILE.jcl, MF!catalog/jcl/CREASTMT.JCL, MF!catalog/jcl/INTCALC.jcl, MF!catalog/jcl/POSTTRAN.jcl, MF!catalog/jcl/READACCT.jcl, UK!migrated_app/cbl/COACTUPC.cl2, UK!migrated_app/cbl/COACTVWC.cl2, UK!migrated_app/cbl/COBIL00C.cl2, UK!migrated_app/jcl/ACCTFILE, UK!migrated_app/jcl/CREASTMT, UK!migrated_app/jcl/INTCALC, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/POSTTRAN, UK!migrated_app/jcl/READACCT | no | Not established as a hand-off | [app/cbl/COACTUPC.cbl:3703-3727], [app/cbl/COACTUPC.cbl:3894-3919] |
| INT-0008 | `AWS.M2.CARDDEMO.ACCTDATA.VSAM.KSDS.DATA` | VSAM data component | MF!catalog/jcl/ACCTFILE.jcl, UK!migrated_app/jcl/ACCTFILE, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/ACCTFILE.jcl:33], [app/jcl/ACCTFILE.jcl:36-49] |
| INT-0009 | `AWS.M2.CARDDEMO.ACCTDATA.VSAM.KSDS.INDEX` | VSAM index component | MF!catalog/jcl/ACCTFILE.jcl, UK!migrated_app/jcl/ACCTFILE, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/ACCTFILE.jcl:33], [app/jcl/ACCTFILE.jcl:36-49] |
| INT-0010 | `AWS.M2.CARDDEMO.CARDDATA.PS` | sequential dataset | MF!catalog/jcl/CARDFILE.jcl, MF!catalog/jcl/MFCATLG1.JCL, UK!bin/deploy_app, UK!migrated_app/jcl/CARDFILE, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/CARDFILE.jcl:68], [app/jcl/CARDFILE.jcl:70-71] |
| INT-0011 | `AWS.M2.CARDDEMO.CARDDATA.VSAM.AIX` | VSAM alternate index | MF!catalog/jcl/CARDFILE.jcl, UK!migrated_app/jcl/CARDFILE, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/CARDFILE.jcl:107], [app/jcl/CARDFILE.jcl:110-112] |
| INT-0012 | `AWS.M2.CARDDEMO.CARDDATA.VSAM.AIX.DATA` | VSAM data component | MF!catalog/jcl/CARDFILE.jcl, UK!migrated_app/jcl/CARDFILE, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/CARDFILE.jcl:80], [app/jcl/CARDFILE.jcl:83-92] |
| INT-0013 | `AWS.M2.CARDDEMO.CARDDATA.VSAM.AIX.INDEX` | VSAM index component | MF!catalog/jcl/CARDFILE.jcl, UK!migrated_app/jcl/CARDFILE, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/CARDFILE.jcl:80], [app/jcl/CARDFILE.jcl:83-92] |
| INT-0014 | `AWS.M2.CARDDEMO.CARDDATA.VSAM.AIX.PATH` | VSAM path | MF!catalog/jcl/CARDFILE.jcl, UK!migrated_app/jcl/CARDFILE, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/cbl/COCRDSLC.cbl:783-807], [app/csd/CARDDEMO.CSD:13-14] |
| INT-0015 | `AWS.M2.CARDDEMO.CARDDATA.VSAM.KSDS` | VSAM cluster | MF!catalog/jcl/CARDFILE.jcl, MF!catalog/jcl/READCARD.jcl, UK!migrated_app/cbl/COCRDLIC.cl2, UK!migrated_app/cbl/COCRDSLC.cl2, UK!migrated_app/cbl/COCRDUPC.cl2, UK!migrated_app/jcl/CARDFILE, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/READCARD | no | Not established as a hand-off | [app/cbl/COCRDLIC.cbl:1129-1136], [app/cbl/COCRDLIC.cbl:1146-1170] |
| INT-0016 | `AWS.M2.CARDDEMO.CARDDATA.VSAM.KSDS.DATA` | VSAM data component | MF!catalog/jcl/CARDFILE.jcl, UK!migrated_app/jcl/CARDFILE, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/CARDFILE.jcl:47], [app/jcl/CARDFILE.jcl:50-63] |
| INT-0017 | `AWS.M2.CARDDEMO.CARDDATA.VSAM.KSDS.INDEX` | VSAM index component | MF!catalog/jcl/CARDFILE.jcl, UK!migrated_app/jcl/CARDFILE, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/CARDFILE.jcl:47], [app/jcl/CARDFILE.jcl:50-63] |
| INT-0018 | `AWS.M2.CARDDEMO.CARDXREF.PS` | sequential dataset | MF!catalog/jcl/MFCATLG1.JCL, MF!catalog/jcl/XREFFILE.jcl, UK!bin/deploy_app, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/XREFFILE | no | Not established as a hand-off | [app/jcl/XREFFILE.jcl:57], [app/jcl/XREFFILE.jcl:59-60] |
| INT-0019 | `AWS.M2.CARDDEMO.CARDXREF.VSAM.AIX` | VSAM alternate index | MF!catalog/jcl/XREFFILE.jcl, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/XREFFILE | no | Not established as a hand-off | [app/jcl/XREFFILE.jcl:97], [app/jcl/XREFFILE.jcl:100-102] |
| INT-0020 | `AWS.M2.CARDDEMO.CARDXREF.VSAM.AIX.DATA` | VSAM data component | MF!catalog/jcl/XREFFILE.jcl, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/XREFFILE | no | Not established as a hand-off | [app/jcl/XREFFILE.jcl:69], [app/jcl/XREFFILE.jcl:72-82] |
| INT-0021 | `AWS.M2.CARDDEMO.CARDXREF.VSAM.AIX.INDEX` | VSAM index component | MF!catalog/jcl/XREFFILE.jcl, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/XREFFILE | no | Not established as a hand-off | [app/jcl/XREFFILE.jcl:69], [app/jcl/XREFFILE.jcl:72-82] |
| INT-0022 | `AWS.M2.CARDDEMO.CARDXREF.VSAM.AIX.PATH` | VSAM path | MF!catalog/jcl/INTCALC.jcl, MF!catalog/jcl/XREFFILE.jcl, UK!migrated_app/jcl/INTCALC, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/XREFFILE | no | Not established as a hand-off | [app/cbl/COACTUPC.cbl:3654-3678], [app/csd/CARDDEMO.CSD:63-65] |
| INT-0023 | `AWS.M2.CARDDEMO.CARDXREF.VSAM.KSDS` | VSAM cluster | MF!catalog/jcl/CREASTMT.JCL, MF!catalog/jcl/INTCALC.jcl, MF!catalog/jcl/POSTTRAN.jcl, MF!catalog/jcl/READXREF.jcl, MF!catalog/jcl/TRANREPT.jcl, MF!catalog/jcl/XREFFILE.jcl, MF!catalog/proc/TRANREPT.PRC, UK!migrated_app/cbl/COTRN02C.cl2, UK!migrated_app/jcl/CREASTMT, UK!migrated_app/jcl/INTCALC, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/POSTTRAN, UK!migrated_app/jcl/READXREF, UK!migrated_app/jcl/TRANREPT, UK!migrated_app/jcl/XREFFILE, UK!migrated_app/proc/TRANREPT | no | Not established as a hand-off | [app/cbl/CBTRN03C.cbl:33], [app/cbl/CBTRN03C.cbl:414-430] |
| INT-0024 | `AWS.M2.CARDDEMO.CARDXREF.VSAM.KSDS.DATA` | VSAM data component | MF!catalog/jcl/XREFFILE.jcl, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/XREFFILE | no | Not established as a hand-off | [app/jcl/XREFFILE.jcl:36], [app/jcl/XREFFILE.jcl:39-52] |
| INT-0025 | `AWS.M2.CARDDEMO.CARDXREF.VSAM.KSDS.INDEX` | VSAM index component | MF!catalog/jcl/XREFFILE.jcl, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/XREFFILE | no | Not established as a hand-off | [app/jcl/XREFFILE.jcl:36], [app/jcl/XREFFILE.jcl:39-52] |
| INT-0026 | `AWS.M2.CARDDEMO.CUSTDATA.PS` | sequential dataset | MF!catalog/jcl/CUSTFILE.jcl, MF!catalog/jcl/MFCATLG1.JCL, UK!bin/deploy_app, UK!migrated_app/jcl/CUSTFILE, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/CUSTFILE.jcl:64], [app/jcl/CUSTFILE.jcl:66-67] |
| INT-0027 | `AWS.M2.CARDDEMO.CUSTDATA.VSAM.KSDS` | VSAM cluster | MF!catalog/jcl/CREASTMT.JCL, MF!catalog/jcl/CUSTFILE.jcl, MF!catalog/jcl/READCUST.jcl, UK!migrated_app/cbl/COACTUPC.cl2, UK!migrated_app/cbl/COACTVWC.cl2, UK!migrated_app/jcl/CREASTMT, UK!migrated_app/jcl/CUSTFILE, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/READCUST | no | Not established as a hand-off | [app/cbl/COACTUPC.cbl:3753-3777], [app/cbl/COACTUPC.cbl:3921-3942] |
| INT-0028 | `AWS.M2.CARDDEMO.CUSTDATA.VSAM.KSDS.DATA` | VSAM data component | MF!catalog/jcl/CUSTFILE.jcl, UK!migrated_app/jcl/CUSTFILE, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/CUSTFILE.jcl:43], [app/jcl/CUSTFILE.jcl:46-59] |
| INT-0029 | `AWS.M2.CARDDEMO.CUSTDATA.VSAM.KSDS.INDEX` | VSAM index component | MF!catalog/jcl/CUSTFILE.jcl, UK!migrated_app/jcl/CUSTFILE, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/CUSTFILE.jcl:43], [app/jcl/CUSTFILE.jcl:46-59] |
| INT-0030 | `AWS.M2.CARDDEMO.DALYREJS` | GDG base | MF!catalog/jcl/DALYREJS.jcl, MF!catalog/jcl/POSTTRAN.jcl, UK!migrated_app/jcl/DALYREJS, UK!migrated_app/jcl/POSTTRAN | no | Not established as a hand-off | [app/jcl/DALYREJS.jcl:21], [app/jcl/DALYREJS.jcl:24-28] |
| INT-0031 | `AWS.M2.CARDDEMO.DALYTRAN.PS` | sequential dataset | MF!catalog/jcl/MFCATLG1.JCL, MF!catalog/jcl/POSTTRAN.jcl, UK!bin/deploy_app, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/POSTTRAN | no | unknown | [app/cbl/CBTRN02C.cbl:29], [app/cbl/CBTRN02C.cbl:238-254] |
| INT-0032 | `AWS.M2.CARDDEMO.DALYTRAN.PS.INIT` | sequential dataset | MF!catalog/jcl/MFCATLG1.JCL, MF!catalog/jcl/TRANFILE.jcl, UK!bin/deploy_app, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TRANFILE | no | Not established as a hand-off | [app/jcl/TRANFILE.jcl:67], [app/jcl/TRANFILE.jcl:69-70] |
| INT-0033 | `AWS.M2.CARDDEMO.DATEPARM` | sequential dataset | MF!catalog/jcl/TRANREPT.jcl, MF!catalog/proc/TRANREPT.PRC, UK!migrated_app/proc/TRANREPT | no | Not established as a hand-off | [app/catlg/LISTCAT.txt:818], [app/cbl/CBTRN03C.cbl:55] |
| INT-0034 | `AWS.M2.CARDDEMO.DISCGRP.PS` | sequential dataset | MF!catalog/jcl/DISCGRP.jcl, MF!catalog/jcl/MFCATLG1.JCL, UK!bin/deploy_app, UK!migrated_app/jcl/DISCGRP, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/DISCGRP.jcl:54], [app/jcl/DISCGRP.jcl:56-57] |
| INT-0035 | `AWS.M2.CARDDEMO.DISCGRP.VSAM.KSDS` | VSAM cluster | MF!catalog/jcl/DISCGRP.jcl, MF!catalog/jcl/INTCALC.jcl, UK!migrated_app/jcl/DISCGRP, UK!migrated_app/jcl/INTCALC, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/DISCGRP.jcl:54], [app/jcl/DISCGRP.jcl:58-59] |
| INT-0036 | `AWS.M2.CARDDEMO.DISCGRP.VSAM.KSDS.DATA` | VSAM data component | MF!catalog/jcl/DISCGRP.jcl, UK!migrated_app/jcl/DISCGRP, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/DISCGRP.jcl:33], [app/jcl/DISCGRP.jcl:36-49] |
| INT-0037 | `AWS.M2.CARDDEMO.DISCGRP.VSAM.KSDS.INDEX` | VSAM index component | MF!catalog/jcl/DISCGRP.jcl, UK!migrated_app/jcl/DISCGRP, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/DISCGRP.jcl:33], [app/jcl/DISCGRP.jcl:36-49] |
| INT-0038 | `AWS.M2.CARDDEMO.STATEMNT.HTML` | sequential dataset | MF!catalog/jcl/CREASTMT.JCL, UK!migrated_app/jcl/CREASTMT | no | Not established as a hand-off | MF specifies deletion then creation: [samples/m2/mf/CardDemo_runtime.zip!catalog/jcl/CREASTMT.JCL:66-71], [samples/m2/mf/CardDemo_runtime.zip!catalog/jcl/CREASTMT.JCL:92-96]. Base output binding: [app/cbl/CBSTM03A.CBL:40], [app/cbl/CBSTM03A.CBL:293]; UK deletion and output allocation: [samples/m2/unikix/UniKix_CardDemo_runtime_v1.zip!migrated_app/jcl/CREASTMT:72-77], [samples/m2/unikix/UniKix_CardDemo_runtime_v1.zip!migrated_app/jcl/CREASTMT:98-102]. |
| INT-0039 | `AWS.M2.CARDDEMO.STATEMNT.PS` | sequential dataset | MF!catalog/jcl/CREASTMT.JCL, UK!migrated_app/jcl/CREASTMT | no | Not established as a hand-off | MF specifies deletion then creation: [samples/m2/mf/CardDemo_runtime.zip!catalog/jcl/CREASTMT.JCL:66], [samples/m2/mf/CardDemo_runtime.zip!catalog/jcl/CREASTMT.JCL:72-75], [samples/m2/mf/CardDemo_runtime.zip!catalog/jcl/CREASTMT.JCL:87-91]. Base output binding: [app/cbl/CBSTM03A.CBL:39], [app/cbl/CBSTM03A.CBL:293]; UK deletion and output allocation: [samples/m2/unikix/UniKix_CardDemo_runtime_v1.zip!migrated_app/jcl/CREASTMT:72], [samples/m2/unikix/UniKix_CardDemo_runtime_v1.zip!migrated_app/jcl/CREASTMT:78-81], [samples/m2/unikix/UniKix_CardDemo_runtime_v1.zip!migrated_app/jcl/CREASTMT:93-97]. |
| INT-0040 | `AWS.M2.CARDDEMO.SYSTRAN` | GDG base | MF!catalog/jcl/COMBTRAN.jcl, MF!catalog/jcl/DEFGDGB.jcl, MF!catalog/jcl/INTCALC.jcl, UK!migrated_app/jcl/COMBTRAN, UK!migrated_app/jcl/DEFGDGB, UK!migrated_app/jcl/INTCALC, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/COMBTRAN.jcl:22], [app/jcl/COMBTRAN.jcl:25-26] |
| INT-0041 | `AWS.M2.CARDDEMO.TCATBALF.BKUP` | GDG base | MF!catalog/jcl/DEFGDGB.jcl, MF!catalog/jcl/PRTCATBL.jcl, UK!migrated_app/jcl/DEFGDGB, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/PRTCATBL | no | Not established as a hand-off | [app/jcl/DEFGDGB.jcl:21], [app/jcl/DEFGDGB.jcl:42-46] |
| INT-0042 | `AWS.M2.CARDDEMO.TCATBALF.PS` | sequential dataset | MF!catalog/jcl/MFCATLG1.JCL, MF!catalog/jcl/TCATBALF.jcl, UK!bin/deploy_app, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TCATBALF | no | Not established as a hand-off | [app/jcl/TCATBALF.jcl:54], [app/jcl/TCATBALF.jcl:56-57] |
| INT-0043 | `AWS.M2.CARDDEMO.TCATBALF.REPT` | sequential dataset | MF!catalog/jcl/PRTCATBL.jcl, UK!migrated_app/jcl/PRTCATBL | no | Not established as a hand-off | [app/jcl/PRTCATBL.jcl:43], [app/jcl/PRTCATBL.jcl:52] |
| INT-0044 | `AWS.M2.CARDDEMO.TCATBALF.VSAM.KSDS` | VSAM cluster | MF!catalog/jcl/INTCALC.jcl, MF!catalog/jcl/POSTTRAN.jcl, MF!catalog/jcl/PRTCATBL.jcl, MF!catalog/jcl/TCATBALF.jcl, UK!migrated_app/jcl/INTCALC, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/POSTTRAN, UK!migrated_app/jcl/PRTCATBL, UK!migrated_app/jcl/TCATBALF | no | Not established as a hand-off | [app/cbl/CBACT04C.cbl:28], [app/cbl/CBACT04C.cbl:236-252] |
| INT-0045 | `AWS.M2.CARDDEMO.TCATBALF.VSAM.KSDS.DATA` | VSAM data component | MF!catalog/jcl/TCATBALF.jcl, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TCATBALF | no | Not established as a hand-off | [app/jcl/TCATBALF.jcl:33], [app/jcl/TCATBALF.jcl:36-49] |
| INT-0046 | `AWS.M2.CARDDEMO.TCATBALF.VSAM.KSDS.INDEX` | VSAM index component | MF!catalog/jcl/TCATBALF.jcl, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TCATBALF | no | Not established as a hand-off | [app/jcl/TCATBALF.jcl:33], [app/jcl/TCATBALF.jcl:36-49] |
| INT-0047 | `AWS.M2.CARDDEMO.TRANCATG.PS` | sequential dataset | MF!catalog/jcl/MFCATLG1.JCL, MF!catalog/jcl/TRANCATG.jcl, UK!bin/deploy_app, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TRANCATG | no | Not established as a hand-off | [app/jcl/TRANCATG.jcl:54], [app/jcl/TRANCATG.jcl:56-57] |
| INT-0048 | `AWS.M2.CARDDEMO.TRANCATG.VSAM.KSDS` | VSAM cluster | MF!catalog/jcl/TRANCATG.jcl, MF!catalog/jcl/TRANREPT.jcl, MF!catalog/proc/TRANREPT.PRC, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TRANCATG, UK!migrated_app/jcl/TRANREPT, UK!migrated_app/proc/TRANREPT | no | Not established as a hand-off | [app/cbl/CBTRN03C.cbl:45], [app/cbl/CBTRN03C.cbl:450-466] |
| INT-0049 | `AWS.M2.CARDDEMO.TRANCATG.VSAM.KSDS.DATA` | VSAM data component | MF!catalog/jcl/TRANCATG.jcl, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TRANCATG | no | Not established as a hand-off | [app/jcl/TRANCATG.jcl:33], [app/jcl/TRANCATG.jcl:36-49] |
| INT-0050 | `AWS.M2.CARDDEMO.TRANCATG.VSAM.KSDS.INDEX` | VSAM index component | MF!catalog/jcl/TRANCATG.jcl, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TRANCATG | no | Not established as a hand-off | [app/jcl/TRANCATG.jcl:33], [app/jcl/TRANCATG.jcl:36-49] |
| INT-0051 | `AWS.M2.CARDDEMO.TRANREPT` | GDG base | MF!catalog/jcl/DEFGDGB.jcl, MF!catalog/jcl/REPTFILE.jcl, MF!catalog/jcl/TRANREPT.jcl, MF!catalog/proc/TRANREPT.PRC, UK!migrated_app/jcl/DEFGDGB, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/REPTFILE, UK!migrated_app/jcl/TRANREPT, UK!migrated_app/proc/TRANREPT | no | Not established as a hand-off | [app/cbl/CBTRN03C.cbl:51], [app/cbl/CBTRN03C.cbl:345] |
| INT-0052 | `AWS.M2.CARDDEMO.TRANSACT.BKUP` | GDG base | MF!catalog/jcl/COMBTRAN.jcl, MF!catalog/jcl/DEFGDGB.jcl, MF!catalog/jcl/TRANBKP.jcl, MF!catalog/jcl/TRANREPT.jcl, MF!catalog/proc/TRANREPT.PRC, UK!migrated_app/jcl/COMBTRAN, UK!migrated_app/jcl/DEFGDGB, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TRANBKP, UK!migrated_app/jcl/TRANREPT, UK!migrated_app/proc/TRANREPT | no | Not established as a hand-off | [app/cbl/CORPT00C.cbl:94], [app/ctl/REPROCT.ctl:15] |
| INT-0053 | `AWS.M2.CARDDEMO.TRANSACT.COMBINED` | GDG base | MF!catalog/jcl/COMBTRAN.jcl, MF!catalog/jcl/DEFGDGB.jcl, UK!migrated_app/jcl/COMBTRAN, UK!migrated_app/jcl/DEFGDGB, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/jcl/COMBTRAN.jcl:41], [app/jcl/COMBTRAN.jcl:43-44] |
| INT-0054 | `AWS.M2.CARDDEMO.TRANSACT.DALY` | GDG base | MF!catalog/jcl/DEFGDGB.jcl, MF!catalog/jcl/TRANREPT.jcl, MF!catalog/proc/TRANREPT.PRC, UK!migrated_app/jcl/DEFGDGB, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TRANREPT, UK!migrated_app/proc/TRANREPT | no | Not established as a hand-off | [app/cbl/CBTRN03C.cbl:29], [app/cbl/CBTRN03C.cbl:249] |
| INT-0055 | `AWS.M2.CARDDEMO.TRANSACT.VSAM.AIX` | VSAM alternate index | MF!catalog/jcl/TRANBKP.jcl, MF!catalog/jcl/TRANFILE.jcl, MF!catalog/jcl/TRANIDX.jcl, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TRANBKP, UK!migrated_app/jcl/TRANFILE, UK!migrated_app/jcl/TRANIDX | no | Not established as a hand-off | [app/jcl/TRANBKP.jcl:37], [app/jcl/TRANBKP.jcl:43-44] |
| INT-0056 | `AWS.M2.CARDDEMO.TRANSACT.VSAM.AIX.DATA` | VSAM data component | MF!catalog/jcl/TRANFILE.jcl, MF!catalog/jcl/TRANIDX.jcl, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TRANFILE, UK!migrated_app/jcl/TRANIDX | no | Not established as a hand-off | [app/jcl/TRANFILE.jcl:79], [app/jcl/TRANFILE.jcl:82-91] |
| INT-0057 | `AWS.M2.CARDDEMO.TRANSACT.VSAM.AIX.INDEX` | VSAM index component | MF!catalog/jcl/TRANFILE.jcl, MF!catalog/jcl/TRANIDX.jcl, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TRANFILE, UK!migrated_app/jcl/TRANIDX | no | Not established as a hand-off | [app/jcl/TRANFILE.jcl:79], [app/jcl/TRANFILE.jcl:82-91] |
| INT-0058 | `AWS.M2.CARDDEMO.TRANSACT.VSAM.AIX.PATH` | VSAM path | MF!catalog/jcl/TRANFILE.jcl, MF!catalog/jcl/TRANIDX.jcl, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TRANFILE, UK!migrated_app/jcl/TRANIDX | no | Not established as a hand-off | [app/jcl/TRANFILE.jcl:96], [app/jcl/TRANFILE.jcl:99-101] |
| INT-0059 | `AWS.M2.CARDDEMO.TRANSACT.VSAM.KSDS` | VSAM cluster | MF!catalog/jcl/COMBTRAN.jcl, MF!catalog/jcl/CREASTMT.JCL, MF!catalog/jcl/POSTTRAN.jcl, MF!catalog/jcl/TRANBKP.jcl, MF!catalog/jcl/TRANFILE.jcl, MF!catalog/jcl/TRANIDX.jcl, MF!catalog/jcl/TRANREPT.jcl, MF!catalog/proc/TRANREPT.PRC, UK!migrated_app/cbl/COBIL00C.cl2, UK!migrated_app/cbl/COTRN00C.cl2, UK!migrated_app/cbl/COTRN01C.cl2, UK!migrated_app/cbl/COTRN02C.cl2, UK!migrated_app/jcl/COMBTRAN, UK!migrated_app/jcl/CREASTMT, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/POSTTRAN, UK!migrated_app/jcl/TRANBKP, UK!migrated_app/jcl/TRANFILE, UK!migrated_app/jcl/TRANIDX, UK!migrated_app/jcl/TRANREPT, UK!migrated_app/proc/TRANREPT | no | unknown | [app/cbl/COBIL00C.cbl:443-465], [app/cbl/COBIL00C.cbl:474-496] |
| INT-0060 | `AWS.M2.CARDDEMO.TRANSACT.VSAM.KSDS.DATA` | VSAM data component | MF!catalog/jcl/TRANBKP.jcl, MF!catalog/jcl/TRANFILE.jcl, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TRANBKP, UK!migrated_app/jcl/TRANFILE | no | Not established as a hand-off | [app/jcl/TRANBKP.jcl:51], [app/jcl/TRANBKP.jcl:54-67] |
| INT-0061 | `AWS.M2.CARDDEMO.TRANSACT.VSAM.KSDS.INDEX` | VSAM index component | MF!catalog/jcl/TRANBKP.jcl, MF!catalog/jcl/TRANFILE.jcl, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TRANBKP, UK!migrated_app/jcl/TRANFILE | no | Not established as a hand-off | [app/jcl/TRANBKP.jcl:51], [app/jcl/TRANBKP.jcl:54-67] |
| INT-0062 | `AWS.M2.CARDDEMO.TRANTYPE.PS` | sequential dataset | MF!catalog/jcl/MFCATLG1.JCL, MF!catalog/jcl/TRANTYPE.jcl, UK!bin/deploy_app, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TRANTYPE | no | Not established as a hand-off | [app/jcl/TRANTYPE.jcl:54], [app/jcl/TRANTYPE.jcl:56-57] |
| INT-0063 | `AWS.M2.CARDDEMO.TRANTYPE.VSAM.KSDS` | VSAM cluster | MF!catalog/jcl/TRANREPT.jcl, MF!catalog/jcl/TRANTYPE.jcl, MF!catalog/proc/TRANREPT.PRC, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TRANREPT, UK!migrated_app/jcl/TRANTYPE, UK!migrated_app/proc/TRANREPT | no | Not established as a hand-off | [app/cbl/CBTRN03C.cbl:39], [app/cbl/CBTRN03C.cbl:432-448] |
| INT-0064 | `AWS.M2.CARDDEMO.TRANTYPE.VSAM.KSDS.DATA` | VSAM data component | MF!catalog/jcl/TRANTYPE.jcl, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TRANTYPE | no | Not established as a hand-off | [app/jcl/TRANTYPE.jcl:33], [app/jcl/TRANTYPE.jcl:36-49] |
| INT-0065 | `AWS.M2.CARDDEMO.TRANTYPE.VSAM.KSDS.INDEX` | VSAM index component | MF!catalog/jcl/TRANTYPE.jcl, UK!migrated_app/jcl/MFCATLG1, UK!migrated_app/jcl/TRANTYPE | no | Not established as a hand-off | [app/jcl/TRANTYPE.jcl:33], [app/jcl/TRANTYPE.jcl:36-49] |
| INT-0066 | `AWS.M2.CARDDEMO.TRXFL.DATA` | VSAM data component | MF!catalog/jcl/CREASTMT.JCL, UK!migrated_app/jcl/CREASTMT | no | Not established as a hand-off | [app/jcl/CREASTMT.JCL:22], [app/jcl/CREASTMT.JCL:29-39] |
| INT-0067 | `AWS.M2.CARDDEMO.TRXFL.INDEX` | VSAM index component | MF!catalog/jcl/CREASTMT.JCL, UK!migrated_app/jcl/CREASTMT | no | Not established as a hand-off | [app/jcl/CREASTMT.JCL:22], [app/jcl/CREASTMT.JCL:29-39] |
| INT-0068 | `AWS.M2.CARDDEMO.TRXFL.SEQ` | sequential dataset | MF!catalog/jcl/CREASTMT.JCL, UK!migrated_app/jcl/CREASTMT | no | Not established as a hand-off | [app/jcl/CREASTMT.JCL:56], [app/jcl/CREASTMT.JCL:58] |
| INT-0069 | `AWS.M2.CARDDEMO.TRXFL.VSAM.KSDS` | VSAM cluster | MF!catalog/jcl/CREASTMT.JCL, UK!migrated_app/jcl/CREASTMT | no | Not established as a hand-off | [app/cbl/CBSTM03A.CBL:731-753], [app/cbl/CBSTM03A.CBL:832-846] |
| INT-0070 | `AWS.M2.CARDDEMO.USRSEC.PS` | sequential dataset | MF!catalog/jcl/DUSRSECJ.jcl, UK!migrated_app/jcl/DUSRSECJ | no | Not established as a hand-off | [app/jcl/DUSRSECJ.jcl:80], [app/jcl/DUSRSECJ.jcl:82] |
| INT-0071 | `AWS.M2.CARDDEMO.USRSEC.VSAM.KSDS` | VSAM cluster | MF!catalog/jcl/DUSRSECJ.jcl, UK!migrated_app/cbl/COSGN00C.cl2, UK!migrated_app/cbl/COUSR00C.cl2, UK!migrated_app/cbl/COUSR01C.cl2, UK!migrated_app/cbl/COUSR02C.cl2, UK!migrated_app/cbl/COUSR03C.cl2, UK!migrated_app/jcl/DUSRSECJ, UK!migrated_app/jcl/MFCATLG1 | no | Not established as a hand-off | [app/cbl/COSGN00C.cbl:211-235], [app/csd/CARDDEMO.CSD:88-89] |
| INT-0072 | `AWS.M2.CARDDEMO.USRSEC.VSAM.KSDS.DAT` | VSAM data component | MF!catalog/jcl/DUSRSECJ.jcl, UK!migrated_app/jcl/DUSRSECJ | no | Not established as a hand-off | [app/jcl/DUSRSECJ.jcl:58], [app/jcl/DUSRSECJ.jcl:64-73] |
| INT-0073 | `AWS.M2.CARDDEMO.USRSEC.VSAM.KSDS.IDX` | VSAM index component | MF!catalog/jcl/DUSRSECJ.jcl, UK!migrated_app/jcl/DUSRSECJ | no | Not established as a hand-off | [app/jcl/DUSRSECJ.jcl:58], [app/jcl/DUSRSECJ.jcl:64-73] |
| INT-0074 | `OEM.CICSTS.DFHCSD` | CICS system definition dataset | MF!catalog/jcl/CBADMCDJ.jcl, UK!migrated_app/jcl/CBADMCDJ | no | Not established as a hand-off | [app/jcl/CBADMCDJ.jcl:27], [app/jcl/CBADMCDJ.jcl:30] |

**Shared tables and IMS segments:** no object row in [integrations.csv](integrations.csv). The relational and IMS queries in part 2 return no base hits; the D9 roll-up is `script` / **REQUIRES-SME** because missing source still leaves the actual total open (GAP-0115). PostgreSQL in a runtime variant is not a base database.

**Dependency clusters** group members linked directly or through other members; the links show source references, not execution. From [integrations.csv](integrations.csv), take every `shared-dataset` and `shared-database-object` row. Split its `owning_unit`, `outside_peers` and `peer_readiness` fields on semicolons, keeping uses aligned. Join all distinct owning UNIT IDs and scoped OUTSIDE paths on the entire row, not just owner/peer pairs from individual uses. A blank, `-` or gap for an unidentified side does not add a member. For example, INT-0007 (`AWS.M2.CARDDEMO.ACCTDATA.VSAM.KSDS`) puts the base jobs ACCTFILE (UNIT-0030), INTCALC (UNIT-0042) and READACCT (UNIT-0046) in C2 with the separately scoped copies from each runtime.

From [call-edges.csv](call-edges.csv), add each `crosses_boundary=yes` pair with any `literal` or `resolved` site as an undirected link, including a named missing target such as GAP-0115. A directed crossing is possible-only if all its recorded sites are `candidate` and no row for the same ordered pair establishes it. List either endpoint as a possible-only crossing neighbour when the other endpoint is in the cluster and it is not. These possible links do not join clusters. Same-side call links (`crosses_boundary=no`) neither join these cross-boundary clusters nor add neighbours; a listed neighbour may still have an established same-side link to a member.

**Member readiness** is the lower of two percentages calculated for that member alone, excluding platform references. Known member percentages use `script` / **INFERRED** unit, edge or shared-object rows; an unknown reading is not a percentage. For an INSIDE member, use its outgoing rows in `call-edges.csv` and, for a unit, `copy_refs`, `dsn_refs` and `db_refs` in [units.csv](units.csv):

- **Source resolution:** Distinct targets, copybooks, dataset names and database objects with source or a definition divided by all distinct references of those kinds. An unnamed target adds one unresolved reference per site.
- **Static certainty:** Distinct call or transfer sites (`call`, `xctl`, `return-transid`) without any `candidate` entry, plus literal dataset names and SQL statements, divided by all distinct sites, names and statements of those kinds.

For a readable OUTSIDE member, use its aligned `peer_readiness` counts (`present`, `static`); a target found in multiple builds counts as present but not statically known if the selected build is ambiguous. An empty category is N/A and the other category determines the percentage. A member with no applicable references does not limit the cluster. Missing or unreadable members are Unknown. Each `cp` in the UniKix deployment script that takes files from the archive's data folder names no dataset, so it counts as one open reference in both percentages; its job and procedure copies are not dataset references (GAP-0491). Choose the weakest in the order Unknown, Low (below 60%), Medium (60% to below 90%), High (90% or more), breaking ties by the lower unrounded percentage and then the full scoped identity. Display percentages to one decimal place.

The cluster lists use these scoped path prefixes: **MF jobs** (`MF!catalog/jcl/`), **MF procedures** (`MF!catalog/proc/`), **UK jobs** (`UK!migrated_app/jcl/`), **UK procedures** (`UK!migrated_app/proc/`) and **UK programs** (`UK!migrated_app/cbl/`) are OUTSIDE paths. **UK transactions** use `TRAN:UK!migrated_app/catlg/tpe/pct.lst:<id>`. MF and UK name the archives listed below; identical member names in different paths are separate identities.

- **C1**
  - **INSIDE members:** TRAN:app/csd/CARDDEMO.CSD:CDV1
  - **OUTSIDE members or missing sides:** GAP-0115
  - **Weakest member:** GAP-0115
  - **Readiness:** Unknown
  - **Possible-only crossing neighbours:** None found
- **C2**
  - **INSIDE members:** COACTUPC (UNIT-0011), COACTVWC (UNIT-0012), COBIL00C (UNIT-0014), COCRDLIC (UNIT-0015), COCRDSLC (UNIT-0016), COCRDUPC (UNIT-0017), TRNRPT00 (UNIT-0020), COSGN00C (UNIT-0021), COTRN00C (UNIT-0022), COTRN01C (UNIT-0023), COTRN02C (UNIT-0024), COUSR00C (UNIT-0025), COUSR01C (UNIT-0026), COUSR02C (UNIT-0027), COUSR03C (UNIT-0028), ACCTFILE (UNIT-0030), CARDFILE (UNIT-0031), COMBTRAN (UNIT-0034), CREASTMT (UNIT-0035), CUSTFILE (UNIT-0036), DALYREJS (UNIT-0037), DEFGDGB (UNIT-0039), DISCGRP (UNIT-0040), DUSRSECJ (UNIT-0041), INTCALC (UNIT-0042), POSTTRAN (UNIT-0044), PRTCATBL (UNIT-0045), READACCT (UNIT-0046), READCARD (UNIT-0047), READCUST (UNIT-0048), READXREF (UNIT-0049), REPTFILE (UNIT-0050), TCATBALF (UNIT-0051), TRANBKP (UNIT-0052), TRANCATG (UNIT-0053), TRANFILE (UNIT-0054), TRANIDX (UNIT-0055), TRANREPT (UNIT-0056), TRANTYPE (UNIT-0057), XREFFILE (UNIT-0058), TRANREPT (UNIT-0060)
  - **OUTSIDE members or missing sides:**
    - MF jobs: `ACCTFILE.jcl`, `CARDFILE.jcl`, `COMBTRAN.jcl`, `CREASTMT.JCL`, `CUSTFILE.jcl`, `DALYREJS.jcl`, `DEFGDGB.jcl`, `DISCGRP.jcl`, `DUSRSECJ.jcl`, `INTCALC.jcl`, `MFCATLG1.JCL`, `POSTTRAN.jcl`, `PRTCATBL.jcl`, `READACCT.jcl`, `READCARD.jcl`, `READCUST.jcl`, `READXREF.jcl`, `REPTFILE.jcl`, `TCATBALF.jcl`, `TRANBKP.jcl`, `TRANCATG.jcl`, `TRANFILE.jcl`, `TRANIDX.jcl`, `TRANREPT.jcl`, `TRANTYPE.jcl`, `XREFFILE.jcl`
    - MF procedures: `TRANREPT.PRC`
    - UK jobs: `ACCTFILE`, `CARDFILE`, `COMBTRAN`, `CREASTMT`, `CUSTFILE`, `DALYREJS`, `DEFGDGB`, `DISCGRP`, `DUSRSECJ`, `INTCALC`, `MFCATLG1`, `POSTTRAN`, `PRTCATBL`, `READACCT`, `READCARD`, `READCUST`, `READXREF`, `REPTFILE`, `TCATBALF`, `TRANBKP`, `TRANCATG`, `TRANFILE`, `TRANIDX`, `TRANREPT`, `TRANTYPE`, `XREFFILE`
    - UK procedures: `TRANREPT`
    - UK programs: `COACTUPC.cl2`, `COACTVWC.cl2`, `COBIL00C.cl2`, `COCRDLIC.cl2`, `COCRDSLC.cl2`, `COCRDUPC.cl2`, `COSGN00C.cl2`, `COTRN00C.cl2`, `COTRN01C.cl2`, `COTRN02C.cl2`, `COUSR00C.cl2`, `COUSR01C.cl2`, `COUSR02C.cl2`, `COUSR03C.cl2`
    - UK deployment script: `UK!bin/deploy_app`
  - **Weakest member:** `UK!bin/deploy_app`
  - **Readiness:** 0.0% (Low; source 0/2, static 0/2)
  - **Possible-only crossing neighbours:**
    - GAP-0151–GAP-0159
    - UNIT-0001, UNIT-0002, UNIT-0003, UNIT-0004, UNIT-0005, UNIT-0006, UNIT-0009, UNIT-0010, UNIT-0029, UNIT-0059
    - MF jobs: `MFCATLG2.JCL`
    - UK generated job: `UK!migrated_app/cbl/CORPT00C.cl2#job-84-125` [samples/m2/unikix/UniKix_CardDemo_runtime_v1.zip!migrated_app/cbl/CORPT00C.cl2:84-125]
- **C3**
  - **INSIDE members:** CBADMCDJ (UNIT-0032)
  - **OUTSIDE members or missing sides:**
    - MF jobs: `CBADMCDJ.jcl`
    - UK jobs: `CBADMCDJ`
  - **Weakest member:** MF jobs: `CBADMCDJ.jcl`
  - **Readiness:** 0.0% (Low; source 0/6, static 1/1)
  - **Possible-only crossing neighbours:** None found
- **C4**
  - **INSIDE members:** DEFCUST (UNIT-0038)
  - **OUTSIDE members or missing sides:**
    - MF jobs: `DEFCUST.jcl`
    - UK jobs: `DEFCUST`
  - **Weakest member:** MF jobs: `DEFCUST.jcl`
  - **Readiness:** 75.0% (Medium; source 3/4, static 4/4)
  - **Possible-only crossing neighbours:** None found

**Inferred co-moves:** the named variant peers in each dataset-sharing cluster are potential co-moves if they use the same deployed data contract; the source does not show a physical allocation or owner. The missing `COCRDSEC` target and candidate-only peers remain unresolved dependencies, not proven running participants. There is no implied migration order.

**Platform services** are excluded from D8–D10 and reference readiness ([call-edges.csv](call-edges.csv), [units.csv](units.csv)); D5 asks separately whether a platform layer is in use.

| Service | Called from or used by | Evidence |
| --- | --- | --- |
| Language Environment date/abend routines `CEEDAYS`, `CEE3ABD` | Date routine and batch error paths | [app/cbl/CSUTLDTC.cbl:116], [app/cbl/CBTRN02C.cbl:711] |
| `IDCAMS` | Indexed dataset definition and copy utilities | [app/jcl/ACCTFILE.jcl:36-49], [app/proc/REPROC.prc:21-28] |
| `SORT` and `IEBGENER` | Report filtering, sequential copy | [app/proc/TRANREPT.prc:35-46], [app/jcl/DUSRSECJ.jcl:32-34] |
| `IEFBR14` | Allocation/deletion step | [app/jcl/PRTCATBL.jcl:21-26] |
| `SDSF` | Jobs sending operator commands to CICS | [app/jcl/CLOSEFIL.jcl:22-30], [app/jcl/OPENFIL.jcl:22-30] |
| `DFHCSDUP` | Definition update utility in `CBADMCDJ` | [app/jcl/CBADMCDJ.jcl:27-32] |
| CICS command services and internal reader | Online programs and the `CORPT00C` queue write for job submission; JES execution unverified ([GAP-0168](gaps.csv)) | [app/cbl/COMEN01C.cbl:107-110], [app/cbl/CORPT00C.cbl:515-535], [app/csd/CARDDEMO.CSD:499-503] |
| Supplied copybooks `DFHAID`, `DFHBMSCA` | Screen attention codes and map attributes | [app/cbl/COADM01C.cbl:60-61] |

**Runtime variants, both OUTSIDE** ([D1 comparison](dimensions.csv)):

- **MF** = `samples/m2/mf/CardDemo_runtime.zip`: holds job/proc members, `csd/CARDDEMO.CSD`, compiled `loadlib/` modules and `xa/ESPGSQLXA64.so`, a PostgreSQL module outside the base.
- **UK** = `samples/m2/unikix/UniKix_CardDemo_runtime_v1.zip`: `migrated_app/` holds source, jobs, maps, layouts and catalogue tables, including a variant-only `SDSF` program.

The comparison matches MF `catalog/{jcl,proc}` and UK `migrated_app/{jcl,proc,cbl,cpy,bms}` against the corresponding base types by case-insensitive stem. It uses line equality after removing carriage returns and trailing blanks; `__MACOSX/` metadata is excluded. Every added or different selected member is listed below. The comparison does not claim equivalence of compiled modules.

| Comparison | Archive | Member |
| --- | --- | --- |
| Added | MF | `catalog/jcl/MFCATLG1.JCL` |
| Added | MF | `catalog/jcl/MFCATLG2.JCL` |
| Added | UK | `migrated_app/cbl/SDSF.cbl` |
| Added | UK | `migrated_app/jcl/MFCATLG1` |
| Different | MF | `catalog/proc/TRANREPT.PRC` |
| Different | UK | `migrated_app/bms/COACTUP.bms` |
| Different | UK | `migrated_app/bms/COACTVW.bms` |
| Different | UK | `migrated_app/cbl/CBSTM03A.cbl` |
| Different | UK | `migrated_app/cbl/COACTUPC.cl2` |
| Different | UK | `migrated_app/cbl/COCRDUPC.cl2` |
| Different | UK | `migrated_app/cbl/CSUTLDTC.cbl` |
| Different | UK | `migrated_app/cpy/CSUTLDPY` |
| Different | UK | `migrated_app/cpy/CUSTREC` |
| Different | UK | `migrated_app/jcl/COMBTRAN` |
| Different | UK | `migrated_app/jcl/CREASTMT` |
| Different | UK | `migrated_app/jcl/DUSRSECJ` |
| Different | UK | `migrated_app/jcl/POSTTRAN` |
| Different | UK | `migrated_app/jcl/TRANBKP` |
| Different | UK | `migrated_app/jcl/TRANREPT` |
| Different | UK | `migrated_app/proc/TRANREPT` |

## 12. Size basis

The assessed source is a clean standalone snapshot, and the recorded size totals separate invocable units from shared supporting definitions.

**Evidence snapshot:** `93ebec71ff7b59a68cedd7c501afe496a8eaa68d`, the commit at `HEAD` before any assessment outputs were written. Run date: **2026-12-31** ([score.csv](score.csv)). The evidence inventory matches that commit outside `docs/complexity/`. No evidence files were modified, untracked, ignored, missing or unreadable, so there are no local deviations to list or hash. One OUTSIDE archive member, `MF!rdef/dfhdrdat`, is binary and cannot be read as text; it limits D8, not the base counts (GAP-0488). Source totals are not lower bounds for the readable base. Counts about schedules, runtime calls and actual allocations are not in these totals.

**Attribution:** 148 INSIDE, 19 OUTSIDE, 0 unattributed physical files ([D1](dimensions.csv), `script` / **INFERRED**). The variant test takes precedence: no alternate build was found inside `app/`, and both archives and their contents are OUTSIDE supporting evidence. Base unit roles are `app/{cbl,jcl,proc}`. `app/{cpy,cpy-bms,bms,csd,ctl}` provides support; `app/{catlg,data}` supplies names and records, not counted lines. `.gitkeep` marks directories, not source. OUTSIDE compile sample jobs and procs are code context, the README and diagrams are leads, and the four root governance files are governance. Neither `.git/` nor `docs/complexity/` belongs to the evidence inventory. Archive member contents are inspected without extraction into the checkout; member counts are not added to the physical file denominator.

[Units](units.csv) and [D1](dimensions.csv) give 14,727 active own lines, 15,953 all own lines, and the active-unit and support line columns (`script` / **INFERRED**). The all-INSIDE language column takes its totals from the [dead-code basis](dead-code.csv) (`script` / **CONFIRMED**). Supporting lines are counted once per distinct member, not once per usage. Blank/comment lines are excluded. Generated job `TRNRPT00` has no separate own lines; its source belongs to `CORPT00C` (UNIT-0019).

| Language | Active unit lines | Active support lines | Inactive support lines | All INSIDE lines |
| --- | --- | --- | --- | --- |
| BMS | 0 | 4113 | 0 | 4113 |
| CICS definitions | 0 | 505 | 0 | 505 |
| COBOL | 13885 | 7492 | 7 | 22332 |
| Control statements | 0 | 1 | 0 | 1 |
| JCL | 842 | 0 | 0 | 1120 |

**Unit counts** ([units.csv](units.csv)) and **support counts** ([D1](dimensions.csv)) are `script` / **INFERRED**; active means reachable under the documented roots. Job rows include the generated job.

| Unit class | All | Active |
| --- | --- | --- |
| program | 28 | 23 |
| job | 30 | 20 |
| proc | 2 | 2 |

| Support class | All | Active |
| --- | --- | --- |
| Copybooks (including symbolic screen layouts) | 45 | 44 |
| BMS maps | 17 | 17 |
| CICS definitions | 1 | 1 |
| Control members | 1 | 1 |

[Workflows](workflows.csv): 122 expanded batch step rows across manual, submitted and isolated chains (`manual` / **INFERRED**); repeats count, online rows do not. [Dimensions](dimensions.csv) D3/D9 report no relational tables or IMS segments evidenced in base (`script` / **REQUIRES-SME** across the two rows), not a closed D9 band. D10 identifies 215 base dataset names (`script` / **INFERRED**): 73 from unit references and 142 additional definition/catalogue names. JCL and catalogue discrepancies and exceptional DD names are logged in [gaps.csv](gaps.csv). D6's actual scheduled step count is unknown.

**Denominator commands.** Run from the repository root and set `TMPDIR` to writable scratch outside the checkout. A new run records the current `HEAD` and UTC date. Set `REPLAY_HISTORICAL=1` before running the block only to reuse the historical hash and date above. Replay stops before creating outputs unless the committed evidence is unchanged and the complete working inventory matches it, with no local Git status entries outside the output tree. Use `status.before` for tracked, untracked and ignored changes and `evidence.diff` for paths, hashes and link targets that differ from `HEAD`, even when Git status is clean. List local differences in this part of the new assessment; register missing paths and read failures from `unreadable.txt` as gaps. Links are not followed, and failed hashes are not counted as zero.

At close, compare `inventory` and `state` with `outside.before` and `status.before`, and verify the hashes in `protected.sha256` if present. An incomplete baseline blocks its check even if the available entries agree. Record failures and blockers in Part 15, or in the closing message if Part 15 cannot be written.

```bash
export PYTHONDONTWRITEBYTECODE=1
ROOT="$(pwd -P)"; OUT=docs/complexity
WORK="$(mktemp -d)" || exit 1
SNAP="$(git rev-parse --verify HEAD)" && RUN_DATE="$(date -u +%F)" || exit 1
EVIDENCE_SCOPE=(. ':(top,exclude)docs/complexity')
: > "$WORK/blocked.txt" && : > "$WORK/made.txt" && : > "$WORK/protected.sha256" || exit 1

evidence_digest() {
  local sum
  sum="$(sha256sum)" && [[ ${sum%% *} =~ ^[0-9a-f]{64}$ ]] || return 1
  printf '%s' "${sum%% *}"
}
inventory() (
  set -o pipefail
  exec 3> "${1:-/dev/null}" || exit 1
  find -P . -path ./.git -prune -o -path "./$OUT" -prune -o ! -type d -print0 |
    { bad=0
      while IFS= read -r -d '' p; do
        if [ -L "$p" ] && target="$(readlink -n -- "$p" && printf '.')"; then
          printf '%q link %q\n' "$p" "${target%.}"
        elif [ ! -L "$p" ] && [ -f "$p" ] && sum="$(evidence_digest < "$p")"; then
          printf '%q file %s\n' "$p" "$sum"
          case "$p" in
            *\\*|*[[:cntrl:]]*) printf 'unsupported manifest path %q\n' "$p" >&2; bad=1 ;;
            *) printf '%s\n' "$p" >&3 || bad=1 ;;
          esac
        else
          printf 'cannot inventory %q\n' "$p" >&2; bad=1
        fi
      done
      exit "$bad"
    } | LC_ALL=C sort
)
commit_inventory() (
  set -o pipefail
  git --no-replace-objects ls-tree -r -z --full-tree "$1" |
    { bad=0
      while IFS= read -r -d '' entry; do
        p="${entry#*$'\t'}"
        case "$p" in .git|.git/*|"$OUT"|"$OUT"/*) continue ;; esac
        read -r mode kind oid <<< "${entry%%$'\t'*}"
        if [ "$mode" = 120000 ] && target="$(git --no-replace-objects cat-file blob "$oid" && printf '.')"; then
          printf '%q link %q\n' "./$p" "${target%.}"
        elif [ "$kind" = blob ] && [ "$mode" != 120000 ] &&
             sum="$(git --no-replace-objects cat-file blob "$oid" | evidence_digest)"; then
          printf '%q file %s\n' "./$p" "$sum"
        else
          printf 'cannot inventory committed path %q\n' "$p" >&2; bad=1
        fi
      done
      exit "$bad"
    } | LC_ALL=C sort
)
state() {
  git status --porcelain=v1 --no-renames --untracked-files=all --ignored --ignore-submodules=none \
    -- "${EVIDENCE_SCOPE[@]}"
}
complete=yes
inventory "$WORK/evidence.txt" > "$WORK/outside.before" 2> "$WORK/unreadable.txt" || complete=no
commit_inventory "$SNAP" > "$WORK/head.before" 2>> "$WORK/unreadable.txt" || complete=no
state > "$WORK/status.before" 2>> "$WORK/unreadable.txt" || complete=no
[ ! -s "$WORK/unreadable.txt" ] || complete=no
[ "$complete" = yes ] || printf 'evidence inventory or status incomplete\n' >> "$WORK/blocked.txt"
same=yes
diff -u -- "$WORK/head.before" "$WORK/outside.before" > "$WORK/evidence.diff" || same=no
[ ! -s "$WORK/status.before" ] || same=no

case "${REPLAY_HISTORICAL:-0}" in
  0) ;;
  1)
    historical=93ebec71ff7b59a68cedd7c501afe496a8eaa68d
    if ! git --no-replace-objects diff-tree --quiet -r --ignore-submodules=none \
         "$historical" "$SNAP" -- "${EVIDENCE_SCOPE[@]}"; then
      printf 'Historical replay blocked: committed evidence differs or cannot be verified.\n' >&2
      exit 1
    fi
    if [ "$complete" != yes ] || [ "$same" != yes ]; then
      printf 'Historical replay blocked: local evidence differs or inventory is incomplete. See %s.\n' "$WORK" >&2
      exit 1
    fi
    SNAP="$historical"; RUN_DATE=2026-12-31
    ;;
  *) printf 'Set REPLAY_HISTORICAL to 0 or 1.\n' >&2; exit 1 ;;
esac
SNAP_ID="$SNAP"; [ "$complete:$same" = yes:yes ] || SNAP_ID="$SNAP+local"

safe_dir() {
  [ ! -L "$1" ] && [ -d "$1" ] && [ "$(cd -P -- "$1" 2>/dev/null && pwd -P)" = "$ROOT/$1" ]
}
with_output_lock() {
  local status=0
  if ! safe_dir docs; then
    printf 'lock docs\n' >> "$WORK/blocked.txt"; return 1
  fi
  {
    if flock -x 9 && safe_dir docs && [ docs -ef /dev/fd/9 ]; then
      "$@" || status=$?
    else
      printf 'lock docs\n' >> "$WORK/blocked.txt"
      status=1
    fi
  } 9< docs || {
    printf 'lock docs\n' >> "$WORK/blocked.txt"; return 1
  }
  return "$status"
}
prepare_outputs() {
  local d
  for d in "$OUT" "$OUT/tools"; do
    if [ ! -e "$d" ] && [ ! -L "$d" ]; then mkdir -- "$d" 2>/dev/null || :; fi
    if ! safe_dir "$d"; then
      printf 'folder %s\n' "$d" >> "$WORK/blocked.txt"; break
    fi
  done
  if safe_dir "$OUT"; then
    find "$OUT" -type f -exec sha256sum {} + > "$WORK/protected.sha256" ||
      printf 'protected output inventory incomplete\n' >> "$WORK/blocked.txt"
  fi
}
if [ ! -e docs ] && [ ! -L docs ]; then mkdir -- docs 2>/dev/null || :; fi
with_output_lock prepare_outputs || :

declare -A ready=()
regular_file() {
  [ ! -L "$1" ] && [ -f "$1" ] && [ "$(stat -c %h -- "$1")" = 1 ]
}
writable() {
  local mode
  [ -w "$1" ] && mode="$(stat -c %a -- "$1")" && (( (8#$mode & 0222) != 0 ))
}
can_write() {
  local p="$OUT/$1" d
  d="${p%/*}"
  if safe_dir "$d" && [ -x "$d" ] && writable "$d" && [ ! -L "$p" ] &&
     { [ ! -e "$p" ] || { grep -qxF "$1" "$WORK/made.txt" && regular_file "$p" && writable "$p"; }; }; then
    return 0
  fi
  printf 'write %s\n' "$1" >> "$WORK/blocked.txt"; return 1
}
not_ready() { ready["$1"]=; }
have() {
  local p="$OUT/$1"
  [ "${ready[$1]:-}" = yes ] && safe_dir "${p%/*}" && regular_file "$p" &&
    [ -r "$p" ] && [ -s "$p" ] && return 0
  printf 'input %s\n' "$1" >> "$WORK/blocked.txt"; return 1
}
made() {
  local p="$OUT/$1"
  safe_dir "${p%/*}" && regular_file "$p" && [ -s "$p" ] || return 1
  if ! grep -qxF "$1" "$WORK/made.txt"; then
    printf '%s\n' "$1" >> "$WORK/made.txt" || return 1
  fi
  ready["$1"]=yes
}
pick() {
  local test="$1" f selected=""
  shift
  for f in "$@"; do
    if "$test" "$f"; then selected="$selected,$f"; fi
  done
  printf '%s\n' "${selected#,}"
}
```

Run these functions in the same Bash shell, not in a subshell or pipeline: `made.txt` records write ownership and `ready` records completed outputs. A manual publication attempt clears its private readiness even if locking fails. All caller writers share the exclusive `docs` lock across ownership checks, writes and completion receipts. Never lock `$OUT` in the caller; the tools lock it themselves. Each path is checked at its own parent, so a blocked `tools` directory does not prevent recording or reading root-level outputs. If the `docs` lock cannot be taken, do not write outputs.

Write each hand-recorded register, tool or narrative draft to a regular file in `$WORK` first, then install it with `record`. For example, `record gaps.csv "$WORK/gaps.csv"` installs the completed gap register; do not redirect to `$OUT/gaps.csv` on the command line. The first pass measures units and leaves unresolved keys for gap registration.

**Protected recording.** Cite sensitive evidence by path and line range only, or by `archive.zip!member:start-end`; never quote the record. Use `<redacted>` wherever a protected operand would otherwise appear. Keep queries exact and replayable by describing how to select the field or occurrence (record layout, field position, statement form or locator), not by embedding the protected operand. Record query results and contrary references as counts, approved names and locators. Record gate conditions as typed structure (such as return code, operator and threshold), with a locator and a redacted operand when needed. Name integration owners by role or organization, not by person, and describe a protected constant by its value class, not its value. Apply the same rule to free text, IDs derived from evidence, and notes and diagnostics copied into the assessment.

```bash
E="$WORK/evidence.txt"
REG=(units.csv call-edges.csv gaps.csv workflows.csv integrations.csv dead-code.csv backlog.csv)

python_bin="$(type -P python3)" || python_bin=
if [ -n "$python_bin" ] &&
   python_version="$("$python_bin" -B -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2> "$WORK/python.err")" &&
   [[ $python_version =~ ^3\.[0-9]+\.[0-9]+$ ]]; then
  printf '%s\n' "$python_version" > "$WORK/python.version"
else
  python_bin=
  printf '%s\n' 'tool Python 3 cannot run' 'build report.html: Python 3 unavailable' >> "$WORK/blocked.txt"
fi

record_allowed() {
  case "$1" in
    gaps.csv|dead-code.csv|workflows.csv|integrations.csv|backlog.csv|assessment.md|tools/compute_metrics.py|tools/build_report.py) return 0 ;;
    units.csv|paragraphs.csv|call-edges.csv|dimensions.csv|score.csv) [ -z "$python_bin" ] ;;
    *) return 1 ;;
  esac
}
record_target() { stat -c '%d:%i:%f:%h:%s:%y:%z' -- "$1"; }
record_locked() {
  local f="$1" source="$2" p prior="" stage status=1 cleanup=0
  record_allowed "$f" || return 1
  p="$OUT/$f"
  not_ready "$f"
  can_write "$f" || return 1
  if [ -e "$p" ]; then
    prior="$(record_target "$p")" || { printf 'record %s\n' "$f" >> "$WORK/blocked.txt"; return 1; }
  fi
  if regular_file "$source" && [ -r "$source" ] && [ -s "$source" ] &&
     stage="$(mktemp -d -- "${p%/*}/.record.XXXXXXXX")"; then
    if cp -- "$source" "$stage/output"; then
      if [ -n "$prior" ]; then
        if can_write "$f" && [ "$prior" = "$(record_target "$p")" ] &&
           chmod --reference="$p" "$stage/output" && mv -T -- "$stage/output" "$p"; then status=0; fi
      elif ln -T -- "$stage/output" "$p"; then
        status=0
      fi
    fi
    rm -f -- "$stage/output" && rmdir -- "$stage" || cleanup=1
    if [ "$status" -eq 0 ] && made "$f"; then
      [ "$cleanup" -ne 0 ] || return 0
      not_ready "$f"
    fi
  fi
  printf 'record %s\n' "$f" >> "$WORK/blocked.txt"; return 1
}
record() {
  [ "$#" -eq 2 ] && record_allowed "$1" || return 1
  not_ready "$1"
  with_output_lock record_locked "$@"
}

generate_locked() {
  local f="$1" record status=0
  shift
  not_ready "$f"
  can_write "$f" && have tools/compute_metrics.py || return 1
  # The script names a file only after replacing it, and may then exit nonzero for another fault.
  record="$("$python_bin" -B "$OUT/tools/compute_metrics.py" "$@" --write "$f")" || status=1
  if [ "$record" != $'published\t'"$f" ] || ! made "$f"; then
    echo "generate $f" >> "$WORK/blocked.txt"; return 1
  fi
  [ "$status" -eq 0 ] || echo "fault $f" >> "$WORK/blocked.txt"
  return "$status"
}
metrics_locked() {
  local f status=0
  [ -n "$python_bin" ] || return 1
  if [ "$1" = 2 ]; then
    have gaps.csv || status=1
    have dead-code.csv || status=1
    [ "$status" -eq 0 ] || return 1
  fi
  for f in units.csv paragraphs.csv call-edges.csv; do
    generate_locked "$f" metrics --pass "$1" --evidence "$E" || status=1
  done
  return "$status"
}
metrics() { with_output_lock metrics_locked "$@"; }

score_locked() {
  local f read_list status=0
  [ -n "$python_bin" ] || return 1
  read_list="$(pick have "${REG[@]}")"
  for f in dimensions.csv score.csv; do
    generate_locked "$f" score --evidence "$E" --read "$read_list" \
      --snapshot "$SNAP_ID" --run-date "$RUN_DATE" || status=1
  done
  return "$status"
}
score() { with_output_lock score_locked; }

build_locked() {
  local read_list
  not_ready report.html
  report_inputs=
  [ -n "$python_bin" ] && can_write report.html && have tools/build_report.py || return 1
  read_list="$(pick have units.csv paragraphs.csv call-edges.csv gaps.csv dead-code.csv \
    workflows.csv integrations.csv backlog.csv dimensions.csv score.csv)"
  if "$python_bin" -B "$OUT/tools/build_report.py" --read "$read_list" && made report.html; then
    report_inputs="$read_list"
    return 0
  fi
  printf 'build report.html\n' >> "$WORK/blocked.txt"; return 1
}
build() { with_output_lock build_locked; }
```

Install the two completed Python tools with `record`, then run `metrics 1` when the interpreter probe succeeds. If Python cannot run, skip the scripted generation and follow Part 16. A script error with a working interpreter does not enable the manual fallback.

Each stage attempts every output and returns nonzero if any was blocked, failed or came with a fault. The script prints `published` and the name of each file it has replaced, so a named file is complete and ready even when the run then exits nonzero. `blocked.txt` lists that case as `fault`, and the diagnostics say what to register. Use the completed siblings; a failed regeneration leaves the prior file owned for retry, but not ready to read. Record `gaps.csv`, then `dead-code.csv`, `workflows.csv`, `integrations.csv` and `backlog.csv` using the manual write procedure above. The second pass attaches gap IDs and dead-code classifications. If its inputs are blocked, report the first-pass keys and blank dead-code classifications in Part 15. Score mode reads the same evidence manifest and the completed registers to produce the scenario, support and attribution counts (D1), the table and representation counts (D3), and the definition-only dataset count (D10).

```bash
metrics 2
score
```

Inspect `blocked.txt` and the score diagnostics before using the results. If a score input was missing or rejected, record its filename, reason and affected dimensions or readiness categories in `gaps.csv`, using the scoped key that the diagnostics name, for example `KEY:score-input:ASSESSMENT:docs/complexity:backlog.csv`, and an existing matching GAP ID or the next free GAP ID. Score links the gap only when `gap_key` holds exactly that key. The metric script never writes the gap register. If that register cannot be updated, disclose the missing input, its effects and the write blocker in Part 15, or in the closing message if Part 15 is also blocked. Never invent a GAP ID or publish the scoped key as one. Rerun `score` after recording the gap or its fallback, before using the dependent results in the narrative or building the report. The retry uses the same evidence, snapshot and date and takes a fresh allowlist from `have`. Use only outputs that completed the retry; a missing input limits only the results that need it, and unknown values stay unknown, not zero.

**Protected release.** `build` generates a candidate, not a release clearance. Use `with_output_lock` to hold the caller's `docs` lock around one current-shell operation that calls `build_locked` and, if it succeeds, checks the exact CSVs in `report_inputs` and the resulting `report.html`. Release only the bytes checked under that lock: if distribution happens later, take a private byte-for-byte copy while the lock is held and distribute that copy, not files reopened after unlocking. Do not call `build` inside that operation: it would try to retake the same `docs` lock. Do not share the candidate, its CSVs or replay output before the private comparison. A successful build or a `have` check does not establish redaction. The builder still reads only the admitted CSVs; the caller performs the separate redaction check in private scratch.

Take the protected fields, not the records or excerpts, from [README.md:157-158], [app/jcl/DUSRSECJ.jcl:35-44], the CICS change-audit fields (for example [app/csd/CARDDEMO.CSD:209]), the records under `app/data/ASCII/` and `app/data/EBCDIC/` and the data files in both archives, and [samples/m2/mf/CardDemo_runtime.zip!app_config.json:21] and [samples/m2/mf/CardDemo_runtime.zip!app_config.json:54]. Select the fields using their layouts and encodings. Compare credentials, secret identifiers, user IDs, personal names (first and last together), and policy, account, card and customer numbers. Field names, layouts and dataset names from the same places remain reportable; identical characters used as a structural query keyword or approved name are not a hit in the protected role.

Read the admitted CSVs with CSV quoting decoded and compare field by field, including decoded values in structured cells. Compare the generated HTML source and its decoded text and attribute values, including chart labels, tooltips, evidence and expandable details. Keep protected values and match data private; do not print them or include them in diagnostics, scratch logs or the release. If a protected field occurs, or the exact inputs, generated page or any required protected fields cannot be checked, hold the page and affected outputs, and record only the failure or blocker by safe file or field locator and reason in Part 15 (or in the closing message if Part 15 is blocked). Correct the affected output and retry before releasing. Do not log or report passes.

The separate, read-only command below reconciles the denominators from the completed CSVs without scanning additional source or writing files. Run it only after `have` accepts the four inputs and they have been checked privately for protected values. It prints only canonical groups, named numeric fields and fixed status markers. An own-line total with blank or invalid rows is a lower bound if any values are known; an empty group is distinct from a group with no known values. A malformed field is never echoed or treated as zero.

For datasets, blank `dsn_refs` means no names only when the unit has a positive `line_end` and nonnegative `active_lines`. An unreadable unit, missing or malformed references, or D10's known-union qualifier makes positive unit and union counts lower bounds, and zero or unavailable counts unknown. The definition-only count is then unknown because additional unit references can change that membership. The D10 shared-dataset count is independent.

```bash
PYTHONIOENCODING=utf-8 python3 -B - <<'PY'
import csv
import re
from collections import Counter
from pathlib import Path

TYPES = ('program', 'job', 'proc')
BASIS = (('BMS', 'map'), ('CICS definitions', 'CICS definition'), ('COBOL', 'copybook'),
         ('COBOL', 'program'), ('Control statements', 'control member'), ('JCL', 'job'), ('JCL', 'proc'))
LANGUAGES = tuple(dict.fromkeys(language for language, _ in BASIS))
COMPONENTS = ('ONLINE-NAV', 'ONLINE-ACCOUNT', 'ONLINE-CARD', 'ONLINE-TRANSACTION', 'ONLINE-REPORT',
              'ONLINE-USER', 'BATCH-DAILY', 'BATCH-SETUP', 'BATCH-UNLISTED', 'SHARED')
BATCH_KINDS = ('documented-batch', 'submitted-batch', 'single-job')
WORKFLOW_KINDS = (*BATCH_KINDS, 'online')
UNKNOWN = 'unknown'
INTEGER = r'(?:0|[1-9][0-9]{0,15})'


def rows(name, *required):
    path = Path('docs/complexity') / (name + '.csv')
    try:
        with path.open(encoding='utf-8', newline='') as source:
            reader = csv.DictReader(source, strict=True)
            header = reader.fieldnames or []
            if len(header) != len(set(header)) or not set(required) <= set(header):
                raise csv.Error
            return list(reader)
    except (OSError, UnicodeError, csv.Error):
        raise SystemExit(f'{name}.csv: denominator replay blocked') from None


def count(value):
    return int(value) if re.fullmatch(INTEGER, value or '') else None


def groups(items, field, allowed):
    by_label = {label: [] for label in (*allowed, UNKNOWN)}
    for item in items:
        label = item[field]
        by_label[label if label in allowed else UNKNOWN].append(item)
    return {label: members for label, members in by_label.items() if members}


def own_lines(group):
    known = [n for row in group if (n := count(row['active_lines'])) is not None]
    missing = len(group) - len(known)
    if not missing:
        return sum(known)
    return f'>={sum(known)} (unknown rows: {missing})' if known else UNKNOWN


def basis_lines(dead):
    grouped = {key: [] for key in BASIS}
    for row in dead:
        key = row['language'], row['unit_class']
        if row['row_kind'] == 'basis' and key in grouped:
            grouped[key].append(count(row['basis_lines']))
    return {key: values[0] if len(values) == 1 and values[0] is not None else UNKNOWN
            for key, values in grouped.items()}


def dataset_count(units):
    names = set()
    complete = bool(units)
    for row in units:
        cell = row.get('dsn_refs')
        if not count(row.get('line_end')) or count(row['active_lines']) is None or cell is None:
            complete = False
        if not cell:
            continue
        for ref in cell.split(';'):
            name, equal, metadata = ref.partition('=')
            state_binding, at, site = metadata.partition('@')
            state, colon, binding = state_binding.partition(':')
            if not (equal and re.fullmatch(r'\S+', name) and colon
                    and state in ('resolved', 'present', 'missing', 'platform', 'unknown', 'candidate')
                    and binding in ('literal', 'symbolic') and (not at or re.fullmatch(
                        r'[^;\r\n]+:[1-9][0-9]*(?:-[1-9][0-9]*)?(?:#[1-9][0-9]*)?', site))):
                complete = False
                continue
            if binding == 'symbolic':
                continue
            raw_name = name.upper()
            if not re.fullmatch(r'[A-Z0-9&*@$#_.-]+(?:\([A-Z0-9@$#+-]+\))?', raw_name):
                complete = False
                continue
            name = re.sub(r'\([+-]?[0-9]+\)$', '', raw_name)
            if (raw_name == 'NULLFILE' or raw_name.startswith('&&') or raw_name == '*' or '(' in name
                    or '&' not in name and re.search(
                        r'(?:^|\.)(?:LOADLIB|LINKLIB|PROCLIB|SDFHLOAD|SIGYCOMP|PARMLIB|CNTL|JCL|PROC)(?:\.|$)', name)):
                continue
            if '&' in name or '*' in name:
                complete = False
            else:
                names.add(name)
    return len(names), complete


def dataset_total(value, complete):
    if complete:
        return value
    return f'>={value}' if isinstance(value, int) and value > 0 else UNKNOWN


def metric_value(value, kind):
    if kind == 'band':
        return int(value) if re.fullmatch(r'[0-4]', value) else UNKNOWN
    if kind == 'percent':
        if value == 'N/A':
            return 'N/A'
        if re.fullmatch(r'(?:0|[1-9][0-9]{0,2})\.[0-9](?:%25)?', value):
            percent = float(value.removesuffix('%25'))
            if percent <= 100:
                return f'{percent:.1f}%'
        return UNKNOWN
    if kind == 'bound' and (match := re.fullmatch(r'>=(' + INTEGER + r')', value)):
        return f'>={int(match[1])}'
    n = count(value)
    return n if n is not None else UNKNOWN


SCENARIOS = ('confirmed', 'documented', 'every_job')
SUPPORT = ('cobol', 'bms', 'cics_definitions', 'control_statements')
METRICS = {
    '1': dict.fromkeys((
        'inside_files', 'outside_files', 'unattributed_files', 'all_unit_lines', 'active_support_lines',
        'documented_with_support_lines',
        *(f'{scenario}_{measure}' for scenario in SCENARIOS for measure in ('units', 'lines')),
        *(f'{state}_support_{lang}_{measure}' for state in ('active', 'inactive') for lang in SUPPORT
          for measure in ('members', 'lines')),
    ), 'bound') | {'unreadable_inside': 'count', 'documented_unit_band': 'band', 'documented_with_support_band': 'band'},
    '3': dict.fromkeys(('store_count', 'flag_count', 'tables', 'packed_fields', 'redefines', 'occurs',
                        'unkeyed_tables', 'filler_fields', 'fields', 'alternate_indexes'), 'count') | {'filler_share': 'percent'},
    '6': {f'{kind}_{field}': 'count' for kind in ('scheduled', 'documented_batch', 'submitted_batch', 'single_job')
          for field in ('units', 'steps', 'gates', 'known_gate_floor', 'conditional_steps', 'unknown_wait_or_day_rows')},
    '9': dict.fromkeys(('shared_database_objects', 'relational_sql_source_hits', 'ims_source_hits'), 'count'),
    '10': dict.fromkeys(('shared_dataset_names', 'unit_dataset_names', 'definition_only_names', 'dataset_names'), 'count'),
}


def metric_values(raw, allowed):
    values = dict.fromkeys(allowed, UNKNOWN)
    seen = set()
    for pair in (raw or '').split(';'):
        key, equal, value = pair.partition('=')
        if key in allowed:
            values[key] = metric_value(value, allowed[key]) if equal and key not in seen else UNKNOWN
            seen.add(key)
    return values


units = rows('units', 'unit_type', 'language', 'component', 'active', 'active_lines')
dead = rows('dead-code', 'row_kind', 'language', 'unit_class', 'basis_lines')
workflows = rows('workflows', 'wf_kind')
dimensions = rows('dimensions', 'number', 'raw_metric')
active = [x for x in units if x['active'] == 'yes']
print('units with unknown activity:', sum(x['active'] not in ('yes', 'no') for x in units))
for label, group in (('all', units), ('documented-active', active)):
    print(label, 'unit types:', {key: len(items) for key, items in groups(group, 'unit_type', TYPES).items()})
    print(label, 'own lines:', own_lines(group))
    for field, allowed in (('language', LANGUAGES), ('component', COMPONENTS)):
        print(label, 'own lines by ' + field + ':', {
            key: own_lines(items) for key, items in groups(group, field, allowed).items()
        })
print('basis lines:', basis_lines(dead))
workflow_counts = {key: len(items) for key, items in groups(workflows, 'wf_kind', WORKFLOW_KINDS).items()}
print('workflow rows by kind:', workflow_counts)
batch_steps = sum(workflow_counts.get(kind, 0) for kind in BATCH_KINDS)
print('batch step rows:', f'>={batch_steps}' if UNKNOWN in workflow_counts else batch_steps)
unit_datasets, dataset_complete = dataset_count(units)
# The producer flattens the known-union qualifier into two numbered fields.
qualifier_keys = ('dataset_count_basis_1', 'dataset_count_basis_2')
if any(pair.partition('=')[0] in qualifier_keys for row in dimensions if row['number'] == '10'
       for pair in (row['raw_metric'] or '').split(';')):
    dataset_complete = False
print('distinct unit dataset names:', dataset_total(unit_datasets, dataset_complete))
number_counts = Counter(row['number'] for row in dimensions)
raw_by_number = {row['number']: row['raw_metric'] for row in dimensions if row['number'] in METRICS}
for number, allowed in METRICS.items():
    raw = raw_by_number[number] if number_counts[number] == 1 else None
    values = metric_values(raw, allowed)
    if number == '10' and not dataset_complete:
        for key in ('unit_dataset_names', 'dataset_names'):
            values[key] = dataset_total(values[key], dataset_complete)
        values['definition_only_names'] = UNKNOWN
    print('D' + number, values)
PY
```

## 13. Representation

The record layouts rely on byte positions, overlapping fields and fixed numeric representations, and the exact data code page remains unspecified ([GAP-0164](gaps.csv)).

[Dimension 3](dimensions.csv) counts a single indexed store (VSAM) and five flags: packed or binary fields, `REDEFINES` overlays, unspecified code page ([GAP-0164](gaps.csv)), unkeyed in-memory tables and byte-offset layouts. `OCCURS` defines repeated storage; it does not imply a database table. Copybook declarations enter this measure once per source member. The store, flag and representation counts, filler share and indexed layouts use `script` / **INFERRED** D3 evidence. The zero database-object reading uses D3/D9 together (`script` / **REQUIRES-SME**); it is not proof of complete database coverage. The filler share uses declarations, not allocated bytes. The packed or binary count (`packed_fields` in D3) covers every declaration with a packed-decimal or binary `USAGE`, the same declarations that raise the flag; most are the binary length fields that the symbolic screen copybooks hold for each map field [app/cpy-bms/COSGN00.CPY:19].

| Feature | Value |
| --- | --- |
| Packed or binary fields | 545 |
| REDEFINES overlays | 554 |
| OCCURS declarations | 29 |
| Unkeyed in-memory tables | 29 |
| Filler declarations (not bytes) | 1605/7331 (21.9%) |
| Key fields | FD-ACCT-ID, FD-CARD-NUM, FD-CUST-ID, FD-DISCGRP-KEY, FD-TRAN-CAT-KEY, FD-TRAN-TYPE, FD-TRANS-ID, FD-TRNXS-ID, FD-XREF-ACCT-ID, FD-XREF-CARD-NUM |
| Distinct alternate index names | 3 |
| Relational tables or IMS segments evidenced in base | 0 |

**Indexed files.** The base job control statements give each file's `NAME` and key layout in `DEFINE CLUSTER`. Read `KEYS` as length followed by offset, whether the values are separated by spaces or a comma. The offset starts at zero, the first byte of the record. Each named cluster has one row, with every definition cited. The `indexed_file_layouts_*` fields in the [D3 row of dimensions.csv](dimensions.csv) record these layouts.

| Indexed file (cluster name) | Key length (bytes) | Zero-based byte offset | Source |
| --- | --- | --- | --- |
| `AWS.CUSTDATA.CLUSTER` | 10 | 0 | [app/jcl/DEFCUST.jcl:35-46] |
| `AWS.M2.CARDDEMO.ACCTDATA.VSAM.KSDS` | 11 | 0 | [app/jcl/ACCTFILE.jcl:36-49] |
| `AWS.M2.CARDDEMO.CARDDATA.VSAM.KSDS` | 16 | 0 | [app/jcl/CARDFILE.jcl:50-63] |
| `AWS.M2.CARDDEMO.CARDXREF.VSAM.KSDS` | 16 | 0 | [app/jcl/XREFFILE.jcl:39-52] |
| `AWS.M2.CARDDEMO.CUSTDATA.VSAM.KSDS` | 9 | 0 | [app/jcl/CUSTFILE.jcl:46-59] |
| `AWS.M2.CARDDEMO.DISCGRP.VSAM.KSDS` | 16 | 0 | [app/jcl/DISCGRP.jcl:36-49] |
| `AWS.M2.CARDDEMO.TCATBALF.VSAM.KSDS` | 17 | 0 | [app/jcl/TCATBALF.jcl:36-49] |
| `AWS.M2.CARDDEMO.TRANCATG.VSAM.KSDS` | 6 | 0 | [app/jcl/TRANCATG.jcl:36-49] |
| `AWS.M2.CARDDEMO.TRANSACT.VSAM.KSDS` | 16 | 0 | [app/jcl/TRANBKP.jcl:54-67], [app/jcl/TRANFILE.jcl:49-62] |
| `AWS.M2.CARDDEMO.TRANTYPE.VSAM.KSDS` | 2 | 0 | [app/jcl/TRANTYPE.jcl:36-49] |
| `AWS.M2.CARDDEMO.TRXFL.VSAM.KSDS` | 32 | 0 | [app/jcl/CREASTMT.JCL:29-39] |
| `AWS.M2.CARDDEMO.USRSEC.VSAM.KSDS` | 8 | 0 | [app/jcl/DUSRSECJ.jcl:64-73] |

**Alternate indexes** provide another way to look up records in the base cluster named by `RELATE`. Each `DEFINE ALTERNATEINDEX` statement has its own row, including both definitions of the transaction index. The `alternate_index_layouts_*` fields in the [D3 row of dimensions.csv](dimensions.csv) record the layouts and both transaction-index locators. Neither table adds a D3 store or flag, nor does it show that a definition was used at runtime.

| Alternate index | Base cluster (`RELATE`) | Key length (bytes) | Zero-based byte offset | Source |
| --- | --- | --- | --- | --- |
| `AWS.M2.CARDDEMO.CARDDATA.VSAM.AIX` | `AWS.M2.CARDDEMO.CARDDATA.VSAM.KSDS` | 11 | 16 | [app/jcl/CARDFILE.jcl:83-92] |
| `AWS.M2.CARDDEMO.CARDXREF.VSAM.AIX` | `AWS.M2.CARDDEMO.CARDXREF.VSAM.KSDS` | 11 | 25 | [app/jcl/XREFFILE.jcl:72-82] |
| `AWS.M2.CARDDEMO.TRANSACT.VSAM.AIX` | `AWS.M2.CARDDEMO.TRANSACT.VSAM.KSDS` | 26 | 304 | [app/jcl/TRANFILE.jcl:82-91] |
| `AWS.M2.CARDDEMO.TRANSACT.VSAM.AIX` | `AWS.M2.CARDDEMO.TRANSACT.VSAM.KSDS` | 26 | 304 | [app/jcl/TRANIDX.jcl:25-34] |

Base definitions bind card, cross-reference and transaction index paths to named files [app/csd/CARDDEMO.CSD:13-90]. The report sort also reads literal byte ranges [app/jcl/TRANREPT.jcl:41-42], and account update uses reference modification against the communication area [app/cbl/COACTUPC.cbl:1010-1013]. Extended Binary Coded Decimal Interchange Code (EBCDIC) is named as an encoding family by the sample data path, not as a code page ([GAP-0164](gaps.csv)); this is a positive D3 flag and an open readiness decision.

## 14. Readiness

Most source references resolve, but shared-object ownership and platform decisions keep the lowest readiness category at zero.

The six categories below come from the committed [score.csv](score.csv) row. Each counts resolved divided by applicable items; an empty known denominator is N/A and an unknown denominator is not a percentage. Source resolution and static constructs count references from the base and exclude platform service references. A named target with no source can still be a known static construct. The transaction definition artifact is present in source; this does not prove installation.

Finding confidence counts eligible labelled call edges to platform services. For example, the [call-edge register](call-edges.csv) labels the call from `UNIT-0029` to the date routine `PLATFORM:CEEDAYS` as INFERRED. Crossings from OUTSIDE into the base are excluded from all six categories.

| Category | Item basis | Resolved | Applicable | Readiness | Counted rows: methods / weakest label |
| --- | --- | --- | --- | --- | --- |
| Source resolution | Distinct targets, copybooks, dataset names and any database objects | 162 | 181 | 89.5% | script / INFERRED |
| Static constructs | Distinct call/transfer sites and dataset names; SQL statements if present | 124 | 135 | 91.9% | script / INFERRED |
| Required artifacts present | Scheduler definitions, transaction definitions and calendar | 1 | 3 | 33.3% | manual + script / REQUIRES-SME |
| Finding confidence | Labelled findings and distinct signal-type/unit pairs | 868 | 973 | 89.2% | manual + script / REQUIRES-SME |
| Shared-object visibility | Other side present with a named owner | 0 | 73 | 0.0% | script / INFERRED |
| Decisions made | Source- or owner-set platform decisions | 0 | 9 | 0.0% | manual / REQUIRES-SME |

**Headline and band:** **0.0% · Low** (FINAL). The [score row](score.csv) publishes this `script` / **REQUIRES-SME** roll-up; across all six compared categories its counted inputs use `manual` and `script`, with weakest label **REQUIRES-SME**. The headline is the lowest known applicable percentage, not an average. Readiness status describes completeness of these denominators; it is separate from the provisional complexity score. [Backlog](backlog.csv), [integrations](integrations.csv) and [gaps](gaps.csv) explain the open artifacts, ownerless objects and platform decisions. A signal pair contributes one item; every label for the pair must qualify for the numerator.

## 15. Gaps and validation backlog

The open items show where source evidence cannot establish what runs, what owns the data, or how accurately the control flow is measured.

**Unresolved CSV reconciliation: CICS file definitions by deck.** The delivered CSVs contain neither a roster nor a count of `DEFINE FILE` statements for either deck. [The integration register](integrations.csv) records file-command uses against shared datasets, not definitions. A file can have multiple uses, and a definition can have no recorded use, so counting uses or distinct file names used cannot establish the per-deck totals. [Dimension 5](dimensions.csv) records platform layers and technology query hits, not definitions by deck. See [Part 16’s source evidence](#16-ambiguities) for the counts and their locators.

The [gap ledger](gaps.csv) gives the exact evidence and band effect for each ID below. Groups list IDs with the same classification limits and label; range notation includes each ID between its endpoints. Confirmed skips and catalogue reconciliations are audits, not new unresolved dependencies. The [validation backlog](backlog.csv) records the associated artifacts, questions and signals. No value is substituted for an unresolved item. Numbers missing from the table are withdrawn IDs and are not reused.

| Impacted classification or audit | Label | Gap IDs |
| --- | --- | --- |
| D10 count audit | CONFIRMED | GAP-0001–GAP-0003, GAP-0006, GAP-0014–GAP-0016, GAP-0018, GAP-0020, GAP-0022, GAP-0024, GAP-0027–GAP-0029, GAP-0032–GAP-0034, GAP-0194–GAP-0227, GAP-0348–GAP-0374 |
| D10 count audit;proc DD binding | CONFIRMED | GAP-0031 |
| OUTSIDE compilation peer readiness | INFERRED | GAP-0112–GAP-0114 |
| catalogue/JCL reconciliation | INFERRED | GAP-0009, GAP-0228–GAP-0239, GAP-0394–GAP-0398 |
| cluster peer readiness | INFERRED | GAP-0051, GAP-0056, GAP-0062, GAP-0075, GAP-0082, GAP-0093, GAP-0443–GAP-0486 |
| cluster peer readiness | REQUIRES-SME | GAP-0376–GAP-0393 |
| cluster peer readiness;input provenance | INFERRED | GAP-0491 |
| cluster peer readiness;possible crossings | INFERRED | GAP-0121–GAP-0125, GAP-0129, GAP-0139, GAP-0146–GAP-0150 |
| cluster peer readiness;possible crossings | REQUIRES-SME | GAP-0050, GAP-0055, GAP-0059–GAP-0061, GAP-0071, GAP-0074, GAP-0077, GAP-0081, GAP-0085–GAP-0086, GAP-0092, GAP-0126–GAP-0128, GAP-0130–GAP-0132, GAP-0488 |
| cluster peer readiness;possible crossings;dataset operation direction;dead-code dataset classification | REQUIRES-SME | GAP-0035–GAP-0042, GAP-0046 |
| control-flow certainty;paragraph reachability;dead-code private items | INFERRED | GAP-0162 |
| dataset name reconciliation | INFERRED | GAP-0399 |
| dataset operation direction | INFERRED | GAP-0487 |
| dataset operation direction;dead-code dataset classification | INFERRED | GAP-0013, GAP-0489–GAP-0490 |
| dataset operation direction;dead-code dataset classification;catalogue/JCL reconciliation | INFERRED | GAP-0007–GAP-0008 |
| dataset operation direction;dead-code dataset classification;cluster peer readiness | INFERRED | GAP-0241–GAP-0245 |
| dataset operation direction;dead-code dataset classification;input provenance | INFERRED | GAP-0175 |
| dataset operation direction;dead-code dataset classification;output provenance | INFERRED | GAP-0187, GAP-0189 |
| dead-code dataset classification;catalogue/JCL reconciliation | INFERRED | GAP-0176 |
| dead-code dataset classification;output provenance | INFERRED | GAP-0188, GAP-0190, GAP-0375 |
| endpoint classification;endpoint owner | INFERRED | GAP-0167 |
| fragile hand-off;shared-object visibility;readiness 5 | INFERRED | GAP-0192 |
| fragile hand-off;workflow order;shared-object visibility | INFERRED | GAP-0191 |
| input provenance;dead-code dataset classification | INFERRED | GAP-0177–GAP-0186 |
| platform attribution | INFERRED | GAP-0163 |
| platform attribution;readiness 6 | INFERRED | GAP-0240 |
| possible crossings;cluster peer readiness | INFERRED | GAP-0043–GAP-0044, GAP-0047, GAP-0049, GAP-0053, GAP-0058, GAP-0068–GAP-0069, GAP-0072, GAP-0080, GAP-0084, GAP-0091, GAP-0095, GAP-0098, GAP-0102, GAP-0104, GAP-0106, GAP-0108, GAP-0110, GAP-0424–GAP-0442 |
| possible crossings;cluster peer readiness;active status;dead-code job classification | INFERRED | GAP-0402–GAP-0414 |
| possible crossings;cluster peer readiness;dead-code unit classification | INFERRED | GAP-0045, GAP-0048, GAP-0073, GAP-0099, GAP-0103, GAP-0105, GAP-0107, GAP-0109, GAP-0111, GAP-0400–GAP-0401, GAP-0415 |
| readiness 1;online successor and depth;dead-code units;dead-code copybooks;dead-code control decks | INFERRED | GAP-0115 |
| readiness 1;other side;dataset operation direction;dead-code dataset classification | INFERRED | GAP-0004 |
| readiness 1;other side;dead-code dataset classification | INFERRED | GAP-0011 |
| readiness 1;possible crossings;dead-code units;dead-code copybooks | INFERRED | GAP-0116–GAP-0120 |
| readiness 1;readiness 2;online successor and depth;dead-code unit classification | INFERRED | GAP-0151–GAP-0159, GAP-0422–GAP-0423 |
| readiness 2;online successor and depth;dead-code unit classification | INFERRED | GAP-0416–GAP-0421 |
| readiness 3;active status;dead-code job classification;workflow day offset and external waits | INFERRED | GAP-0005, GAP-0010, GAP-0012, GAP-0017, GAP-0019, GAP-0021, GAP-0023, GAP-0025–GAP-0026, GAP-0030 |
| readiness 3;readiness 6;workflow day offsets;cross-day successors | INFERRED | GAP-0161 |
| readiness 3;readiness 6;workflow schedules;external waits;day offsets;dead-code jobs | INFERRED | GAP-0160 |
| readiness 4;business-rule signal meaning | REQUIRES-SME | GAP-0246–GAP-0247, GAP-0249, GAP-0251–GAP-0252, GAP-0254–GAP-0256, GAP-0258–GAP-0264, GAP-0266–GAP-0290, GAP-0292–GAP-0304, GAP-0306–GAP-0311, GAP-0313–GAP-0322, GAP-0324–GAP-0347 |
| readiness 5;shared dataset owner;peer deployment | INFERRED | GAP-0193 |
| readiness 6 | INFERRED | GAP-0164–GAP-0166 |
| readiness 6;entry point confirmation;possible crossings | INFERRED | GAP-0169 |
| resource source resolution | INFERRED | GAP-0170–GAP-0174 |
| submission confirmation;workflow external wait;endpoint owner | INFERRED | GAP-0168 |

**Open artifact and platform decisions** ([backlog.csv](backlog.csv)). The queue write is shown in source; the JES receiver, ownership and execution remain open separately ([GAP-0168](gaps.csv)).

| Item | Open artifact or decision | Gap |
| --- | --- | --- |
| BL-0001 | Scheduler definitions | GAP-0160 |
| BL-0003 | Execution calendars | GAP-0161 |
| BL-0004 | Base data code page | [GAP-0164](gaps.csv) |
| BL-0005 | Base COBOL compiler level | [GAP-0165](gaps.csv) |
| BL-0006 | Base COBOL numeric options | [GAP-0165](gaps.csv) |
| BL-0007 | Deployed scheduler | GAP-0160 |
| BL-0008 | Deployed calendar and day boundaries | GAP-0161 |
| BL-0009 | Deployed security manager | [GAP-0166](gaps.csv) |
| BL-0010 | Installed CICS definition set | GAP-0169 |
| BL-0011 | Deployed operating system release | [GAP-0240](gaps.csv) |
| BL-0012 | Deployed CICS runtime version | [GAP-0240](gaps.csv) |

**Unresolved signal rows** ([backlog.csv](backlog.csv)): every total below uses only `manual` / **REQUIRES-SME** signal rows. The wider backlog has both `manual` and `script` rows, with weakest label **REQUIRES-SME**; its `script` rows (BL-0001 and BL-0003) are artifact checks, not signals. Each signal row carries all its location evidence; an occurrence count measures sites rather than independent rules.

| Signal type | Unresolved backlog IDs | Occurrence count in unresolved rows |
| --- | --- | --- |
| collation-or-bit-level-logic | BL-0028, BL-0038, BL-0041, BL-0045, BL-0049, BL-0052, BL-0055, BL-0059, BL-0063, BL-0066, BL-0069, BL-0073, BL-0076, BL-0078, BL-0081, BL-0085, BL-0088, BL-0092, BL-0096, BL-0099, BL-0102, BL-0107–BL-0108, BL-0112, BL-0116, BL-0120 | 365 |
| date-and-calendar-logic | BL-0014, BL-0018, BL-0022, BL-0026, BL-0030, BL-0034, BL-0036, BL-0039, BL-0047, BL-0050, BL-0053, BL-0056, BL-0061, BL-0064, BL-0067, BL-0070–BL-0071, BL-0079, BL-0083, BL-0086, BL-0089, BL-0094, BL-0097, BL-0100, BL-0103–BL-0104, BL-0115, BL-0119 | 1098 |
| hard-coded-constants | BL-0013, BL-0016, BL-0019, BL-0021, BL-0024, BL-0027, BL-0031–BL-0032, BL-0035, BL-0040, BL-0044, BL-0048, BL-0051, BL-0054, BL-0058, BL-0062, BL-0065, BL-0068, BL-0072, BL-0077, BL-0080, BL-0084, BL-0087, BL-0091, BL-0095, BL-0098, BL-0101, BL-0106, BL-0109, BL-0111, BL-0113, BL-0117, BL-0121 | 1723 |
| rounded-or-fixed-point-arithmetic | BL-0029, BL-0037, BL-0043, BL-0046, BL-0057, BL-0090 | 16 |

## 16. Ambiguities

These interpretations distinguish what the repository actually says from assumptions in the supplied description and from conventions needed to compute the assessment.

**Model readings** ([dimensions.csv](dimensions.csv), [units.csv](units.csv), [call-edges.csv](call-edges.csv), [workflows.csv](workflows.csv), [integrations.csv](integrations.csv), [dead-code.csv](dead-code.csv), [score.csv](score.csv)).

- **Activation and generated source.** The README supplies manual roots, not a scheduler. Activation scenarios are sensitivity checks. `TRNRPT00` is its own unit because it has a `JOB` statement and invokes a proc, but its literal lines count only in `CORPT00C`. `OPENFIL` and the `TRANREPT` proc use member names although their statements say `OEPNFIL` and `REPROC` [app/jcl/OPENFIL.jcl:1], [app/proc/TRANREPT.prc:1].
- **Volume band.** Documented-active unit lines are band 1. Adding active support would yield 26,838 lines, band 2; both D1 totals are `script` / **INFERRED**, and the rating uses units only. Missing `COCRDSEC` is an OUTSIDE side, not missing bytes of any base member, so it opens D7–D9 rather than D1/D2 or estate coverage.
- **Variants and data names.** Same-named programs or jobs stay scoped to their source; absent library binding preserves candidates, not guaranteed local or base execution. A generation suffix denotes a version of the base dataset. Different cluster, component, alternate-index and path names are not collapsed.
- **Exact bands and gates.** Numeric zero bands use their literal limits; a zero floor on an open band is not proof of absence. The highest satisfied execution band wins because the band wording overlaps. `CEEDAYS` and `CEE3ABD` are inferred Language Environment routines and could be part of the base language runtime rather than an extra layer. The manual lists and generated submission do not count as scheduled workflows. JCL gates belong to each job occurrence; a utility-internal predicate is not a gate.
- **Flow and liveness.** Essential complexity is an estimate from region reduction; exits from performed ranges can be overcounted. Cognitive complexity follows SonarSource's nesting approach, with this assessment mapping `EVALUATE` and looping `PERFORM` to nesting constructs. Units reached only from dead code can be DEAD-LIKELY despite a static reference. DEAD-CONFIRMED requires evidence that rules out other relevant paths.
- **Readiness.** The request left fractional results above 89% and below 90% unclassified. Using unrounded percentages, Low is below 60%, Medium is 60% up to but not including 90%, and High still requires at least 90% in every applicable category. An unknown category leaves the band unknown unless a known category already fixes it at Low. Platform services are excluded from reference readiness, and outside peer readiness is member-specific.
- **Cluster boundary.** The cluster rule joins INSIDE and OUTSIDE members and lists members linked only by a possible edge beside the cluster. Part 11 reads both kinds of call link as crossings, while shared objects join all their identified users. Using same-side calls for both joins and neighbours instead would pull local callers or targets, including opaque runtime modules, into the clusters and could change their weakest readiness. It would not change D8, which counts crossings only.
- **Register design and exclusions.** Extra join, basis and state fields preserve reproducibility. Only private data leaf declarations with the same no-name/no-enclosing-group-use result within one program are grouped in dead findings; every member range stays in `item_ranges`. The 60 rows therefore represent 122 items, not one item per row (`script` / **INFERRED**). The backlog groups distinct statement or declaration sites (including `COPY` evidence) per signal type, INSIDE unit and label: **3,223 occurrences, 100 rows, 96 signal pairs and 4 mixed-label pairs** (`manual` / **REQUIRES-SME** for the signal subset). Any unresolved label keeps the entire pair out of readiness category 4's numerator. The gap table groups IDs for navigation, not as a change of register grain. Shared objects are kept in `integrations.csv`, separate from endpoint types.

  The unscored business-rule signals use four selection rules:

  - **Rounded or fixed-point arithmetic:** explicit rounding (`ROUNDED`) or arithmetic on decimal fields, such as `COMPUTE`, `MULTIPLY` or `DIVIDE`.
  - **Date and calendar logic:** date fields, clock or date routines, or fixed date parameters in jobs.
  - **Hard-coded constants:** fixed rates, limits, codes or identifiers that steer decisions or processing.
  - **Collation or bit-level logic:** character conversion, range comparisons on character fields, tests for `LOW-VALUES` or `HIGH-VALUES`, or direct storage addressing.

  Cursor positions and display-only text do not qualify. Each signal row in `backlog.csv` records the exact rule used to select its sites.

- **Documentation tooling.** If the Part 12 interpreter probe cannot run Python 3, both scripts (`compute_metrics.py` and `build_report.py`) still ship. Prepare `units.csv`, `paragraphs.csv` and `call-edges.csv` by reading the source, keeping every required column and unit row. Values supported by direct reading use method `manual` and label `INFERRED` or `REQUIRES-SME`; metrics only a script can measure stay blank with a gap ID. Rate `dimensions.csv` by hand using the same bands: keep supported exact ratings and upper bounds, and widen only where the evidence is insufficient. Calculate `score.csv` from the same formulas and use that run's snapshot ID and date. Publish those five additional CSVs from completed drafts in `$WORK` with the same guarded `record` command as the manual registers (for example, `record units.csv "$WORK/units.csv"`). Use only completed inputs accepted by `have`. With a working interpreter, those five CSVs are script-only. `report.html` has no manual publisher; record missing Python, the blocked report and the checks that need either in Part 15 of that run.

  A protected-path collision is different: leave the existing file untouched and block only work that depends on that output. Record the collision in `gaps.csv` and part 15 where writable, or in the closing message if neither can be written. Do not substitute output from an older run.

  Opaque variant binaries are evidence of artifacts, not executable inputs to this assessment. Sensitive values are redacted (for example, [README.md:157-158] and [app/jcl/DUSRSECJ.jcl:35-44]); path and line evidence does not reproduce those values.

**Checked input claims** (the supplied stack description and README are leads, not runtime facts; the source locators and linked records show what the repository supports):

| Claim | Evidence-based reading |
| --- | --- |
| No JCL job streams are included. | The [unit register](units.csv) includes 29 job members, such as `POSTTRAN` [app/jcl/POSTTRAN.jcl:1], plus the generated job (UNIT-0020). |
| There are 18 online and 10 batch programs. | The [enabled CSD mappings](call-edges.csv) have 18 distinct handler names, 17 with base program source and one missing (CDV1 → `COCRDSEC`). 10 other [program units](units.csv) serve batch paths, including the report writer `CBTRN03C` invoked by JCL even though its component is ONLINE-REPORT; `CSUTLDTC` is a shared date routine called from the online code, not an additional enabled transaction handler [app/csd/CARDDEMO.CSD:306-488], [app/cbl/COTRN02C.cbl:393-413], [app/cbl/CSUTLDTC.cbl:116]. `CBADMCDJ` also defines five different candidate transaction mappings; those definitions do not add enabled base source handlers [app/jcl/CBADMCDJ.jcl:147-157]. |
| Transaction IDs include `CCVW`, `CBIL` and `CRPT`. | Neither definition set has these IDs; the [CSD entry mappings](call-edges.csv) show card view, bill payment and reports as `CCDL`, `CB00` and `CR00` [app/csd/CARDDEMO.CSD:306-488], [app/jcl/CBADMCDJ.jcl:147-157]. |
| At least 13 CICS files are defined. | Counting lines that start with `DEFINE FILE`, ignoring indentation and case, confirms eight file resources in the CSD and none in the job's definition deck [app/csd/CARDDEMO.CSD:1-98], [app/jcl/CBADMCDJ.jcl:44-159]. These are counts of definitions, not DDs, programs, datasets or runtime uses. See [Part 15’s unresolved CSV reconciliation](#15-gaps-and-validation-backlog). |
| Programs use CICS LINK and HANDLE CONDITION. | The [CICS LINK/START and HANDLE CONDITION queries](#2-languages-and-adapters) find neither. Source has [`XCTL` from UNIT-0011](call-edges.csv) and `HANDLE ABEND` instead [app/cbl/COACTUPC.cbl:956-959], [app/cbl/COACTUPC.cbl:862-864]. |
| `CEESECS`, `CEEDATE` and `CEECBLDY` are used. | The [vendor-routine and CEE definition queries](#2-languages-and-adapters) show calls only to [`CEEDAYS` and `CEE3ABD`](call-edges.csv) [app/cbl/CSUTLDTC.cbl:116], [app/cbl/CBTRN02C.cbl:711], with no matching routine source. |
| The communication area is 1,024 bytes. | The shared layout totals 160 bytes; a calling program may append state, as in the 2,000-byte account update return ([WF-015/9](workflows.csv)) [app/cpy/COCOM01Y.cpy:19-44], [app/cbl/COACTUPC.cbl:850], [app/cbl/COACTUPC.cbl:1010-1018]. |
| Online report requests run the statement program `CBSTM03A`. | The generated job [invokes `TRANREPT`, which runs `CBTRN03C`](call-edges.csv); `CREASTMT` invokes `CBSTM03A` for statements ([WF-003/3 and WF-001/51](workflows.csv)) [app/cbl/CORPT00C.cbl:84-94], [app/proc/TRANREPT.prc:57], [app/jcl/CREASTMT.JCL:79-96]. |
| Statements are written to generation data groups. | The statement outputs are ordinary dataset names; the report proc writes a generation (compare the outputs in [WF-001/51 and WF-003/3](workflows.csv)) [app/jcl/CREASTMT.JCL:87-96], [app/proc/TRANREPT.prc:74-78]. |
| `CBACT01C`, `CBACT02C` and `CBACT03C` load the master files. | Each opens its named file for input only ([WF-008/1, WF-009/1 and WF-011/1](workflows.csv)) [app/cbl/CBACT01C.cbl:135], [app/cbl/CBACT02C.cbl:120], [app/cbl/CBACT03C.cbl:120]. |
| `CLOSEFIL` and `OPENFIL` execute `IEFBR14` [README.md:247-252]. | Both [invoke `SDSF`](call-edges.csv) [app/jcl/CLOSEFIL.jcl:22], [app/jcl/OPENFIL.jcl:22]. |
| RACF is used [README.md:37]. | The [RACF query](#2-languages-and-adapters) finds no application-source calls and only negative catalogue attributes; the deployed security manager is not established ([GAP-0166](gaps.csv)) [app/catlg/LISTCAT.txt:43]. |
| The README lists Db2 and IMS as features planned for upcoming releases [README.md:283-290]. | The [relational SQL and IMS queries](#2-languages-and-adapters) find no matches in base source or the catalogue. The diagram page named IMS [diagrams/CARDDEMO-DataModel.drawio:1] and the PostgreSQL module in the Micro Focus variant (`samples/m2/mf/CardDemo_runtime.zip!xa/ESPGSQLXA64.so`) are leads, not evidence of a database in the base. |
| Enterprise COBOL, z/OS, Language Environment and JES identify the deployed base stack. | COBOL and the internal-reader path are evidenced, and Language Environment attribution is inferred. The base compiler and options ([GAP-0165](gaps.csv)), deployed z/OS and CICS releases ([GAP-0240](gaps.csv)), and JES binding and execution ([GAP-0168](gaps.csv)) are not established ([technology queries](#2-languages-and-adapters)) [samples/proc/BUILDBAT.prc:24-35], [app/catlg/LISTCAT.txt:13], [app/csd/CARDDEMO.CSD:499-503]. |
