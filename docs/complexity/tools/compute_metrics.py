#!/usr/bin/env python3
"""Measure CardDemo source and rate it using complexity model v2.2.

Run from the repository root using the guarded procedure in assessment.md.
After python3 docs/complexity/tools/compute_metrics.py, use either:

    metrics --pass {1,2} --evidence PATH --write CSV,...
    score --evidence PATH --read CSV,... --write CSV,... --snapshot ID --run-date YYYY-MM-DD

Use exact comma-separated CSV basenames. Pass only authorized output basenames
in --write, which must be nonempty. Pass 1 reads evidence only; pass 2 also uses
the completed gaps.csv and dead-code.csv ledgers. Score uses evidence and the
registers listed in --read; use --read '' when no register is available. ID is
the full Git hash, with optional +local. In both modes, standard output contains
one published<TAB>basename receipt per successful publication, in --write order.
Record those receipts even on nonzero exit; never mark an unreported file
complete. Diagnostics go to standard error. Import the CSV registers as text,
not as formulas; legal member names may start with @.

ZIP evidence is read in memory. No source, control deck, or vendor executable is run.
Normalized statements, COPY and PROC expansion, JCL substitution, and COBOL flow
analysis have work limits. A limit keeps the unit's own line count and leaves
affected measures unknown; the diagnostic identifies the scope for the gap ledger.

All adapters are static scripts. Count nonblank physical code lines once.
COBOL uses columns 8–72, omits records marked * or / in column 7 and excludes
unquoted *> inline comments. A continuation that contributes code counts as its
own physical record even when its text is folded. JCL and procs omit //* comments
and comments in instream control statements; literal DD data follows its deck
rules. BMS omits * in column 1 and counts continuation lines. CICS definitions
and standalone control members omit column-1 * and /* ... */ comments. Include
expanded procedure COPY text in flow and friction, not in the unit's own line
count. Count generated job text in its COBOL host, not in the job itself.

V(G) starts at 1 per unit and per reported paragraph. Add 1 for each IF (none
for ELSE), each EVALUATE WHEN except WHEN OTHER, each UNTIL or TIMES in a looping
PERFORM (including each UNTIL after AFTER, none for a plain PERFORM), and each
AND or OR in a condition. Add 1 for each recognized AT END, INVALID KEY,
ON SIZE ERROR, ON OVERFLOW or ON EXCEPTION (none for their NOT forms), and for
each SEARCH WHEN. A plain GO TO adds none; GO TO DEPENDING ON adds 1 per written
target, and an altered GO TO adds 1 per distinct possible target after the first.
Add 1 per CICS handler label registered, none for cancellation. JCL/proc
V(G) is 1 plus the IF and COND decisions in the expanded step graph; the same
JOB condition evaluated after multiple steps counts once. Utility-control IF
and COND are not JCL decisions.

COBOL vg_floor starts at 1. Add one per graph-reachable variable-dependent IF,
one per looping PERFORM with a reachable variable-dependent test, and one per
reachable non-default EVALUATE body selected by a variable-dependent test.
Adjacent WHENs sharing one body count once. Exclude logical operators, handler
phrases, constant-only conditions, unreachable decisions and decisions reached
only through a widened TIMES tail.

For COBOL ev(G), reduce single-entry, single-exit IF, EVALUATE, inline PERFORM
and backward-GO TO regions from the inside out; ev(G) is 1 plus the decisions
that remain. Mid-region entry or an early jump can prevent reduction; program
termination alone does not. A jump to the last paragraph of its own performed
range is treated as unstructured, so ev(G) can be high and never supplies a
rating floor. JCL/proc ev(G) is 1 because JCL cannot jump. Measured COBOL values
from this static keyword/graph adapter are INFERRED, not compiler control-flow
graph measurements or evidence of execution.

Source bindings do not prove execution.
CICS data bindings use same-build definitions (a CSD, or an archive's own file
table joined to its cluster catalogue) and conservative literal proof. Metrics
reports unresolved bindings by source location, with registered GAP IDs in pass 2.
A deployment script in an archive names no dataset when it copies a data folder,
so each such copy counts in peer readiness as one reference that is not resolved.
"""

import argparse
from binascii import crc32
from bisect import bisect_right
from collections import Counter, defaultdict, deque
import csv
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, replace
from datetime import date
from functools import lru_cache
from io import BytesIO
from itertools import groupby
import json
from pathlib import Path, PurePosixPath
import os
import re
import shlex
import stat
from struct import Struct, error as StructError
import sys
from hashlib import sha256
from unicodedata import category
from urllib.parse import unquote
from zipfile import BadZipFile, ZIP_BZIP2, ZIP_DEFLATED, ZIP_LZMA, ZIP_STORED, ZipFile

try:
    import bz2
except ImportError:
    bz2 = None
try:
    import fcntl
except ImportError:
    fcntl = None
try:
    import lzma
except ImportError:
    lzma = None
try:
    import zlib
except ImportError:
    zlib = None


OUT = Path('docs/complexity')
COMMON = 'method label label_reason evidence gap_id'.split()
FRICTION = ('goto alter perform_thru redefines packed_binary odo inspect string '
            'unstring refmod dynamic_call handler').split()
READINESS = ('source_resolution static_constructs required_artifacts_present '
             'finding_confidence shared_object_visibility decisions_made').split()
HEADERS = {
    'units.csv': ('unit_id name unit_type language path line_start line_end component '
                  'active root_evidence dead_class lines_counted_in active_lines vg vg_floor '
                  'evg cognitive max_nesting avg_nesting density tier flag_nesting '
                  'flag_cognitive').split() + ['fr_' + k for k in FRICTION] + (
                  'friction_sum fan_in fan_out rank_vg rank_cognitive rank_density '
                  'copy_refs dsn_refs db_refs').split(),
    'paragraphs.csv': ('unit_id paragraph path line_start line_end included_from vg '
                       'nesting lines flag_vg flag_lines').split(),
    'call-edges.csv': ('from_unit to_unit kind target_state crosses_boundary '
                       'peer_readiness sites binding resolution').split(),
    'dimensions.csv': 'number name weight rating_low rating_high raw_metric range_reason'.split(),
    'score.csv': 'score_low score_high width status evidence_assessed'.split() + [
        k + suffix for k in READINESS for suffix in ('', '_resolved', '_applicable')
    ] + 'headline headline_status band snapshot_id run_date'.split(),
}
METRIC_FILES = frozenset(('units.csv', 'paragraphs.csv', 'call-edges.csv'))
SCORE_FILES = frozenset(('dimensions.csv', 'score.csv'))
INPUT_FIELDS = {
    'units.csv': HEADERS['units.csv'] + COMMON,
    'call-edges.csv': HEADERS['call-edges.csv'] + COMMON,
    'gaps.csv': ('gap_key item limits_dimensions limits_classifications band_effect').split() + COMMON,
    'workflows.csv': ('wf_id wf_kind entry step_order unit invokes inputs outputs successor step_name proc_path '
                      'occurrence gate_key gate_type gate_condition external_wait restart_point day_offset '
                      'state_key screen tran_current tran_next state_passed depth').split() + COMMON,
    'integrations.csv': ('int_id endpoint type object_kind d7_scope other_side_missing fragile_handoff owner '
                         'owning_unit mechanism direction layout_or_dataset outside_peers peer_readiness '
                         'schedule failure_handling').split() + COMMON,
    'dead-code.csv': ('row_kind dead_id class unit_id member language unit_class line_start line_end item_count '
                      'item_ranges lines net_lines basis_lines query query_result reference_state '
                      'contrary_reference pass classification').split() + COMMON,
    'backlog.csv': 'bl_id item kind signal_type unit_id occurrences resolver affects state'.split() + COMMON,
}
ROLES = {
    'cbl': 'program', 'jcl': 'job', 'proc': 'proc', 'cpy': 'copybook',
    'cpy-bms': 'copybook', 'bms': 'map', 'csd': 'CICS definition',
    'ctl': 'control member', 'catlg': 'catalogue', 'data': 'data',
}
LANGUAGES = {
    'program': 'COBOL', 'copybook': 'COBOL', 'job': 'JCL', 'proc': 'JCL',
    'map': 'BMS', 'CICS definition': 'CICS definitions', 'control member': 'Control statements',
}
UNITS = frozenset(('program', 'job', 'proc'))
EXTENSIONS = dict(zip(
    ('.cbl', '.cob', '.jcl', '.prc', '.proc', '.cpy', '.bms', '.csd', '.ctl'),
    ('program', 'program', 'job', 'proc', 'proc', 'copybook', 'map', 'CICS definition', 'control member'),
))
PLATFORM = frozenset(('CEEDAYS', 'CEE3ABD', 'IDCAMS', 'SORT', 'IEBGENER', 'IEFBR14',
                      'SDSF', 'DFHCSDUP', 'DFHAID', 'DFHBMSCA', 'INTRDR', 'INREADER'))
NAME = r'[A-Z0-9@$#][A-Z0-9@$#_-]*'
LITERAL = r"(?:'(?:[^'\n]|'')*'|\"(?:[^\"\n]|\"\")*\")"
GAP_ID = re.compile(r'GAP-\d{4,}')
JCL_INVOCATION_ROOTS = 'JCL invocation roots: '
STATEFUL_RETURN = 'RETURN with TRANSID and COMMAREA'
STATELESS_RETURN_SITE = 'RETURN without COMMAREA at '
MENU_TABLE_TRANSFER_SITE = 'literal-backed menu table at '


class AssessmentError(Exception):
    """A blocked input or unsafe operation; diagnostic text contains no records."""


def warn(message):
    print(message, file=sys.stderr)


def fields(value):
    return tuple(x for x in value.split(';') if x)


def joined(values):
    return ';'.join(str(value) for value in values)


def require_safe_filesystem():
    """Fail closed when the host cannot pin directories or reject symlinks."""
    flags = ('O_DIRECTORY', 'O_NOFOLLOW', 'O_NONBLOCK')
    dir_fd = getattr(os, 'supports_dir_fd', ())
    follow = getattr(os, 'supports_follow_symlinks', ())
    if (not all(hasattr(os, flag) for flag in flags)
            or not all(operation in dir_fd for operation in (os.open, os.stat, os.unlink, os.rename))
            or os.stat not in follow or os.scandir not in getattr(os, 'supports_fd', ())):
        raise AssessmentError('Safe filesystem access unavailable: require O_DIRECTORY, O_NOFOLLOW, '
                              'O_NONBLOCK and descriptor-relative open, stat, scandir, unlink and rename')


@contextmanager
def open_directory(path):
    """Pin a directory reached without following any symlink."""
    absolute = path.absolute()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    if '..' in absolute.parts:
        raise AssessmentError('parent traversal is not allowed')
    with ExitStack() as stack:
        directory = os.open(absolute.anchor, flags)
        stack.callback(os.close, directory)
        for part in absolute.parts[1:]:
            directory = os.open(part, flags, dir_fd=directory)
            stack.callback(os.close, directory)
        yield directory


def regular_entry(directory, name):
    entry = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if not stat.S_ISREG(entry.st_mode):
        raise AssessmentError('not a regular file')
    return entry


def open_regular_at(directory, name, flags=os.O_RDONLY):
    # Do not open a device or FIFO observed at the leaf. Check the opened inode
    # as well: even a pinned parent does not freeze its directory entries.
    entry = regular_entry(directory, name)
    fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(opened, entry):
            raise AssessmentError('file changed during admission')
    except BaseException:
        os.close(fd)
        raise
    return fd


def open_regular(path, mode, **options):
    """Open regular evidence or a register for reading only."""
    if mode not in ('r', 'rb'):
        raise ValueError('open_regular accepts only read modes')
    if not path.name or path.name == '..':
        raise AssessmentError('invalid file path')

    def opener(name, flags):
        leaf = Path(name)
        with open_directory(leaf.parent) as directory:
            return open_regular_at(directory, leaf.name, flags)

    return open(path, mode, opener=opener, **options)


def regular_open_failure(directory, name):
    try:
        os.close(open_regular_at(directory, name))
    except AssessmentError as exc:
        return str(exc)
    except OSError as exc:
        return type(exc).__name__
    return ''


def names(value, allowed, *, empty=False):
    parts = value.split(',') if value else []
    if not parts and not empty:
        raise argparse.ArgumentTypeError('select at least one CSV basename')
    seen = set()
    for position, name in enumerate(parts, 1):
        if name not in allowed:
            raise argparse.ArgumentTypeError(f'item {position}: invalid CSV basename')
        if name in seen:
            raise argparse.ArgumentTypeError(f'item {position}: duplicate CSV basename')
        seen.add(name)
    return parts


UNIT_ID = re.compile(r'UNIT-[0-9]{4,}')
WORKFLOW_ID = re.compile(r'WF-[0-9]{3,}')
STEP_ID = r'[1-9][0-9]*'
STATE_ID = r'S-(?:0[1-9]|[1-9][0-9]+)'
WORKFLOW_ROW_FIELDS = ('wf_id', 'wf_kind', 'step_order', 'state_key', 'entry', 'unit', 'invokes', 'proc_path')
INTEGRATION_UNKNOWNS = ('direction', 'layout_or_dataset', 'outside_peers', 'peer_readiness', 'schedule', 'failure_handling')
EDGE_SITE_FIELDS = ('sites', 'binding', 'resolution')
SIGNAL_TYPES = ('rounded-or-fixed-point-arithmetic', 'date-and-calendar-logic',
                'hard-coded-constants', 'collation-or-bit-level-logic')
SITE_ID = re.compile(r'[^;\r\n]+:[1-9][0-9]*(?:-[1-9][0-9]*)?(?:#[1-9][0-9]*)?')
DEAD_CLASSES = ('DEAD-CONFIRMED', 'DEAD-LIKELY', 'POSSIBLY-LIVE')
DEAD_OPEN_STATES = ('dynamic-only', 'missing-definition')
DEAD_UNREFERENCED_STATES = ('none', *DEAD_OPEN_STATES)
DEAD_WHOLE_RULES = {
    'unreferenced program': (('program',), DEAD_UNREFERENCED_STATES),
    'unreferenced job': (('job',), DEAD_UNREFERENCED_STATES),
    'unreferenced proc': (('proc',), DEAD_UNREFERENCED_STATES),
    'unreferenced control deck': (('control member',), ('none',)),
    'unreferenced job, proc or control deck': (('job', 'proc', 'control member'), DEAD_UNREFERENCED_STATES),
    'unreferenced copybook': (('copybook',), ('none',)),
    'unreferenced copybook or include': (('copybook',), ('none',)),
    'unit reachable only from dead units': (UNITS, ('dead-only',)),
    'unit or copybook reachable only from dead units': ((*UNITS, 'copybook'), ('dead-only',)),
}
DEAD_FINDING_RULES = {
    **DEAD_WHOLE_RULES,
    'unreachable paragraph or section': (('program', 'copybook'), ('none', 'dead-only', 'range-end-only')),
    'branch on a literal constant': (('program', 'copybook'), ('none',)),
    'unreferenced data item': (('program', 'copybook'), ('none', 'dead-only')),
    'data item never referenced': (('program', 'copybook'), ('none', 'dead-only')),
    'commented-out code block': (LANGUAGES, ('', 'none')),
    'jcl step always skipped': (('job', 'proc'), ('none',)),
    'dataset written and never read': (('dataset',), ('one-direction',)),
    'dataset read and never written': (('dataset',), ('one-direction',)),
    'dataset written and never read, or read and never written': (('dataset',), ('one-direction',)),
}
DEAD_REFERENCE_STATES = frozenset(state for _, states in DEAD_FINDING_RULES.values() for state in states)
REGISTER_IDENTITIES = {
    'units.csv': {'unit_id'}, 'call-edges.csv': {'from_unit', 'to_unit', 'kind'},
    'gaps.csv': {'gap_id', 'gap_key'}, 'workflows.csv': {'wf_id', 'step_order'},
    'integrations.csv': {'int_id'}, 'dead-code.csv': {'dead_id', 'row_kind'},
    'backlog.csv': {'bl_id'},
}


@dataclass
class RegisterIssue:
    columns: tuple[str, ...]
    message: str
    row: dict | None = None
    summary: str = ''
    missing_roster: str = ''


def register_list(value):
    return value.split(';') if value else []


def valid_count(value, *, minimum=0):
    if not re.fullmatch(r'[0-9]+', value):
        return False
    try:
        return int(value) >= minimum
    except ValueError:
        return False


def scoped_gap_key(value):
    """Check each component of a published key without normalizing the lookup spelling."""
    prefix, _, rest = value.partition(':')
    kind, _, identity = rest.partition(':')
    if prefix != 'KEY' or not re.fullmatch(r'[A-Za-z0-9-]+', kind):
        return False
    scope, _, name = identity.rpartition(':')
    side, _, path = scope.partition(':')
    if scope == 'OUTSIDE' or (kind == 'score-input' and scope == f'ASSESSMENT:{OUT.as_posix()}') or (
            side in ('INSIDE', 'OUTSIDE', UNATTRIBUTED)
            and canonical_job_path(path, legacy=kind == 'submit-jcl' and side == 'OUTSIDE')):
        return canonical_sql_name(name) if kind == 'sql-table' else canonical_identity(name)
    caller, site = gap_site_parts(identity)
    if not site:
        return False
    if caller.startswith('TRAN:'):
        return endpoint_kind(caller) == 'TRAN'
    if kind in ('cics-file', 'cics-map'):
        origin, _, ordinal = caller.rpartition('#')
        if re.fullmatch(r'(?:[2-9]|[1-9][0-9]+)', ordinal):
            caller = origin
    side, _, path = caller.partition(':')
    return bool(UNIT_ID.fullmatch(caller) or side in ('INSIDE', 'OUTSIDE', UNATTRIBUTED)
                and canonical_job_path(path))


def gap_site_parts(identity):
    """Separate a caller from its physical site chain, whose paths escape @."""
    if identity.startswith('TRAN:'):
        # The transaction atom can contain @. Its final @ before the first
        # site's line number is the caller/site separator.
        _, _, rest = identity.partition(':')
        path, _, rest = rest.partition(':')
        transaction_and_path, colon, rest = rest.partition(':')
        transaction, at, site_path = transaction_and_path.rpartition('@')
        caller, site = f'TRAN:{path}:{transaction}', site_path + colon + rest
    else:
        caller, at, site = identity.partition('@')
    return (caller, site) if at and canonical_site(site) else ('', '')


def gap_dimension_token(value):
    return re.fullmatch(r'(?:D|dimension\s+)?(10|[1-9])', value.strip(), re.I)


def readiness_token(value):
    return re.fullmatch(r'(?:readiness[ :_-]*|r)([1-6])', value.strip(), re.I)


def valid_gap_classification(value):
    value = value.strip()
    # Reserve the readiness prefix for category tokens, not prose fallbacks.
    if re.match(r'readiness|r[ :_-]*(?:[0-9]|(?:zero|one|two|three|four|five|six|seven|eight|nine|ten)\b)',
                value, re.I):
        return bool(readiness_token(value))
    # Other classifications include prose such as "cluster peer readiness" and "D10 count audit".
    return gap_prose(value) and bool(re.fullmatch(r"[A-Za-z][\w /,():.'&-]*", value))


def gap_prose(value):
    return bool(re.search(r'[A-Za-z]', value)) and value.strip().casefold() not in ('unknown', 'n/a', 'none')


GAP_LOCATOR = re.compile(r'([^:]+):([1-9][0-9]*)(?:-([1-9][0-9]*))?(?:#[1-9][0-9]*)?')
GAP_PYTHON = r'python(?:3|\s+3)(?:\.[0-9]+)*'
GAP_SEARCH_SCOPE = re.compile(
    r'\b(?:evidence\.txt|evidence (?:set|inventory)|(?:readable )?(?:checkout|repository|inventory)'
    r'|app|samples|diagrams|README\.md|(?:both )?archives?)\b', re.I)


def gap_source_path(path):
    container, *members = path.split('!')
    return evidence_path_allowed(container) and all(safe_relative(member) for member in members)


def gap_search_command(clause):
    command = clause.split(maxsplit=1)
    if len(command) != 2 or command[0] not in ('rg', 'grep', 'find', 'git', 'test'):
        return False
    tool, arguments = command
    try:
        operands = [arg for arg in shlex.split(arguments) if not arg.startswith('-')]
    except ValueError:
        return False

    def scoped(arg):
        return arg == '.' or (gap_source_path(normalize_evidence_path(arg.rstrip('/')))
                              and ('/' in arg or GAP_SEARCH_SCOPE.fullmatch(arg)))

    if tool in ('rg', 'grep'):
        return len(operands) >= 2 and bool(operands[0]) and scoped(operands[-1])
    if tool == 'find':
        return bool(operands and scoped(operands[0]) and re.search(r'\s-(?:name|iname|path|type)\s', clause))
    if tool == 'git':
        return len(operands) >= 2 and operands[0] == 'ls-files' and scoped(operands[-1])
    return (len(operands) == 1 and re.fullmatch(r'-[efr]\s+.+', arguments) is not None
            and operands[0].startswith('docs/complexity/') and PurePosixPath(operands[0]).name in INPUT_FIELDS
            and safe_relative(operands[0]))


def gap_query_evidence(clause, following_scope):
    # A member lookup supplies archive and member scope even when no source lines exist.
    archive = re.fullmatch(
        rf'{GAP_PYTHON}\s+zipfile\s+(?:exact\s+)?member\s+(?:lookup|read)'
        r'(?:\s+and\s+UTF-8\s+text\s+check)?\s*:?\s+(.+?\.zip![^:]+?)'
        r'(?:\s*:\s*.+|\s+is\s+.+)?', clause, re.I)
    if archive and gap_source_path(normalize_evidence_path(archive[1])):
        return True
    # The allowlist or have check is against the current assessment's named register,
    # not evidence about an application source file.
    score_command = (rf'(?:(?:{GAP_PYTHON}\s+)?(?:[\w./-]*/)?compute_metrics\.py\s+)?score\b'
                     r'|(?:bash\s+)?(?:guarded\s+)?have\b|guarded\b')
    if (re.match(score_command, clause, re.I)
            and re.search(r'(?i)(?:--read\b|\bread[- ]set\b|\ballowlist\b|\bhave\s+)', clause)
            and any(re.search(rf'(?<![\w.-]){re.escape(name)}(?![\w.-])', clause) for name in INPUT_FIELDS)):
        return True
    search = re.match(
        rf'{GAP_PYTHON}\s+(?:(?P<enumeration>Path\.name\s+inventory|csv\.DictReader)'
        r'|re\.(?:I|search|findall|fullmatch)|(?:case-insensitive\s+)?(?:exact[- ]name|whole[- ]name)'
        r'(?:\s+(?:search|lookup))?)\s+', clause, re.I)
    if search:
        query = clause[search.end():]
        scope = re.search(r'(?i)\b(?:(?:over|in|against|across|under|of)\s+|scope\s*[:=]\s*)', query)
        if (scope and GAP_SEARCH_SCOPE.search(query, scope.end())
                and (scope.start() or search['enumeration'])):
            return True
        if query and following_scope:
            return True
    return gap_search_command(clause)


def valid_gap_evidence(value, evidence_line_count=None):
    """Recognize provenance without executing commands from the ledger."""
    following_scope = False
    for part in reversed(register_list(value)):
        clause = part.strip()
        locator = clause[1:-1] if clause.startswith('[') and clause.endswith(']') else clause
        if span := locator_span(normalize_evidence_path(locator)):
            path, _, last = span
            if gap_source_path(path) and (evidence_line_count is None or last <= evidence_line_count(path)):
                return True
        if gap_query_evidence(clause, following_scope):
            return True
        if scope := re.match(r'(?i)(?:scope\s*[:=]|inventory\s+evidence\.txt\s*:)', clause):
            following_scope |= bool(GAP_SEARCH_SCOPE.search(clause, scope.end()))
    return False


def endpoint_kind(value):
    if UNIT_ID.fullmatch(value):
        return 'UNIT'
    if GAP_ID.fullmatch(value):
        return 'GAP'
    kind, _, location = value.partition(':')
    if kind == 'PLATFORM' and re.fullmatch(NAME, location):
        return kind
    if kind == 'TRAN':
        location, _, transaction = location.rpartition(':')
        if canonical_path(location) and (re.fullmatch(NAME, transaction) or REDACTED_IDENTITY.search(transaction)
                                         and canonical_identity(transaction)):
            return kind
    if kind == 'OUTSIDE' and canonical_job_path(location):
        return kind
    return ''


def valid_endpoint(value, allowed=('UNIT', 'GAP', 'PLATFORM', 'OUTSIDE', 'TRAN')):
    return endpoint_kind(value) in allowed


def valid_ref(column, ref):
    name, separator, metadata = ref.partition('=')
    if not separator:
        return False
    states = ('resolved', 'present', 'missing', 'platform', 'unknown', 'candidate')
    if column == 'copy_refs':
        return canonical_identity(name) and metadata in states
    status, at, site = metadata.partition('@')
    state, _, binding = status.partition(':')
    if state not in states or binding not in ('literal', 'symbolic') or at and not canonical_site(site):
        return False
    if column == 'db_refs':
        return bool(at) if name == SQL_STATEMENT else canonical_sql_name(name)
    return canonical_identity(name) or binding == 'symbolic' and canonical_dataset_site(name)


def validate_register_row(name, row, seen, missing, *, score=True, evidence_line_count=None):
    """Yield affected columns and safe diagnostics; blanks are checked by grain."""
    def check(column, predicate, description, *, optional=False):
        value = row[column]
        if (value or not optional) and not predicate(value):
            yield (column,), description

    def enum(column, allowed, *, optional=False):
        yield from check(column, allowed.__contains__, 'invalid enum', optional=optional)

    def count(column, minimum=0, *, optional=True):
        yield from check(column, lambda value: valid_count(value, minimum=minimum),
                         'expected a nonnegative integer' if minimum == 0 else 'expected a positive integer',
                         optional=optional)

    def items(column, predicate):
        yield from check(column, lambda value: all(predicate(x) for x in register_list(value)),
                         'invalid list item', optional=True)

    def align(columns, *, nonempty=False):
        columns = tuple(column for column in columns if column not in missing)
        values = [register_list(row[column]) for column in columns]
        if values and (len({len(items) for items in values}) != 1 or nonempty and not values[0]
                       or any('' in items for items in values)):
            yield columns, 'unaligned lists or missing list item'

    def positional(column, arity, predicate, *, unknown=False):
        slots = row[column].split(';') if arity or row[column] else []
        if len(slots) != arity:
            yield (column,), f'expected {arity} aligned slots, found {len(slots)}'
            return
        has_gap = any(GAP_ID.fullmatch(value) for value in register_list(row['gap_id']))
        for position, value in enumerate(slots, 1):
            if not value:
                if not unknown or not has_gap:
                    reason = 'unknown slot requires a GAP ID' if unknown else 'required slot is blank'
                    yield (column,), f'item {position}: {reason}'
            elif not predicate(value):
                yield (column,), f'item {position}: invalid slot value'

    def identity(*columns, optional=False):
        key = tuple(row[column] for column in columns)
        if any(not value for value in key):
            if not optional:
                yield columns, 'missing identity'
            return
        entries = seen.setdefault(columns, set())
        if key in entries:
            yield columns, 'duplicate identity'
        entries.add(key)

    yield from enum('label', ('CONFIRMED', 'INFERRED', 'ASSUMED', 'REQUIRES-SME'))
    yield from enum('method', ('parser', 'cfg', 'script', 'manual'))
    if name != 'gaps.csv':
        yield from items('gap_id', lambda value: GAP_ID.fullmatch(value)
                         or name in ('units.csv', 'call-edges.csv') and scoped_gap_key(value))

    if name == 'units.csv':
        yield from check('unit_id', UNIT_ID.fullmatch, 'invalid UNIT ID')
        yield from identity('unit_id')
        yield from enum('unit_type', ('program', 'job', 'proc'))
        yield from enum('language', ('COBOL', 'JCL'))
        yield from enum('active', ('yes', 'no'))
        yield from items('root_evidence', ('confirmed-transaction', 'confirmed-scheduler', 'active-submission',
                                           'documented-daily', 'documented-setup').__contains__)
        yield from check('name', canonical_identity, 'invalid unit name')
        yield from check('path', canonical_path, 'invalid unit path')
        yield from check('component', str.strip, 'required unit field is blank')
        yield from enum('dead_class', DEAD_CLASSES, optional=True)
        yield from enum('tier', ('Low', 'Medium', 'High', 'Very high'), optional=True)
        for column in ('flag_nesting', 'flag_cognitive'):
            yield from enum(column, ('yes', 'no'), optional=True)
        for column in ('line_start', 'line_end', 'vg', 'vg_floor', 'evg', 'rank_vg', 'rank_cognitive', 'rank_density'):
            yield from count(column, 1)
        for column in ('active_lines', 'cognitive', 'max_nesting', 'friction_sum', 'fan_in', 'fan_out',
                       *('fr_' + key for key in FRICTION)):
            yield from count(column, optional=not (column in ('fan_in', 'fan_out') and bool(row['vg'])))
        for column in ('avg_nesting', 'density'):
            yield from check(column, lambda value: re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', value),
                             'expected a nonnegative decimal', optional=True)
        yield from check('lines_counted_in', UNIT_ID.fullmatch, 'invalid UNIT ID', optional=True)
        for column in ('copy_refs', 'dsn_refs', 'db_refs'):
            yield from items(column, lambda ref: valid_ref(column, ref))
            names_ = []
            for ref in register_list(row[column]):
                identifier, _, metadata = ref.partition('=')
                if column == 'db_refs' and identifier == SQL_STATEMENT:
                    identifier += '@' + metadata.partition('@')[2]
                names_.append(identifier)
            if len(set(names_)) != len(names_):
                yield (column,), 'duplicate reference'
    elif name == 'call-edges.csv':
        yield from identity('from_unit', 'to_unit', 'kind')
        yield from check('from_unit', lambda value: valid_endpoint(value, ('UNIT', 'OUTSIDE', 'TRAN')),
                         'invalid origin endpoint ID')
        yield from check('to_unit', lambda value: valid_endpoint(value) or scoped_gap_key(value),
                         'invalid target endpoint ID')
        yield from enum('kind', ('call', 'xctl', 'entry', 'exec-pgm', 'exec-proc', 'submit-jcl', 'return-transid'))
        yield from enum('target_state', ('present', 'missing', 'platform', 'unknown'))
        yield from enum('crosses_boundary', ('yes', 'no'))
        yield from check('peer_readiness', valid_peer_readiness, 'invalid peer readiness', optional=True)
        states = {'UNIT': ('present',), 'TRAN': ('present',), 'OUTSIDE': ('present', 'missing'),
                  'GAP': ('missing', 'unknown'), 'PLATFORM': ('platform',)}
        if (kind := endpoint_kind(row['to_unit'])) in states and row['target_state'] not in states[kind]:
            yield ('to_unit', 'target_state'), 'target state contradicts the endpoint kind'
        yield from align(EDGE_SITE_FIELDS, nonempty=True)
        for position, (site, binding, resolution) in enumerate(zip(*(register_list(row[column])
                                                                 for column in EDGE_SITE_FIELDS)), 1):
            if faults := edge_site_faults(site, binding, resolution, evidence_line_count):
                yield faults, f'item {position}: invalid site or binding/resolution pair'
    elif name == 'gaps.csv':
        yield from check('gap_id', GAP_ID.fullmatch, 'invalid GAP ID')
        yield from identity('gap_id')
        yield from check('gap_key', scoped_gap_key, 'invalid scoped gap key', optional=True)
        yield from identity('gap_key', optional=True)
        if score:
            yield from check('item', gap_prose, 'required gap item is blank or unspecified')
            yield from items('limits_dimensions', gap_dimension_token)
            yield from items('limits_classifications', valid_gap_classification)
            yield from check('band_effect', gap_prose, 'required band effect or reason for no dimension limit is absent')
            if (not row['limits_classifications'] and 'limits_classifications' not in missing
                    and not gap_prose(row['label_reason'])):
                yield ('limits_classifications',), 'missing classification limit or explanation'
            if row['label'] == 'INFERRED':
                yield from check('label_reason', gap_prose, 'inferred gap requires a reason')
            yield from check('evidence', lambda value: valid_gap_evidence(value, evidence_line_count),
                             'expected an evidence locator or reproducible tool/query with scope')
    elif name == 'workflows.csv':
        yield from check('wf_id', WORKFLOW_ID.fullmatch, 'invalid workflow ID')
        yield from enum('wf_kind', ('documented-batch', 'submitted-batch', 'single-job', 'online'))
        online = row['wf_kind'] == 'online'
        entry_kinds = ('TRAN',) if online else ('UNIT', 'GAP', 'OUTSIDE')
        yield from check('entry', lambda value: valid_endpoint(value, entry_kinds), 'invalid workflow entry')
        yield from check('unit', lambda value: valid_endpoint(value, ('UNIT', 'GAP', 'OUTSIDE')),
                         'invalid workflow unit')
        yield from items('invokes', valid_endpoint)
        yield from items('proc_path', lambda value: all(re.fullmatch(NAME, part, re.I)
                                                      for part in value.split('/')))
        yield from check('step_order', lambda value: re.fullmatch(STEP_ID, value),
                         'invalid workflow step ID; expected a positive integer')
        destination = STATE_ID if online else STEP_ID
        yield from items('successor', lambda value: GAP_ID.fullmatch(value) or value == 'END'
                         or re.fullmatch(rf'WF-[0-9]{{3,}}/{destination}', value))
        yield from check('state_key', lambda value: re.fullmatch(STATE_ID, value) if online else not value,
                         'expected an online S-nn state ID' if online else 'batch step cannot carry an online state ID')
        yield from check('occurrence', lambda value: re.fullmatch(r'[1-9][0-9]*(?:\.[1-9][0-9]*)*', value),
                         'invalid occurrence', optional=True)
        yield from items('gate_key', SITE_ID.fullmatch)
        if 'gate_key' not in missing:
            gates = len(register_list(row['gate_key']))
            yield from positional('gate_type', gates, ('IF', 'COND', 'WAIT', 'CROSS-DAY').__contains__)
            yield from positional('gate_condition', gates, str.strip, unknown=True)
        yield from enum('restart_point', ('yes', 'no'), optional=True)
        yield from check('day_offset', lambda value: valid_count(value.removeprefix('+')) if not value.startswith('-')
                         else valid_count(value[1:]), 'expected an integer day offset', optional=True)
        yield from count('depth')
    elif name == 'integrations.csv':
        yield from check('int_id', lambda value: re.fullmatch(r'INT-[0-9]{4,}', value), 'invalid integration ID')
        yield from identity('int_id')
        yield from enum('type', ENDPOINT_TYPES | SHARED_TYPES)
        yield from check('endpoint', str.strip, 'required endpoint is blank')
        if row['type'] in ENDPOINT_TYPES:
            yield from check('d7_scope', ('confirmed', 'candidate').__contains__,
                             'endpoint scope must be confirmed or candidate')
        elif row['type'] in SHARED_TYPES:
            yield from enum('d7_scope', ('-',))
        yield from enum('other_side_missing', ('yes', 'no', 'unknown', '-'), optional=True)
        yield from enum('fragile_handoff', ('yes', 'no', 'unknown', 'candidate', 'proved', 'unproved', '-'), optional=True)
        owners = register_list(row['owning_unit'])
        if not owners:
            yield ('owning_unit',), 'required owning-unit list is empty'
            yield ('outside_peers',), 'cannot align peer slots without owning units'
        else:
            def owner(value):
                return valid_endpoint(value, ('UNIT', 'GAP'))

            def peer(value):
                return value == '-' or valid_endpoint(value, ('OUTSIDE', 'GAP'))

            def required_text(value):
                return value != '-' and bool(value.strip())

            yield from positional('owning_unit', len(owners), owner)
            yield from positional('mechanism', len(owners), required_text)
            yield from positional('evidence', len(owners), required_text)
            predicates = {'outside_peers': peer, 'peer_readiness': valid_peer_readiness,
                          'failure_handling': ('wired', 'fail-closed', 'unknown', '-').__contains__}
            for column in INTEGRATION_UNKNOWNS:
                yield from positional(column, len(owners), predicates.get(column, str.strip), unknown=True)
            mechanisms, peers = (row[column].split(';') for column in ('mechanism', 'outside_peers'))
            if len(owners) == len(mechanisms) == len(peers):
                positions = {}
                for position, (unit, mechanism, other) in enumerate(zip(owners, mechanisms, peers, strict=True), 1):
                    if not (owner(unit) and required_text(mechanism) and (not other or peer(other))):
                        continue
                    key = unit, mechanism.strip(), other
                    first = positions.setdefault(key, position)
                    if position != first:
                        yield ('mechanism',), f'item {position}: duplicate use key (also item {first})'
    elif name == 'dead-code.csv':
        kind = row['row_kind']
        yield from enum('row_kind', ('finding', 'basis', 'run'))
        yield from check('evidence', str.strip, 'required evidence is blank')
        finding_fields = ('dead_id', 'class', 'unit_id', 'member', 'line_start', 'line_end', 'item_count',
                          'item_ranges', 'lines', 'net_lines', 'reference_state', 'contrary_reference', 'classification')
        if kind == 'finding':
            forbidden = ('basis_lines', 'pass')
            yield from check('dead_id', lambda value: re.fullmatch(r'DEAD-[0-9]{4,}', value), 'invalid dead-code ID')
            yield from identity('dead_id')
            finding_class = row['class'].strip().lower()
            unit_class = row['unit_class']
            reference_state = row['reference_state']
            allowed_units, allowed_states = DEAD_FINDING_RULES.get(
                finding_class, ((*LANGUAGES, 'dataset'), DEAD_REFERENCE_STATES))
            yield from check('class', lambda value: value.strip().lower() in DEAD_FINDING_RULES, 'invalid finding class')
            yield from check('unit_class', allowed_units.__contains__, 'invalid unit class for finding class')
            yield from check('reference_state', allowed_states.__contains__, 'invalid reference state for finding class')
            yield from enum('classification', DEAD_CLASSES)
            if reference_state in allowed_states and row['classification'] in DEAD_CLASSES:
                if ((row['classification'] == 'POSSIBLY-LIVE') != (reference_state in DEAD_OPEN_STATES)
                        or reference_state in ('dead-only', 'range-end-only', 'one-direction')
                        and row['classification'] != 'DEAD-LIKELY'):
                    yield ('reference_state', 'classification'), 'reference state and classification are incompatible'
            if unit_class == 'dataset':
                forbidden += ('language',)
            elif unit_class in LANGUAGES and row['language'] != LANGUAGES[unit_class]:
                yield ('language',), 'language does not match unit class'
            yield from check('unit_id', UNIT_ID.fullmatch, 'invalid or missing UNIT ID', optional=unit_class not in UNITS)
            for column in ('member', 'query', 'query_result'):
                yield from check(column, str.strip, 'required finding field is blank')
            yield from count('item_count', 1, optional=False)
            yield from items('item_ranges', SITE_ID.fullmatch)
            if valid_count(row['item_count'], minimum=1):
                item_count = int(row['item_count'])
                if len(register_list(row['item_ranges'])) != item_count:
                    yield ('item_ranges', 'item_count'), 'expected one locator per item'
                if finding_class in DEAD_WHOLE_RULES and unit_class in UNITS and item_count != 1:
                    yield ('item_count',), 'expected one item for a whole-unit finding'
            start, end = row['line_start'], row['line_end']
            for column in ('line_start', 'line_end'):
                yield from count(column, 1)
            if bool(start) != bool(end) or (valid_count(start, minimum=1) and valid_count(end, minimum=1)
                                            and int(start) > int(end)):
                yield ('line_start', 'line_end'), 'expected a complete, ordered line range'
            for column in ('lines', 'net_lines'):
                yield from count(column, optional=False)
            if valid_count(row['lines']) and valid_count(row['net_lines']) and int(row['net_lines']) > int(row['lines']):
                yield ('net_lines', 'lines'), 'net line count exceeds the item line count'
        elif kind == 'basis':
            forbidden = (*finding_fields, 'pass')
            yield from identity('language', 'unit_class')
            yield from enum('unit_class', LANGUAGES)
            if row['unit_class'] in LANGUAGES and row['language'] != LANGUAGES[row['unit_class']]:
                yield ('language',), 'language does not match basis unit class'
            yield from count('basis_lines', optional=False)
        elif kind == 'run':
            forbidden = (*finding_fields, 'language', 'unit_class', 'basis_lines')
            yield from count('pass', 1, optional=False)
        else:
            forbidden = ()
        for column in forbidden:
            if row[column]:
                yield (column,), f'not allowed on a {kind} row'
    elif name == 'backlog.csv':
        yield from check('bl_id', lambda value: re.fullmatch(r'BL-[0-9]{4,}', value), 'invalid backlog ID')
        yield from identity('bl_id')
        yield from enum('kind', ('question', 'artifact', 'required-artifact', 'decision', 'platform-decision', 'signal'))
        yield from enum('resolver', ('artifact', 'SME', 'client'))
        yield from enum('state', ('open', 'resolved'))
        yield from check('item', str.strip, 'required item is blank')
        yield from check('affects', str.strip, 'required affects field is blank')
        yield from check('unit_id', UNIT_ID.fullmatch, 'invalid UNIT ID', optional=row['kind'] != 'signal')
        yield from count('occurrences', 1, optional=row['kind'] != 'signal')
        if row['kind'] == 'signal':
            yield from check('signal_type', SIGNAL_TYPES.__contains__, 'invalid signal type')
            sites = register_list(row['evidence'])
            if not sites or not all(SITE_ID.fullmatch(site) for site in sites):
                yield ('evidence',), 'signal requires an evidence locator for every occurrence'
            elif len(set(sites)) != len(sites):
                yield ('evidence',), 'duplicate signal evidence locator; distinguish statements on the same line by ordinal'
            if valid_count(row['occurrences'], minimum=1) and int(row['occurrences']) != len(sites):
                yield ('occurrences',), f'occurrence count does not match {len(sites)} evidence slots'


# Register budgets are independent. Provenance can be wide even when the tables are small.
MAX_REGISTER_BYTES = 4 * 1024 * 1024
MAX_REGISTER_RECORD_BYTES = 256 * 1024
MAX_REGISTER_COLUMNS = 64
MAX_REGISTER_ROWS = 8_192
MAX_REGISTER_ISSUES = 2_048


def register_records(stream, name):
    """Bound physical reads and logical records before the CSV parser allocates fields."""
    total = record_bytes = 0

    def lines():
        nonlocal total, record_bytes
        while text := stream.readline(MAX_REGISTER_RECORD_BYTES - record_bytes + 1):
            size = len(text.encode('utf-8'))
            total += size
            record_bytes += size
            if total > MAX_REGISTER_BYTES:
                raise AssessmentError(f'{name}: exceeds the register byte limit')
            if record_bytes > MAX_REGISTER_RECORD_BYTES:
                raise AssessmentError(f'{name}: exceeds the CSV record byte limit')
            yield text

    reader = csv.reader(lines(), strict=True)
    while True:
        record_bytes = 0
        try:
            row = next(reader, None)
        except (OSError, UnicodeError, csv.Error) as exc:
            raise AssessmentError(f'{name}: cannot read register at row {max(1, reader.line_num)} '
                                  f'({type(exc).__name__})') from None
        if row is None:
            return
        if len(row) > MAX_REGISTER_COLUMNS:
            raise AssessmentError(f'{name}: row {reader.line_num}, exceeds the column limit')
        yield reader.line_num, row


def read_register(name, *, issues=None, dead_basis=None, evidence_line_count=None):
    """Read a register; pass 2 returns admitted dead-code findings and their incomplete status."""
    dead_pass2 = name == 'dead-code.csv' and dead_basis is not None
    rejected = set()
    validation_issues = []
    issue_count = 0

    def account_issue():
        nonlocal issue_count
        issue_count += 1
        if issue_count > MAX_REGISTER_ISSUES:
            raise AssessmentError(f'{name}: exceeds the validation issue limit')

    try:
        stream = open_regular(OUT / name, 'r', encoding='utf-8', newline='')
    except (AssessmentError, OSError) as exc:
        reason = str(exc) if isinstance(exc, AssessmentError) else type(exc).__name__
        raise AssessmentError(f'{name}: cannot open register ({reason})') from None
    try:
        with stream:
            if os.fstat(stream.fileno()).st_size > MAX_REGISTER_BYTES:
                raise AssessmentError(f'{name}: exceeds the register byte limit')
            records = register_records(stream, name)
            _, header = next(records, (1, []))
            missing = set(INPUT_FIELDS[name]) - set(header)
            if len(header) != len(set(header)) or '' in header:
                raise AssessmentError(f'{name}: row 1, duplicate or blank header column')
            identity = REGISTER_IDENTITIES[name]
            if missing:
                message = f'{name}: row 1, missing columns: {", ".join(sorted(missing))}'
                if issues is None or missing & identity:
                    raise AssessmentError(message)
                account_issue()
                validation_issues.append(RegisterIssue(tuple(sorted(missing)), message))
            rows, seen = [], {}
            for position, (line, cells) in enumerate(records, 1):
                if position > MAX_REGISTER_ROWS:
                    raise AssessmentError(f'{name}: exceeds the register row limit')
                if not cells:
                    continue
                if len(cells) != len(header):
                    raise AssessmentError(f'{name}: row {line}, row width does not match header')
                row = dict(zip(header, cells, strict=True))
                row.update(dict.fromkeys(missing, ''))
                for columns, reason in validate_register_row(name, row, seen, missing, score=issues is not None,
                                                             evidence_line_count=evidence_line_count):
                    if missing.intersection(columns):
                        continue
                    message = f'{name}: row {line}, {"/".join(columns)}: {reason}'
                    local_reference = (name == 'call-edges.csv' and columns in (('from_unit',), ('to_unit',))
                                       or name == 'workflows.csv' and columns in (('wf_id',), ('step_order',)))
                    if dead_pass2:
                        account_issue()
                        rejected.add(id(row))
                        warn(message)
                    elif (issues is None or not local_reference
                          and (identity.intersection(columns) or reason in ('missing identity', 'duplicate identity'))):
                        raise AssessmentError(message)
                    else:
                        account_issue()
                        validation_issues.append(RegisterIssue(columns, message, row))
                rows.append(row)
            if name == 'dead-code.csv':
                runs = [row for row in rows if row['row_kind'] == 'run']
                invalid_run = len(runs) != 1 or id(runs[0]) in rejected
                if invalid_run:
                    message = f'{name}: requires exactly one valid run row'
                    if not dead_pass2:
                        raise AssessmentError(message)
                    warn(message)
                if dead_pass2:
                    findings = [row for row in rows if row['row_kind'] == 'finding']
                    finding_ids = Counter(row['dead_id'] for row in findings)
                    basis_keys = Counter((row['language'], row['unit_class']) for row in rows if row['row_kind'] == 'basis')
                    covered = {key for row in rows if row['row_kind'] == 'basis' and id(row) not in rejected
                               and basis_keys[key := (row['language'], row['unit_class'])] == 1}
                    for language, unit_class in sorted(dead_basis - covered):
                        warn(f'{name}: missing valid basis row for measured group {language}/{unit_class}')
                    for language, unit_class in sorted(covered - dead_basis):
                        warn(f'{name}: basis group {language}/{unit_class} is not in the measured inventory')
                    admitted = [row for row in findings if id(row) not in rejected and finding_ids[row['dead_id']] == 1]
                    # Run and basis rows are required even when there are no findings.
                    incomplete = invalid_run or covered != dead_basis or bool(rejected)
                    return admitted, incomplete
            if issues is not None:
                issues.extend(validation_issues)
            return rows
    except OSError as exc:
        raise AssessmentError(f'{name}: cannot read register ({type(exc).__name__})') from None


def require_safe_publication():
    dir_fd = getattr(os, 'supports_dir_fd', ())
    follow = getattr(os, 'supports_follow_symlinks', ())
    if (not all(op in dir_fd for op in (os.mkdir, os.rmdir, os.link)) or os.link not in follow
            or not all(hasattr(os, name) for name in ('fchmod', 'fchown', 'fsync', 'geteuid'))
            or not all(hasattr(fcntl, name) for name in ('flock', 'LOCK_EX', 'LOCK_UN'))):
        raise AssessmentError('Safe publication unavailable: require private directory staging, '
                              'descriptor-relative hard links and directory locking')


def output_entry(directory, name, *, display=None):
    try:
        entry = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
        raise AssessmentError(f'{display or name}: expected a regular, singly linked file')
    return entry


def output_state(entry):
    # atime changes on reads; ctime tracks changes such as chmod, chown and ACL updates.
    return (entry.st_dev, entry.st_ino, entry.st_mode, entry.st_nlink, entry.st_uid, entry.st_gid,
            entry.st_size, entry.st_mtime_ns, entry.st_ctime_ns)


def check_output(directory, name, fd, expected, *, display=None):
    entry = output_entry(directory, name, display=display)
    if entry is None or output_state(entry) != expected or output_state(os.fstat(fd)) != expected:
        raise AssessmentError(f'{display or name}: file changed during publication')


@contextmanager
def output_target(directory, name):
    """Keep the authorized destination pinned without modifying it."""
    entry = output_entry(directory, name)
    if entry is None:
        yield None
        return
    # Privilege to bypass permission bits is not permission to replace a read-only artifact.
    if not entry.st_mode & 0o222:
        raise AssessmentError(f'{name}: destination is not writable')
    fd = os.open(name, os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    try:
        check_output(directory, name, fd, output_state(entry))
        yield fd, entry
    finally:
        os.close(fd)


def remove_stage(directory, name):
    try:
        os.unlink(name, dir_fd=directory)
    except FileNotFoundError:
        pass


def remove_stage_directory(directory, name, original):
    try:
        if not os.path.samestat(original, os.stat(name, dir_fd=directory, follow_symlinks=False)):
            raise AssessmentError('staging directory changed during cleanup')
        os.rmdir(name, dir_fd=directory)
    except FileNotFoundError:
        pass


def private_directory(entry):
    return stat.S_ISDIR(entry.st_mode) and entry.st_uid == os.geteuid() and not entry.st_mode & 0o077


def stage_file(directory, cleanup):
    while True:
        name = f'.compute-metrics-{os.urandom(12).hex()}'
        try:
            os.mkdir(name, 0o700, dir_fd=directory)
        except FileExistsError:
            continue
        break
    original = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if not private_directory(original):
        raise AssessmentError('staging directory is not private')
    cleanup.callback(remove_stage_directory, directory, name, original)
    stage = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
    cleanup.callback(os.close, stage)
    current = os.fstat(stage)
    if not os.path.samestat(original, current) or not private_directory(current):
        raise AssessmentError('staging directory changed during open')

    temporary = 'register.csv'
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    fd = os.open(temporary, flags, 0o666, dir_fd=stage)
    cleanup.callback(os.close, fd)
    cleanup.callback(remove_stage, stage, temporary)
    return stage, temporary, fd


def write_register(name, rows, fd, previous):
    """Finish the staged CSV while keeping its inode pinned for publication."""
    with os.fdopen(fd, 'w', encoding='utf-8', newline='', closefd=False) as stream:
        writer = csv.DictWriter(stream, HEADERS[name] + COMMON, lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
        stream.flush()
        if previous is not None:
            staged = os.fstat(fd)
            if (staged.st_uid, staged.st_gid) != (previous.st_uid, previous.st_gid):
                os.fchown(fd, previous.st_uid, previous.st_gid)
            mode = stat.S_IMODE(previous.st_mode)
            os.fchmod(fd, mode)
            if stat.S_IMODE(os.fstat(fd).st_mode) != mode:
                raise AssessmentError(f'{name}: destination permissions could not be preserved')
        os.fsync(fd)
    return output_state(os.fstat(fd))


def publish_register(directory, name, target, rows):
    committed = False
    try:
        with ExitStack() as cleanup:
            stage, temporary, fd = stage_file(directory, cleanup)
            previous = None if target is None else target[1]
            staged = write_register(name, rows, fd, previous)
            fcntl.flock(directory, fcntl.LOCK_EX)
            try:
                with open_directory(OUT) as current:
                    if not os.path.samestat(os.fstat(directory), os.fstat(current)):
                        raise AssessmentError(f'{name}: output directory changed: {OUT}')
                if not private_directory(os.fstat(stage)):
                    raise AssessmentError(f'{name}: staging directory is not private')
                check_output(stage, temporary, fd, staged, display=name)
                if target is None:
                    # A link atomically claims a free name without overwriting any occupant.
                    try:
                        os.link(temporary, name, src_dir_fd=stage, dst_dir_fd=directory, follow_symlinks=False)
                    except FileExistsError:
                        raise AssessmentError(f'{name}: destination appeared during publication') from None
                else:
                    destination_fd, entry = target
                    check_output(directory, name, destination_fd, output_state(entry))
                    os.rename(temporary, name, src_dir_fd=stage, dst_dir_fd=directory)
                committed = True
            finally:
                fcntl.flock(directory, fcntl.LOCK_UN)
    except (AssessmentError, OSError) as exc:
        if not committed:
            raise
        cause = str(exc) if isinstance(exc, AssessmentError) else exc.strerror or type(exc).__name__
        warn(f'{name}: published but publication cleanup failed ({cause})')
        return False
    return True


@dataclass
class Source:
    path: str
    scope: str
    side: str
    role: str
    text: str | None = field(repr=False)
    language: str = ''
    _raw_member: str = field(default='', repr=False)
    _protected: re.Pattern | None = field(default=None, repr=False)
    _inventory_alias: bool = field(default=False, repr=False)

    @property
    def private_member(self):
        return self._raw_member or unquote(self.path.rsplit('!', 1)[-1])

    @property
    def member_name(self):
        if self._inventory_alias:
            return self.path
        return PurePosixPath(self.private_member).stem.upper()

    def publish_name(self, name):
        if self._inventory_alias and name == self.path:
            return name
        return encode_identity(name, protected=self._protected)

    @property
    def name(self):
        return self.publish_name(self.member_name)

    @property
    def key(self):
        return f'{self.side}:{self.path}'

    @property
    def lines(self):
        return self.text.splitlines() if self.text is not None else []


MAX_INVENTORY_BYTES = 4 * 1024 * 1024
MAX_INVENTORY_PATHS = 16_384
INVENTORY_LIMIT = 'The --evidence list has entries of unknown scope'
IDENTITY_DELIMITERS = frozenset('%!;:=,<>[]\\')
REDACTED_IDENTITY = re.compile(r'<redacted>~[0-9a-f]{24}')
JOB_SPAN_SUFFIX = re.compile(r'#job-([1-9][0-9]*)-([1-9][0-9]*)(?:-([1-9][0-9]*))?\Z')


def safe_relative(value):
    return bool(value and not value.startswith('/') and '\\' not in value
                and not any(p in ('', '.', '..') for p in value.split('/'))
                and not any(ord(c) < 32 or 127 <= ord(c) <= 159 or 0xD800 <= ord(c) <= 0xDFFF
                            for c in value))


def normalize_evidence_path(value):
    start = 0
    while value.startswith('./', start):
        start += 2
    return value[start:]


def encode_identity(value, *, path=False, sql_component=False, protected=None):
    """Encode one raw name or path, before adding any list or locator syntax."""
    reserved = IDENTITY_DELIMITERS | (frozenset('@#') if path else frozenset('/'))
    output = []
    leading = True
    display_shape = protected.sub('X', value) if protected and value.startswith('@') else value
    formula_markers = '+-' if re.fullmatch(NAME, display_shape, re.I) else '+-@'

    def append(text):
        nonlocal leading
        for char in text:
            if (char in reserved or char.isspace() or category(char) in ('Cc', 'Cf')
                    or leading and char in formula_markers
                    or sql_component and not (char.isascii() and (char.isalnum() or char in '_$'))):
                output.extend(f'%{byte:02X}' for byte in char.encode('utf-8'))
            else:
                output.append(char)
            leading = path and char == '/'

    start = 0
    if protected:
        for match in protected.finditer(value):
            append(value[start:match.start()])
            tag = sha256(match[0].encode('utf-8')).hexdigest()[:24]
            output.append(f'<redacted>~{tag}')
            leading = False
            start = match.end()
    append(value[start:])
    return ''.join(output)


def encode_locator(path, *, protected=None):
    return encode_identity(path, path=True, protected=protected)


def canonical_identity(value, *, path=False, sql_component=False):
    """Accept only the producer's escapes and reserved redaction marker."""
    if not value:
        return False
    comparable = REDACTED_IDENTITY.sub('X', value)
    try:
        decoded = unquote(comparable, errors='strict')
        return ((not path or safe_relative(decoded))
                and encode_identity(decoded, path=path, sql_component=sql_component) == comparable)
    except UnicodeError:
        return False


def canonical_path(path):
    """Check a published local or archive path without accessing the filesystem."""
    return all(canonical_identity(part, path=True) for part in path.split('!'))


def canonical_job_path(path, *, legacy=False):
    """Allow a generated deck suffix outside the encoded source path."""
    if span := JOB_SPAN_SUFFIX.search(path):
        try:
            first, last = int(span[1]), int(span[2])
            occurrence = int(span[3]) if span[3] else 2
        except ValueError:
            return False
        path = path[:span.start()]
        # Prior submit-jcl ledger keys used the declaration line and deck
        # column, not a physical span. Accept their syntax without rewriting.
        if occurrence < 2 or (first > last and not (legacy and '!' in path and not span[3])):
            return False
    return canonical_path(path)


def canonical_sql_name(name):
    return all(canonical_identity(part, sql_component=True) for part in name.split('.'))


def locator_span(locator):
    """Return (published path, first line, last line) for a canonical source citation."""
    match = GAP_LOCATOR.fullmatch(locator)
    if not match or not canonical_path(match[1]):
        return None
    try:
        first, last = int(match[2]), int(match[3] or match[2])
    except ValueError:
        return None
    return (match[1], first, last) if first <= last else None


def canonical_site(site):
    return all(locator_span(part) for part in site.split('@'))


def edge_site_faults(site, binding, resolution, evidence_line_count=None):
    spans = [locator_span(part) for part in citation_chain(site, '@')]
    if not all(spans) or (evidence_line_count is not None
                          and any(last > evidence_line_count(path) for path, _, last in spans)):
        return ('sites',)
    if binding not in ('static', 'dynamic'):
        return ('binding',)
    if resolution not in ('literal', 'resolved', 'candidate'):
        return ('resolution',)
    if (binding, resolution) in (('dynamic', 'literal'), ('static', 'resolved')):
        return ('binding', 'resolution')
    return ()


def publish_sql_name(name, protected):
    return '.'.join(encode_identity(unquote(part), sql_component=True, protected=protected)
                    for part in name.split('.'))


def canonical_dataset_site(value):
    if locator_span(value):
        return True
    path, marker, dd = value.partition('#')
    if marker and locator_span(path) and canonical_identity(dd):
        return True
    caller, at, site = value.partition('@')
    return bool(at and UNIT_ID.fullmatch(caller.partition('#')[0]) and canonical_site(site)
                and ('#' not in caller or valid_count(caller.partition('#')[2], minimum=1)))


def evidence_path_allowed(path):
    return (safe_relative(path) and path not in ('.git', str(OUT))
            and not path.startswith(('.git/', f'{OUT}/')))


def inventory_paths(inventory):
    try:
        # Normalize the POSIX double-slash anchor without resolving any links.
        absolute = Path('/').joinpath(*inventory.absolute().parts[1:])
        if absolute.is_relative_to(Path.cwd()):
            raise AssessmentError('must be outside the checkout')
        with open_regular(absolute, 'rb') as stream:
            if os.fstat(stream.fileno()).st_size > MAX_INVENTORY_BYTES:
                raise AssessmentError('exceeds the byte limit')
            data = stream.read(MAX_INVENTORY_BYTES + 1)
        if len(data) > MAX_INVENTORY_BYTES:
            raise AssessmentError('exceeds the byte limit')
        entries = data.decode('utf-8-sig').split('\n', MAX_INVENTORY_PATHS + 1)
        if len(entries) > MAX_INVENTORY_PATHS + 1 or len(entries) > MAX_INVENTORY_PATHS and entries[-1]:
            raise AssessmentError('exceeds the path limit')
        paths, denied, unavailable = {}, {}, {}
        for number, raw in enumerate(entries, 1):
            if not (raw := raw.removesuffix('\r')):
                continue
            path = normalize_evidence_path(raw)
            if not safe_relative(path):
                raise AssessmentError(f'line {number}: invalid relative path')
            if not evidence_path_allowed(path) or path in paths or path in denied or path in unavailable:
                continue
            leaf = Path(path)
            try:
                with open_directory(leaf.parent) as directory:
                    regular_entry(directory, leaf.name)
            except PermissionError:
                denied[path] = number
                continue
            except (OSError, AssessmentError):
                unavailable[path] = number
                continue
            paths[path] = number
        if not paths:
            raise AssessmentError('no existing regular evidence entries')
    except (OSError, UnicodeError, ValueError, AssessmentError) as exc:
        if isinstance(exc, UnicodeError):
            reason = 'not valid UTF-8'
        elif isinstance(exc, AssessmentError):
            reason = str(exc)
        elif isinstance(exc, OSError):
            reason = f'file access failed ({type(exc).__name__})'
        else:
            reason = 'invalid list path'
        raise AssessmentError(f'Cannot read --evidence list: {reason}') from None
    for number in unavailable.values():
        warn(f'--evidence list line {number}: no verified regular evidence entry')
    return paths, denied, unavailable


def attribute(path, variant_root=''):
    p = PurePosixPath(path)
    parts = p.parts
    if variant_root:
        role = 'archive' if p.suffix.lower() == '.zip' else archive_role(path)
        return 'OUTSIDE', role, variant_root
    side, scope = ('INSIDE', 'base') if parts[0] == 'app' else ('OUTSIDE', 'checkout')
    if p.suffix.lower() == '.zip':
        return side, 'archive', path
    if side == 'INSIDE':
        if p.name == '.gitkeep':
            return side, 'placeholder', scope
        if len(parts) > 2 and parts[1] in ROLES:
            return side, ROLES[parts[1]], scope
        return side, 'unattributed', scope
    if parts[0] == 'samples' and len(parts) > 2 and parts[1] in ('jcl', 'proc'):
        return side, ROLES[parts[1]], scope
    if parts[0] == 'diagrams' or path == 'README.md':
        return side, 'lead', scope
    if path in ('LICENSE', 'NOTICE', 'CONTRIBUTING.md', 'CODE_OF_CONDUCT.md'):
        return side, 'governance', scope
    return side, 'unattributed', scope


# Keep evidence well below the memory needed to model the expanded source.
# ZIP size and central-directory budgets also apply before ZipFile allocates entries.
MAX_MEMBER_BYTES = 2 * 1024 * 1024
MAX_EVIDENCE_BYTES = 32 * 1024 * 1024
MAX_MEMBER_LINES = 50_000
MAX_EVIDENCE_LINES = 250_000
MAX_ZIP_BYTES = 8 * 1024 * 1024
MAX_ZIP_DIRECTORY_BYTES = 1024 * 1024
MAX_ZIP_ENTRIES = 8_192
MAX_TOTAL_ZIP_ENTRIES = 32_768
MAX_ZIP_COUNT = 128
MAX_ZIP_DEPTH = 4
READ_CHUNK = 64 * 1024
COMPILED_SUFFIXES = frozenset(('.so', '.mod', '.gnt', '.int', '.dll', '.class', '.o', '.a'))
BINARY_SUFFIXES = frozenset(('.png', '.jpg', '.jpeg', '.gif', '.ico', '.pdf', '.idx', '.dta'))
RECORD_SUFFIXES = frozenset(('.dat', '.ps', '.init'))
BINARY_CONTROL = re.compile(r'[\x00-\x08\x0b\x0e-\x1f\x7f-\x9f]')
TEXT_LINE_BREAKS = ('\r', '\n', '\f', '\u2028', '\u2029')
ZIP_CODECS = {ZIP_DEFLATED: zlib, ZIP_BZIP2: bz2, ZIP_LZMA: lzma}
ZIP_CODEC_ERRORS = ((zlib.error,) if zlib is not None else ()) + ((lzma.LZMAError,) if lzma is not None else ())
ARCHIVE_ERRORS = (OSError, AssessmentError, BadZipFile, EOFError, NotImplementedError, ValueError,
                  OverflowError, StructError) + ZIP_CODEC_ERRORS
ZIP_SIGNATURES = (b'PK\x03\x04', b'PK\x05\x06')
ZIP_LOCAL_HEADER = Struct('<4s2xHH16xHH')  # signature, flags, method, name and extra lengths
ZIP_LZMA_HEADER = Struct('<2xHBI')  # version, properties length, LZMA1 property byte and dictionary size
ZIP_EXPLICIT_LIMIT = frozenset((ZIP_BZIP2, ZIP_LZMA))
COMPARE_ROLES = frozenset(('job', 'proc', 'program', 'copybook', 'map'))
VARIANT_MARKERS = dict(
    program=r'\b(?:PROGRAM-ID|PROCEDURE DIVISION)\b', job=r'^//\S+\s+JOB\b',
    proc=r'^//(?:\S+\s+|\s*)(?:PROC|EXEC)\b', map=r'\bDFHM(?:SD|DI|DF)\b',
    copybook=r'\b(?:PIC|COPY|PERFORM|IF|MOVE)\b|^\s*\d{2}\s+\S',
)
VARIANT_MARKERS['CICS definition'] = r'\bDEFINE\s+(?:TRANSACTION|FILE|PROGRAM|TDQUEUE|MAPSET)\b'
VARIANT_MARKERS['control member'] = r'\b(?:DEFINE|REPRO|SORT|INCLUDE)\b'
UNATTRIBUTED = 'UNATTRIBUTED'
VARIANT_ATTRIBUTION_LIMIT = 'Application-like package is not established as base or variant'
SQL_MEMBER_SUFFIXES = frozenset(('.sql', '.ddl', '.dclgen'))
IMS_MEMBER_SUFFIXES = frozenset(('.dbd', '.psb', '.ims'))


def variant_procedure_statements(lines, code):
    if procedure := PROCEDURE.search(strip_quoted(code)):
        first = code.count('\n', 0, procedure.end())
        column = procedure.end() - code.rfind('\n', 0, procedure.end()) - 1
        tokens = [Token(word, line) for i, line in enumerate(lines[first:])
                  for word in TOKEN.findall(line.text.upper()[column if i == 0 else 0:])]
        yield from (words for words, _, debug in cics_statements(tokens) if not debug)


def variant_references(role, lines, code):
    """Yield typed, static operands rather than names that occur in prose or comments."""
    if role in ('program', 'copybook'):
        for _, _, name, _ in copy_directives(lines):
            yield 'copybook', name
        for words in variant_procedure_statements(lines, code):
            if len(words) > 1 and words[0] == 'CALL' and (name := literal_name(words[1])):
                yield 'program', name
            elif (words[:2] == ['EXEC', 'CICS'] and words[-1] == 'END-EXEC'
                  and words[2] in ('LINK', 'XCTL') and (options := cics_options(words[3:-1]))):
                programs = options.get('PROGRAM', ())
                if len(programs) == 1 and len(programs[0]) == 1 and (name := literal_name(programs[0][0])):
                    yield 'program', name
    elif role in ('job', 'proc'):
        cards = list(jcl_cards(lines))
        if role == 'job' and not any(card.op == 'JOB' for card in cards):
            return
        for card in cards:
            if card.op != 'EXEC' or card.limited:
                continue
            first = next(operands(card.args), '')
            key, equals, value = first.partition('=')
            if equals and key.strip() not in ('PGM', 'PROC'):
                continue
            value = value.strip() if equals else first.strip()
            name = literal_name(value) if re.fullmatch(LITERAL, value) else value
            if has_name(name) and not name.isdecimal():
                yield 'program' if equals and key.strip() == 'PGM' else 'proc', name


def carddemo_package_name(name):
    return bool(re.search(r'(?<![A-Z0-9])CARD[-_ ]?DEMO(?![A-Z0-9])', name, re.I))


def carddemo_manifest(source):
    """Read an explicit package identity, not mentions in installation notes."""
    name = PurePosixPath(source.private_member).name.lower()
    if name not in ('package.json', 'manifest.json', 'app_config.json') or not source.text:
        return False
    try:
        manifest = json.loads(source.text)
    except (ValueError, RecursionError):
        return False
    return isinstance(manifest, dict) and any(
        isinstance(value, str) and carddemo_package_name(value) for key, value in manifest.items()
        if key.lower() in ('name', 'application', 'application-name', 'application_name'))


def carddemo_package_root(source, manifests):
    member = PurePosixPath(source.private_member)
    locator = PurePosixPath(source.path.rsplit('!', 1)[-1])
    for path, raw in zip(locator.parents, member.parents):
        if '!' not in source.path and (raw.parts in ((), ('app',)) or
                len(raw.parts) == 2 and raw.parts[0] == 'app' and raw.name in ROLES):
            continue  # A manifest at a base collection cannot claim the whole collection.
        if carddemo_package_name(raw.name) or path.as_posix() in manifests:
            return path.as_posix()
    return ''


def optional_store_or_messaging(source):
    """Use complete typed commands, not product keywords or strings in package text."""
    if source.text is None:
        return False
    path = PurePosixPath(source.private_member)
    if path.stem.casefold() == 'readme' or path.suffix.lower() in ('.md', '.rst', '.adoc'):
        return False
    suffix = path.suffix.lower()
    standalone_sql = suffix in SQL_MEMBER_SUFFIXES
    ims_deck = suffix in IMS_MEMBER_SUFFIXES
    role = archive_role(source.private_member)
    if standalone_sql or ims_deck:
        role = 'unattributed' if standalone_sql else 'control member'
    elif role == 'unattributed' and source.role in LANGUAGES:
        role = source.role
    if not (role in LANGUAGES or standalone_sql):
        return False
    lines = [line for line in code_lines(replace(source, role=role)) if not line.debug]
    if role == 'program' and not declared_program_id(lines):
        return False
    routines = r'MQ(?:CONNX?|OPEN|CLOSE|PUT1?|GET|DISC|INQ|SET|CMIT|BACK)|CBLTDLI|AIBTDLI'
    if role in ('program', 'copybook') and any(
            len(words) > 1 and words[0] == 'CALL' and re.fullmatch(routines, literal_name(words[1]))
            for words in variant_procedure_statements(lines, logical(lines))):
        return True

    def store_statements(statements, *, standalone=False):
        for kind, _, _, body, complete in database_blocks(statements, standalone=standalone):
            if not (complete and body):
                continue
            if kind == 'DLI':
                if re.match(r'\s*(?:GU|GN|GNP|GHU|GHN|GHNP|ISRT|REPL|DLET|PCB|SCHD)\b', sql_mask(body)):
                    return True
            else:
                objects, definitions_, known = sql_statement(body)
                if objects or definitions_ or not known:
                    return True
        return any(ims_objects(statements))

    if role in ('job', 'proc'):
        return any(kind == 'program' and name in ('DSNUTILB', 'DSNTIAUL', 'DSNTEP2', 'DFSRRC00', 'CSQUTIL')
                   for kind, name in variant_references(role, lines, ''))
    if standalone_sql:
        return store_statements(lines, standalone=True)
    return role in ('program', 'copybook', 'control member') and store_statements(lines)


def is_compiled_module(path):
    parts = PurePosixPath(path).parts
    suffix = PurePosixPath(path).suffix.lower()
    return suffix in COMPILED_SUFFIXES or not suffix and any(part.lower() == 'loadlib' for part in parts[:-1])


def is_variant_only_store_module(source, variant_archives):
    return (source.side == 'OUTSIDE' and source.role == 'binary module' and source.scope in variant_archives
            and source.private_member.casefold() in ('xa/espgsqlxa64.so', 'xa/espgsqlxa64_s.so'))


def is_known_binary(path, role):
    name = PurePosixPath(path)
    return role == 'binary module' or name.suffix.lower() in BINARY_SUFFIXES or name.name == '.DS_Store'


def roster_candidate(path):
    side, role, _ = attribute(path)
    return (side == 'INSIDE' and role in UNITS and not document_path(path)
            and not (is_compiled_module(path) or is_known_binary(path, role)))


def archive_role(member):
    path = PurePosixPath(member)
    if path.name == '.gitkeep':
        return 'placeholder'
    if path.suffix.lower() == '.zip':
        return 'archive'
    folders = tuple(part.lower() for part in path.parts[:-1])
    if member.lower().endswith(('/catlg/tpe/pct.lst', '/catlg/tpe/fct.lst')):
        return 'CICS definition'
    if any(folder in ('data', 'datasets', 'records') for folder in folders):
        return 'data'
    if 'catalog' in folders and 'listcat' in path.name.lower():
        return 'catalogue'
    extension = path.suffix.lower()
    if folders and not path.name.startswith('.'):
        return ROLES.get(folders[-1], EXTENSIONS.get(extension, 'unattributed'))
    return EXTENSIONS.get(extension, 'unattributed')


def expected_record_encoding(path, role):
    p = PurePosixPath(path)
    return role == 'data' and (p.suffix.lower() in RECORD_SUFFIXES
                               or 'ebcdic' in (part.lower() for part in p.parts[:-1]))


def decode(data, role, path=''):
    records = expected_record_encoding(path, role)
    try:
        text = data.decode('utf-8-sig')
    except UnicodeError:
        if records:
            return None
        raise AssessmentError('not valid UTF-8') from None
    if BINARY_CONTROL.search(text):
        if records:
            return None
        raise AssessmentError('not UTF-8 source text (binary controls)')
    return text


# Copybook field widths are shared by the sequential samples and the vendor
# indexed files. Match the documented record prefix before reading an embedded
# record; never treat index bytes or arbitrary runs of digits as whole records.
PERSON_FIELD = r"[^\W\d_](?:[^\W\d_]|[ .'-])*"
PRIVATE_RECORDS = {
    'USRSEC': (80, r'[A-Z0-9]{8}(?=[A-Za-z][A-Za-z .\'-]{19}[A-Za-z][A-Za-z .\'-]{19})',
               ((0, 8), (48, 56)), (8, 28, 28, 48)),
    'CUSTDATA': (500, r'(?<![0-9])[0-9]{9}(?=[A-Za-z][A-Za-z .\'-]{24}[ A-Za-z][A-Za-z .\'-]{24}[A-Za-z][A-Za-z .\'-]{24})',
                 ((0, 9), (318, 328)), (9, 34, 59, 84)),
    'ACCTDATA': (300, r'(?<![0-9])[0-9]{11}(?=[YN][0-9]{11})', ((0, 11),), ()),
    'CARDDATA': (150, r'(?<![0-9])[0-9]{30}(?=[A-Za-z][A-Za-z .\'-]{49})', ((0, 16), (16, 27)), ()),
    'CARDXREF': (50, r'(?<![0-9])[0-9]{36}(?![0-9])', ((0, 16), (16, 25), (25, 36)), ()),
    'TRANSACT': (350, r'(?<![0-9])[0-9]{16}(?=[A-Z0-9]{2}[0-9]{4})', ((262, 278),), ()),
    'TCATBALF': (50, r'(?<![0-9])[0-9]{11}(?=[A-Z0-9]{2}[0-9]{4})', ((0, 11),), ()),
}
RECORD_ALIASES = {'CUSTDAT': 'CUSTDATA', 'ACCTDAT': 'ACCTDATA', 'ACCDATA': 'ACCTDATA',
                  'CARDDAT': 'CARDDATA', 'CCXREF': 'CARDXREF', 'DALYTRAN': 'TRANSACT',
                  'TRXFL': 'TRANSACT', 'TCATBAL': 'TCATBALF'}


def private_record_kind(path):
    return next((RECORD_ALIASES.get(part, part) for part in PurePosixPath(path).name.upper().split('.')
                 if RECORD_ALIASES.get(part, part) in PRIVATE_RECORDS), '')


@dataclass
class ProtectedValues:
    values: set[str] = field(default_factory=set, repr=False)
    people: set[tuple[str, str]] = field(default_factory=set, repr=False)

    def person(self, first, last):
        first, last = first.strip(), last.strip()
        if re.fullmatch(PERSON_FIELD, first) and re.fullmatch(PERSON_FIELD, last):
            self.people.add((first, last))

    def record(self, kind, record):
        _, _, fields_, name = PRIVATE_RECORDS[kind]
        for first, last in fields_:
            value = record[first:last].strip()
            if value and (kind == 'USRSEC' and re.fullmatch(r'[^\s\x00-\x1f\x7f]+', value)
                          or kind != 'USRSEC' and re.fullmatch(r'[0-9]+', value)):
                self.values.add(value)
        if name:
            a, b, c, d = name
            self.person(record[a:b], record[c:d])
        if kind == 'CARDDATA':
            parts = record[30:80].split()
            if len(parts) >= 2:
                self.person(parts[0], parts[-1])
                if len(parts) > 2:
                    self.person(' '.join(parts[:-1]), parts[-1])

    def records(self, path, data, kind):
        width, prefix, _, _ = PRIVATE_RECORDS[kind]
        p = PurePosixPath(path)
        is_indexed = p.suffix.lower() == '.dta' or '.VSAM.' in p.name.upper()
        if is_indexed:
            text = data.decode('latin-1')
            for match in re.finditer(prefix, text):
                record = text[match.start():match.start() + width]
                # Ignore index keys and page fragments that are not complete data records.
                if len(record) == width and record.isprintable():
                    self.record(kind, record)
            return
        if p.suffix.lower() == '.txt' and 'ASCII' in p.parts:
            width = 36 if kind == 'CARDXREF' else width
            for record in data.split(b'\n'):
                record = record.removesuffix(b'\r')
                if len(record) == width:
                    self.record(kind, record.decode('latin-1'))
            return
        encoding = 'cp037' if 'EBCDIC' in p.parts else 'latin-1'
        for offset in range(0, len(data) - width + 1, width):
            self.record(kind, data[offset:offset + width].decode(encoding))

    def source(self, path, member, text):
        if not text:
            return
        if path == 'README.md':
            self.values.update(value for pair in re.findall(
                r'\buserid\s+([\w@#$-]+)\s+and\b[^\n]*?\bpassword\s+([\w@#$-]+)', text, re.I)
                               for value in pair)
        elif path == 'app/jcl/DUSRSECJ.jcl':
            instream = False
            for line in text.splitlines():
                if line.startswith(('//', '/*')):
                    instream = bool(re.match(r'^//\S*\s+DD\s+(?:\*|DATA)(?:\s|,|$)', line, re.I))
                elif instream and len(line) >= 57 and re.fullmatch(r'[A-Z0-9]{8}', line[:8]):
                    self.record('USRSEC', line)
        elif member.lower().endswith('.csd'):
            self.values.update(re.findall(r'\bCHANGEUSRID\s*\(\s*([\w@#$-]+)\s*\)', text, re.I))
        elif member == 'app_config.json' and '!' in path:
            try:
                config = json.loads(text)
            except (ValueError, RecursionError):
                return
            pending = [config]
            while pending:
                item = pending.pop()
                if isinstance(item, dict):
                    for key, value in item.items():
                        if isinstance(value, str) and key.lower() in ('secret-manager-arn', 'policy-number', 'account-number'):
                            self.values.add(value)
                            if key.lower() == 'secret-manager-arn' and (account := re.search(r':([0-9]{12}):', value)):
                                self.values.add(account[1])
                        elif isinstance(value, (dict, list)):
                            pending.append(value)
                elif isinstance(item, list):
                    pending.extend(item)

    def matcher(self):
        """Match protected fields inside composite names, not only whole words."""
        # Preserve the original spelling as well as the spelling used by the
        # member-name adapter (uppercasing can expand a Unicode character).
        values = self.values | {value.upper() for value in self.values}
        people = self.people | {(first.upper(), last.upper()) for first, last in self.people}
        exact = [re.escape(value) for value in sorted(filter(None, values), key=lambda value: (-len(value), value))]
        # Match paired names with or without filename separators, but do not
        # mistake different path components for one person's name.
        pairs = []
        for first, last in sorted(people, key=lambda pair: (-sum(map(len, pair)), pair)):
            parts = re.findall(r'[^\W\d_]+', f'{first} {last}')
            pairs.append(r'(?:[^\w/]|_)*'.join(map(re.escape, parts)))
        return re.compile('|'.join((*pairs, *exact)), re.I) if pairs or exact else None


class ArchiveInput:
    """Bound ZipFile's metadata reads before it parses the central directory."""

    def __init__(self, stream, size):
        self.stream = stream
        self.size = size

    def read(self, size=-1):
        requested = size if size >= 0 else max(0, self.size - self.tell())
        if requested > MAX_ZIP_DIRECTORY_BYTES:
            raise AssessmentError('ZIP metadata exceeds the byte limit')
        return self.stream.read(requested)

    def seek(self, offset, whence=0):
        return self.stream.seek(offset, whence)

    def tell(self):
        return self.stream.tell()

    def seekable(self):
        return True


def zip_read_exact(stream, size):
    data = stream.read(size)
    if len(data) != size:
        raise AssessmentError('truncated ZIP member')
    return data


def check_zip_local_header(stream, info, boundary):
    """Check the entire local entry span before seeking or opening its payload."""
    if not 0 <= info.header_offset <= boundary - ZIP_LOCAL_HEADER.size:
        raise AssessmentError('ZIP member header lies outside its entry')
    stream.seek(info.header_offset)
    signature, flags, method, name_size, extra_size = ZIP_LOCAL_HEADER.unpack(
        zip_read_exact(stream, ZIP_LOCAL_HEADER.size))
    if signature != ZIP_SIGNATURES[0] or flags != info.flag_bits or method != info.compress_type:
        raise AssessmentError('ZIP member header does not match the directory')
    if flags & 0x60:
        raise AssessmentError('unsupported ZIP member flags')
    if not 0 <= info.compress_size <= boundary - stream.tell() - name_size - extra_size:
        raise AssessmentError('ZIP member extends outside its entry')
    encoding = 'utf-8' if flags & 0x800 else 'cp437'
    if zip_read_exact(stream, name_size).decode(encoding) != info.orig_filename:
        raise AssessmentError('ZIP member name does not match the directory')
    stream.seek(extra_size, os.SEEK_CUR)


def bounded_zip_payload(stream, info):
    """Decode a checked BZIP2 or LZMA payload with bounded output buffering."""
    remaining = info.compress_size
    if info.compress_type == ZIP_BZIP2:
        # The BZIP2 format bounds its own block size; cap each decoded chunk too.
        decoder = bz2.BZ2Decompressor()
        needs_end_marker = True
    else:
        if remaining < ZIP_LZMA_HEADER.size:
            raise AssessmentError('truncated ZIP LZMA properties')
        props_size, properties, dictionary = ZIP_LZMA_HEADER.unpack(zip_read_exact(stream, ZIP_LZMA_HEADER.size))
        remaining -= ZIP_LZMA_HEADER.size
        lc, lp, pb = properties % 9, properties // 9 % 5, properties // 45
        if props_size != 5 or lc + lp > 4 or pb > 4:
            raise AssessmentError('invalid ZIP LZMA properties')
        # Valid back-references cannot reach past the output already decoded.
        # Keep liblzma's 4 KiB minimum without allocating an advertised large dictionary.
        decoder = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[dict(
            id=lzma.FILTER_LZMA1, lc=lc, lp=lp, pb=pb, dict_size=max(4096, min(dictionary, info.file_size)))])
        needs_end_marker = bool(info.flag_bits & 0x02)

    data = bytearray()
    while not decoder.eof:
        chunk = b''
        if decoder.needs_input:
            if not remaining:
                break
            chunk = zip_read_exact(stream, min(READ_CHUNK, remaining))
            remaining -= len(chunk)
        data.extend(decoder.decompress(chunk, max_length=min(READ_CHUNK, info.file_size - len(data) + 1)))
        if len(data) > info.file_size:
            raise AssessmentError('ZIP member exceeds its declared size')
    if (len(data) != info.file_size or remaining or (needs_end_marker and not decoder.eof)
            or decoder.unused_data or crc32(data) != info.CRC):
        raise AssessmentError('ZIP member failed size or integrity validation')
    return data


@dataclass
class Universe:
    sources: list[Source] = field(default_factory=list)
    unreadable: set[str] = field(default_factory=set)
    unknown_inventory_entries: int = 0
    lost_roster_entries: set[int] = field(default_factory=set, init=False)
    listed_roster_paths: set[str] = field(default_factory=set, init=False)
    roster_evidence_paths: set[str] = field(default_factory=set, init=False)
    unverified_inventory_paths: set[str] = field(default_factory=set, init=False)
    by: dict[str, Source] = field(default_factory=dict, init=False)
    _reasons: dict[str, str] = field(default_factory=dict, init=False)
    _bytes: int = field(default=0, init=False)
    _text_lines: int = field(default=0, init=False)
    _zip_count: int = field(default=0, init=False)
    _zip_entries: int = field(default=0, init=False)
    _loose_variants: set[str] = field(default_factory=set, init=False)
    _archive_variants: set[str] = field(default_factory=set, init=False)
    _ambiguous_loose: set[str] = field(default_factory=set, init=False)
    attribution_gaps: dict[str, str] = field(default_factory=dict, init=False)
    attribution_members: dict[tuple[str, str], set[str]] = field(default_factory=lambda: defaultdict(set), init=False)
    _private: ProtectedValues | None = field(default=None, init=False, repr=False)
    _protected: re.Pattern | None = field(default=None, init=False, repr=False)
    _line_counts: dict[str, int] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self):
        self.by.update((source.path, source) for source in self.sources)

    def add(self, path, scope, side, role, text=None, *, raw_member=None, inventory_alias=False):
        source = Source(path, scope, side, role, text, LANGUAGES.get(role, ''),
                        _raw_member=raw_member if raw_member is not None else unquote(path.rsplit('!', 1)[-1]),
                        _protected=self._protected, _inventory_alias=inventory_alias)
        self.sources.append(source)
        self.by[path] = source
        return source

    def publish_name(self, name):
        return encode_identity(name, protected=self._protected)

    def publish_path(self, path):
        return encode_locator(path, protected=self._protected)

    def finish_identities(self):
        """Switch to public aliases before any source identity reaches a register or diagnostic."""
        self._protected = self._private.matcher()
        self._private = None
        paths = {path: '!'.join(self.publish_path(unquote(part)) for part in path.split('!'))
                 for path in self.by.keys() | self.unreadable}
        for source in self.sources:
            source.path = paths[source.path]
            source.scope = paths.get(source.scope, source.scope)
            source._protected = self._protected
        self.by = {source.path: source for source in self.sources}
        self.unreadable = {paths[path] for path in self.unreadable}
        self._reasons = {paths[path]: reason for path, reason in self._reasons.items()}
        for path, reason in self._reasons.items():
            warn(f'Evidence unavailable: {path} ({reason})')

    def evidence_locator(self, value):
        """Resolve a public citation against a readable evidence path and its physical lines."""
        if citation := locator_span(value):
            path, _, last = citation
            source = self.by.get(path)
            if source is not None and source.text is not None and path not in self.unreadable:
                if path not in self._line_counts:
                    self._line_counts[path] = len(source.lines)
                if last <= self._line_counts[path]:
                    return value
        return None

    def mark_unreadable(self, path, reason):
        if path not in self.unreadable:
            self.unreadable.add(path)
            self._reasons[path] = reason
            if self._private is None:
                warn(f'Evidence unavailable: {path} ({reason})')

    @property
    def unreadable_sources(self):
        return tuple(self.by[path] for path in sorted(self.unreadable) if path in self.by)

    @property
    def unreadable_gaps(self):
        """First-pass keys and path-only reasons, including evidence without a unit row."""
        return {pregap('unreadable', source=source, name=source.member_name):
                self._reasons.get(source.path, 'source not readable')
                for source in self.unreadable_sources}

    def attribute_loose(self, path, *, directory=False, raw=None):
        """Apply the nearest established package boundary before regular checkout attribution."""
        member = PurePosixPath(path)
        parents = (member, *member.parents) if directory else member.parents
        for parent in parents:
            root = parent.as_posix()
            if root in self._loose_variants:
                return attribute(raw or path, root)
            if root in self._ambiguous_loose:
                return UNATTRIBUTED, 'unattributed', root
        return attribute(raw or path)

    def include_denied_inventory(self, denied):
        """Retain listed unreadable members without publishing unverified names."""
        for raw, number in sorted(denied.items()):
            side, role, scope = self.attribute_loose(self.publish_path(raw), raw=raw)
            digest = sha256(b'denied evidence entry\0' + raw.encode('utf-8')).hexdigest()[:24]
            alias = f'<redacted>~{digest}'
            if side != UNATTRIBUTED and is_compiled_module(raw):
                role = 'binary module'
            self.add(alias, alias if scope == raw else scope, side, role, inventory_alias=True)
            self.unverified_inventory_paths.add(alias)
            self.mark_unreadable(alias, f'permission denied verifying --evidence list line {number}')

    def restore_unreadable(self, gaps):
        """Admit only ledger omissions on the side established by the evidence."""
        accepted = []
        prefix = 'KEY:unreadable:'
        for row in gaps:
            key = row.get('gap_key', '')
            if not key.startswith(prefix):
                accepted.append(row)
                continue
            _, _, location = key[len(prefix):].partition(':')
            path, _, _ = location.rpartition(':')
            if not gap_source_path(path) or not evidence_path_allowed(unquote(path.partition('!')[0])):
                continue
            source = self.by.get(path)
            if source is None:
                # ZIP membership comes from the pinned container, not a ledger name.
                if '!' in path:
                    continue
                raw = unquote(path)
                if self.publish_path(raw) != path:
                    continue
                side, role, scope = self.attribute_loose(path)
                role = 'binary module' if is_compiled_module(raw) else role
                candidate = Source(path, scope, side, role, None)
                if key != pregap('unreadable', source=candidate, name=candidate.member_name):
                    continue
                leaf = Path(raw)
                try:
                    with open_directory(leaf.parent) as directory:
                        regular_entry(directory, leaf.name)
                        if not regular_open_failure(directory, leaf.name):
                            continue
                except (OSError, AssessmentError):
                    continue
                source = self.add(path, scope, side, role)
                self.mark_unreadable(path, 'recorded as unavailable in gaps.csv')
            if (key == pregap('unreadable', source=source, name=source.member_name)
                    and (source.path in self.unreadable or source.text is None)):
                accepted.append(row)
        if len(accepted) != len(gaps):
            warn(f'gaps.csv: {len(gaps) - len(accepted)} unreadable entries not supported by the evidence inventory')
        return accepted

    def read_payload(self, stream, size):
        if size > MAX_MEMBER_BYTES:
            raise AssessmentError('exceeds the per-member byte limit')
        remaining = MAX_EVIDENCE_BYTES - self._bytes
        if size > remaining:
            raise AssessmentError('exceeds the remaining evidence byte budget')
        # Reserve the declared size even for a failed read. A changed file also
        # cannot bypass the aggregate budget by growing after the size check.
        self._bytes += size
        limit = min(remaining, MAX_MEMBER_BYTES)
        data = bytearray()
        try:
            while chunk := stream.read(min(READ_CHUNK, limit - len(data) + 1)):
                data.extend(chunk)
                if len(data) > limit:
                    raise AssessmentError('exceeds the evidence read budget')
        finally:
            self._bytes += max(0, min(len(data), limit) - size)
        return data

    def text_payload(self, data, role, path):
        text = decode(data, role, path)
        if text:
            # Bound per-line object allocation before any reader calls splitlines().
            lines = (sum(text.count(sep) for sep in TEXT_LINE_BREAKS) - text.count('\r\n')
                     + (not text.endswith(TEXT_LINE_BREAKS)))
            if lines > MAX_MEMBER_LINES or self._text_lines + lines > MAX_EVIDENCE_LINES:
                raise AssessmentError('exceeds the evidence line budget')
            self._text_lines += lines
        return text

    def archive(self, stream, size, container, depth=1):
        if size > MAX_ZIP_BYTES or depth > MAX_ZIP_DEPTH or self._zip_count >= MAX_ZIP_COUNT:
            raise AssessmentError('exceeds the ZIP size, depth or count limit')
        self._zip_count += 1
        with ZipFile(ArchiveInput(stream, size)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ZIP_ENTRIES or self._zip_entries + len(entries) > MAX_TOTAL_ZIP_ENTRIES:
                raise AssessmentError('exceeds the ZIP entry count budget')
            self._zip_entries += len(entries)
            start_dir = archive.start_dir
            if not 0 <= start_dir <= size:
                raise AssessmentError('ZIP directory lies outside the archive')
            offsets = sorted({info.header_offset for info in entries if 0 <= info.header_offset < start_dir})
            members = defaultdict(list)
            for info in entries:
                name = normalize_evidence_path(info.orig_filename)
                if name.startswith('__MACOSX/') or info.is_dir() and safe_relative(name.removesuffix('/')):
                    continue
                if not safe_relative(name):
                    self.mark_unreadable(container.path, 'unsafe ZIP entry name')
                    continue
                members[name].append(info)
            for member, infos in sorted(members.items()):
                path = f'{container.path}!{encode_locator(member)}'
                role = 'binary module' if is_compiled_module(member) else archive_role(member)
                source = self.add(path, container.path, 'OUTSIDE', role)
                if len(infos) != 1:
                    self.mark_unreadable(path, 'duplicate ZIP member name')
                    continue
                info, = infos
                mode = stat.S_IFMT(info.external_attr >> 16) if info.create_system == 3 else 0
                if mode not in (0, stat.S_IFREG):
                    self.mark_unreadable(path, 'not a regular ZIP member')
                    continue
                private_kind = private_record_kind(member) if role == 'data' else ''
                binary = is_known_binary(member, role)
                try:
                    next_entry = bisect_right(offsets, info.header_offset)
                    boundary = offsets[next_entry] if next_entry < len(offsets) else start_dir
                    check_zip_local_header(stream, info, boundary)
                    if binary and not (private_kind and PurePosixPath(member).suffix.lower() == '.dta'):
                        continue
                    if info.file_size > MAX_MEMBER_BYTES:
                        raise AssessmentError('exceeds the per-member byte limit')
                    if info.file_size > MAX_EVIDENCE_BYTES - self._bytes:
                        raise AssessmentError('exceeds the remaining evidence byte budget')
                    method = info.compress_type
                    if method != ZIP_STORED:
                        if method not in ZIP_CODECS:
                            raise AssessmentError('unsupported ZIP compression method')
                        if ZIP_CODECS[method] is None:
                            raise AssessmentError('ZIP compression method unavailable on this host')
                    if info.flag_bits & 1:
                        raise AssessmentError('encrypted ZIP member')
                    if method in ZIP_EXPLICIT_LIMIT:
                        # The byte budget is reserved before decoding, even if the codec fails.
                        self._bytes += info.file_size
                        data = bounded_zip_payload(stream, info)
                    else:
                        with archive.open(info) as payload:
                            data = self.read_payload(payload, info.file_size)
                    if private_kind and self._private is not None:
                        self._private.records(member, data, private_kind)
                    if role == 'archive' or data[:4] in ZIP_SIGNATURES:
                        source.role, source.language = 'archive', ''
                        with BytesIO(data) as nested:
                            self.archive(nested, len(data), source, depth + 1)
                    elif not binary:
                        source.text = self.text_payload(data, role, member)
                        if self._private is not None:
                            self._private.source(path, member, source.text)
                except ARCHIVE_ERRORS as exc:
                    reason = ('corrupt compressed ZIP stream' if isinstance(exc, ZIP_CODEC_ERRORS)
                              else str(exc) if isinstance(exc, AssessmentError) else type(exc).__name__)
                    self.mark_unreadable(path, reason)

    def include_inventory_omissions(self, listed):
        """Preserve unreadable app omissions without admitting readable snapshot drift."""
        pending = ['app']
        seen = 0
        while pending:
            folder = pending.pop()
            try:
                with open_directory(Path(folder)) as directory, os.scandir(directory) as entries:
                    for entry in entries:
                        seen += 1
                        if seen > MAX_INVENTORY_PATHS:
                            raise AssessmentError('app/ listing exceeds the path limit')
                        raw = f'{folder}/{entry.name}'
                        if entry.is_dir(follow_symlinks=False):
                            if evidence_path_allowed(raw):
                                pending.append(raw)
                            else:
                                self.unknown_inventory_entries += 1
                                warn('Evidence inventory incomplete: unrepresentable app directory')
                        elif raw not in listed and entry.is_file(follow_symlinks=False):
                            reason = regular_open_failure(directory, entry.name)
                            if not reason or reason in ('FileNotFoundError', 'NotADirectoryError'):
                                warn('Evidence snapshot drift: unlisted app file; original inventory retained')
                            elif not evidence_path_allowed(raw):
                                self.unknown_inventory_entries += 1
                                warn('Evidence inventory incomplete: unrepresentable unreadable app file')
                            else:
                                path = self.publish_path(raw)
                                side, role, scope = self.attribute_loose(path)
                                self.add(path, scope, side, 'binary module' if is_compiled_module(raw) else role,
                                         raw_member=raw)
                                self.mark_unreadable(path, f'omitted from the readable evidence inventory ({reason})')
            except FileNotFoundError:
                if folder != 'app':
                    warn('Evidence snapshot drift: app directory no longer exists; original inventory retained')
            except (OSError, AssessmentError) as exc:
                path = self.publish_path(folder)
                if path not in self.by:
                    side, _, scope = self.attribute_loose(path, directory=True)
                    self.add(path, scope, side, 'unattributed', raw_member=folder)
                self.unverified_inventory_paths.add(path)
                self.mark_unreadable(path, str(exc) if isinstance(exc, AssessmentError) else type(exc).__name__)
                if seen > MAX_INVENTORY_PATHS:
                    break

    @classmethod
    def load(cls, inventory):
        require_safe_filesystem()
        universe = cls()
        universe._private = ProtectedValues()
        paths, denied, unavailable = inventory_paths(inventory)
        universe.unknown_inventory_entries = len(unavailable)
        # A nested package can use sibling sources or a manifest to establish its side.
        package_roots = {parent for raw in paths.keys() | denied.keys() | unavailable.keys()
                         if roster_candidate(raw) for parent in PurePosixPath(raw).parents if len(parent.parts) > 2}

        def affects_roster(raw):
            if document_path(raw):
                return False
            side, role, _ = attribute(raw)
            return (roster_candidate(raw) or raw == 'app/csd/CARDDEMO.CSD'
                    or side == 'INSIDE' and role == 'control member'
                    or any(parent in package_roots for parent in PurePosixPath(raw).parents))

        universe.lost_roster_entries.update(number for raw, number in (denied | unavailable).items()
                                            if affects_roster(raw))
        verified, witnesses = [], []
        for raw, number in sorted(paths.items()):
            path = encode_locator(raw)
            side, role, scope = attribute(path)
            source = universe.add(path, scope, side, 'binary module' if is_compiled_module(raw) else role)
            roster_evidence = affects_roster(raw)
            if roster_candidate(raw):
                verified.append(source)
            if roster_evidence:
                witnesses.append(source)
            opened = False
            try:
                with open_regular(Path(raw), 'rb') as stream:
                    opened = True
                    size = os.fstat(stream.fileno()).st_size
                    if not is_known_binary(raw, source.role):
                        signature = stream.read(4)
                        stream.seek(0)
                        if source.role == 'archive' or signature in ZIP_SIGNATURES:
                            source.role, source.language, source.scope = 'archive', '', path
                            universe.archive(stream, size, source)
                        else:
                            data = universe.read_payload(stream, size)
                            if source.role == 'data' and (kind := private_record_kind(raw)):
                                universe._private.records(raw, data, kind)
                            source.text = universe.text_payload(data, source.role, raw)
                            universe._private.source(raw, raw, source.text)
            except ARCHIVE_ERRORS as exc:
                if (roster_evidence and (not opened or isinstance(exc, OSError))
                        and not isinstance(exc, PermissionError)):
                    universe.lost_roster_entries.add(number)
                universe.mark_unreadable(path, str(exc) if isinstance(exc, AssessmentError) else type(exc).__name__)
        universe.finish_identities()
        universe.listed_roster_paths.update(source.path for source in verified)
        universe.roster_evidence_paths.update(source.path for source in witnesses)
        universe.discover_variants()
        universe.include_denied_inventory(denied)
        universe.include_inventory_omissions(set(paths) | denied.keys())
        return universe

    def inside(self):
        return (s for s in self.sources if s.side == 'INSIDE')

    def admit_unit_members(self):
        """Resolve path candidates before indexing names or allocating UNIT IDs."""
        admitted, opaque = set(), defaultdict(list)
        for source in self.inside():
            if source.role not in UNITS:
                continue
            identity = source.role, source.member_name
            if scheduler_document(source):
                source.role, source.language = 'unattributed', ''
            elif unit_member_format(source):
                admitted.add(identity)
            elif source.text is None and source.path in self.listed_roster_paths:
                opaque[identity].append(source)
            else:
                source.role, source.language = 'unattributed', ''
        if not opaque:
            return

        references = set()
        for source in self.inside():
            if source.text is None or scheduler_document(source):
                continue
            if source.role in UNITS:
                lines = list(code_lines(source))
                if source.role == 'program' and (name := declared_program_id(lines)):
                    admitted.add(('program', name))
                references.update(variant_references(source.role, lines, logical(lines)))
                if source.role in ('job', 'proc'):
                    references.update(('job', name) for card in jcl_cards(lines) if card.op == 'COMMAND'
                                      and not card.limited and (name := submit_member(job_command(card.site))))
            elif source.path == 'app/csd/CARDDEMO.CSD' and source.role == 'CICS definition':
                for kind, name, body, *_ in definitions(list(code_lines(source))):
                    if kind == 'PROGRAM':
                        references.add(('program', name))
                    elif kind == 'TRANSACTION' and (target := program_operand(body)[0]):
                        references.add(('program', target))
            elif source.role == 'control member':
                records = scheduler_statement_lines(source)
                if records.complete:
                    references.update(('job', name) for name, _, _, _ in scheduler_definitions(records.statements))

        for identity, sources in opaque.items():
            if len(sources) == 1 and identity in references and identity not in admitted:
                continue  # A typed base statement corroborates this listed member's identity.
            for source in sources:
                source.role, source.language = 'unattributed', ''

    def unresolved_attribution(self, source):
        if source.side == UNATTRIBUTED:
            return True
        if source.role != 'unattributed':
            return False
        parts = source.path.split('!')
        # A known variant attributes its contents even when a member has no typed role.
        return not (source.scope in self._loose_variants
                    or any('!'.join(parts[:i]) in self._archive_variants for i in range(1, len(parts)))
                    or len(parts) > 1 and any(parent.as_posix() in self._loose_variants
                                              for parent in PurePosixPath(parts[0]).parents))

    @property
    def unattributed_paths(self):
        return tuple(sorted(source.path for source in self.sources if self.unresolved_attribution(source)))

    @staticmethod
    def loose_collection(path):
        parts = PurePosixPath(path).parts
        if len(parts) < 2:
            return ''
        if parts[0] == 'app' and len(parts) == 3 and parts[1] in ROLES:
            return ''  # The top-level application collections define the base.
        parent = parts[:-1]
        # An explicit member-type folder belongs to its enclosing build. Otherwise
        # use the nearest folder; a nested build must not take unrelated siblings out.
        if len(parent) > 1 and parent[-1].lower() in ROLES:
            build = parent[:-1]
            if build not in (('app',), ('samples',)):
                return '/'.join(build)
        return '/'.join(parent) if parent != ('app',) else ''

    def discover_variants(self):
        """Apply typed replacement and optional-feature tests before app path defaults."""
        base_names = defaultdict(set)
        base_definitions = defaultdict(set)
        for source in self.inside():
            if source.role not in VARIANT_MARKERS or '!' in source.path or self.loose_collection(source.path):
                continue
            if scheduler_document(source) or source.role in UNITS and not unit_member_format(source):
                continue
            base_names[source.role].add(source.member_name)
            if source.text is None or source.role not in ('program', 'proc', 'copybook'):
                continue
            lines = list(code_lines(source))
            if source.role == 'program':
                if name := declared_program_id(lines):
                    base_names[source.role].add(name)
                    base_definitions[source.role, name].add(source.path)
            elif source.role == 'proc':
                if any(card.op in ('PROC', 'EXEC') for card in jcl_cards(lines)):
                    base_definitions[source.role, source.member_name].add(source.path)
            elif re.search(VARIANT_MARKERS['copybook'], strip_quoted(logical(lines)), re.M):
                base_definitions[source.role, source.member_name].add(source.path)
        loose, archives = defaultdict(list), defaultdict(list)
        for source in self.sources:
            if '!' in source.path:
                archives[source.scope].append(source)
            elif (root := self.loose_collection(source.path)) and source.role not in ('archive', 'binary module'):
                loose[root].append(source)

        def qualifies(group):
            members, references = set(), set()
            witness = fallback = ''
            for source in group:
                if scheduler_document(source):
                    continue
                path = PurePosixPath(source.private_member)
                inferred = archive_role(source.private_member)
                role = source.role if inferred == 'unattributed' else inferred
                if role not in VARIANT_MARKERS:
                    continue
                lines = [line for line in code_lines(replace(source, role=role)) if not line.debug]
                code = logical(lines)
                typed = re.search(VARIANT_MARKERS[role], strip_quoted(code), re.M)
                if not typed:
                    if not path.suffix or path.suffix.lower() in EXTENSIONS:
                        fallback = fallback or source.path
                        members.add((role, source.member_name))  # A local entry may shadow a base name.
                    continue
                if not witness:
                    line = lines[code.count('\n', 0, typed.start())]
                    witness = line.through(line)
                names = {source.member_name}
                declared = declared_program_id(lines) if role == 'program' else ''
                if declared:
                    names.add(declared)
                if names & base_names[role]:
                    return True, witness, members
                members.update((role, name) for name in names)
                if role == 'CICS definition':
                    for kind, name, body, *_ in definitions(lines):
                        if kind == 'TRANSACTION':
                            members.add(('transaction', name))
                            if program := program_operand(body)[0]:
                                references.add(('program', program))
                elif role != 'program' or declared:
                    references.update(variant_references(role, lines, code))
            confirmed = any(len(base_definitions.get(reference, ())) == 1 for reference in references - members)
            return confirmed, witness or fallback, members

        def record_ambiguity(root, witness, members):
            scope = f'{UNATTRIBUTED}:{root}'
            self.attribution_gaps[pregap('variant-attribution', side=scope, name='package')] = witness
            for member in members:
                self.attribution_members[member].add(scope)

        # Explicit identities may sit above several nested member collections.
        # Corroborate only with members of that identity, not with neighboring builds.
        loose_manifests = {PurePosixPath(source.path).parent.as_posix() for source in self.sources
                           if '!' not in source.path and carddemo_manifest(source)}
        optional_loose = defaultdict(list)
        for group in loose.values():
            for source in group:
                if root := carddemo_package_root(source, loose_manifests):
                    optional_loose[root].append(source)
        self._loose_variants.update(root for root, group in optional_loose.items()
                                    if any(optional_store_or_messaging(source) for source in group))

        loose_witnesses = {}
        for root, group in sorted(loose.items()):
            qualified, witness, members = qualifies(group)
            if qualified:
                self._loose_variants.add(root)
            elif witness and root.startswith('app/'):
                loose_witnesses[root] = witness, members
        archive_manifests = {root: {PurePosixPath(s.path.rsplit('!', 1)[-1]).parent.as_posix()
                                    for s in group if carddemo_manifest(s)} for root, group in archives.items()}
        archive_witnesses = {}
        for root, group in sorted(archives.items()):
            qualified, witness, members = qualifies(group)
            if not qualified:
                container = self.by[root]
                enclosing = carddemo_package_root(container, archive_manifests[container.scope]
                                                  if '!' in root else loose_manifests)
                named = carddemo_package_name(PurePosixPath(container.private_member).stem)
                qualified = any(
                    (named or enclosing or carddemo_package_root(source, archive_manifests[root]))
                    and optional_store_or_messaging(source) for source in group)
                if qualified and enclosing and '!' not in root:
                    self._loose_variants.add(enclosing)
            if qualified:
                self._archive_variants.add(root)
            elif witness:
                archive_witnesses[root] = witness, members
        for root, (witness, members) in loose_witnesses.items():
            # An unproved subcollection cannot put a proven OUTSIDE build back in question.
            if root not in self._loose_variants and not any(
                    parent.as_posix() in self._loose_variants for parent in PurePosixPath(root).parents):
                self._ambiguous_loose.add(root)
                record_ambiguity(root, witness, members)

        for source in self.sources:
            if '!' in source.path:
                source.side = self.by[source.scope].side
            else:
                side, role, scope = self.attribute_loose(source.path)
                if scope in self._loose_variants or side == UNATTRIBUTED:
                    source.side = side
                    if source.role != 'archive':
                        source.scope = scope
                        if source.role != 'binary module' and role != 'unattributed':
                            source.role = role
            if source.path in self._archive_variants:
                source.side, source.role = 'OUTSIDE', 'variant archive'
            elif source.side != 'OUTSIDE' and source.path in archive_witnesses:
                source.side = UNATTRIBUTED
                record_ambiguity(source.path, *archive_witnesses[source.path])
            if (source.role not in ('archive', 'variant archive', 'binary module')
                    and (source.scope in self._loose_variants or source.scope in self._archive_variants)
                    and PurePosixPath(source.private_member).suffix.lower() in SQL_MEMBER_SUFFIXES | IMS_MEMBER_SUFFIXES):
                source.role = 'control member'
            if source.side == UNATTRIBUTED or ('!' in source.path and source.side == 'INSIDE' and source.role in UNITS):
                # Unproved membership is evidence, not a deployed unit or a definite peer.
                source.role = 'unattributed'
            source.language = LANGUAGES.get(source.role, '')

    def variants(self):
        base = {(s.role, s.name): s for s in self.inside() if '!' not in s.path}
        comparison_roots = {'catalog': {'jcl', 'proc'}, 'migrated_app': {'jcl', 'proc', 'cbl', 'cpy', 'bms'}}
        known_archives = {source.scope for source in self.sources if '!' in source.path
                          and source.path.rsplit('!', 1)[1].split('/')[0] in comparison_roots}
        changes = {}
        for source in self.sources:
            if source.role not in COMPARE_ROLES:
                continue
            if '!' in source.path:
                if source.scope not in self._archive_variants:
                    continue
                member = source.path.rsplit('!', 1)[1].split('/')
                if source.scope in known_archives and (len(member) < 3 or
                        member[1] not in comparison_roots.get(member[0], ())):
                    continue
            elif source.scope not in self._loose_variants:
                continue
            original = base.get((source.role, source.name))
            if source.text is None or original is not None and original.text is None:
                changes[source.path] = 'unknown'
            elif original is None:
                changes[source.path] = 'added'
            elif [line.rstrip(' \t\r') for line in source.lines] != [line.rstrip(' \t\r') for line in original.lines]:
                changes[source.path] = 'different'
        return changes


def snapshot_id(value):
    if not re.fullmatch(r'(?:[a-f0-9]{40}|[a-f0-9]{64})(?:\+local)?', value):
        raise argparse.ArgumentTypeError('expected a full Git hash with optional +local')
    return value


def run_date(value):
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        raise argparse.ArgumentTypeError('expected YYYY-MM-DD')
    try:
        date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError('expected a valid calendar date') from None
    return value


class CliParser(argparse.ArgumentParser):
    def __init__(self, **options):
        super().__init__(allow_abbrev=False, exit_on_error=False, **options)

    def error(self, _message):
        # Never print an argparse diagnostic unless its contents are controlled here.
        self.reject('invalid command line')

    def reject(self, category):
        self.print_usage(sys.stderr)
        self.exit(2, f'{self.prog}: error: {category}\n')


def cli():
    parser = CliParser(prog='compute_metrics.py', description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest='mode', required=True)
    metrics = commands.add_parser('metrics')
    metrics.add_argument('--pass', dest='pass_number', type=int, choices=(1, 2), required=True)
    score = commands.add_parser('score')
    score.add_argument('--read', required=True, metavar='CSV,...',
                       type=lambda value: names(value, INPUT_FIELDS, empty=True),
                       help='allowed basenames: ' + ', '.join(sorted(INPUT_FIELDS)) + '; an empty list is valid')
    score.add_argument('--snapshot', required=True, type=snapshot_id)
    score.add_argument('--run-date', required=True, type=run_date)
    for command, allowed in ((metrics, METRIC_FILES), (score, SCORE_FILES)):
        command.set_defaults(command_parser=command)
        command.add_argument('--evidence', required=True, type=Path)
        command.add_argument('--write', required=True, metavar='CSV,...',
                             type=lambda value, allowed=allowed: names(value, allowed),
                             help='nonempty list of allowed basenames: ' + ', '.join(sorted(allowed)))
    return parser


@dataclass(frozen=True)
class DeckDeclaration:
    path: str
    number: int
    groups: tuple[tuple[str, int], ...]
    column: int

    @property
    def site(self):
        return f'{self.path}:{self.number}'


@dataclass(frozen=True)
class SymbolicDeckField:
    name: str
    offset: int
    length: int
    line_start: int
    line_end: int


@dataclass(frozen=True)
class Line:
    path: str
    number: int
    text: str
    included_from: str = ''
    debug: bool = False
    end_number: int | None = None
    continuation: bool = False
    deck: DeckDeclaration | None = None
    deck_kind: str = ''
    symbolic_fields: tuple[SymbolicDeckField, ...] = ()
    deck_record_column: int = 0
    jcl_blanks_after: tuple['Line', ...] = ()
    copy_hole: bool = False

    @property
    def site(self):
        return f'{self.path}:{self.number}'

    @property
    def copy_sites(self):
        """COPY statements that brought this line in, outermost first; '@' joins them so a site stays one list item."""
        return tuple(filter(None, self.included_from.split('@')))

    def through(self, last):
        end = last.end_number or last.number
        return self.site if self.number == end else f'{self.site}-{end}'


COBOL_QUOTE_OR_COMMENT = re.compile(r"['\"]|\*>")
IDENTIFICATION_DIVISION = re.compile(r'\s*(?:IDENTIFICATION|ID)\s+DIVISION\s*\.')
PROGRAM_ID = re.compile(rf'\s*PROGRAM-ID\s*\.\s*({LITERAL}|{NAME})'
                        rf'(?:\s+AS\s+{LITERAL})?(?:\s+(?:IS|COMMON|INITIAL|RECURSIVE|PROGRAM))*\s*\.')
PROCEDURE = re.compile(r'\bPROCEDURE\s+DIVISION\b[^.]*\.', re.I)
JCL_CARD = re.compile(r'^//(?:(?P<name>[\w@$#.-]+)\s+|\s+)(?P<op>[A-Z]+)(?:\s+(?P<args>.*))?$', re.I)
JCL_OPS = frozenset(('SET', 'JOB', 'EXEC', 'PROC', 'PEND', 'DD', 'JCLLIB', 'IF', 'ELSE', 'ENDIF', 'INCLUDE', 'OUTPUT', 'COMMAND', 'EXPORT'))
TOKEN = re.compile(rf'{LITERAL}|[+-]?\d+\.\d+|[A-Z0-9_$@#-]+|[^\s]', re.I)


def strip_quoted(text):
    """Mask complete literals without shifting offsets or record boundaries."""
    return re.sub(LITERAL, lambda m: ' ' * len(m[0]), text)


def cobol_segment(text, quote=''):
    """Return fixed-format code up to an unquoted inline comment, and the open delimiter."""
    end = 0
    while match := COBOL_QUOTE_OR_COMMENT.search(text, end):
        token = match[0]
        end = match.end()
        if quote:
            if token == quote:
                if text[end:end + 1] == quote:
                    end += 1
                else:
                    quote = ''
        elif token == '*>':
            return text[:match.start()], quote
        else:
            quote = token
    return text, quote


def cobol_lines(source):
    """Yield logical code on its first record and empty, countable continuation records.

    Line.number is the physical record number. A folded head records the last
    physical record number in Line.end_number. Its continuation records have
    empty text and Line.continuation set.
    """
    group = []
    quote = ''
    for number, raw in enumerate(source.lines, 1):
        indicator = raw[6:7]
        if indicator in ('*', '/'):
            continue
        text = raw[7:72]
        if not text.strip():
            continue
        if indicator == '-' and group:
            segment = text.lstrip()
            head = group[0]
            if quote:
                if segment.startswith(quote):
                    segment = segment[1:]
                segment, quote = cobol_segment(segment, quote)
                joined_text = head.text + segment
            else:
                segment, quote = cobol_segment(segment)
                if not segment.strip():
                    continue
                joined_text = head.text.rstrip() + segment
            group[0] = replace(head, text=joined_text, end_number=number)
            group.append(Line(source.path, number, '', debug=head.debug, continuation=True))
            continue
        text, new_quote = cobol_segment(text)
        if not text.strip():
            continue
        yield from group
        group = [Line(source.path, number, text, debug=indicator.upper() == 'D')]
        quote = new_quote
    yield from group


def control_text(text, block):
    """Remove control statements' line/block comments without inspecting quoted operands."""
    if block:
        _, close, text = text.partition('*/')
        if not close:
            return '', True
    elif text.startswith('*'):
        return '', False
    clean = []
    start = 0
    pattern = re.compile(rf'{LITERAL}|/\*')
    while match := pattern.search(text, start):
        if match[0] != '/*':
            clean.append(text[start:match.end()])
            start = match.end()
            continue
        clean.append(text[start:match.start()])
        close = text.find('*/', match.end())
        if close == -1:
            return ''.join(clean), True
        clean.append(' ')
        start = close + 2
    clean.append(text[start:])
    return ''.join(clean), False


def shell_source(source):
    if not source.text:
        return False
    path = PurePosixPath(source.path.rsplit('!', 1)[-1])
    shebang = source.text.partition('\n')[0]
    return (path.suffix.lower() in ('.sh', '.bash', '.ksh', '.env')
            or bool(re.match(r'^#!.*[/\s](?:sh|bash|dash|ksh|zsh|ash)(?:\s|$)', shebang)))


def shell_segment(text, quote, word_start):
    pos = 0
    while pos < len(text):
        token = text[pos]
        if token == '\\' and quote != "'":
            if pos == len(text) - 1:
                return text[:pos], quote, word_start, True
            pos += 2
            word_start = False
            continue
        if quote:
            if token == quote:
                quote = ''
        elif token in "'\"`":
            quote = token
            word_start = False
        elif token == '#' and word_start:
            return text[:pos], '', True, False
        else:
            word_start = token.isspace() or token in ';|&()<>'
        pos += 1
    return text, quote, word_start, False


def shell_lines(source):
    parts = []
    quote = ''
    word_start = True
    for number, raw in enumerate(source.lines, 1):
        if not parts:
            first = number
        text, quote, word_start, escaped = shell_segment(raw, quote, word_start)
        parts.append(text)
        if escaped or quote:
            if not escaped:
                parts.append(' ')
            continue
        joined_text = ''.join(parts)
        if joined_text.strip():
            yield Line(source.path, first, joined_text, end_number=number if first != number else None)
        parts.clear()
        word_start = True
    if parts and (joined_text := ''.join(parts)).strip():
        yield Line(source.path, first, joined_text, end_number=number if first != number else None)


def code_lines(source):
    role = source.role
    if role in ('program', 'copybook'):
        yield from cobol_lines(source)
        return
    if role in ('job', 'proc'):
        raw = (Line(source.path, number, text) for number, text in enumerate(source.lines, 1))
        previous = None
        blanks = []
        for kind, line, _ in jcl_records(raw):
            if not line.text.strip():
                if kind == 'deck':
                    blanks.append(line)
                continue
            if previous is not None:
                yield replace(previous, jcl_blanks_after=tuple(blanks)) if blanks else previous
            previous = line
            blanks.clear()
        if previous is not None:
            yield replace(previous, jcl_blanks_after=tuple(blanks)) if blanks else previous
        return
    if shell_source(source):
        yield from shell_lines(source)
        return
    block = False
    for number, line in enumerate(source.lines, 1):
        if role == 'map' and line.startswith('*'):
            continue
        if role in ('CICS definition', 'control member'):
            line, block = control_text(line, block)
        if line.strip():
            yield Line(source.path, number, line)


def logical(lines):
    """Join normalized records, retaining one newline-delimited slot per Line."""
    return '\n'.join(line.text for line in lines).upper()


def declared_program_id(lines):
    """Read the entry declaration, not a PROGRAM-ID phrase elsewhere in the member."""
    text = logical(line for line in lines if not line.debug)
    directives = r'[ \t]*(?:(?:CBL|PROCESS)(?=\s|$)|>>)[^\n]*(?:\n|$)'
    preamble = re.match(rf'(?:[ \t]*\n|{directives})*', text).end()
    division = IDENTIFICATION_DIVISION.match(text, preamble)
    declaration = PROGRAM_ID.match(text, division.end() if division else preamble)
    if not declaration:
        return ''
    name = declaration[1]
    return literal_name(name) if name.startswith(("'", '"')) else name if not name.isdecimal() else ''


def unit_member_format(source):
    """Recognize a typed member, using a matching suffix only without readable text."""
    if source.text is None:
        return EXTENSIONS.get(PurePosixPath(source.private_member).suffix.lower()) == source.role
    if source.role == 'program':
        return bool(declared_program_id(cobol_lines(source)))
    raw = (Line(source.path, number, text) for number, text in enumerate(source.lines, 1) if text.strip())
    for kind, _, part in jcl_records(raw):
        if kind in ('continue', 'limit'):
            continue
        if kind != 'card':
            return False
        name, op, _ = part
        if source.role == 'job':
            return op == 'JOB' and has_name(name)
        if op in ('PROC', 'EXEC'):
            return True  # A catalogued procedure can omit its PROC card.
        if op not in ('SET', 'EXPORT', 'JCLLIB', 'INCLUDE', 'OUTPUT'):
            return False
    return False


def copy_words(lines, *, directive=False):
    pattern = re.compile(rf'==|{TOKEN.pattern}', re.I) if directive else TOKEN
    return [(match[0], i, match.start(), match.end())
            for i, line in enumerate(lines) for match in pattern.finditer(line.text)]


def copy_directives(lines):
    """Yield COPY word spans, reading quoted literals and pseudo-text atomically."""
    words = copy_words(lines, directive=True)

    def replacement_text(tokens):
        pieces = []
        previous = None
        for word, row, start, end in tokens:
            if previous is not None:
                pieces.append(lines[row].text[previous[1]:start] if previous[0] == row else ' ')
            pieces.append(word)
            previous = row, end
        return ''.join(pieces)

    def operand_at(pos):
        if pos >= len(words) or words[pos][0] == '.':
            return None
        if words[pos][0] != '==':
            return words[pos:pos + 1], pos + 1
        for end in range(pos + 1, len(words)):
            if words[end][0] == '==':
                return words[pos + 1:end], end + 1
        return None

    i = 0
    while i + 2 < len(words):
        if words[i][0].upper() != 'COPY':
            i += 1
            continue
        member = words[i + 1][0]
        if not (has_name(member.upper()) or re.fullmatch(LITERAL, member)):
            i += 1
            continue
        name = member.strip("'\"").upper()
        pos = i + 2
        if words[pos][0].upper() == 'SUPPRESS':
            pos += 1
        rules = []
        replacing = pos < len(words) and words[pos][0].upper() == 'REPLACING'
        if replacing:
            pos += 1
            while (before := operand_at(pos)) is not None:
                old, by = before
                if by >= len(words) or words[by][0].upper() != 'BY':
                    break
                after = operand_at(by + 1)
                if after is None:
                    break
                new, pos = after
                if old:
                    rules.append((tuple(word for word, *_ in old), replacement_text(new)))
        if pos < len(words) and words[pos][0] == '.' and (not replacing or rules):
            yield words[i], words[pos], name, rules
            i = pos + 1
        else:
            i += 1


def replace_copy_words(lines, rules, *, match_work=None, text_work=None):
    """Apply one non-recursive replacement pass to included text words."""
    if not rules:
        return lines
    if any(line.copy_hole for line in lines):
        # An absent member can separate words that look adjacent in the partial text.
        result = []
        for hole, part in groupby(lines, key=lambda line: line.copy_hole):
            chunk = list(part)
            result.extend(chunk if hole else replace_copy_words(chunk, rules, match_work=match_work,
                                                                text_work=text_work))
        return result

    def key(word):
        return word if word.startswith(("'", '"')) else word.upper()

    substitutions = [(tuple(map(key, before)), after) for before, after in rules]
    words = copy_words(lines)
    keys = [key(word) for word, *_ in words]
    edits = []
    i = 0
    while i < len(keys):
        for pattern, new in substitutions:
            if match_work is not None:
                match_work.take(len(pattern))
            end = i + len(pattern)
            if tuple(keys[i:end]) == pattern:
                if text_work is not None:
                    text_work.take(len(new))
                edits.append((words[i], words[end - 1], new))
                i = end
                break
        else:
            i += 1
    result = list(lines)
    for (_, first, start, _), (_, last, _, end), text in reversed(edits):
        head, tail = result[first], result[last]
        if first == last:
            result[first] = replace(head, text=head.text[:start] + text + head.text[end:])
        else:
            end_number = max(head.end_number or head.number, tail.end_number or tail.number)
            result[first] = replace(head, text=head.text[:start] + text,
                                    end_number=end_number if head.path == tail.path else head.end_number)
            for row in range(first + 1, last):
                result[row] = replace(result[row], text='')
            result[last] = replace(tail, text=' ' * min(end, 4) + tail.text[end:])
    return result


@dataclass
class Card:
    name: str
    op: str
    args: str
    site: Line
    deck: list[Line] = field(default_factory=list)
    last: Line | None = None
    limited: bool = False


def jcl_structure(text, quote='', depth=0):
    """Yield character positions and the quote/parenthesis state before each."""
    pos = 0
    while pos < len(text):
        token = text[pos]
        yield pos, token, quote, depth
        if quote:
            if token == quote:
                if text[pos + 1:pos + 2] == quote:
                    pos += 1
                else:
                    quote = ''
        elif token in "'\"":
            quote = token
        elif token == '(':
            depth += 1
        elif token == ')':
            depth = max(0, depth - 1)
        pos += 1


def jcl_part(text, op, quote='', depth=0):
    if op in ('ELSE', 'ENDIF', 'PEND'):
        return ''
    for pos, token, quoted, nested in jcl_structure(text, quote, depth):
        if quoted or nested:
            continue
        if op == 'IF':
            if re.match(r'\bTHEN\b', text[pos:], re.I) and (pos == 0 or text[pos - 1].isspace()):
                return text[:pos + 4]
        elif token.isspace():
            left, right = text[:pos].rstrip(), text[pos:].lstrip()
            if (not left or left.endswith('=') or right.startswith(('=', ','))
                    or left.endswith(',') and re.match(r"(?:[\w@$#-]+\s*=|[('\"])", right)):
                continue
            return left
    return text if quote else text.rstrip()


def operands(text):
    """Split comma-delimited operands, keeping parenthesized/quoted groups."""
    start = 0
    for pos, token, quote, depth in jcl_structure(text):
        if token == ',' and not (quote or depth):
            yield text[start:pos].strip()
            start = pos + 1
    if text[start:].strip():
        yield text[start:].strip()


def jcl_records(lines):
    """Classify records once by card state; consume delimiters before parsing JCL."""
    op = args = flavor = delimiter = ''
    block = custom = in_deck = limited = False
    for line in lines:
        raw = line.text.rstrip()
        if (flavor and raw == delimiter) or (not flavor and raw in ('//', '/*', '/*EOF')):
            yield 'boundary', line, None
            op = args = flavor = delimiter = ''
            block = custom = in_deck = False
            continue
        if flavor != 'DATA' and raw.startswith('//*'):
            continue
        text = raw[:72]
        match = JCL_CARD.fullmatch(text)
        statement = match is not None and match['op'].upper() in JCL_OPS
        quote = ''
        depth = 0
        if op and not limited:
            _, _, quote, depth = deque(jcl_structure(args + ' '), maxlen=1)[0]
        fragment = text[2:].lstrip()
        needs_continuation = (limited or quote or depth or args.endswith(',')
                              and re.match(r'[\w@$#-]+\s*=', fragment))
        continuation = (op and not in_deck and text.startswith('//') and text[2:3].isspace()
                        and not statement and (not flavor or needs_continuation))
        if flavor and not continuation and (flavor == 'DATA' or not raw.startswith('//')):
            in_deck = True
            if flavor == 'DATA' or custom or line.symbolic_fields:
                yield 'deck', line, None
            else:
                clean, block = control_text(line.text, block)
                if clean.strip() or not block and not line.text.strip():
                    yield 'deck', replace(line, text=clean), None
            continue
        if raw.startswith('//') and flavor and not continuation:
            if not statement:
                yield 'boundary', line, None
            op = args = flavor = delimiter = ''
            block = custom = in_deck = False
            if not statement:
                continue
        if statement:
            op = match['op'].upper()
            args = jcl_part(match['args'] or '', op)
            limited = False
            yield 'card', replace(line, text=text), ((match['name'] or '').upper(), op, args.upper())
        elif continuation:
            if limited:
                yield 'limit', replace(line, text=text), None
                continue
            part = jcl_part(fragment, op, quote, depth)
            # Some shipped continuations name DSN without a preceding comma.
            separator = ('' if quote else ', ' if re.match(r'DSN(?:AME)?\s*=', part, re.I)
                         and not args.endswith(',') and not depth else ' ')
            addition = separator + part
            if len(args) + len(addition) > MAX_STATEMENT_CHARS:
                limited = True
                yield 'limit', replace(line, text=text), None
                continue
            args += addition
            yield 'continue', replace(line, text=text), addition.upper()
        else:
            clean, block = control_text(line.text, block)
            if clean.strip():
                yield 'other', replace(line, text=clean), None
            continue
        fields_ = list(operands(args)) if op == 'DD' else []
        flavor = fields_[0].upper() if fields_ and fields_[0].upper() in ('*', 'DATA') else ''
        dlm = next((v.strip().strip("'\"") for arg in fields_[1:]
                    for k, eq, v in [arg.partition('=')] if eq and k.strip().upper() == 'DLM'), '')
        delimiter, custom = dlm or '/*', bool(dlm)
        block = in_deck = False


def jcl_cards(lines):
    """Yield Card objects with continuation operands folded into Card.args.

    Instream records, including restored blanks, are attached to Card.deck.
    """
    def with_blanks():
        for line in lines:
            yield line
            yield from line.jcl_blanks_after

    card = None
    for kind, line, part in jcl_records(with_blanks()):
        if kind in ('boundary', 'card'):
            if card:
                yield card
            card = Card(*part, line) if kind == 'card' else None
        elif card and kind == 'continue':
            card.args += part
            card.last = line
        elif card and kind == 'limit':
            card.limited = True
            card.args = ''
            card.last = line
        elif card and kind == 'deck' and not card.limited:
            card.deck.append(line)
    if card:
        yield card


def params(text):
    return {key.strip(): value.strip() for operand in operands(text)
            for key, mark, value in [operand.partition('=')] if mark}


def substitute(text, symbols):
    work = WorkBudget(MAX_JCL_SYMBOL_WORK, 'jcl-symbol', 'JCL symbol substitution work limit')
    pattern = re.compile(r'&([A-Z][A-Z0-9_]*)(\.)?')
    for _ in range(len(symbols) + 1):
        updated = bounded_substitution(text, pattern, symbols.get, work)
        if updated == text:
            break
        text = updated
    return text


def execution(card):
    first = next(operands(card.args), '')
    if first.startswith('PGM='):
        return 'exec-pgm', first[4:].strip("'\"")
    return 'exec-proc', first.removeprefix('PROC=').strip("'\"")


CICS_RESOURCE_COMMAND = re.compile(r'(?<![\w-])(?:DEFINE|ALTER|DELETE|ADD|REMOVE)\s+[A-Z0-9-]+\s*\(')
CICS_PROGRAM_TOKENS = re.compile(rf"{LITERAL}|[()'\"]|(?<![\w-])PROGRAM(?![\w-])")
CICS_PROGRAM_VALUE = re.compile(rf"\s*\(\s*(?:({NAME})|'({NAME})'|\"({NAME})\")\s*\)(?=$|\s|[,;])")


def program_operand(body):
    """Return the unique complete top-level PROGRAM operand and its end offset."""
    depth, operand = 0, None
    for token in CICS_PROGRAM_TOKENS.finditer(body):
        if token[0] == '(':
            depth += 1
        elif token[0] == ')':
            depth -= 1
        elif token[0] in ("'", '"'):
            return '', 0  # An unmatched delimiter cannot supply a literal value.
        elif token[0] == 'PROGRAM' and depth == 0:
            if operand is not None:
                return '', 0
            operand = CICS_PROGRAM_VALUE.match(body, token.end())
            if operand is None:
                return '', 0
    if operand is None:
        return '', 0
    return next(group for group in operand.groups() if group is not None), operand.end()


def definitions(lines):
    text = logical(lines)
    masked = strip_quoted(text)
    starts = list(re.finditer(rf'(?<![\w-])DEFINE\s+(?P<kind>TRANSACTION|PROGRAM|MAPSET|FILE|TDQUEUE)\s*\(\s*(?P<name>{NAME})\s*\)',
                              masked))
    for i, match in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
        if match['kind'] == 'TRANSACTION' and (command := CICS_RESOURCE_COMMAND.search(masked, match.end(), end)):
            end = command.start()
        body = text[match.end():end]
        start_site = lines[text.count('\n', 0, match.start())]
        _, operand_end = program_operand(body) if match['kind'] == 'TRANSACTION' else ('', 0)
        end_site = lines[text.count('\n', 0, match.end() + operand_end - 1)] if operand_end else start_site
        yield match['kind'], match['name'], body, start_site, end_site


@dataclass
class DeckItem:
    level: int
    name: str
    start: Line
    last: Line
    clause: str
    value_site: Line | None
    column: int
    children: list = field(default_factory=list)


def deck_items(lines):
    """Recover storage hierarchy without interpreting literal contents as declarations."""
    text = '\n'.join(line.text for line in lines)
    masked = strip_quoted(text)
    proc = PROCEDURE.search(masked)
    end = proc.start() if proc else len(text)
    entries = list(re.finditer(rf'(?m)(?:^|(?<=\.))[ \t]*(0?[1-9]|[1-4][0-9]|66|77|78|88)\s+({NAME})(?=[.\s]|$)',
                               masked[:end], re.I))
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line.text) + 1)

    def at(pos):
        return lines[bisect_right(offsets, pos) - 1]

    roots, stack = [], []
    for entry, following in zip(entries, [*entries[1:], None]):
        level = int(entry[1])
        if level in (66, 78, 88):
            continue
        clause = text[entry.end():following.start() if following else end].rstrip()
        value = re.search(rf'\bVALUE\s+(?:IS\s+)?({LITERAL})', clause, re.I)
        column = entry.start(1) - text.rfind('\n', 0, entry.start(1)) + 7
        item = DeckItem(level, entry[2].upper(), at(entry.start(1)), at(entry.end() + max(len(clause) - 1, 0)),
                        clause, at(entry.end() + value.start(1)) if value else None, column)
        while stack and (stack[-1].level == 77 or level == 77 or stack[-1].level >= level):
            stack.pop()
        (stack[-1].children if stack else roots).append(item)
        stack.append(item)
    return roots


def deck_record(item, path):
    """Assemble a fixed-width record; do not turn an unspecified field into a literal."""
    layout = strip_quoted(item.clause)
    if re.search(r'\b(?:OCCURS|REDEFINES)\b', layout, re.I):
        return None
    if item.children:
        chunks, symbolic, offset = [], [], 0
        end = item.start.number
        for child in item.children:
            record = deck_record(child, path)
            if record is None or offset + len(record.text) > 80:
                return None
            chunks.append(record.text)
            symbolic.extend(replace(f, offset=f.offset + offset) for f in record.symbolic_fields)
            offset += len(record.text)
            end = record.end_number or record.number
        return Line(path, item.start.number, ''.join(chunks), end_number=end,
                    symbolic_fields=tuple(symbolic), deck_record_column=item.column)
    pic = re.search(r'\bPIC(?:TURE)?\s+(?:IS\s+)?X(?:\((\d{1,4})\))?(?=[\s.]|$)', layout, re.I)
    if not pic:
        return None
    width = int(pic[1] or 1)
    if not 1 <= width <= 80:
        return None
    end = item.last.end_number or item.last.number
    value = re.search(rf'\bVALUE\s+(?:IS\s+)?({LITERAL})', item.clause, re.I)
    if item.value_site and value:
        quote = value[1][0]
        literal = value[1][1:-1].replace(quote * 2, quote)
        if len(literal) <= width:
            return Line(path, item.value_site.number, literal.ljust(width), end_number=end,
                        deck_record_column=item.column)
        return None
    symbolic = () if item.name == 'FILLER' and re.search(r'\bVALUE\s+(?:IS\s+)?SPACES?\b', layout, re.I) else (
        SymbolicDeckField(item.name, 0, width, item.start.number, end),)
    return Line(path, item.start.number, ' ' * width, end_number=end,
                symbolic_fields=symbolic, deck_record_column=item.column)


def generated_jobs(source, lines):
    """Yield (declaration_line, records) for JOB literals and their storage siblings.

    Each record carries the deck's DeckDeclaration: source path, JOB declaration
    line and column, and enclosing data-item aliases. The column distinguishes
    declarations on the same line. Line.deck_kind classifies the record;
    Line.symbolic_fields holds zero-based record offsets, widths and source
    declaration spans.
    """
    if not any(re.search(r"[\"']//[\w@$#.-]+\s+JOB\b", line.text, re.I) for line in lines):
        return

    def scan(items, groups):
        pending = []
        for item in items:
            record = deck_record(item, source.path)
            aliases = ()
            # A one-child group and its child describe the same physical record.
            # Keep the literal's locator and retain the group's name as a storage alias.
            while record is not None and len(item.children) == 1:
                child = item.children[0]
                nested = deck_record(child, source.path)
                if nested is None or nested.text != record.text:
                    break
                aliases += ((item.name, item.start.number),)
                item, record = child, nested
            if record is not None:
                pending.append((item, record, aliases))
            elif pending:
                yield groups, pending
                pending = []
            if item.children:
                yield from scan(item.children, (*groups, *aliases, (item.name, item.start.number)))
        if pending:
            yield groups, pending

    def coordinate(record):
        return record.number, record.deck_record_column

    def deck_rows(identity, records, aliases):
        if len(records) == 1 and aliases:
            identity = replace(identity, groups=(*identity.groups, *aliases))
            records = [replace(records[0], deck=identity)]
        return identity.number, records

    for groups, candidates in scan(deck_items(lines), ()):
        events = {coordinate(record): (kind, part) for kind, record, part in
                  jcl_records(record for _, record, _ in candidates)}
        identity, records, header_aliases = None, [], ()
        for item, record, aliases in candidates:
            kind, part = events.get(coordinate(record), ('comment', None) if record.text.startswith('//*') else ('', None))
            if kind == 'card' and part[1] == 'JOB' and not record.symbolic_fields:
                if records:
                    yield deck_rows(identity, records, header_aliases)
                identity = DeckDeclaration(source.path, item.start.number, groups, item.column)
                records, header_aliases = [], aliases
            if identity is None:
                continue
            if kind and kind != 'other':
                records.append(replace(record, deck=identity, deck_kind=kind))
            if not kind or kind == 'other' or kind == 'boundary' and record.text.rstrip() in ('//', '/*EOF'):
                if records:
                    yield deck_rows(identity, records, header_aliases)
                identity, records = None, []
        if records:
            yield deck_rows(identity, records, header_aliases)


SCHEDULER_PRODUCT_NAME = r'CONTROL-?M|CTM|CA-?7|OPC|TWS|ZEKE|AUTOSYS|JOBTRAC'
SCHEDULER_ROOT_PREFIX = rf'(?P<product>{SCHEDULER_PRODUCT_NAME}|CTM[A-Z]+)\s+'
SCHEDULED_JOB = re.compile(rf'^(?:{SCHEDULER_ROOT_PREFIX})?(?:SCHEDULE\s+JOB|DEFINE\s+SCHEDULED\s+JOB)'
                           rf'\s*[:= ]+(?P<job>{NAME})(?=$|[,\s])')
PRODUCT_JOB = re.compile(rf'^{SCHEDULER_ROOT_PREFIX}(?:DEFINE\s+)?JOB\s*[:= ]+(?P<job>{NAME})(?=$|[,\s])')
AUTOSYS_JOB = re.compile(rf'^INSERT_JOB\s*:\s*(?P<job>{NAME})\s+JOB_TYPE\s*:\s*[A-Z][A-Z0-9_]*(?=$|[,\s])')
AUTOSYS_ATTRIBUTE = re.compile(r'(?:%s)\s*:\s*\S.*' % '|'.join(
    'ALARM_IF_FAIL ALARM_IF_TERMINATED APPLICATION AUTO_DELETE AUTO_HOLD AVG_RUNTIME BOX_FAILURE BOX_NAME BOX_SUCCESS '
    'BOX_TERMINATOR CHK_FILES COMMAND CONDITION COPY_JCL DATE_CONDITIONS DAYS_OF_WEEK DESCRIPTION ENVVARS '
    'EXCLUDE_CALENDAR FAIL_CODES GROUP HEARTBEAT_INTERVAL INTERACTIVE JCL_LIBRARY JCL_MEMBER JOB_CLASS JOB_LOAD '
    'JOB_TERMINATOR MACHINE MAX_EXIT_SUCCESS MAX_RUN_ALARM MIN_RUN_ALARM MUST_COMPLETE_TIMES MUST_START_TIMES N_RETRYS '
    'NOTIFICATION_EMAILADDRESS NOTIFICATION_ID NOTIFICATION_MSG OWNER PERMISSION PRIORITY PROFILE RESOURCES '
    'RUN_CALENDAR RUN_WINDOW SEND_NOTIFICATION SERVICE_DESK SHELL START_MINS START_TIMES STD_ERR_FILE STD_IN_FILE '
    'STD_OUT_FILE SUCCESS_CODES TERM_RUN_TIME TIMEZONE ULIMIT WATCH_FILE WATCH_FILE_MIN_SIZE WATCH_FILE_TYPE '
    'WATCH_INTERVAL'.split()))
SCHEDULER_HEADER = re.compile(rf'^(?:{SCHEDULER_ROOT_PREFIX})?SCHEDULE\s+{NAME}\s*:?')
SCHEDULED_MEMBER = re.compile(rf'^(?:JOB\s*[:= ]+|[A-Z0-9@$#_-]+#)(?P<job>{NAME})(?=$|[,\s])')
SCHEDULER_PRODUCT_OPERAND = re.compile(
    rf'[,\s]+(?:PRODUCT|SCHEDULER)\s*[:=]\s*(?:{SCHEDULER_PRODUCT_NAME})(?=$|[,\s])')
SCHEDULE_SUCCESSOR = re.compile(
    rf'^(?:{SCHEDULER_ROOT_PREFIX})?(?:SCHEDULE\s+)?(?:SUCCESSOR|DEPENDENCY)\s+(?:JOB\s+)?'
    rf'(?P<origin>{NAME})(?:\s*->\s*|\s+(?:TO\s+)?)(?:JOB\s+)?(?P<target>{NAME})$')
SCHEDULE_ORDER = re.compile(rf'\s+(?P<order>AFTER|BEFORE)\s+(?:JOB\s+)?(?P<peer>{NAME})$')
SCHEDULE_OPTIONS = re.compile(
    rf'(?:[,\s]+[A-Z][A-Z0-9_-]*\s*[:=]\s*(?:{LITERAL}|[A-Z0-9_@$#*./:+%&()-]+))*(?:{SCHEDULE_ORDER.pattern})?')
SCHEDULE_END = frozenset(('END', 'ENDSCHEDULE', 'END-SCHEDULE'))
# Clauses between a schedule header and its jobs. A clause that ends like a sentence is not a typed record.
SCHEDULE_CLAUSE = re.compile(
    rf':|DESCRIPTION\s+{LITERAL}|(?:ON|EXCEPT|FREEDAYS|AT|UNTIL|ONUNTIL|DEADLINE|EVERY|CARRYFORWARD|MATCHING|FOLLOWS|NEEDS|'
    r'OPENS|PRIORITY|PROMPT|LIMIT|KEYSCHED|KEYJOB|CONFIRMED|DRAFT|TIMEZONE|TZ|VALIDFROM|VARTABLE)(?:\s.*(?<![.!?]))?')


def job_command(line):
    text = line.text.strip().upper()
    if text.startswith('//') and (card := JCL_CARD.fullmatch(text)) and card['op'] == 'COMMAND':
        return (card['args'] or '').strip(" '\"")
    return text


SUBMIT_MEMBER = re.compile(rf'^(?:TSO\s+)?SUBMIT\s+(?:\(?\s*)[\'\"]?'
                           rf'(?:[A-Z0-9@$#_.-]+\(({NAME})\)|(?:[A-Z0-9_.-]+/)*({NAME})(?:\.JCL)?)(?=[\'\"\s,;)]|$)')


def submit_member(command):
    match = SUBMIT_MEMBER.match(command)
    return (match[1] or match[2]) if match else ''


def scheduler_job(text, in_schedule):
    match = SCHEDULED_JOB.match(text) or PRODUCT_JOB.match(text) or AUTOSYS_JOB.match(text)
    if not match and in_schedule:
        match = SCHEDULED_MEMBER.match(text)
    if match and SCHEDULE_OPTIONS.fullmatch(text, match.end()):
        return match
    return None


def scheduler_definitions(lines):
    """Yield (job_name, definition_line, schedule_header, product_proof_line).

    The last two fields may be None. Product proof can be on the definition
    itself or on the schedule header.
    """
    header = product_header = None
    for line in lines:
        text = job_command(line)
        if match := SCHEDULER_HEADER.fullmatch(text):
            header = line
            product_header = line if re.fullmatch(SCHEDULER_PRODUCT_NAME, match['product'] or '') else None
        elif text in SCHEDULE_END:
            header = product_header = None
        elif match := scheduler_job(text, header is not None):
            explicit = SCHEDULER_PRODUCT_OPERAND.match(text, match.end())
            if match.re is SCHEDULED_MEMBER:
                proof = line if explicit else product_header
            elif match.re is AUTOSYS_JOB:
                proof = None
            else:
                proof = line if explicit or re.fullmatch(SCHEDULER_PRODUCT_NAME, match['product'] or '') else None
            yield match['job'], line, header, proof


def has_name(value):
    return bool(re.fullmatch(NAME, value))


def pregap(kind, *, source=None, name='', caller='', site=None, side=None):
    if name:
        scope = side if side is not None else source.key if source else 'OUTSIDE'
        if kind == 'sql-table':
            identity = publish_sql_name(name, source._protected if source else None)
        elif source is None or kind.startswith('dataset'):
            identity = encode_identity(name)
        else:
            identity = source.publish_name(name)
        return f'KEY:{kind}:{scope}:{identity}'
    return f'KEY:{kind}:{caller}@{site.site}'


def transaction_endpoint(source, name):
    return f'TRAN:{source.path}:{source.publish_name(name)}'


@dataclass
class Unit:
    source: Source
    name: str
    kind: str
    start: int
    end: int | None
    lines: list[Line]
    id: str = ''
    host: str = ''
    component: str = ''
    roots: set[str] = field(default_factory=set)
    root_sites: set[str] = field(default_factory=set)
    root_note: str = ''
    copies: dict[str, str] = field(default_factory=dict)
    support: set[str] = field(default_factory=set)
    dsns: dict[str, tuple[str, str]] = field(default_factory=dict)
    db: set[str] = field(default_factory=set)
    gaps: set[str] = field(default_factory=set)
    expanded: list[Line] = field(default_factory=list)
    procedure_copy_sites: set[str] = field(default_factory=set)

    @property
    def evidence(self):
        if self.end is None:
            return f'Inventory read failed: {self.source.path}'
        return f'{self.source.path}:{self.start}-{max(self.start, self.end)}'


@dataclass
class Edge:
    origin: str
    target: str
    kind: str
    state: str
    crossing: bool
    details: set[str] = field(default_factory=set)
    sites: set[tuple[str, int, str, str, str]] = field(default_factory=set)
    gaps: set[str] = field(default_factory=set)
    evidence: set[str] = field(default_factory=set)

    @property
    def established(self):
        return any(site[-1] != 'candidate' for site in self.sites)

    @property
    def literal(self):
        return any(site[-2:] == ('static', 'literal') for site in self.sites)


@dataclass(frozen=True)
class NativeDeckRecord:
    target: str | int
    position: int
    minimum_width: int


@dataclass(frozen=True)
class NativeSubmission:
    context: str
    source: Source
    target: str
    name: str
    site: Line
    end: Line
    bound: bool
    evidence: tuple[str, ...]


def manual_roots(source):
    headings = {'installation on the mainframe': 'setup', 'running full batch': 'daily'}
    header = re.compile(r'^\s*\|\s*Jobname\s*\|\s*What it does\s*\|\s*$', re.I)
    separator = re.compile(r'^\s*\|\s*:?-+:?\s*\|\s*:?-+:?\s*\|\s*$')
    member = re.compile(rf'^\s*\|\s*({NAME})\s*\|\s*([^|]+)\|\s*$')
    sections = defaultdict(list)
    lines = source.lines if source else []
    section, depth = '', 0
    for number, text in enumerate(lines, 1):
        if heading := re.match(r'^(#{1,6})(?=\s)', text):
            title = text[heading.end():].strip().rstrip('#').rstrip()
            if title:
                name = headings.get(title.lower(), '')
                if name or len(heading[1]) <= depth:
                    section, depth = name, len(heading[1])
        if section and re.fullmatch(r'\s*[-*+]\s+Execute the following JCLs in order\s*[:.]?\s*', text, re.I):
            sections[section].append(number)
    result, missing = {}, {}
    for section in headings.values():
        starts = sections[section]
        table = defaultdict(set)
        if len(starts) == 1:
            number = starts[0]
            while number < len(lines) and not lines[number].strip():
                number += 1
            if number + 1 < len(lines) and header.fullmatch(lines[number]) and separator.fullmatch(lines[number+1]):
                number += 2
                while number < len(lines) and lines[number].lstrip().startswith('|'):
                    row = member.fullmatch(lines[number])
                    if not row or not row[2].strip() or row[1].isdecimal():
                        table.clear()
                        break
                    table[row[1]].add(f'README.md:{number+1}')
                    number += 1
        if not table:
            site = f'README.md:{starts[0]}' if starts else 'README.md'
            missing[section] = f'{site}: {section} run list is unavailable, malformed or ambiguous'
        result[section] = table
    return result['setup'], result['daily'], missing


COMPONENTS = {
    'ONLINE-NAV': 'CC00 CM00 CA00', 'ONLINE-ACCOUNT': 'CAVW CAUP',
    'ONLINE-CARD': 'CCLI CCDL CCUP CDV1', 'ONLINE-TRANSACTION': 'CT00 CT01 CT02 CB00',
    'ONLINE-REPORT': 'CR00', 'ONLINE-USER': 'CU00 CU01 CU02 CU03',
}
TRAN_COMPONENT = {name: group for group, names_ in COMPONENTS.items() for name in names_.split()}
CALL = re.compile(rf'\bCALL\s+({LITERAL}|{NAME})', re.I)
DSN_VALUE = r"[A-Z0-9&*@$#_.-]+(?:\([A-Z0-9@$#+-]+\))?"
CATALOGUE_KINDS = 'NONVSAM CLUSTER DATA INDEX PATH AIX GDG ALTERNATEINDEX USERCATALOG'
CATALOGUE = re.compile(rf"(?:{'|'.join(CATALOGUE_KINDS.split())})\s+-+\s+({DSN_VALUE})")
CATALOGUE_QUERY = ('Scan each catalogue record after removing leading whitespace and LISTCAT printer prefixes '
                   f'(spaces, 0, 1, hyphens); match {CATALOGUE_KINDS} followed by a dash separator and a dataset name')
MAX_STATEMENT_CHARS = 16_384


class AnalysisLimit(Exception):
    def __init__(self, kind, reason, site=None):
        super().__init__(reason)
        self.kind = kind
        self.site = site


MAX_COPY_DEPTH = 32
MAX_COPY_LINES = 50_000
MAX_COPY_CHARS = 2_000_000
MAX_COPY_MATCH_WORK = 1_000_000
MAX_PROC_DEPTH = 32
MAX_JCL_WORK = 30_000
MAX_JCL_SYMBOL_CHARS = 4_096
MAX_JCL_SYMBOL_WORK = 100_000
MAX_COBOL_NESTING = 64
MAX_COBOL_TOKENS = 100_000
MAX_COBOL_STATES = 160_000
MAX_COBOL_TRANSITIONS = 400_000
MAX_PERFORM_CYCLE_WORK = 100_000
MAX_ESSENTIAL_WORK = 5_000_000
MAX_ESSENTIAL_REGION_MEMBERS = 600_000

REFERENCE_WORK_LIMITS = frozenset(('copy-expansion', 'jcl-expansion', 'jcl-symbol', 'cobol-nesting', 'cobol-flow'))
ANALYSIS_LIMIT_REASONS = {
    'copy-expansion': 'COPY expansion budget', 'jcl-expansion': 'JCL expansion budget',
    'jcl-symbol': 'JCL symbol substitution budget', 'cobol-nesting': 'COBOL nesting budget',
    'cobol-flow': 'COBOL flow budget', 'cobol-essential': 'COBOL essential-flow reduction budget',
    'cobol-cycles': 'COBOL recursive PERFORM enumeration budget', 'batch-dataflow': 'COBOL batch CALL analysis budget',
    'sql-statement': 'normalized SQL or DL/I statement length', 'catalogue-record': 'normalized catalogue record length',
    'technology-statement': 'normalized technology-query statement length',
}


class WorkBudget:
    def __init__(self, amount, kind, reason):
        self.remaining = amount
        self.kind = kind
        self.reason = reason

    def take(self, count=1, *, site=None):
        self.remaining -= count
        if self.remaining < 0:
            raise AnalysisLimit(self.kind, self.reason, site)


def catalogue_name(text):
    match = CATALOGUE.match(text.lstrip().lstrip('01 -').upper())
    return match[1] if match else ''


DSNAME = re.compile(rf"\b(?:DSNAME|NAME)\s*\(\s*['\"]?({DSN_VALUE})")


def dataset_operand(value):
    """Classify a DD operand without treating unbound qualifiers as temporaries."""
    raw = value.strip("'\" ").upper()
    name = re.sub(r'\([+-]?\d+\)$', '', raw)
    if raw == 'NULLFILE':
        return raw, 'dataset-placeholder'
    if (raw.startswith('&&') or raw == '*' or re.fullmatch(rf'{DSN_VALUE}', raw) and '(' in name
            or '&' not in name and re.search(
                r'(?:^|\.)(?:LOADLIB|LINKLIB|PROCLIB|SDFHLOAD|SIGYCOMP|PARMLIB|CNTL|JCL|PROC)(?:\.|$)', name)):
        return raw, 'dataset-skipped'
    if not name or not re.fullmatch(DSN_VALUE, name):
        return '', 'symbolic'
    return name, 'symbolic' if '&' in name or '*' in name else 'literal'


def dataset_name(value):
    """Return a countable literal name; GDG relatives share their base name."""
    name, kind = dataset_operand(value)
    return name if kind == 'literal' else ''


def catalogue_rows(lines):
    """Yield (CICS file, dataset) from an archive's catalogue table; the file is '' where the table names none."""
    for row in csv.DictReader(line.text for line in lines):
        dsn = (row.get('dataset') or '').strip().upper()
        if re.fullmatch(DSN_VALUE, dsn):
            yield (row.get('fct name') or '').strip().upper(), dsn


def operand(text, key):
    match = re.search(rf'\b{key}\s*\(\s*({LITERAL}|{NAME})', text)
    return match[1] if match else ''


def literal_name(token):
    if token.startswith(("'", '"')):
        name = token[1:-1].strip()
        return name if has_name(name) and not name.isdecimal() else ''
    return ''


SQL_STATEMENT = 'SQL-STATEMENT'
SQL_IDENTIFIER = r'(?:"(?:[^"\n]|"")+"|[A-Z_@$#][A-Z0-9_@$#]*)'
SQL_LEXEME = re.compile(rf"{LITERAL}|{SQL_IDENTIFIER}|\S")
SQL_MASK_START = re.compile(r"['\"]|--|/\*")
SQL_QUOTE_END = {quote: re.compile(f'[{quote}\\n]') for quote in "'\""}
DATABASE_BLOCK = re.compile(r'\bEXEC\s+(SQL|DLI)\b|\bEND-EXEC\b')
SQL_CREATE = r'CREATE\s+(?:OR\s+REPLACE\s+)?(?:GLOBAL\s+TEMPORARY\s+|TEMPORARY\s+)?'
SQL_INDIRECT_KIND = r'(?:MATERIALIZED\s+)?VIEW|SYNONYM|ALIAS'
DATABASE_INDIRECTION = re.compile(rf'(?:{SQL_CREATE}|(?:ALTER|DROP|REFRESH|RENAME|COMMENT\s+ON)\s+)'
                                  rf'({SQL_INDIRECT_KIND})\b')
DATABASE_DDL = re.compile(rf'(?m)^[^\S\n]*(?:{SQL_CREATE}TABLE\b|DECLARE\b|{DATABASE_INDIRECTION.pattern})')
DECLARE_TABLE = re.compile(r'\sTABLE\b')
DATABASE_QUERY = ('database_facts: typed COBOL with scoped COPY expansion for cited uses, and SQL/DDL and IMS members; '
                  'EXEC SQL … END-EXEC, dynamic SQL including prepared-statement DESCRIBE, CREATE/DECLARE TABLE, '
                  'typed view, synonym or alias, EXEC DLI … END-EXEC and IMS DBD, PSBGEN, PCB, SEGM, SENSEG statements')


def sql_mask(text, *, comments_only=False, on_unclosed=None):
    """Blank SQL comments/literals without shifting physical statement locations."""
    chunks = []
    pos = 0
    while match := SQL_MASK_START.search(text, pos):
        start, end = match.span()
        marker = match[0]
        quoted = marker in SQL_QUOTE_END
        if quoted:
            while stop := SQL_QUOTE_END[marker].search(text, end):
                end = stop.end()
                if stop[0] == '\n':
                    end -= 1
                    break
                if text[end:end+1] != marker:
                    break
                end += 1
            else:
                end = len(text)
        elif marker == '--':
            stop = text.find('\n', end)
            end = len(text) if stop < 0 else stop
        else:
            stop = text.find('*/', end)
            if stop < 0 and on_unclosed is not None:
                on_unclosed(start)
            end = len(text) if stop < 0 else stop + 2
        hidden = text[start:end]
        chunks.extend((text[pos:start], hidden if quoted and comments_only else
                       re.sub(r'[^\n]+', lambda m: ' ' * len(m[0]), hidden)))
        pos = end
    chunks.append(text[pos:])
    return ''.join(chunks)


def sql_identifier(tokens, i):
    """Read a qualified SQL identifier; literals and host variables are not relation names."""
    names = []
    while i < len(tokens) and re.fullmatch(SQL_IDENTIFIER, tokens[i]):
        token = tokens[i]
        if token.startswith('"'):
            token = token[1:-1].replace('""', '"')
        # Keep each qualified component distinct from dots and the SQL-STATEMENT tag.
        names.append(encode_identity(token, sql_component=True))
        i += 1
        if i + 1 >= len(tokens) or tokens[i] != '.' or not re.fullmatch(SQL_IDENTIFIER, tokens[i + 1]):
            break
        i += 1
    return '.'.join(names), i


def sql_statement(body):
    """Return named relations, declarations, and whether the statement is statically known."""
    tokens = SQL_LEXEME.findall(sql_mask(body, comments_only=True))
    if not tokens:
        return set(), set(), False
    if tokens[0] == 'DESCRIBE':
        if tokens[1:2] == ['TABLE']:
            name, end = sql_identifier(tokens, 2)
            if name and tokens[2] not in ('INTO', 'USING') and tokens[end:end+1] != ['.']:
                return {('table', name)}, set(), True
            return set(), set(), False
        # OUTPUT is optional for a prepared statement. Its name and the
        # descriptor in INTO are not relation names.
        if tokens[1:2] in (['INPUT'], ['OUTPUT'], [':']) or tokens[2:3] == ['INTO']:
            return set(), set(), False
    text = sql_mask(body).strip()
    declarations = set()
    head = re.match(rf'{SQL_CREATE}(TABLE|{SQL_INDIRECT_KIND})\b', text)
    declared = re.match(rf'DECLARE\s+({SQL_IDENTIFIER}(?:\s*\.\s*{SQL_IDENTIFIER})*)\s+TABLE\b',
                        sql_mask(body, comments_only=True).strip())
    if head:
        start = len(head[0].split())
        # IF NOT EXISTS is an option on some SQL dialects, not a relation name.
        if tokens[start:start+3] == ['IF', 'NOT', 'EXISTS']:
            start += 3
        name, _ = sql_identifier(tokens, start)
        if name:
            declarations.add((head[1].split()[-1].lower(), name))
    elif declared:
        name, _ = sql_identifier(tokens, 1)
        if name:
            declarations.add(('table', name))

    ctes = set()
    if tokens[0] == 'WITH':
        i = 2 if tokens[1:2] == ['RECURSIVE'] else 1
        while i < len(tokens):
            name, i = sql_identifier(tokens, i)
            if not name:
                break
            if tokens[i:i+1] == ['(']:
                while i < len(tokens) and tokens[i] != ')':
                    i += 1
                i += 1
            if tokens[i:i+2] != ['AS', '(']:
                break
            ctes.add(name)
            depth, i = 1, i + 2
            while i < len(tokens) and depth:
                depth += (tokens[i] == '(') - (tokens[i] == ')')
                i += 1
            if tokens[i:i+1] != [',']:
                break
            i += 1

    relations, queries, from_lists = set(), set(), set()
    depth = 0
    for i, token in enumerate(tokens):
        previous = tokens[i-1] if i else ''
        following = tokens[i+1:i+2]
        if token == '(':
            depth += 1
        elif token == ')':
            queries.discard(depth)
            from_lists.discard(depth)
            depth = max(0, depth - 1)
        if token in ('SELECT', 'DELETE'):
            queries.add(depth)
            from_lists.discard(depth)
        elif token in ('WHERE', 'GROUP', 'HAVING', 'ORDER', 'UNION', 'INTERSECT', 'EXCEPT',
                       'FETCH', 'LIMIT', 'OFFSET', 'FOR', 'SET', 'ON', 'VALUES'):
            from_lists.discard(depth)
        from_item = ((token in ('FROM', 'JOIN') and depth in queries)
                     or token == ',' and depth in from_lists
                     or token == 'USING' and tokens[0] == 'MERGE')
        target = (token == 'INTO' and previous in ('INSERT', 'MERGE')
                  or token == 'UPDATE' and (i == 0 or previous == ')' and not depth and tokens[0] == 'WITH')
                  or token == 'TABLE' and previous in ('ALTER', 'TRUNCATE', 'LOCK', 'DROP'))
        if not from_item and not target:
            continue
        if token in ('FROM', 'JOIN'):
            from_lists.add(depth)
        start = i + 2 if following in (['ONLY'], ['LATERAL']) else i + 1
        name, end = sql_identifier(tokens, start)
        if name and name not in ctes and not (from_item and tokens[end:end+1] == ['(']):
            relations.add(('table', name))

    dynamic = bool(re.match(r'(?:PREPARE|EXECUTE)\b|CALL\s*:', text)
                   or re.match(r'DECLARE\s+\S+\s+.*?\bCURSOR\b.*?\bFOR\s+(?!SELECT\b|WITH\b|VALUES\b)\S',
                               text, re.S))
    return relations, declarations, not dynamic


def database_blocks(lines, *, standalone=False, on_unclosed=None):
    """Yield SQL and DL/I statements with stable, copy-aware identities."""
    text = logical(lines)
    offsets = [0, *(m.end() for m in re.finditer('\n', text))]
    unclosed_offset = len(text)

    def unclosed(offset):
        nonlocal unclosed_offset
        unclosed_offset = offset
        if on_unclosed is not None:
            on_unclosed(lines[bisect_right(offsets, offset) - 1])

    masked = sql_mask(text, on_unclosed=unclosed if standalone else None)
    ordinal = Counter()
    occupied = []

    def fact(kind, start, body_start, end, *, stop=None, complete=True):
        first = bisect_right(offsets, start) - 1
        last = bisect_right(offsets, (end if stop is None else stop) - 1)
        line = lines[first]
        key = line.site, line.included_from
        ordinal[key] += 1
        site = '@'.join(filter(None, (f'{line.site}#{ordinal[key]}', line.included_from)))
        body = text[body_start:end] if end - body_start <= MAX_STATEMENT_CHARS else None
        return kind, site, lines[first:last], body, complete and end <= unclosed_offset

    current = None
    for match in DATABASE_BLOCK.finditer(masked):
        if current:
            stop = match.start() if match[1] else match.end()
            yield fact(current[1], current.start(), current.end(), match.start(), stop=stop, complete=not match[1])
            occupied.append((current.start(), stop))
            current = None
        if match[1]:
            current = match
    if current:
        yield fact(current[1], current.start(), current.end(), len(text), complete=False)
        occupied.append((current.start(), len(text)))

    # DDL decks also occur as standalone evidence, without EXEC SQL delimiters.
    parts, position = [], 0
    for start, stop in occupied:
        parts.extend((masked[position:start], re.sub(r'[^\n]', ' ', masked[start:stop])))
        position = stop
    masked = ''.join((*parts, masked[position:]))
    if standalone:
        start = 0
        for end in [*(m.start() for m in re.finditer(';', masked)), len(masked)]:
            first = re.search(r'\S', masked[start:end])
            if first:
                offset = start + first.start()
                stop = end + 1 if end < len(masked) else offset + len(sql_mask(text[offset:end], comments_only=True).rstrip())
                yield fact('SQL', offset, offset, end, stop=stop)
            start = end + 1
    else:
        starts = list(DATABASE_DDL.finditer(masked))
        for i, match in enumerate(starts):
            start = match.start() + len(match[0]) - len(match[0].lstrip())
            limit = starts[i+1].start() if i+1 < len(starts) else len(text)
            end = masked.find(';', start, limit)
            stop = limit if end < 0 else end
            if match[0].endswith('DECLARE') and not DECLARE_TABLE.search(masked, match.end(), stop):
                continue
            yield fact('SQL-DDL', start, start, stop)


def ims_objects(lines):
    """Read named IMS definition and sensitivity statements, never record literals."""
    statements = re.compile(rf'^\s*(?:{NAME}\s+)?(DBD|PSBGEN|SEGM|PCB|SENSEG)\s+(.*)$')
    operands = {'DBD': ('dbd', 'NAME'), 'PSBGEN': ('psb', 'PSBNAME'), 'SEGM': ('segment', 'NAME'),
                'PCB': ('dbd', 'DBDNAME'), 'SENSEG': ('segment', 'NAME')}
    for line in lines:
        if match := statements.match(line.text.upper()):
            kind, key = operands[match[1]]
            if value := re.search(rf'\b{key}\s*=\s*({NAME})(?=\s|,|$)', strip_quoted(match[2])):
                yield (kind, value[1]), line.site, match[1] in ('DBD', 'PSBGEN', 'SEGM')


SQL_DATA_ACCESS = re.compile(r'^(?:SELECT|WITH|INSERT|UPDATE|DELETE|MERGE|TRUNCATE)\b'
                             r'|^DECLARE\b.*?\bCURSOR\b.*?\bFOR\s+(?:SELECT|WITH)\b', re.S)
DLI_SEGMENT_ACCESS = re.compile(r'^\s*(?:GU|GN|GNP|GHU|GHN|GHNP|ISRT|REPL|DLET)\b')


def sql_data_access(body):
    """Distinguish queries and writes from definitions and metadata operations."""
    return SQL_DATA_ACCESS.match(sql_mask(body).lstrip()) is not None


@dataclass
class DatabaseFacts:
    definitions: dict = field(default_factory=lambda: defaultdict(set))
    unattributed_definitions: dict = field(default_factory=lambda: defaultdict(set))
    uses: dict = field(default_factory=lambda: {side: defaultdict(lambda: defaultdict(set))
                                                for side in ('INSIDE', 'OUTSIDE', UNATTRIBUTED)})
    sql: dict = field(default_factory=lambda: defaultdict(dict))
    open_sites: dict = field(default_factory=lambda: defaultdict(set))
    scopes: Counter = field(default_factory=Counter)

    @property
    def shared(self):
        return {key for key in self.uses['INSIDE'].keys() & self.uses['OUTSIDE'].keys()
                if key[0] in ('table', 'segment') and not (
                    key[0] == 'table' and key not in self.definitions and any(
                        (kind, key[1]) in self.definitions for kind in ('view', 'synonym', 'alias')))}

    @property
    def evidence(self):
        context = self.scopes[UNATTRIBUTED]
        return (f'{DATABASE_QUERY}; all readable INSIDE ({self.scopes["INSIDE"]}), '
                f'OUTSIDE including archive members ({self.scopes["OUTSIDE"]})'
                + (f', and unattributed context ({context})' if context else ''))

    def present(self, key):
        kind, name = key
        return key in self.definitions or kind == 'table' and any(
            (other, name) in self.definitions for other in ('view', 'synonym', 'alias'))


def database_side(source, model):
    return UNATTRIBUTED if model.universe.unresolved_attribution(source) else source.side


def database_member(source, model):
    """Select database source adapters, not prose, records, or flattened JCL DD payloads."""
    path = PurePosixPath(source.private_member)
    suffix = path.suffix.lower()
    if (source.text is None or source.path in model.universe.unreadable
            or path.stem.casefold() == 'readme' or suffix in ('.md', '.rst', '.adoc')
            or source.role not in ('program', 'copybook', 'control member', 'unattributed')):
        return None
    adapter, lines = search_source(source, model.lines[source.path])
    if adapter.role == 'program' and not declared_program_id(lines):
        return None
    standalone = suffix in SQL_MEMBER_SUFFIXES
    if not standalone and adapter.role not in ('program', 'copybook', 'control member'):
        return None
    operations = adapter.role == 'program' or standalone or suffix in IMS_MEMBER_SUFFIXES
    return adapter.role, lines, standalone, operations


def database_use_chain(records):
    """Keep each physical statement fragment with the COPY invocations that inserted it."""
    first = last = records[0]
    sites = []
    for line in records[1:]:
        if (line.path, line.included_from) != (last.path, last.included_from) or line.number < last.number:
            sites.extend((first.through(last), *first.copy_sites))
            first = line
        last = line
    sites.extend((first.through(last), *first.copy_sites))
    return tuple(dict.fromkeys(sites))


def scan_database_member(model, facts, source, lines, *, standalone=False, operations=True, on_limit=None):
    side = database_side(source, model)
    uses = facts.uses[side]
    definitions = facts.unattributed_definitions if side == UNATTRIBUTED else facts.definitions
    lines = [line for line in lines if not line.debug]

    def limited(reason, line):
        limit = AnalysisLimit('sql-statement', reason, line)
        if on_limit is None:
            model.limit_analysis(source, limit)
        else:
            on_limit(limit)

    def unclosed(line):
        limited('unterminated SQL block comment', line)

    for kind, site, records, body, complete in database_blocks(lines, standalone=standalone, on_unclosed=unclosed):
        line = records[0]
        if not operations and kind == 'DLI':
            continue
        if body is None:
            limited('normalized SQL or DL/I statement length', line)
            continue
        complete = complete and not any(record.copy_hole for record in records)
        if kind == 'DLI':
            if not complete:
                continue
            masked = sql_mask(body)
            for match in re.finditer(r'\b(SEGMENT|PSB|DBD)\s*\(', masked):
                if match[1] == 'SEGMENT' and not DLI_SEGMENT_ACCESS.match(masked):
                    continue
                selector = re.match(rf'\s*({LITERAL}|{NAME})\s*\)', body[match.end():])
                if selector and has_name(argument := selector[1].strip('\'"')):
                    uses[match[1].lower(), argument][source.path].add(database_use_chain(records))
            continue
        objects, definitions_, known = sql_statement(body)
        if indirect := DATABASE_INDIRECTION.match(sql_mask(body).lstrip()):
            facts.open_sites[indirect[1].split()[-1].lower()].add(line.site)
        if complete:
            for key in definitions_:
                definitions[key].add((source.path, line.site))
        if operations and complete and known and objects and sql_data_access(body):
            chain = database_use_chain(records)
            for key in objects:
                uses[key][source.path].add(chain)
        if operations and kind == 'SQL':
            facts.sql[source.path][site] = objects, known and complete
            if not (known and complete):
                facts.open_sites['dynamic or incomplete SQL'].add(line.site)
    for key, site, definition in ims_objects(lines):
        # A segment definition or a PSB sensitivity declaration does not access segment data.
        if definition:
            definitions[key].add((source.path, site))


def database_facts(model):
    facts = DatabaseFacts()
    for source in model.universe.sources:
        if source.text is None:
            continue
        facts.scopes[database_side(source, model)] += 1
        if member := database_member(source, model):
            _, lines, standalone, operations = member
            scan_database_member(model, facts, source, lines, standalone=standalone, operations=operations)
    return facts


def shared_database_key(row):
    """Normalize a registered table or segment to the database scanner's key."""
    kind = row['object_kind'].lower()
    endpoint = row['endpoint'].strip().upper()
    if re.search(r'\bsegment\b', kind):
        name = endpoint[1:-1] if re.fullmatch(LITERAL, endpoint) else endpoint
        return ('segment', name) if re.fullmatch(NAME, name) else None
    if re.search(r'\btable\b', kind):
        if re.fullmatch(rf'{SQL_IDENTIFIER}(?:\s*\.\s*{SQL_IDENTIFIER})*', endpoint):
            name, _ = sql_identifier(SQL_LEXEME.findall(endpoint), 0)
            return 'table', name
        part = r'(?:[A-Z0-9_$]|%[0-9A-F]{2})+'
        if re.fullmatch(rf'{part}(?:\.{part})*', endpoint):
            return 'table', endpoint  # Already normalized by the source scanner.
    return None


def database_ref_counts(value):
    """The two disjoint readiness grains encoded in units.csv db_refs."""
    presence, static = {}, {}
    for name, state, binding, site in parse_refs(value):
        if name == SQL_STATEMENT and site:
            static[site] = static.get(site, True) and binding == 'literal' and state == 'resolved'
        elif state != 'platform':
            presence[name] = presence.get(name, False) or state in ('resolved', 'present')
    return presence, static


@dataclass
class BmsMap:
    path: str
    mapset_site: str
    site: str
    fields: list[tuple[str, str]] = field(default_factory=list)
    layouts: dict[str, tuple[str, ...]] = field(default_factory=dict)
    csd_sites: tuple[tuple[str, bool], ...] = ()


@dataclass(frozen=True)
class BmsUse:
    program: str
    command: str
    site: str
    copy_sites: tuple[str, ...]
    mapset: str
    mapname: str
    definition: BmsMap
    copied_layout: str


class Model:
    def __init__(self, universe):
        self.universe = universe
        universe.admit_unit_members()
        self.sources = {s.path: s for s in universe.sources}
        variant_archives = {source.path for source in universe.sources if source.role == 'variant archive'}
        stores = [source for source in universe.sources if is_variant_only_store_module(source, variant_archives)]
        self.variant_store_paths = frozenset(source.path for source in stores)
        self.variant_store_names = frozenset(source.member_name for source in stores)
        self.lines = {s.path: list(code_lines(s)) for s in universe.sources if s.text is not None}
        self._schedule_records = {}
        self.index = defaultdict(list)
        self.program_ids = {}
        self.ids = {}
        self.units = []
        self.by_id = {}
        self.edges = {}
        self.decks = defaultdict(list)
        self.exec_context = defaultdict(set)
        self.native_submissions = []
        self.trans = defaultdict(list)
        self.file_defs = defaultdict(list)
        self.mapsets = Counter()
        self.map_defs = defaultdict(list)
        self.map_uses = []
        self.definition_gaps = {}
        self.cics_gaps = {}
        self.queue_defs = {}
        self.archive_libraries = defaultdict(lambda: defaultdict(list))
        self.archive_library_sites = defaultdict(list)
        self.archive_dsn_libraries = defaultdict(dict)
        self.datasets = defaultdict(set)
        self.catalogue_names = set()
        self.analysis_gaps = defaultdict(dict)
        self.generated_analysis_gaps = defaultdict(dict)
        self.operations = defaultdict(set)
        self.peer_refs = defaultdict(dict)
        self.peer_sites = defaultdict(dict)
        self.setup, self.daily, self.manual_issues = manual_roots(self.sources.get('README.md'))
        for source in universe.sources:
            if source.side == UNATTRIBUTED or source.path in self.variant_store_paths:
                continue
            if source.role in LANGUAGES:
                if source.role in UNITS and scheduler_document(source):
                    continue  # Documentary examples are not alternative member definitions.
                names_ = {source.member_name}
                if source.role == 'program':
                    if name := declared_program_id(self.lines.get(source.path, ())):
                        self.program_ids[source.path] = name
                        names_.add(name)
                for name in names_:
                    self.index[source.role, name].append(source)
            elif source.role == 'binary module' and ('!' in source.path or '/loadlib/' in '/' + source.path.lower()):
                self.index['program', source.member_name].append(source)
        self.inventory()
        self.read_archive_libraries()
        self.read_definitions()
        self.database = database_facts(self)
        self.database_copy_facts = {}

    def variant_store_endpoint(self, endpoint):
        return endpoint.startswith('OUTSIDE:') and endpoint.removeprefix('OUTSIDE:') in self.variant_store_paths

    def variant_store_gap(self, key):
        if not key.startswith('KEY:'):
            return False
        _, _, scope = key.removeprefix('KEY:').partition(':')
        # Named gaps use <endpoint>:<name>; site gaps use <endpoint>@<locator>.
        return (self.variant_store_endpoint(scope.rpartition(':')[0])
                or self.variant_store_endpoint(scope.rpartition('@')[0]))

    def variant_store_gap_ids(self, gaps):
        return {row['gap_id'] for row in gaps if self.variant_store_gap(row.get('gap_key', ''))}

    def variant_store_edge(self, row, gap_ids):
        return any(value in gap_ids or self.variant_store_endpoint(value) or self.variant_store_gap(value)
                   for value in (row['from_unit'], row['to_unit']))

    def limit_analysis(self, source, limit, *, unit=None):
        unit = unit or self.by_id.get(self.ids.get(source.path))
        by_kind = self.generated_analysis_gaps[unit.id] if unit and unit.host else self.analysis_gaps[source.path]
        if limit.kind not in by_kind:
            site = limit.site or Line(source.path, unit.start if unit else 1, '')
            key = pregap(limit.kind, caller=unit.id if unit else source.key, site=site)
            by_kind[limit.kind] = key, site.site, str(limit)
            if unit:
                unit.gaps.add(key)
        return by_kind[limit.kind][0]

    def unit_limits(self, unit):
        if unit.host:
            return self.generated_analysis_gaps.get(unit.id, {})
        return self.analysis_gaps.get(unit.source.path, {})

    def reference_limited(self, source, *, unit=None):
        limits = self.unit_limits(unit) if unit is not None else self.analysis_gaps.get(source.path, {})
        return bool(REFERENCE_WORK_LIMITS.intersection(limits))

    def analysis_limits(self, kinds, *, side=None, gaps=()):
        limits = {detail[0]: detail[2] for path, by_kind in self.analysis_gaps.items()
                  if path not in self.variant_store_paths and (side is None or self.sources[path].side == side)
                  for kind, detail in by_kind.items() if kind in kinds}
        if side != 'OUTSIDE':
            limits.update({detail[0]: detail[2] for by_kind in self.generated_analysis_gaps.values()
                           for kind, detail in by_kind.items() if kind in kinds})
        if gaps:
            owners = {source.key for source in self.sources.values() if source.path not in self.variant_store_paths
                      and (side is None or source.side == side)}
            owners.update(unit.id for unit in self.units if side is None or unit.source.side == side)
            for gap in gaps:
                key = gap.get('gap_key', '')
                kind, _, scope = key.removeprefix('KEY:').partition(':')
                caller, _, site = scope.partition('@')
                if key.startswith('KEY:') and kind in kinds and caller in owners and SITE_ID.fullmatch(site):
                    limits.setdefault(key, ANALYSIS_LIMIT_REASONS[kind])
        return limits

    def read_archive_libraries(self):
        for source in self.universe.sources:
            if source.text is None or '!' not in source.path:
                continue
            member = source.path.rsplit('!', 1)[1]
            if member == 'app_config.json':
                try:
                    definition = json.loads(source.text)['definition']
                except (TypeError, KeyError, ValueError, RecursionError):
                    self.universe.mark_unreadable(source.path, 'malformed archive configuration definition')
                    continue
                invalid = []
                for role, section, key in (('job', 'batch-settings', 'jcl-file-location'),
                                           ('cics-program', 'cics-settings', 'binary-file-location'),
                                           ('cics-definition', 'cics-settings', 'csd-file-location')):
                    try:
                        location = definition[section][key]
                    except (TypeError, KeyError):
                        location = None
                    if location is None and role == 'cics-definition':
                        continue  # Without this optional mapping the CSD is a candidate definition set.
                    if isinstance(location, str):
                        location = re.sub(r'^\$\{[^}]+\}/', '', location).rstrip('/')
                    if not isinstance(location, str) or not safe_relative(location):
                        invalid.append(f'{section}/{key}')
                        continue
                    self.archive_libraries[source.scope][role].append(self.universe.publish_path(location))
                    for line in self.lines[source.path]:
                        if f'"{key}"' in line.text:
                            self.archive_library_sites[source.scope, role].append(line.site)
                            break
                if invalid:
                    self.universe.mark_unreadable(source.path, 'missing or invalid archive configuration fields: '
                                                  + ', '.join(invalid))
            else:
                rules = {
                    'bin/compile': (
                        ('built-program', 'migrated_app/cbl', r'^\s*mv\s+"\$filename\.class"\s+"\$PR/loadlib/?"'),
                        ('copybook', 'migrated_app/cpy', r'^export COBCPY=.*:\$MIGAPP_DIR/cpy:'),
                        ('copybook', 'migrated_app/cpy-bms', r'^export COBCPY=.*:\$MIGAPP_DIR/cpy-bms:'),
                    ),
                    'bin/deploy_app': (('job', 'migrated_app/jcl', r'^cp \$MIGAPP_DIR/jcl/\* \$PR/jcl/'),
                                       ('proc', 'migrated_app/proc', r'^cp \$MIGAPP_DIR/proc/\* \$PR/jcl/')),
                    'bin/carddemo.env': (('joblib', '', r'^export JOBLIB=\$PROJECT_ROOT/loadlib\s*$'),),
                    'migrated_app/catlg/bpe/BPECAT.nonvsam.csv': (('linklib', '', r'^nonvsam,SYS1\.LINKLIB,DIR,,0,\$JOBLIB,'),),
                }
                for role, location, pattern in rules.get(member, ()):
                    for line in self.lines[source.path]:
                        if re.search(pattern, line.text):
                            if location:
                                self.archive_libraries[source.scope][role].append(location)
                            sites = self.archive_library_sites[source.scope, role]
                            if line.site not in sites:
                                sites.append(line.site)
                            break
                if member == 'migrated_app/catlg/bpe/BPECAT.nonvsam.csv':
                    destinations = {'$JOBLIB': 'built-program', '$PR/loadlib': 'built-program',
                                    '$PROJECT_ROOT/loadlib': 'built-program', '$PR/jcl/mvsp': 'proc',
                                    '$PROJECT_ROOT/jcl/mvsp': 'proc', '$PR/jcl/jmvs': 'job',
                                    '$PROJECT_ROOT/jcl/jmvs': 'job'}
                    for line in self.lines[source.path]:
                        cols = line.text.split(',')
                        if len(cols) > 5 and cols[2] == 'DIR' and (role := destinations.get(cols[5].rstrip('/'))):
                            record = self.archive_dsn_libraries[source.scope].setdefault(cols[1], (role, line.site))
                            if record[0] != role:
                                self.archive_dsn_libraries[source.scope][cols[1]] = '', ''

    def inventory(self):
        for source in self.universe.inside():
            if source.role not in UNITS:
                continue
            lines = self.lines.get(source.path, [])
            self.units.append(Unit(source, source.member_name, source.role, 1,
                                   len(source.lines) if source.text is not None else None, lines))
            if source.role == 'program':
                for start, deck in generated_jobs(source, lines):
                    job = next(jcl_cards(deck))
                    self.units.append(Unit(source, job.name, 'job', start, deck[-1].number, deck))
        self.units.sort(key=lambda unit: (unit.source.path, unit.start))
        for i, unit in enumerate(self.units, 1):
            unit.id = f'UNIT-{i:04d}'
            self.by_id[unit.id] = unit
            if unit.kind == unit.source.role:
                self.ids[unit.source.path] = unit.id
            else:
                unit.host = self.ids[unit.source.path]
            if unit.end is None:
                unit.gaps.add(pregap('unreadable', source=unit.source, name=unit.name))
            if unit.host:
                self.decks[unit.source.path].append((unit.source, unit.id, unit.name, unit.lines))
        for source in self.universe.sources:
            if source.side != 'OUTSIDE' or source.role != 'program' or source.path not in self.lines:
                continue
            occurrences = Counter()
            for _, deck in generated_jobs(source, self.lines[source.path]):
                job = next(jcl_cards(deck))
                first, last = deck[0].number, deck[-1].end_number or deck[-1].number
                occurrences[first, last] += 1
                path = f'{source.path}#job-{first}-{last}'
                if occurrences[first, last] > 1:
                    path += f'-{occurrences[first, last]}'
                member = replace(source, path=path, role='job', text=logical(deck))
                self.sources[path] = member
                self.decks[source.path].append((member, member.key, job.name, deck))

    def read_definitions(self):
        symbolic_layouts = defaultdict(lambda: defaultdict(list))
        csd_mapsets = defaultdict(list)
        macro = re.compile(rf'^\s*(?:({NAME})[ \t]+)?(DFHMSD|DFHMDI|DFHMDF)\b')
        layout_group = re.compile(rf'^\s*01\s+({NAME})[IO](?=\s|\.|$)')
        for source in self.universe.sources:
            lines = self.lines.get(source.path, [])
            if source.role == 'catalogue':
                for line in lines:
                    if len(line.text) > MAX_STATEMENT_CHARS:
                        self.limit_analysis(source, AnalysisLimit('catalogue-record', 'normalized catalogue record length', line))
                    elif name := catalogue_name(line.text):
                        self.datasets[source.scope].add(name)
                        if source.side == 'INSIDE' and (canonical := dataset_name(name)):
                            self.catalogue_names.add(canonical)
            elif source.role == 'copybook':
                for line in lines:
                    if group := layout_group.match(line.text.upper()):
                        symbolic_layouts[source.scope, group[1]][source.path].append(line.site)
            elif source.role == 'map':
                mapset, mapset_site, current = '', '', None
                for line in lines:
                    text = line.text.upper()
                    if not (label := macro.match(text)):
                        continue
                    name, kind = label.groups()
                    if kind == 'DFHMSD':
                        mapset, mapset_site, current = '', '', None
                        if name and not re.search(r'\bTYPE\s*=\s*FINAL\b', text[label.end():]):
                            mapset, mapset_site = name, line.site
                            self.mapsets[source.scope, name] += 1
                    elif kind == 'DFHMDI':
                        current = BmsMap(source.path, mapset_site, line.site) if mapset and name else None
                        if current:
                            self.map_defs[source.scope, mapset, name].append(current)
                    elif name and current:
                        current.fields.append((name, line.site))
            elif source.role in ('job', 'proc', 'control member'):
                text = logical(lines)
                for match in re.finditer(r'\bDEFINE\s+(?:CLUSTER|PATH|ALTERNATEINDEX|GENERATIONDATAGROUP)\b(.+?)(?=\b(?:DEFINE|DELETE|REPRO|IF|SET)\b|$)', text, re.S):
                    self.datasets[source.scope].update(DSNAME.findall(match[1]))
            if source.path.endswith('/catlg/tpe/pct.lst'):
                for site in lines:
                    columns = next(csv.reader([site.text]))
                    if (len(columns) >= 3 and has_name(columns[0].strip().upper())
                            and re.fullmatch(r'[A-Z0-9]{4}', columns[2].strip().upper())):
                        program, tran = columns[0].strip().upper(), columns[2].strip().upper()
                        self.trans[source.scope, tran].append((source, program, site, site, False, True))
                continue
            if source.path.endswith('/catlg/tpe/fct.lst'):
                for name, dsn in self.archive_files(source):
                    self.file_defs[source.scope, name].append((dsn, source, True))
                continue
            if re.search(r'/catlg/bpe/BPECAT\.(?:cluster|nonvsam|gdg_base)\.csv$', source.path):
                self.datasets[source.scope].update(dsn for _, dsn in catalogue_rows(lines))
                continue
            if source.role not in ('CICS definition', 'job'):
                continue
            decks = [(lines, True)] if source.role == 'CICS definition' else [
                (card.deck, False) for card in jcl_cards(lines) if card.deck
            ]
            for deck, installed in decks:
                for kind, name, body, site, end in definitions(deck):
                    if kind == 'TRANSACTION':
                        program, _ = program_operand(body)
                        enabled = installed and 'STATUS(ENABLED)' in re.sub(r'\s+', '', body)
                        self.trans[source.scope, name].append((source, program, site, end, enabled, installed))
                    elif kind == 'FILE':
                        labels = list(re.finditer(r'(?<![\w-])DSNAME(?![\w-])', strip_quoted(body)))
                        dsn = ''
                        if len(labels) == 1:
                            value = re.match(rf"\s*\(\s*({DSN_VALUE}|'{DSN_VALUE}'|\"{DSN_VALUE}\")\s*\)",
                                             body[labels[0].end():])
                            if value:
                                dsn = value[1].strip("'\"")
                                if installed:
                                    self.datasets[source.scope].update((dsn, dataset_name(dsn) or dsn))
                        self.file_defs[source.scope, name].append((dsn, source, installed))
                    elif kind == 'TDQUEUE' and installed and operand(body, 'DDNAME') in ('INREADER', 'INTRDR'):
                        self.queue_defs[source.scope, name] = site
                    elif kind == 'MAPSET':
                        csd_mapsets[source.scope, name].append((site.site, installed))

        for (scope, mapset, mapname), maps in self.map_defs.items():
            for definition in maps:
                definition.layouts = {path: tuple(sites) for path, sites in symbolic_layouts[scope, mapname].items()}
                definition.csd_sites = tuple(csd_mapsets[scope, mapset])
                if not definition.layouts:
                    key = pregap('bms-layout', source=self.sources[definition.path], name=f'{mapset}.{mapname}')
                    self.definition_gaps[key] = f'{definition.site}: no same-scope symbolic group {mapname}I/O'

    def archive_files(self, table):
        """Yield each file of an archive's CICS file table with its dataset name.

        The table names files only. The cluster catalogue beside it names the
        dataset behind a file. A file with no single dataset there gets ''.
        """
        catalogue = f'{PurePosixPath(table.path).parents[1]}/bpe/BPECAT.cluster.csv'
        clusters = defaultdict(set)
        for name, dsn in catalogue_rows(self.lines.get(catalogue, [])):
            clusters[name].add(dsn)
        for line in self.lines.get(table.path, []):
            if not line.text.strip():
                continue
            try:
                columns = next(csv.reader([line.text], strict=True))
            except csv.Error:
                columns = []
            # The UniKix FCT format has fifteen columns, including the file name.
            if len(columns) == 15 and has_name(name := columns[0].strip().upper()):
                yield name, next(iter(clusters[name])) if len(clusters[name]) == 1 else ''
            else:
                key = pregap('archive-file-table-row', caller=table.key, site=line)
                self.definition_gaps[key] = f'{line.site}: malformed archive file-table row'
                warn(self.definition_gaps[key])

    def library_selection(self, source, role, name, library):
        scope = source.scope
        sites = self.archive_library_sites
        folders = self.archive_libraries[scope]
        proof = ()
        key = ''
        if role == 'copybook':
            key = 'copybook'
        elif role == 'proc' and library == 'proc-default':
            key = 'proc'
        elif role == 'program' and library == 'cics':
            key = 'cics-program'
            if not folders[key]:
                catalogue = f'{scope}!migrated_app/catlg/tpe/ppt.lst'
                registered = tuple(line.site for line in self.lines.get(catalogue, ())
                                   if line.text.split(',', 1)[0].strip().upper() == name)
                if registered:
                    key, proof = 'built-program', registered
        elif role == 'program' and library == 'batch-default':
            if sites[scope, 'joblib'] and sites[scope, 'linklib']:
                key, proof = 'built-program', (*sites[scope, 'joblib'], *sites[scope, 'linklib'])
        def select(key, proof):
            if key and sites[scope, key]:
                for folder in dict.fromkeys(folders[key]):
                    prefix = f'{scope}!{folder}/'
                    targets = [option for option in self.index[role, name] if option.path.startswith(prefix)]
                    if targets:
                        return targets, (*proof, *sites[scope, key])
            return [], ()

        prefix, separator, dsns = library.partition(':')
        expected = {('program', 'batch'): 'built-program', ('proc', 'proc'): 'proc', ('job', 'reader'): 'job'}.get((role, prefix))
        if separator and expected:
            if prefix == 'batch' and not sites[scope, 'joblib']:
                return [], ()
            evidence = list(sites[scope, 'joblib']) if prefix == 'batch' else []
            for dsn in dsns.split(','):
                selected, site = self.archive_dsn_libraries[scope].get(dsn, ('', ''))
                if selected != expected or not folders[selected] or not sites[scope, selected]:
                    break  # An unproved earlier library can shadow every later one.
                evidence.append(site)
                targets, citation = select(selected, evidence)
                if targets:
                    return targets, citation
            return [], ()
        return select(key, proof)

    def lookup(self, source, role, name, *, library=''):
        options = self.index[role, name]
        if source.scope == 'base':
            local = [target for target in options if target.scope == 'base']
            return (local or options), len(local or options) > 1 or bool(options and not local)
        proved, _ = self.library_selection(source, role, name, library)
        if proved:
            return proved, len(proved) != 1
        return options, bool(options and (len(options) != 1 or options[0].scope != 'base'
                                          or (role, name) in self.universe.attribution_members))

    def batch_library(self, load):
        if not load:
            return 'batch-default'
        operands_ = [params(card.args) for card in load]
        return 'batch:' + ','.join(values.get('DSN', values.get('DSNAME', '')).strip("'\"")
                                  for values in operands_)

    def record(self, origin, target, kind, state, crossing, site, binding='static', resolution='literal', gap='',
               *, end=None, related=()):
        key = origin, target, kind
        edge = self.edges.setdefault(key, Edge(origin, target, kind, state, crossing))
        occurrence = '@'.join(filter(None, (site.site, site.included_from)))
        edge.sites.add((site.path, site.number, occurrence, binding, resolution))
        end = end or site
        if end.path == site.path and end.number > site.number:
            edge.evidence.add(f'{site.site}-{end.number}')
        else:
            edge.evidence.add(site.site)
            if end.path != site.path:
                edge.evidence.add(end.site)
        edge.evidence.update(site.copy_sites)
        edge.evidence.update(related)
        if gap:
            edge.gaps.add(gap)

    def peer_transfer(self, source, role, name, site, *, present, known):
        if source.side != 'OUTSIDE':
            return
        refs, sites = self.peer_refs[source.path], self.peer_sites[source.path]
        occurrence = '@'.join(filter(None, (site.site, site.included_from)))
        key = (role, name) if name else ('unknown-target-site', occurrence)
        refs[key] = refs.get(key, (False, False))[0] or present, False
        sites[occurrence] = sites.get(occurrence, True) and known

    def link_unattributed(self, source, origin, kind, role, name, site, binding, scopes, *, end=None, related=()):
        for scope in sorted(scopes):
            gap = pregap(f'variant-{role}', source=source, side=scope, name=name)
            self.record(origin, gap, kind, 'unknown', True, site, binding, 'candidate', gap,
                        end=end, related=related)
            self.edges[origin, gap, kind].gaps.add(pregap('variant-attribution', side=scope, name='package'))

    def link(self, source, origin, kind, name, site, resolution='literal', binding='static',
             *, end=None, related=(), library='', selection=None, declared=False, context=''):
        role = 'proc' if kind == 'exec-proc' else 'job' if kind == 'submit-jcl' else 'program'
        inside = source.side == 'INSIDE'
        if selection is not None:
            options, competing = selection
        else:
            options, competing = self.lookup(source, role, name, library=library) if name else ([], False)
        if declared:
            definitions = [target for target in options if target.role == 'binary module'
                           or self.program_ids.get(target.path) == name]
            opaque = [target for target in options if target.role == 'program' and target.text is None]
            options = [*definitions, *opaque]
            competing |= bool(opaque)  # The member exists, but its PROGRAM-ID cannot be checked.
        proved, library_sites = self.library_selection(source, role, name, library)
        if name in PLATFORM and role == 'program' and not any(option in proved for option in options):
            self.record(origin, f'PLATFORM:{name}', kind, 'platform', False, site, binding, resolution,
                        end=end, related=related)
            return
        scopes = self.universe.attribution_members.get((role, name), ())
        if any(option in proved for option in options) or (inside and any(option.side == 'INSIDE' for option in options)):
            scopes = ()  # A selected library or the base's own member proves the lookup scope.
        if (role == 'program' and name in self.variant_store_names and not options and not scopes
                and not self.index.get((role, name))):
            return  # An inventoried variant-only store is not an unresolved base program.
        competing |= bool(scopes)
        self.peer_transfer(source, role, name, site,
                           present=any(option.role != 'binary module' for option in options),
                           known=bool(name) and not competing and resolution != 'candidate')
        self.link_unattributed(source, origin, kind, role, name, site, binding, scopes, end=end, related=related)
        if not options:
            if scopes:
                return
            gap = pregap(role if name else kind, source=source, name=name, caller=origin, site=site,
                         side=f'OUTSIDE:{source.scope}')
            self.record(origin, gap, kind, 'missing' if name else 'unknown', inside,
                        site, binding, resolution, gap, end=end, related=related)
            return
        seen = set()
        for target in options:
            identity = self.ids.get(target.path, target.key)
            if identity in seen:
                continue
            seen.add(identity)
            actual = 'candidate' if competing else resolution
            crossing = inside != (target.side == 'INSIDE')
            gap = ''
            if actual == 'candidate' and crossing:
                gap = pregap('crossing', source=target, name=name)
            if actual == 'candidate' and not gap:
                gap = pregap(kind, source=target, name=name)
            proof = library_sites if target in proved and not competing else ()
            # The link can identify a source member even when its text cannot be read.
            state = 'missing' if target.role == 'binary module' else 'present'
            self.record(origin, identity, kind, state, crossing, site, binding, actual, gap,
                        end=end, related=(*related, *proof))
            if target.text is None or target.path in self.universe.unreadable:
                self.edges[origin, identity, kind].gaps.add(pregap('unreadable', source=target, name=target.member_name))
            if context and binding == 'static' and actual == 'literal':
                self.exec_context[origin, identity, kind].add(context)

    def copies(self, unit, *, scoped=False, require_library=False, on_limit=None, exclude_documents=False):
        source = unit.source
        if 'copy-expansion' in self.analysis_gaps.get(source.path, {}):
            return False
        line_work = WorkBudget(MAX_COPY_LINES, 'copy-expansion', 'COPY expanded line limit')
        text_work = WorkBudget(MAX_COPY_CHARS, 'copy-expansion', 'COPY expanded text limit')
        match_work = WorkBudget(MAX_COPY_MATCH_WORK, 'copy-expansion', 'COPY replacement work limit')

        def expand(lines, stack, procedural=False, *, site=None):
            if len(stack) - 1 > MAX_COPY_DEPTH:
                raise AnalysisLimit('copy-expansion', 'COPY expansion depth limit', site)
            line_work.take(max(1, len(lines)), site=site)
            text_work.take(sum(len(line.text) + 1 for line in lines), site=site)
            procedure_start = (len(lines), 0)
            # A nested member inherits the division at its insertion point.
            if site is None:
                text = logical(lines)
                masked = re.sub(r'==.*?==', lambda match: re.sub(r'[^\n]', ' ', match[0]),
                                strip_quoted(text), flags=re.S)
                header = re.search(r'(?m)^[ \t]*PROCEDURE\s+DIVISION\b', masked)
                if header:
                    procedure_start = (text.count('\n', 0, header.end()),
                                       header.end() - text.rfind('\n', 0, header.end()) - 1)
            result = []
            cursor, offset = 0, 0

            def host_slice(row, start, end=None):
                line = lines[row]
                fragment = line.text[start:end]
                if fragment.strip():
                    line_work.take(site=line)
                    result.append(replace(line, text=' ' * min(start, 4) + fragment))

            for (_, i, start, _), (_, j, _, end), name, rules in copy_directives(lines):
                in_procedure = procedural or (i, start) >= procedure_start
                if scoped:
                    options = [s for s in self.index['copybook', name] if s.scope == source.scope
                               and (not exclude_documents or not scheduler_document(s))]
                    competing = len(options) > 1
                    if require_library and options and not competing:
                        proved, _ = self.library_selection(source, 'copybook', name, '')
                        competing = options[0] not in proved
                else:
                    options, competing = self.lookup(source, 'copybook', name)
                    if source.side == 'OUTSIDE' and name not in PLATFORM:
                        self.peer_refs[source.path]['copybook', name] = any(s.text is not None for s in options), False
                target = options[0] if len(options) == 1 else None
                scopes = self.universe.attribution_members.get(('copybook', name), ()) if not options else ()
                expandable = target and target.text is not None and target.path not in stack and not competing
                unit.copies[name] = ('platform' if name in PLATFORM else 'resolved' if expandable
                                     else 'unknown' if options or scopes else 'missing')
                if cursor < i:
                    if offset:
                        host_slice(cursor, offset)
                        cursor += 1
                    result.extend(lines[cursor:i])
                    offset = 0
                host_slice(i, offset, start)
                if expandable:
                    unit.support.add(target.path)
                    copied = expand(self.lines[target.path], stack | {target.path}, in_procedure, site=lines[i])
                    if in_procedure or scoped:
                        call_site = lines[i].through(lines[j])
                        debug = scoped and any(line.debug for line in lines[i:j + 1])
                        line_work.take(len(copied), site=lines[i])
                        for line in replace_copy_words(copied, rules, match_work=match_work, text_work=text_work):
                            text_work.take(len(line.text) + len(call_site) + len(line.included_from), site=lines[i])
                            result.append(replace(line, debug=line.debug or debug,
                                                  included_from='@'.join(filter(None, (call_site, line.included_from)))))
                else:
                    if name not in PLATFORM or in_procedure:
                        if options:
                            for candidate in options:
                                kind = 'unreadable' if candidate.text is None else 'copybook'
                                unit.gaps.add(pregap(kind, source=candidate,
                                                    name=candidate.member_name if kind == 'unreadable' else name))
                        elif scopes:
                            unit.gaps.update(pregap('variant-attribution', side=scope, name='package') for scope in scopes)
                        else:
                            unit.gaps.add(pregap('copybook', source=source, side=f'OUTSIDE:{lines[i].path}', name=name))
                    if in_procedure:
                        # Keep visible statements on either side separate without claiming this is a real period.
                        line_work.take(site=lines[i])
                        result.append(replace(lines[i], text='.', copy_hole=True,
                                              end_number=lines[j].end_number or lines[j].number))
                cursor, offset = j, end
            if offset:
                host_slice(cursor, offset)
                cursor += 1
            result.extend(lines[cursor:])
            return result

        original_gaps = set(unit.gaps)
        unit.procedure_copy_sites.clear()
        try:
            unit.expanded = expand(unit.lines, {source.path})
        except AnalysisLimit as limit:
            unit.expanded = []
            unit.copies.clear()
            unit.support.clear()
            unit.gaps.intersection_update(original_gaps)
            if on_limit is None:
                self.limit_analysis(source, limit)
            else:
                on_limit(limit)
            return False
        unit.procedure_copy_sites.update(site for line in unit.expanded if line.copy_hole
                                         for site in (line.through(line), *line.copy_sites))
        return True

    def edge_rows(self):
        for edge in sorted(self.edges.values(), key=lambda e: (e.origin, e.target, e.kind)):
            sites = sorted(edge.sites)
            details = set(edge.details)
            # One lexical PROC edge can represent several effective EXECs. Preserve
            # their top-level invocation roots without changing the edge or site grain.
            origin = self.by_id.get(edge.origin)
            if (origin and origin.kind == 'proc' and edge.target in self.by_id and edge.literal
                    and edge.kind in ('exec-pgm', 'exec-proc')):
                roots = self.exec_context.get((edge.origin, edge.target, edge.kind), set()) & self.by_id.keys()
                details.add(JCL_INVOCATION_ROOTS + (' '.join(sorted(roots)) or 'none'))
            peer = next((end.removeprefix('OUTSIDE:') for end in (edge.origin, edge.target)
                         if end.startswith('OUTSIDE:')), '')
            if not peer and edge.crossing:
                peer = next((end.rsplit(':', 1)[0].removeprefix('TRAN:') for end in (edge.origin, edge.target)
                             if end.startswith('TRAN:') and self.sources[end.rsplit(':', 1)[0].removeprefix('TRAN:')].side == 'OUTSIDE'), '')
            peer_limits = self.analysis_gaps.get(peer, {})
            for kind in peer_limits.keys() & (REFERENCE_WORK_LIMITS | {'sql-statement', 'batch-dataflow'}):
                key, _, reason = peer_limits[kind]
                edge.gaps.add(key)
                details.add(f'Peer analysis incomplete: {reason}')
            readiness = self.peer_readiness(peer) if peer else ('unknown' if edge.crossing and edge.state != 'present' else '')
            reasons = ['Static source binding; execution is not observed' if edge.established else
                       'Scope or dynamic value cannot be closed', *sorted(details)]
            if not readiness:
                reasons.append('Peer readiness not applicable: no OUTSIDE application peer to assess')
            yield dict(from_unit=edge.origin, to_unit=edge.target, kind=edge.kind, target_state=edge.state,
                       crosses_boundary=yes(edge.crossing), peer_readiness=readiness,
                       sites=joined(s[2] for s in sites), binding=joined(s[3] for s in sites), resolution=joined(s[4] for s in sites),
                       method='script', label='INFERRED', label_reason='; '.join(reasons),
                       evidence=joined(sorted(edge.evidence)), gap_id=joined(sorted(edge.gaps)))

    def peer_readiness(self, path):
        source = self.sources.get(path)
        if not source or source.text is None or self.reference_limited(source):
            return 'unknown'
        if self.analysis_gaps.get(path, {}).keys() & {'sql-statement', 'batch-dataflow'}:
            return 'unknown'
        refs = self.peer_refs.get(path, {})
        presence, static = {}, {}
        for (role, name), (present, known) in refs.items():
            if role == 'dataset':
                # An allocation may be local or uncertain even when a definition exists elsewhere.
                present = known and (present or any(name in names_ for names_ in self.datasets.values()))
                static[role, name] = known
            elif role == 'transaction':
                present = present or any(tran == name and entries for (_, tran), entries in self.trans.items())
            elif role != 'unknown-target-site':
                present = present or any(option.text is not None for option in self.index.get((role, name), ()))
            presence[role, name] = bool(present)

        # A step/proc/entry target belongs to presence, not to the call/transfer-site static grain.
        sites = self.peer_sites.get(path, {})
        for edge in self.edges.values():
            if (edge.origin != source.key or edge.kind not in ('call', 'xctl', 'return-transid')
                    or edge.state == 'platform'):
                continue
            for _, _, site, _, resolution in edge.sites:
                key = 'transfer', site
                static[key] = static.get(key, True) and sites.get(site, True) and resolution != 'candidate'
        for site, (objects, known) in self.database.sql.get(path, {}).items():
            static['sql', site] = known
            for key in objects:
                presence[key] = self.database.present(key)

        if not presence and not static:
            return 'N/A'
        present = f'{sum(presence.values())}/{len(presence)}' if presence else 'N/A'
        certainty = f'{sum(static.values())}/{len(static)}' if static else 'N/A'
        return f'present={present}|static={certainty}'

    def live_transaction(self, source, enabled):
        if source.side == 'INSIDE':
            return source.path == 'app/csd/CARDDEMO.CSD' and enabled
        if source.path.endswith('!migrated_app/catlg/tpe/pct.lst'):
            return True
        member = source.path.rsplit('!', 1)[-1]
        return enabled and any(member == location or member.startswith(location + '/')
                               for location in self.archive_libraries[source.scope]['cics-definition'])

    def canonical_transactions(self):
        path = 'app/csd/CARDDEMO.CSD'
        source = self.sources.get(path)
        if source is None or source.side != 'INSIDE':
            return
        for key, definitions_ in self.trans.items():
            self.trans[key] = [entry for entry in definitions_ if entry[0] != source]

        def field(body, key):
            matches = list(re.finditer(rf'(?<![\w-]){key}\s*\(', strip_quoted(body)))
            if len(matches) == 1:
                argument = re.match(rf'\s*({NAME}|{LITERAL})\s*\)', body[matches[0].end():])
                if argument:
                    return argument[1].strip("'\"")
            return ''

        lines = self.lines.get(path, [])
        resources = list(definitions(lines))
        line_index = {line.number: i for i, line in enumerate(lines)}
        for i, (kind, name, body, site, _) in enumerate(resources):
            if kind == 'TRANSACTION':
                program, _ = program_operand(body)
                enabled = field(body, 'STATUS') == 'ENABLED'
                first = line_index[site.number]
                last = line_index[resources[i+1][3].number] - 1 if i + 1 < len(resources) else len(lines) - 1
                end = lines[next((j - 1 for j in range(first + 1, last + 1)
                                  if CICS_RESOURCE_COMMAND.match(strip_quoted(lines[j].text.upper()).lstrip())), max(first, last))]
                self.trans['base', name].append((source, program, site, end, enabled, True))

    def return_edges(self, source, origin, site, end, candidates, *, literal, open_target, related=()):
        inside = source.side == 'INSIDE'
        binding = 'static' if literal else 'dynamic'
        certain = 'literal' if literal else 'resolved'
        for name in sorted(candidates):
            entries = self.trans.get((source.scope, name), ())
            if not entries:
                entries = [entry for (scope, tran), definitions_ in self.trans.items()
                           if scope != source.scope and tran == name for entry in definitions_]
            scopes = self.universe.attribution_members.get(('transaction', name), ()) if not entries else ()
            self.peer_transfer(source, 'transaction', name, site, present=bool(entries),
                               known=not open_target and not scopes and (not entries or len(entries) == 1 and
                                   entries[0][0].scope == source.scope and self.live_transaction(entries[0][0], entries[0][4])))
            for target, _, definition, _, enabled, _ in entries:
                established = not open_target and target.scope == source.scope and self.live_transaction(target, enabled)
                gap = '' if established else pregap('transaction-set', source=target, name=name)
                self.record(origin, transaction_endpoint(target, name), 'return-transid', 'present',
                            inside != (target.side == 'INSIDE'), site, binding,
                            certain if established else 'candidate', gap, end=end,
                            related=(*related, definition.site))
            if scopes:
                self.link_unattributed(source, origin, 'return-transid', 'transaction', name, site, binding, scopes,
                                       end=end, related=related)
            elif not entries:
                gap = pregap('transaction', source=source, name=name, side=f'OUTSIDE:{source.scope}')
                self.record(origin, gap, 'return-transid', 'missing', inside, site, binding,
                            'candidate' if open_target else certain, gap, end=end, related=related)
        if open_target:
            self.peer_transfer(source, 'transaction', '', site, present=False, known=False)
            gap = pregap('return-transid', caller=origin, site=site)
            self.record(origin, gap, 'return-transid', 'unknown', inside, site, binding, 'candidate', gap,
                        end=end, related=related)

    @staticmethod
    def transfer_layout(lines):
        """Find elementary display widths, literal initial bytes and communication-area offsets."""
        defaults, tables, aliases, counts = {}, {}, defaultdict(set), Counter()
        display, groups = {}, {}
        initial_storage = set()
        section = ''
        for line in lines:
            if header := re.match(r'\s*([A-Z-]+)\s+SECTION\s*\.', line.text, re.I):
                section = header[1].upper()
            if section in ('WORKING-STORAGE', 'LOCAL-STORAGE'):
                initial_storage.add(id(line))
        picture = re.compile(r'(?<![\w-])PIC(?:TURE)?\s+(?:IS\s+)?((?:[X9](?:\(\s*\d{1,5}\s*\))?)+)(?=\s|$)')
        symbols = re.compile(r'([X9])(?:\(\s*(\d{1,5})\s*\))?')
        non_display = re.compile(r'(?<![\w-])(?:COMP(?:UTATIONAL)?(?:-[A-Z0-9]+)?|BINARY(?:-[A-Z0-9]+)?|'
                                 r'PACKED-DECIMAL|DISPLAY-1|NATIONAL|UTF-8|INDEX|SIGN)(?![\w-])')
        from_program = 'CDEMO-FROM-PROGRAM'
        unknown = frozenset(), frozenset(), True

        def clauses(item):
            return strip_quoted(item.clause.upper()).partition('.')[0]

        def storage(item):
            layout = clauses(item)
            match = picture.search(layout)
            if not match or non_display.search(layout):
                return 0, False, False
            parts = symbols.findall(match[1])
            lengths = [int(repeat or 1) for _, repeat in parts]
            width = sum(lengths)
            if not all(lengths) or width > 32767:  # Keep literal byte facts bounded to a CICS communication area.
                return 0, False, False
            kind = {symbol for symbol, _ in parts}
            if len(kind) != 1:
                return 0, False, False
            return width, kind == {'X'}, bool(re.search(r'(?<![\w-])JUST(?:IFIED)?(?![\w-])', layout))

        def declaration(item, end=None):
            end = end or item.last
            if end.path == item.start.path and end.number >= item.start.number:
                return frozenset((item.start.through(end), *item.start.copy_sites))
            return frozenset((item.start.site, end.site, *item.start.copy_sites, *end.copy_sites))

        def initial(item, width):
            if id(item.start) not in initial_storage:
                return None
            keyword = re.search(r'(?<![\w-])VALUE(?![\w-])', clauses(item))
            if keyword is None:
                return None
            match = re.match(rf'\s+(?:IS\s+)?({LITERAL})', item.clause[keyword.end():], re.I)
            if not match:
                return None
            token = match[1]
            text = token[1:-1].replace(token[0] * 2, token[0]).upper()
            evidence = declaration(item, item.value_site or item.start)
            if not width or not text.isascii():
                return frozenset(), evidence, True
            # VALUE initializes storage; JUSTIFIED applies to subsequent MOVE, not initialization.
            return frozenset((text[:width].ljust(width),)), evidence, False

        def slots(items, *, one_occurrence=False):
            position, fields = 0, []
            for item in items:
                layout = clauses(item)
                if (non_display.search(layout) or re.search(r'(?<![\w-])REDEFINES(?![\w-])', layout)
                        or not one_occurrence and re.search(r'(?<![\w-])OCCURS(?![\w-])', layout)):
                    return 0, []
                if item.children:
                    width, children = slots(item.children)
                    if not width:
                        return 0, []
                    fields.extend((position + offset, size, child) for offset, size, child in children)
                else:
                    width = storage(item)[0]
                    if not width:
                        return 0, []
                    fields.append((position, width, item))
                position += width
            return position, fields

        def offset_of(items):
            position = 0
            for item in items:
                if re.search(r'(?<![\w-])(?:OCCURS|REDEFINES)(?![\w-])', clauses(item)):
                    return None
                if item.name == from_program:
                    return position
                if from_program in aliases.get(item.name, ()):
                    offset = offset_of(item.children)
                    return None if offset is None else position + offset
                width = slots([item])[0]
                if not width:
                    return None
                position += width
            return None

        def walk(items, parents=(), occurs=False, unsupported_usage=False):
            preceding = {}
            for item in items:
                counts[item.name] += 1
                layout = clauses(item)
                variable_layout = unsupported_usage or bool(non_display.search(layout))
                own_occurs = re.search(r'\bOCCURS\s+(\d{1,5})\b', layout)
                for parent in (*parents, item.name):
                    aliases[parent].add(item.name)
                width, alpha, right = storage(item)
                width = width if alpha and not variable_layout and not item.children else 0
                if width and not occurs and not own_occurs:
                    display[item.name] = width, right, declaration(item)
                if item.children and not variable_layout and not occurs and not own_occurs:
                    groups[item.name] = item
                if not occurs and not own_occurs and (fact := initial(item, width)) is not None:
                    defaults[item.name] = fact
                if own_occurs and not occurs and int(own_occurs[1]) and not variable_layout:
                    for _, width, field_ in slots([item], one_occurrence=True)[1]:
                        if width == 8 and storage(field_)[1] and (fact := initial(field_, width)) is not None:
                            tables[field_.name] = int(own_occurs[1]), (fact,), True
                redefine = re.search(rf'\bREDEFINES\s+({NAME})\b', layout)
                backing = preceding.get(redefine[1]) if redefine else None
                if backing and not variable_layout:
                    _, backing_slots = slots([backing])
                    literals = {(offset, width): child for offset, width, child in backing_slots}
                    for table in item.children:
                        repeat = re.search(r'\bOCCURS\s+(\d{1,5})\b', clauses(table))
                        if not repeat or item.children != [table]:
                            continue
                        stride, fields = slots([table], one_occurrence=True)
                        for offset, width, child in fields:
                            if width != 8 or not stride or not storage(child)[1]:
                                continue
                            facts = []
                            for i in range(min(int(repeat[1]), len(backing_slots))):
                                record = literals.get((i * stride + offset, width))
                                fact = initial(record, width) if record and storage(record)[1] else None
                                facts.append(fact)
                            if any(fact is not None for fact in facts):
                                tables[child.name] = int(repeat[1]), tuple(fact or unknown for fact in facts), False
                                for affected in aliases.values():
                                    if backing.name in affected:
                                        affected.add(child.name)
                walk(item.children, (*parents, item.name), occurs or bool(own_occurs), variable_layout)
                preceding[item.name] = item

        walk(deck_items(lines))
        areas = {}
        if counts[from_program] == 1 and from_program in display:
            areas = {name: offset for name, item in groups.items() if counts[name] == 1
                     and from_program in aliases[name] and (offset := offset_of(item.children)) is not None}
        return ({name: fact for name, fact in defaults.items() if counts[name] == 1},
                {name: facts for name, facts in tables.items() if counts[name] == 1}, aliases,
                {name: layout for name, layout in display.items() if counts[name] == 1}, areas)

    def transfer_flow(self, lines, *, flow=None, write_events=None, deck_fields=()):
        flow = flow if flow is not None else CobolFlow(lines)
        defaults, tables, aliases, display, areas = self.transfer_layout(lines)
        _, _, footprints = cics_storage(logical(lines).split('PROCEDURE DIVISION', 1)[0])
        for name, fields in footprints.items():
            aliases[name].update(fields)
        events, writes = dict(write_events or {}), {}
        watch = {'CDEMO-FROM-PROGRAM', 'DFHCOMMAREA'}
        watch.update(args[0] for _, args, *_ in events.values() if args and has_name(args[0]))
        output = {'INTO', 'SET', 'RESP', 'RESP2', 'RIDFLD', 'LENGTH', 'COMMAREA', 'CHANNEL'}

        def operands_at(start):
            stop, depth = start, 0
            while stop < len(flow.tokens):
                token = flow.tokens[stop]
                if depth == 0 and (token.boundary or token.value in STATEMENT_BOUNDARY or flow.phrase(stop)[0]):
                    break
                depth += (token.value == '(') - (token.value == ')')
                stop += 1
            return flow.words[start:stop], stop

        exec_end = -1
        for pc, token in enumerate(flow.tokens):
            word = token.value
            if pc <= exec_end or token.boundary or word not in CONTROL:
                continue
            if word == 'EXEC' and pc in flow.skip:
                exec_end = end = flow.skip[pc] - 1
                if (flow.words[pc+1:pc+2] != ['CICS'] or end <= pc+2
                        or any(flow.tokens[i].line.copy_hole for i in range(pc + 1, end))):
                    continue
                verb, args = flow.words[pc+2], flow.words[pc+3:end]
                if verb == 'WRITEQ' and args[:1] == ['TD']:
                    verb, args = 'WRITEQ TD', args[1:]
                options = cics_options(args) or {}
                if verb in ('XCTL', 'RETURN', 'WRITEQ TD'):
                    key = {'XCTL': 'PROGRAM', 'RETURN': 'TRANSID', 'WRITEQ TD': 'QUEUE'}[verb]
                    if key in options or verb == 'XCTL':
                        target = options[key][0] if len(options.get(key, ())) == 1 else ()
                        area = single_cics_option(options, 'COMMAREA' if verb != 'WRITEQ TD' else 'FROM')
                        events[pc] = (verb, target, area, token.line, flow.tokens[end].line, options)
                        watch.update(name for name in (*target[:1], area) if has_name(name))
                mutations = output if verb in ('LINK', 'RECEIVE', 'READ', 'READQ', 'GET', 'ASSIGN', 'ADDRESS') else {'RESP', 'RESP2'}
                writes[pc] = ((), tuple(arg[0] for key in mutations for arg in options.get(key, ()) if arg))
                continue
            args, end = operands_at(pc+1)
            if word == 'CALL' and args:
                events[pc] = ('CALL', tuple(args[:1]), '', token.line, flow.tokens[max(pc, end-1)].line, {})
                if has_name(args[0]):
                    watch.add(args[0])
                writes[pc] = ((), tuple(args[args.index('USING')+1:]) if 'USING' in args else ())
            elif word == 'MOVE' and 'TO' in args:
                to = args.index('TO')
                writes[pc] = (tuple(args[:to]), tuple(args[to+1:]))
            elif word == 'WRITE' and pc in (write_events or ()) and 'FROM' in args:
                # WRITE FROM also moves the operand into the FD record before the write.
                writes[pc] = events[pc][1], tuple(args[:1])
            elif word in ('ACCEPT', 'ADD', 'COMPUTE', 'DIVIDE', 'INITIALIZE', 'INSPECT', 'MULTIPLY',
                          'READ', 'RETURN', 'REWRITE', 'SET', 'STRING', 'SUBTRACT', 'UNSTRING'):
                writes[pc] = ((), tuple(args))
        if not events:
            return flow, defaults, tables, display, areas, set(), events, {}

        deck_parents = defaultdict(set)
        for group in deck_fields:
            for name in aliases.get(group, ()):
                deck_parents[name].add(group)

        def affected(names):
            touched = set().union(*({name} | aliases.get(name, set()) for name in names))
            return touched.union(*(deck_parents.get(name, ()) for name in touched)) if deck_parents else touched

        bounded = defaultdict(list)
        for pc, (_, args, *_) in events.items():
            if len(args) == 4 and args[0] in tables and args[1] == '(' and has_name(args[2]) and not args[2].isdecimal():
                limit, values, repeat = tables[args[0]]
                if not repeat and (len(values) < limit or any(value[2] for value in values)):
                    bounded[args[0], args[2]].append(self.subscript_bound(flow, lines, pc, args[2], writes, affected))
        for (table, subscript), bounds in bounded.items():
            values = tables[table][1]
            if all(bounds) and (count := max(bound[0] for bound in bounds)) <= len(values):
                proof = frozenset().union(*(bound[1] for bound in bounds))
                tables[table, subscript] = count, tuple(
                    (names, evidence | proof, open_value) for names, evidence, open_value in values[:count]), False

        while True:
            more = {args[0] for args, dest in writes.values() if args and has_name(args[0]) and affected(dest) & watch}
            if more <= watch:
                break
            watch.update(more)
        mutations = {}
        for pc, (args, dest) in writes.items():
            touched = affected(dest) & watch
            if touched:
                mutations[pc] = args, dest, touched
        return flow, defaults, tables, display, areas, watch, events, mutations

    @staticmethod
    def stored_operand(graph, token):
        """The operand of a statement no path reaches: its literal VALUE, if nothing ever overwrites it."""
        _, defaults, *_, writes = graph
        if len(token) == 1 and not any(token[0] in touched for *_, touched in writes.values()):
            values, evidence, open_value = defaults.get(token[0], (frozenset(), frozenset(), True))
            names = frozenset(value.rstrip(' ') for value in values if has_name(value.rstrip(' ')))
            return names, evidence, open_value or not names
        return frozenset(), frozenset(), True

    @staticmethod
    def subscript_bound(flow, lines, pc, subscript, writes, affected):
        """The filled-entry count a menu tests its option against before the transfer, with its citations.

        OCCURS can reserve more slots than the literals fill. A test of the subscript against a count that
        keeps its numeric VALUE limits the transfer to the filled entries, one resolved row for each.
        """
        declared = defaultdict(list)
        pending = deck_items(lines)
        while pending:
            item = pending.pop()
            pending.extend(item.children)
            declared[item.name].append(item)
        for at in range(pc - 1, -1, -1):
            if at in writes and subscript in affected(writes[at][1]):
                return None
            if flow.words[at] != subscript:
                continue
            words = flow.words[at + 1:at + 5]
            words = words[words[:1] == ['IS']:]
            if words[:1] == ['>']:
                count = words[1:2]
            elif words[:1] == ['GREATER']:
                count = words[1 + (words[1:2] == ['THAN']):][:1]
            else:
                continue
            if not count or len(declared[count[0]]) != 1:
                continue
            item, = declared[count[0]]
            value = re.search(r'\bVALUE\s+(?:IS\s+)?(\d{1,5})(?=[.\s]|$)', strip_quoted(item.clause), re.I)
            if (value and int(value[1]) and not re.search(r'\b(?:OCCURS|REDEFINES)\b', item.clause, re.I)
                    and not any(count[0] in affected(targets) for _, targets in writes.values())):
                line = flow.tokens[at].line
                return int(value[1]), frozenset((line.site, *line.copy_sites, item.start.site, *item.start.copy_sites))
        return None

    @staticmethod
    def reaching_transfers(analysis, incoming, deck_defaults, *, deck_minimum=None, native_paths=None, native_display=()):
        flow, defaults, tables, display, areas, watch, events, writes = analysis
        unknown = frozenset(), frozenset(), True
        field_ = 'CDEMO-FROM-PROGRAM'

        def combine(a, b):
            return a[0] | b[0], a[1] | b[1], a[2] or b[2]

        def location(line):
            return frozenset((line.site, *line.copy_sites))

        def convert(fact, transform, evidence=()):
            values = {transform(value) for value in fact[0]}
            open_value = fact[2] or not values or None in values
            return frozenset(values - {None}), fact[1].union(evidence), open_value

        def target_name(value):
            name = value.rstrip(' ') if isinstance(value, str) else ''
            return name if has_name(name) and not name.isdecimal() else None

        def deck_identity(value):
            return value[0] if isinstance(value, tuple) else None

        def write_operand(value):
            return value if isinstance(value, NativeDeckRecord) else deck_identity(value)

        def receive(fact, name):
            width, right, evidence = display.get(name, (0, False, ()))

            def store(value):
                if isinstance(value, NativeDeckRecord):
                    return value if name in native_display and not right and width >= value.minimum_width else None
                if isinstance(value, tuple):  # An opaque generated-deck identity, not program-name bytes.
                    if deck_minimum and value[0] in deck_minimum and (right or width < deck_minimum[value[0]]):
                        return None
                    return value
                if width and value.isascii():
                    return value[-width:].rjust(width) if right else value[:width].ljust(width)
                return None

            return convert(fact, store, evidence)

        def area_slice(fact, offset, name):
            width, _, evidence = display.get(name, (0, False, ()))

            def extract(value):
                start, text = value
                first = offset - start
                if width and first >= 0 and first + width <= len(text):
                    return text[first:first + width]
                return None

            return convert(fact, extract, evidence)

        def area_bytes(fact, offset):
            return convert(fact, lambda value: (offset, value) if isinstance(value, str) else None)

        def limit_area(fact, length):
            def clip(value):
                offset, text = value
                return (offset, text[:length - offset]) if offset < length else None
            return convert(fact, clip)

        def read(state, args):
            if not args:
                return unknown
            token = args[0]
            if len(args) == 1:
                if re.fullmatch(LITERAL, token):
                    text = token[1:-1].replace(token[0] * 2, token[0])
                    return frozenset((text,)), frozenset(), False
                if token == 'DFHCOMMAREA':
                    return area_slice(state[token], 0, token)
                return state.get(token, unknown)
            if (token in tables and args[1:2] == ('(',) and args[-1:] == (')',)
                    and not {'(', ')', ':'}.intersection(args[2:-1])):
                if state.get(token) != seed.get(token):
                    return unknown
                limit, values, repeat = tables[token]
                if len(args) == 4 and args[2].isdecimal():
                    index = int(args[2][:8]) - 1 if len(args[2]) <= 8 else -1
                    if 0 <= index < limit and (repeat or index < len(values)):
                        return values[0 if repeat else index]
                    return unknown
                if len(args) == 4:
                    limit, values, repeat = tables.get((token, args[2]), tables[token])
                result = (frozenset(), frozenset(), not repeat and len(values) < limit)
                for value in values:
                    result = combine(result, value)
                return result
            if token in deck_defaults and args[1:2] == ('(',) and ':' not in args:
                fact = state.get(token, unknown)
                if native_paths is not None:
                    return convert(fact, lambda value: None if isinstance(value, NativeDeckRecord) else value)
                return fact
            return unknown

        def group_source(state, args, offset):
            fact = state['DFHCOMMAREA']
            if len(args) == 1:
                return area_slice(fact, offset, field_)
            if args[1:4] == ('(', '1', ':') and args[-1:] == (')',):
                if len(args) == 6 and args[4].isdecimal() and len(args[4]) <= 8:
                    fact = limit_area(fact, int(args[4]))
                return area_slice(fact, offset, field_)
            return unknown

        seed = {name: defaults.get(name, unknown) for name in watch}
        seed.update({name: (frozenset(value if isinstance(value, NativeDeckRecord) else (value,) for value in values),
                            evidence, open_value) for name, (values, evidence, open_value) in deck_defaults.items()})
        seed['DFHCOMMAREA'] = incoming
        linkage_offset = areas.get('DFHCOMMAREA')
        if linkage_offset is not None:
            seed[field_] = area_slice(incoming, linkage_offset, field_)
        for name in tables.keys() & watch:
            seed[name] = frozenset(), frozenset(), False
        facts = {}
        if not events:
            return facts
        todo = deque([(0, (), ())])
        states = {todo[0]: seed}
        state_work = WorkBudget(MAX_COBOL_STATES, 'cobol-flow', 'COBOL transfer state limit')
        transitions = WorkBudget(MAX_COBOL_TRANSITIONS, 'cobol-flow', 'COBOL transfer transition limit')
        while todo:
            transitions.take()
            context = todo.popleft()
            state = states[context]
            pc, frames, enabled = context
            event = events.get(pc)
            if event:
                verb, operand_, area, _, _, options = event
                fact = convert(read(state, operand_), write_operand if verb == 'WRITE' else target_name)
                carried = unknown
                if verb == 'WRITEQ TD':
                    carried = convert(state.get(area, unknown), deck_identity)
                elif verb == 'XCTL' and area:
                    if area == 'DFHCOMMAREA':
                        carried = state[area]
                    elif area in areas:
                        carried = area_bytes(state.get(field_, unknown), areas[area])
                    else:
                        carried = area_bytes(state.get(area, unknown), 0)
                    length = single_cics_option(options, 'LENGTH').strip("'\"")
                    if length.isdecimal() and len(length) <= 8:
                        carried = limit_area(carried, int(length))
                pair = fact, carried
                if pc in facts:
                    pair = tuple(combine(a, b) for a, b in zip(facts[pc], pair))
                facts[pc] = pair
            if pc in writes:
                args, dest, touched = writes[pc]
                updated = state.copy()
                source_fact = read(state, args)
                line = flow.tokens[pc].line
                provenance = location(line)
                for region in flow.regions:
                    if region.kind in ('IF', 'EVALUATE') and region.head < pc < region.end:
                        provenance |= location(flow.tokens[region.head].line)
                simple_dest = not any(word in dest for word in ('(', 'OF', 'IN'))
                for name in touched:
                    candidate = unknown
                    if simple_dest and args:
                        offsets = {areas[item] for item in dest if item in areas}
                        if name == field_ and args[0] == 'DFHCOMMAREA' and len(offsets) == 1 and name not in dest:
                            candidate = group_source(state, args, next(iter(offsets)))
                        elif name in dest:
                            candidate = receive(source_fact, name)
                    if name == 'DFHCOMMAREA':
                        candidate = area_bytes(candidate, 0)
                    candidate = candidate[0], candidate[1] | provenance, candidate[2]
                    if line.debug:
                        candidate = combine(state.get(name, unknown), candidate)
                    updated[name] = candidate
                if linkage_offset is not None and field_ in touched:
                    updated['DFHCOMMAREA'] = area_bytes(updated[field_], linkage_offset)
                state = updated
            following = list(flow.successor_steps(pc, frames, enabled))
            summarized = False
            if not following and pc in flow.calls:
                _, end, continuation = flow.calls[pc]
                if (end, continuation) in frames:
                    # A recursive summary can return, but its writes are not proved.
                    state = {name: (frozenset(), location(flow.tokens[pc].line), True) for name in state}
                    following.append((continuation, frames, enabled))
                    summarized = True
            if event and event[0] == 'XCTL' and {'RESP', 'RESP2', 'NOHANDLE'} & event[-1].keys():
                following.append((flow.skip[pc], frames, enabled))
            if native_paths is not None:
                operand = fact if event and event[0] == 'WRITE' else unknown
                native_paths[context] = following, operand, summarized
            for successor in following:
                transitions.take()
                if not 0 <= successor[0] < len(flow.tokens):
                    continue
                old = states.get(successor)
                if old is None:
                    state_work.take(1 + len(state) // 8)
                    states[successor] = state
                    todo.append(successor)
                else:
                    merged = {name: combine(old[name], value) for name, value in state.items()}
                    if merged != old:
                        states[successor] = merged
                        todo.append(successor)
        return facts

    @staticmethod
    def deck_seeds(decks, lines, *, include_single_record=False, native_records=False):
        seeds = defaultdict(set)
        citations = defaultdict(set)
        entries = defaultdict(set)
        positions = defaultdict(set)
        for _, identity, _, records in decks:
            declaration = records[0].deck
            proof = records[0].through(records[-1])
            if native_records and len(records) > 1:
                # Group identities remain leads; only positioned records can prove the native stream.
                for position, record in enumerate(records):
                    if not record.symbolic_fields:
                        key = declaration.path, record.number, record.deck_record_column
                        positions[key].add((NativeDeckRecord(identity, position, len(record.text.rstrip(' '))),
                                            record.site))
            for group, number in declaration.groups:
                seeds[group, number].add(identity)
                citations[group, number].add(proof)
            if include_single_record and len(records) == 1:
                entries[declaration.number, declaration.column].add((identity, proof))
        if not seeds and not entries and not positions:
            return {}
        private_display = cics_storage(logical(lines).split('PROCEDURE DIVISION', 1)[0])[0] if positions else {}
        result = {}
        counts = Counter()

        def walk(items):
            preceding = {}
            for item in items:
                coordinate = item.name, item.start.number
                counts[item.name] += 1
                data = seeds[coordinate].copy()
                proof = citations[coordinate].copy()
                for identity, citation in entries[item.start.number, item.column]:
                    data.add(identity)
                    proof.add(citation)
                if overlay := re.search(rf'\bREDEFINES\s+({NAME})\b', strip_quoted(item.clause)):
                    values, evidence = preceding.get(overlay[1], (set(), set()))
                    data.update(values)
                    proof.update(evidence)
                if data:
                    result[item.name] = (frozenset(data), frozenset(proof | {item.start.site}), len(data) != 1)
                preceding[item.name] = data, proof
                if (item.name in private_display and item.value_site and not item.start.debug
                        and not item.value_site.debug):
                    key = item.start.path, item.value_site.number, item.column
                    if positional := positions.get(key):
                        values, evidence = zip(*positional)
                        result[item.name] = (frozenset(values), frozenset((*evidence, item.start.site)), len(values) != 1)
                # A group can contain unrelated children. Only record-sized array
                # items in an explicit REDEFINES inherit the backing deck.
                if overlay and data:
                    for child in item.children:
                        if re.search(r'\bOCCURS\s+\d+', child.clause) and re.search(r'\bPIC\s+X\(0*80\)', child.clause):
                            key = child.name, child.start.number
                            seeds[key].update(data)
                            citations[key].update(proof | {item.start.site})
                walk(item.children)

        walk(deck_items(lines))
        return {name: value for name, value in result.items() if counts[name] == 1}

    def transfer_edges(self, programs, incomplete_procedures):
        unknown = frozenset(), frozenset(), True
        graphs, deck_seeds = {}, {}
        for path, lines in programs.items():
            try:
                graphs[path] = self.transfer_flow(lines)
            except AnalysisLimit as limit:
                self.limit_analysis(self.sources[path], limit)
                continue
            if path not in incomplete_procedures:
                deck_seeds[path] = self.deck_seeds(self.decks[path], lines)
        incoming, reached = defaultdict(lambda: unknown), {}
        pending = deque(deck_seeds)
        queued = set(deck_seeds)
        while pending:
            path = pending.popleft()
            queued.discard(path)
            source = self.sources[path]
            graph = graphs[path]
            try:
                reached[path] = self.reaching_transfers(graph, incoming[path], deck_seeds[path])
            except AnalysisLimit as limit:
                self.limit_analysis(source, limit)
                del graphs[path]
                reached.pop(path, None)
                continue
            for pc, (_, carried) in reached[path].items():
                verb, token, area, site, end, _ = graph[-2][pc]
                if not (verb == 'XCTL' and area and carried[0]):
                    continue
                names, proof, _ = reached[path][pc][0]
                for name in names:
                    targets, _ = self.lookup(source, 'program', name, library='cics')
                    for target in targets:
                        if target.path not in deck_seeds or target.path not in graphs:
                            continue
                        old = incoming[target.path]
                        new = old[0] | carried[0], old[1] | carried[1] | proof | {site.through(end)}, True
                        if new != old:
                            incoming[target.path] = new
                            if target.path not in queued:
                                queued.add(target.path)
                                pending.append(target.path)

        for path, graph in graphs.items():
            source = self.sources[path]
            origin = self.ids.get(path, source.key)
            for pc, (verb, token, area, site, end, options) in graph[-2].items():
                if verb == 'WRITEQ TD':
                    continue
                literal = len(token) == 1 and bool(re.fullmatch(LITERAL, token[0]))
                if literal:
                    name = literal_name(token[0])
                    values, evidence, open_target = ({name} if name else set()), set(), not name
                elif path in incomplete_procedures:
                    # Omitted code can change reaching values, even those seeded by VALUE clauses.
                    values, evidence, open_target = unknown
                else:
                    values, evidence, open_target = reached[path].get(pc, (self.stored_operand(graph, token),))[0]
                if verb == 'RETURN':
                    self.return_edges(source, origin, site, end, values, literal=literal,
                                      open_target=open_target, related=evidence)
                    areas = options.get('COMMAREA', ())
                    if area or (source.side == 'INSIDE' and token and len(areas) == 1 and areas[0]):
                        self.describe_edges(origin, 'return-transid', site, STATEFUL_RETURN)
                    elif source.side == 'INSIDE' and token and 'COMMAREA' not in options:
                        self.describe_edges(origin, 'return-transid', site, STATELESS_RETURN_SITE, cite_site=True)
                    continue
                kind = verb.lower()
                binding = 'static' if literal else 'dynamic'
                resolution = 'candidate' if open_target else 'literal' if literal else 'resolved'
                for name in sorted(values):
                    self.link(source, origin, kind, name, site, resolution, binding, end=end,
                              library='cics' if verb == 'XCTL' else '', related=evidence)
                if open_target:
                    self.link(source, origin, kind, '', site, 'candidate', binding, end=end, related=evidence)
                if verb == 'XCTL' and len(token) > 1 and token[0] in graph[2] and values:
                    self.describe_edges(origin, kind, site, MENU_TABLE_TRANSFER_SITE, cite_site=True)
        return graphs, reached

    def describe_edges(self, origin, kind, site, text, *, cite_site=False):
        occurrence = '@'.join(filter(None, (site.site, site.included_from)))
        if cite_site:
            text += occurrence
        for edge in self.edges.values():
            if edge.origin == origin and edge.kind == kind and any(item[2] == occurrence for item in edge.sites):
                edge.details.add(text)

    def deck_submission_sites(self, source, graph, reached, entries):
        decks = {entry[1]: entry for entry in entries}
        for pc, (verb, _, data, site, end, _) in graph[-2].items():
            if verb != 'WRITEQ TD' or pc not in reached or not data:
                continue
            (queues, queue_sites, open_queue), (values, assignments, open_data) = reached[pc]
            definitions_ = [self.queue_defs[source.scope, queue] for queue in queues
                            if (source.scope, queue) in self.queue_defs]
            installed = [(definition.path == 'app/csd/CARDDEMO.CSD' and source.side == 'INSIDE')
                         for definition in definitions_]
            reader = bool(installed and all(installed) and len(installed) == len(queues) and not open_queue)
            possible = [decks[identity] for identity in sorted(values & decks.keys())]
            if possible or definitions_ or queues.intersection(('INTRDR', 'INREADER')):
                related = queue_sites | assignments | {definition.site for definition in definitions_}
                yield site, end, possible, reader, open_data, related

    def deck_submissions(self, graphs, reached):
        for path, graph in graphs.items():
            source = self.sources[path]
            origin = self.ids.get(path, source.key)
            for site, end, possible, reader, open_data, related in self.deck_submission_sites(
                    source, graph, reached.get(path, {}), self.decks[path]):
                if not possible or open_data:
                    self.link(source, origin, 'submit-jcl', '', site, 'candidate', 'dynamic', end=end, related=related)
                for member, identity, name, records in possible:
                    closed = reader and len(possible) == 1 and not open_data
                    gap = '' if closed else pregap('submit-jcl', source=member, name=name)
                    self.record(origin, identity, 'submit-jcl', 'present', False, site, 'dynamic',
                                'resolved' if closed else 'candidate', gap, end=end,
                                related=(*related, records[0].through(records[-1])))

    @staticmethod
    def native_reader_dd(invocation, dd):
        """Classify the WRITE's DD, not any reader allocated by the step."""
        card = invocation.dd.get(dd)
        if card is None:
            return None, ()
        values = params(card.args)
        sysout = values.get('SYSOUT', '')
        related = (*invocation.dd_provenance[dd], card.last or card.site)
        if ('&' in sysout or 'DDNAME' in values or 'REF' in values or card.args.lstrip().startswith('*.')
                or values.get('DSN', values.get('DSNAME', '')).startswith('*.')):
            return None, related
        return bool(re.fullmatch(r"\(\s*[A-Z0-9*]?\s*,\s*(?:INTRDR|'INTRDR')\s*(?:,\s*[A-Z0-9@$#-]*)?\s*\)",
                                 sysout)), related

    def native_submission_evidence(self, context, invocation, programs, profiles, *,
                                   contextual_decks=None, contextual_targets=None):
        if invocation.kind != 'exec-pgm':
            return
        reader_dds = [dd for dd in invocation.dd if self.native_reader_dd(invocation, dd)[0]]
        contextual = contextual_decks is not None
        if contextual and not reader_dds:
            return  # Context requires a typed reader DD, not a guess from a deck alone.
        targets = invocation.targets
        if contextual_targets is not None:
            targets += tuple(contextual_targets.get(invocation.name, ()))
        pending = [(target, not invocation.competing, ()) for target in targets]
        visited = set()
        while pending:
            source, selected, call_sites = pending.pop()
            if (source.path, selected) in visited or source.path not in programs:
                continue
            visited.add((source.path, selected))
            if self.reference_limited(source):
                continue
            entries = self.decks.get(source.path, ())
            if contextual:
                entries = contextual_decks.get(source.path, entries)
            if source.path not in profiles:
                lines = programs[source.path]
                try:
                    profile = BatchProgram(source, lines)
                    writes = tuple(profile.native_writes(lines))
                    facts, sequences = {}, set()
                    if writes and entries:
                        seeds = self.deck_seeds(entries, lines, include_single_record=True, native_records=True)
                        minimums = {identity: len(records[0].text.rstrip()) for _, identity, _, records in entries}
                        lengths = {identity: len(records) for _, identity, _, records in entries if len(records) > 1}
                        events = {pc: ('WRITE', value, '', site, end, {}) for pc, _, value, site, end, _ in writes}
                        graph = self.transfer_flow(lines, flow=profile.flow, write_events=events, deck_fields=seeds)
                        positioned = any(isinstance(value, NativeDeckRecord)
                                         for values, _, _ in seeds.values() for value in values)
                        native_paths = {} if positioned else None
                        display = cics_storage(logical(lines).split('PROCEDURE DIVISION', 1)[0],
                                               include_file=True)[0] if positioned else ()
                        facts = self.reaching_transfers(graph, (frozenset(), frozenset(), True), seeds,
                                                        deck_minimum=minimums, native_paths=native_paths,
                                                        native_display=display)
                        if native_paths and not profile.flow.unresolved:
                            sequences = profile.native_deck_sequences(writes, native_paths, lengths, display)
                    reachable = profile.flow.reachable()
                except AnalysisLimit as limit:
                    self.limit_analysis(source, limit)
                    continue
                profiles[source.path] = profile, writes, facts, reachable, sequences
            profile, writes, facts, reachable, sequences = profiles[source.path]
            decks = {identity: (name, records) for _, identity, name, records in entries}
            for pc, dd, _, site, end, _ in writes:
                reader, dd_sites = self.native_reader_dd(invocation, dd)
                if reader is False or contextual and not reader:
                    continue
                values, proof, open_ = facts[pc][0] if pc in facts else (set(), set(), True)
                possible = sorted({value.target if isinstance(value, NativeDeckRecord) else value
                                   for value in values} & decks.keys())
                if not possible and not (reader or not dd and reader_dds):
                    continue
                evidence = set(proof) | {line.site for line in (invocation.card.site, *invocation.callers,
                                                                *invocation.related, *call_sites, *dd_sites)}
                if not dd:
                    evidence.update(line.site for key in reader_dds
                                    for line in self.native_reader_dd(invocation, key)[1])
                bound = bool(reader and selected and len(possible) == 1 and not open_ and not site.debug
                             and not profile.formals and not profile.flow.unresolved)
                width = profile.native_record_width(profile.flow.words[pc+1]) if possible else 0
                for identity in possible:
                    name, records = decks[identity]
                    if len(records) == 1:
                        fits = width >= len(records[0].text.rstrip())
                        proved = fits
                    else:
                        fits = any(isinstance(value, NativeDeckRecord) and value.target == identity
                                   and width >= value.minimum_width for value in values)
                        proved = (dd, identity) in sequences
                    if not contextual or fits:
                        locations = tuple(sorted(evidence | {records[0].through(records[-1])}))
                        yield NativeSubmission(context, source, identity, name, site, end, bound and proved, locations)
                if not contextual and (not possible or open_):
                    yield NativeSubmission(context, source, '', '', site, end, False, tuple(sorted(evidence)))
            for pc, (name, _) in profile.calls.items():
                if pc not in reachable or not name or name in PLATFORM:
                    continue
                targets, competing = self.lookup(source, 'program', name)
                if contextual_targets is not None:
                    targets = (*targets, *contextual_targets.get(name, ()))
                for target in targets:
                    closed = selected and not competing and not profile.formals and not profile.flow.unresolved
                    pending.append((target, closed, (*call_sites, profile.flow.tokens[pc].line)))

    def reader_member_submissions(self, invocation):
        if (invocation.kind, invocation.name) != ('exec-pgm', 'IEBGENER'):
            return
        if not self.native_reader_dd(invocation, 'SYSUT2')[0]:
            return
        for key, entry in invocation.dd.items():
            if key.split('#', 1)[0] != 'SYSUT1':
                continue
            values = params(entry.args)
            allocation = values.get('DSN', values.get('DSNAME', '')).strip("'\"")
            if match := re.fullmatch(rf'([^,()]+)\(({NAME})\)', allocation):
                yield match[2], match[1], key, entry

    def unresolved_submission_sources(self):
        """Build temporary typed adapters, without adding units, decks or definitions to the model."""
        jobs, programs, decks, targets = [], {}, {}, defaultdict(list)
        for path, lines in self.lines.items():
            source = self.sources[path]
            if not self.universe.unresolved_attribution(source) or scheduler_document(source):
                continue
            adapter, lines = search_source(source, lines, context=True)
            if adapter.role in ('job', 'proc'):
                jobs.append((adapter, lines))
            elif adapter.role == 'program' and not self.reference_limited(source):
                program = Unit(adapter, adapter.member_name, 'program', 1, len(adapter.lines), lines)
                if not self.copies(program, scoped=True, require_library=True) or program.procedure_copy_sites:
                    continue
                programs[path] = program.expanded
                names_ = {adapter.member_name, declared_program_id(lines)}
                for name in names_:
                    if has_name(name):
                        targets[name].append(adapter)
                entries = []
                for number, (_, records) in enumerate(generated_jobs(adapter, lines)):
                    job = next(jcl_cards(records))
                    entries.append((adapter, number, job.name, records))
                    jobs.append((replace(adapter, role='job'), records))
                if entries:
                    decks[path] = entries
        return jobs, programs, decks, targets

    def invocation_edges(self, programs):
        invoked = set()
        profiles, context_profiles = {}, {}
        context_jobs, context_programs, context_decks, context_targets = self.unresolved_submission_sources()
        context_paths = set(context_programs)
        all_programs = programs | context_programs
        names_ = {unit.name for unit in self.units if unit.kind == 'job' and not unit.host}
        context_sites = defaultdict(set)

        def cite(name, *sites):
            if name in names_ and (locators := {site for site in sites if self.universe.evidence_locator(site)}):
                context_sites[name].update(locators)

        def cite_write(name, site, end, *related):
            locations = (site.through(end),) if site.path == end.path else (site.site, end.site)
            cite(name, *locations, *site.copy_sites, *end.copy_sites, *related)

        for path, entries in context_decks.items():
            source, lines = self.sources[path], context_programs[path]
            try:
                seeds = self.deck_seeds(entries, lines, include_single_record=True)
                graph = self.transfer_flow(lines, deck_fields=seeds)
                minimums = {identity: len(records[0].text.rstrip()) for _, identity, _, records in entries}
                reached = self.reaching_transfers(graph, (frozenset(), frozenset(), True), seeds, deck_minimum=minimums)
            except AnalysisLimit as limit:
                self.limit_analysis(source, limit)
                continue
            for site, end, possible, _, _, related in self.deck_submission_sites(source, graph, reached, entries):
                for _, _, name, records in possible:
                    cite_write(name, site, end, records[0].through(records[-1]), *related)

        def expand(source, origin, lines, *, contextual=False):
            graph = self.job_graph(source, lines, unit=self.by_id.get(origin))
            if graph is None:
                return
            for invocation in graph.invocations:
                member, card = invocation.source, invocation.card
                evidence = tuple(line.site for line in (*invocation.callers, *invocation.related))
                if not contextual:
                    caller = origin if source.path == member.path else self.ids.get(member.path, member.key)
                    if source.path != member.path:
                        invoked.add(member.path)
                    kind, name = invocation.kind, invocation.name
                    known = has_name(name)
                    inline = kind == 'exec-proc' and any(target.path == source.path for target in invocation.targets)
                    if not inline:  # The lexical steps of an in-stream proc still belong to its job member.
                        self.link(member, caller, kind, name if known else '', card.site,
                                  'literal' if known else 'candidate', 'static' if known else 'dynamic',
                                  library=invocation.library, selection=(invocation.targets, invocation.competing),
                                  related=evidence, context=origin)
                    self.native_submissions.extend(self.native_submission_evidence(origin, invocation, programs, profiles))
                if contextual or context_decks:
                    for write in self.native_submission_evidence(origin, invocation, all_programs, context_profiles,
                                                                 contextual_decks=context_decks,
                                                                 contextual_targets=context_targets):
                        if contextual or write.source.path in context_paths or any(
                                span and span[0] in context_paths for span in map(locator_span, write.evidence)):
                            cite_write(write.name, write.site, write.end, *write.evidence)
                for name, library, key, entry in self.reader_member_submissions(invocation):
                    reader = invocation.dd['SYSUT2']
                    if contextual:
                        dd_sites = (*invocation.dd_provenance[key], *invocation.dd_provenance['SYSUT2'])
                        cite(name, *evidence, card.site.through(card.last or card.site),
                             entry.site.through(entry.last or entry.site), reader.site.through(reader.last or reader.site),
                             *(line.site for line in dd_sites if line not in (entry.site, reader.site)))
                    else:
                        self.link(member, caller, 'submit-jcl', name, entry.site, library=f'reader:{library}',
                                  related=(*evidence, card.site.site, reader.site.site))

        jobs = [(unit.source, unit.id, unit.lines) for unit in self.units if unit.kind == 'job']
        jobs.extend((source, source.key, self.lines[source.path]) for source in self.universe.sources
                    if source.side == 'OUTSIDE' and source.role == 'job' and source.path in self.lines
                    and not scheduler_document(source))
        jobs.extend((source, identity, records) for decks in self.decks.values()
                    for source, identity, _, records in decks if source.side == 'OUTSIDE')
        for source, origin, lines in jobs:
            expand(source, origin, lines)
        # A proc never invoked by a modeled job may still be invocable on its
        # own. Its defaults must not contaminate a proc invocation that supplied overrides.
        for source in self.universe.sources:
            if (source.role == 'proc' and source.path in self.lines and source.path not in invoked
                    and not scheduler_document(source)):
                expand(source, self.ids.get(source.path, source.key), self.lines[source.path])
        for source, lines in context_jobs:
            expand(source, source.key, lines, contextual=True)
            for card in jcl_cards(lines):
                if card.op == 'COMMAND' and (name := submit_member(card.args.strip(" '\""))):
                    cite(name, card.site.through(card.last or card.site))
        return context_sites

    def source_edges(self):
        self.canonical_transactions()
        programs, incomplete_procedures = {}, set()
        for source in self.universe.sources:
            if source.role != 'program' or source.path not in self.lines:
                continue
            if (unit_id := self.ids.get(source.path)) and not self.copies(self.by_id[unit_id]):
                continue
            program = Unit(source, source.name, 'program', 1, len(source.lines), self.lines[source.path])
            if not self.copies(program, scoped=True, require_library=source.side == 'OUTSIDE'):
                continue
            if program.procedure_copy_sites:
                incomplete_procedures.add(source.path)
            programs[source.path] = program.expanded
        graphs, reached = self.transfer_edges(programs, incomplete_procedures)
        self.deck_submissions(graphs, reached)

        for (_, tran), entries in sorted(self.trans.items()):
            for source, program, site, end, enabled, _ in entries:
                canonical = source.side == 'INSIDE' and source.path == 'app/csd/CARDDEMO.CSD'
                if canonical and not enabled:
                    continue  # Disabled or unspecified status is not a live entry.
                origin = transaction_endpoint(source, tran)
                live = self.live_transaction(source, enabled)
                selection = None
                if canonical:
                    candidates = [target for target in self.index['program', program] if target.side == 'INSIDE']
                    targets = [target for target in candidates if self.program_ids.get(target.path) == program]
                    if targets:
                        selection = targets, len(targets) != 1
                    else:
                        opaque = [target for target in candidates if target.text is None]
                        selection = opaque, bool(opaque)
                related = self.archive_library_sites[source.scope, 'cics-definition'] if live and source.side == 'OUTSIDE' else ()
                self.link(source, origin, 'entry', program, site, 'literal' if live and program else 'candidate',
                          end=end, library='cics', selection=selection, declared=not canonical, related=related)
                if canonical and selection[0] and not selection[1]:
                    unit = self.by_id[self.ids[selection[0][0].path]]
                    unit.roots.add('confirmed-transaction')
                    unit.root_sites.add(site.through(end))
                    if not unit.component:
                        unit.component = TRAN_COMPONENT.get(tran, 'ONLINE-NAV')

        context_sites = self.invocation_edges({path: lines for path, lines in programs.items()
                                               if path not in incomplete_procedures})
        self.job_root_evidence(context_sites)

    def schedule_records(self, source):
        if source.path not in self._schedule_records:
            lines = self.lines.get(source.path, ())
            adapter, lines = (search_source(source, lines, context=True)
                              if source.role == 'unattributed' and lines and lines[0].text.startswith('//')
                              else (source, lines))
            self._schedule_records[source.path] = scheduler_statement_lines(adapter, lines)
        return self._schedule_records[source.path]

    def is_confirmed_schedule(self, source, unit):
        if source.side == UNATTRIBUTED or not self.schedule_records(source).complete:
            return False
        parts = source.path.split('!')
        if len(parts) == 1:
            if source.scope not in ('base', 'checkout'):
                return False
        else:
            outer = PurePosixPath(parts[0])
            if len(outer.parts) > 1:
                _, _, scope = self.universe.attribute_loose(outer.parent.as_posix(), directory=True)
                if scope not in ('base', 'checkout'):
                    return False
            if any(self.sources['!'.join(parts[:i])].role == 'variant archive' for i in range(1, len(parts))):
                return False
        if source.scope == 'base':
            targets, competing = self.lookup(source, 'job', unit.name)
            return not competing and targets == [unit.source]
        # A checkout definition does not use the jobs in unrelated variant builds.
        # An unresolved local member can still make the binding ambiguous.
        identity = 'job', unit.name
        return (identity not in self.universe.attribution_members
                and [target for target in self.index[identity]
                     if target.scope in ('base', 'checkout', source.scope)] == [unit.source])

    def job_root_evidence(self, context_sites):
        file_members = [unit for unit in self.units if unit.kind == 'job' and not unit.host]
        if not file_members:
            return
        by_name = {unit.name: unit for unit in file_members}
        missing = {}
        for section, reason in self.manual_issues.items():
            key = pregap('manual-run-list', side='OUTSIDE:README.md', name=section)
            self.definition_gaps[key] = reason
            missing[section] = key
            warn(reason)
        for section, table in (('setup', self.setup), ('daily', self.daily)):
            for name, locations in table.items():
                if name not in by_name:
                    where = ', '.join(sorted(locations))
                    warn(f'{where}: {section} run-list name has no base job member')
        for unit in file_members:
            if unit.name in self.daily:
                unit.roots.add('documented-daily')
                unit.root_sites.update(self.daily[unit.name])
            elif unit.name in self.setup:
                unit.roots.add('documented-setup')
                unit.root_sites.update(self.setup[unit.name])
            if unit.name not in self.daily:
                unit.gaps.update(missing.values())
            if self.manual_issues and unit.name not in self.daily:
                unit.root_note = 'README run-list coverage is incomplete'

        for name, sites in context_sites.items():
            if unit := by_name.get(name):
                unit.root_sites.update(sites)
                unit.gaps.add(pregap('submit-jcl', source=unit.source, name=unit.name))

        for path, lines in self.lines.items():
            source = self.sources[path]
            if source.role == 'data' or scheduler_document(source):
                continue  # Documents and records are not scheduler definitions or commands.
            unresolved = self.universe.unresolved_attribution(source)
            _, searchable = search_source(source, lines, context=unresolved)
            for name, line, header, _ in scheduler_definitions(self.schedule_records(source).statements):
                if unit := by_name.get(name):
                    unit.root_sites.add(line.through(line))
                    if header:
                        unit.root_sites.add(header.through(header))
                    if self.is_confirmed_schedule(source, unit):
                        unit.roots.add('confirmed-scheduler')
                    else:
                        unit.gaps.add(pregap('scheduler-job', source=unit.source, name=unit.name))
            for line in searchable:
                if name := submit_member(job_command(line)):
                    if unresolved:
                        if unit := by_name.get(name):
                            unit.root_sites.add(line.site)
                            unit.gaps.add(pregap('submit-jcl', source=unit.source, name=unit.name))
                    elif name in by_name or ('job', name) in self.index:
                        self.link(source, self.ids.get(path, source.key), 'submit-jcl', name, line, 'candidate')

    def activation(self):
        activated_by = defaultdict(set)
        submissions = defaultdict(set)
        internal = [edge for edge in self.edges.values() if edge.origin in self.by_id and edge.target in self.by_id]
        for edge in internal:
            if edge.kind == 'submit-jcl':
                if (edge.established and edge.state == 'present'
                        and self.by_id[edge.origin].kind == 'program' and self.by_id[edge.target].kind == 'job'):
                    submissions[edge.target].add(edge.origin)
                continue
            if not edge.literal:
                continue
            if edge.kind == 'call':
                activated_by[edge.origin].add(edge.target)
            elif edge.kind in ('exec-pgm', 'exec-proc'):
                contexts = self.exec_context[edge.origin, edge.target, edge.kind]
                for context in contexts & self.by_id.keys():
                    activated_by[context].add(edge.target)
        submitted_jobs = defaultdict(set)
        for job, programs in submissions.items():
            for program in programs:
                submitted_jobs[program].add(job)
        native_jobs = defaultdict(set)

        def base_reader(write):
            entry = self.by_id.get(write.context)
            return (write.bound and entry is not None and entry.kind == 'job' and write.target in self.by_id
                    and write.source.path in self.ids)

        for write in self.native_submissions:
            if base_reader(write):
                # A program can have a reader in one job and an unrelated DD in
                # another. Only this particular entry can activate the deck.
                native_jobs[write.context].add(write.target)

        def close(roots, include_submission=True):
            active = set(roots)
            queue = deque(sorted(active))
            while queue:
                unit = queue.popleft()
                outgoing = (activated_by[unit] | submitted_jobs[unit] | native_jobs[unit]
                            if include_submission else activated_by[unit])
                for target in sorted(outgoing - active):
                    active.add(target)
                    queue.append(target)
            return active

        confirmed = close((u.id for u in self.units if u.roots & {'confirmed-transaction', 'confirmed-scheduler'}),
                          include_submission=False)
        documented = close(u.id for u in self.units if u.roots)
        every = close(u.id for u in self.units if u.roots or u.kind == 'job')
        proofs = {(write.source.path, write.site.site, write.site.included_from, write.target)
                  for write in self.native_submissions if base_reader(write) and write.context in documented}
        for write in self.native_submissions:
            source = write.source
            origin = self.ids.get(source.path, source.key)
            closed = base_reader(write) and write.context in documented
            occurrence = source.path, write.site.site, write.site.included_from, write.target
            if occurrence in proofs and not closed:
                continue  # Keep the evidence of the active invocation that actually binds this WRITE.
            if not write.target:
                self.link(source, origin, 'submit-jcl', '', write.site, 'candidate', 'dynamic', end=write.end,
                          related=write.evidence)
                key = pregap('submit-jcl', caller=origin, site=write.site)
                self.edges[origin, key, 'submit-jcl'].details.add('Native COBOL WRITE: the submitted job deck is not proved')
                continue
            target = self.by_id.get(write.target) or self.sources[write.target.removeprefix('OUTSIDE:')]
            member = target.source if isinstance(target, Unit) else target
            gap = '' if closed else pregap('submit-jcl', source=member, name=write.name)
            self.record(origin, write.target, 'submit-jcl', 'present', source.side != member.side, write.site,
                        'dynamic', 'resolved' if closed else 'candidate', gap, end=write.end, related=write.evidence)
            detail = ('Native COBOL WRITE through the effective internal-reader DD of an active invocation' if closed else
                      'Native COBOL WRITE: no active invocation proves both the deck and its internal-reader DD')
            self.edges[origin, write.target, 'submit-jcl'].details.add(detail)
            if closed:
                submissions[write.target].add(origin)
        incoming, referenced = defaultdict(list), defaultdict(list)
        for edge in self.edges.values():
            if edge.kind == 'submit-jcl' and edge.target in self.by_id:
                referenced[edge.target].append(edge)
            if (edge.kind in ('call', 'exec-pgm', 'exec-proc') and edge.established
                    and edge.origin in self.by_id and edge.target in self.by_id):
                incoming[edge.target].append(edge)

        fixed, dependencies = {}, {}
        for unit in self.units:
            callers = set()
            if unit.component:
                fixed[unit.id] = unit.component
            elif unit.kind == 'job':
                submitters = submissions[unit.id]
                live = submitters & documented
                if live:
                    unit.roots.add('active-submission')
                    for edge in referenced[unit.id]:
                        if edge.origin in live and edge.established:
                            unit.root_sites.update(edge.evidence)
                if submitters:
                    # A job inherits one submitting program, not a synthetic
                    # SHARED job component. Prefer active evidence, then source order.
                    callers.add(min(live or submitters))
                else:
                    fixed[unit.id] = ('BATCH-DAILY' if unit.name in self.daily else
                                      'BATCH-SETUP' if unit.name in self.setup else 'BATCH-UNLISTED')
                if not unit.host and not unit.roots:
                    unit.gaps.add(pregap('job-schedule', source=unit.source, name=unit.name))
                    for edge in referenced[unit.id]:
                        unit.root_sites.update(edge.evidence)
                    outcome = ('typed references found; no base activation proved' if referenced[unit.id] or
                               any(key.startswith(('KEY:scheduler-job:', 'KEY:submit-jcl:')) for key in unit.gaps)
                               else 'no typed reference proved by the search')
                    note = ('Python metrics typed job-member search over readable checkout and archive text '
                            '(effective internal-reader DDs and reachable COBOL WRITEs, WRITEQ TD, SUBMIT and '
                            'scheduler definitions): ' + outcome)
                    unit.root_note = '; '.join(filter(None, (unit.root_note, note)))
            else:
                candidates = incoming[unit.id]
                active = {edge.origin for edge in candidates if edge.origin in documented and (
                          edge.kind == 'call' or self.exec_context[edge.origin, edge.target, edge.kind] & documented)}
                callers = active or {edge.origin for edge in candidates}
                if not callers:
                    fixed[unit.id] = 'BATCH-UNLISTED'
            dependencies[unit.id] = callers

        groups = {u.id: {fixed[u.id]} if u.id in fixed else set() for u in self.units}
        consumers = defaultdict(set)
        for unit, callers in dependencies.items():
            for caller in callers:
                consumers[caller].add(unit)

        def propagate(seeds):
            pending = deque(sorted(seeds))
            while pending:
                source = pending.popleft()
                for target in sorted(consumers[source]):
                    new = groups[source] - groups[target]
                    if new:
                        groups[target].update(new)
                        pending.append(target)

        propagate(fixed)
        rootless = {unit for unit, group in groups.items() if not group}
        for unit in rootless:
            groups[unit].add('BATCH-UNLISTED')
        propagate(rootless)
        for unit in self.units:
            group = groups[unit.id]
            unit.component = 'SHARED' if len(group) > 1 else next(iter(group))
        return {'confirmed': confirmed, 'documented': documented, 'every_job': every}

    def cics_bindings(self, source, unit):
        # Keep the provenance analysis and same-build COPY lookup independent of transfer edges.
        program = Unit(source, source.name, 'program', 1, len(source.lines), self.lines[source.path])
        if not self.copies(program, scoped=True):
            return
        origin = unit.id if unit else source.key
        unresolved_counts = Counter()

        def unresolved(kind, site, reason):
            occurrence = '@'.join(filter(None, (site.site, site.included_from)))
            unresolved_counts[kind, occurrence] += 1
            ordinal = unresolved_counts[kind, occurrence]
            # Keep the first key and the physical citation unchanged.
            caller = origin if ordinal == 1 else f'{origin}#{ordinal}'
            item = f'{caller}@{occurrence}'
            key = f'KEY:{kind}:{item}'
            self.cics_gaps[key] = reason
            if unit:
                unit.gaps.add(key)
                if kind == 'cics-file':
                    unit.dsns[item] = 'unknown', 'symbolic'
            elif kind == 'cics-file':
                self.peer_refs[source.path]['dataset', item] = False, False

        for verb, names_, site in cics_data_operands(program.expanded, complete=not program.gaps):
            if verb in CICS_FILE_OPS:
                file, = names_
                definitions_ = self.file_defs.get((source.scope, file), ())
                if len(definitions_) == 1 and definitions_[0][0] and definitions_[0][2]:
                    dsn, definition, _ = definitions_[0]
                    self.add_dataset(unit, source, dsn, {CICS_FILE_OPS[verb]}, site)
                    if unit:
                        unit.support.add(definition.path)
                else:
                    reason = ('FILE/DATASET operand not proved' if not file else
                              'same-scope FILE definitions compete' if len(definitions_) > 1 else
                              'installed same-scope FILE with DSNAME not found')
                    unresolved('cics-file', site, reason)
            else:
                mapset, mapname = names_
                definitions_ = self.map_defs.get((source.scope, mapset, mapname), ())
                if self.mapsets[source.scope, mapset] == 1 and len(definitions_) == 1:
                    definition, = definitions_
                    copied = sorted(program.support & definition.layouts.keys())
                    self.map_uses.append(BmsUse(origin, verb, site.site, site.copy_sites, mapset, mapname,
                                               definition, copied[0] if len(copied) == 1 else ''))
                    if unit:
                        unit.support.add(definition.path)
                    if not definition.layouts or len(copied or definition.layouts) > 1:
                        key = pregap('bms-layout', source=self.sources[definition.path], name=f'{mapset}.{mapname}')
                        reason = ('same-scope symbolic copybook missing' if not definition.layouts else
                                  'same-scope symbolic copybooks compete')
                        self.definition_gaps[key] = f'{definition.site}: {reason}'
                        if unit:
                            unit.gaps.add(key)
                elif mapset and mapname:
                    key = pregap('cics-map', source=source, name=f'{mapset}.{mapname}')
                    self.cics_gaps[key] = f'{site.site}: same-scope BMS map or mapset missing or ambiguous'
                    if unit:
                        unit.gaps.add(key)
                else:
                    unresolved('cics-map', site, 'MAP/MAPSET operand not proved')

    def job_graph(self, source, lines, *, unit=None):
        if self.reference_limited(source, unit=unit):
            return None
        try:
            return self.expanded_jcl(source, jcl_cards(lines))
        except AnalysisLimit as limit:
            if limit.site is None and lines:
                limit = AnalysisLimit(limit.kind, str(limit), lines[0])
            self.limit_analysis(source, limit, unit=unit)
            return None

    def expanded_jcl(self, source, cards):
        """Return a JclGraph for one entry job/proc, with EXECs in invocation order.

        Edge consumers use graph.invocations (including proc calls), effective
        kind/name and DDs, lexical card.site/source, caller sites and related
        evidence. Do not combine a proc's standalone defaults with its actual
        invocations when deciding what an entry job can activate. The graph's
        nodes are entry (0), exit (1), gates, PGM executions and opaque proc calls.
        """
        work = WorkBudget(MAX_JCL_WORK, 'jcl-expansion', 'JCL expanded card and graph work limit')
        symbol_work = WorkBudget(MAX_JCL_SYMBOL_WORK, 'jcl-symbol', 'JCL symbol substitution work limit')
        graph = JclGraph()
        root_cards = []
        for card in cards:
            work.take(site=card.site)
            root_cards.append(card)
        cards = root_cards
        inline = {}
        entry = []
        ends = [i for i, card in enumerate(cards) if card.op == 'PEND']
        i = 0
        while i < len(cards):
            card = cards[i]
            if card.op == 'PROC' and entry and entry[0].op == 'JOB':
                index = bisect_right(ends, i)
                if index < len(ends):
                    end = ends[index]
                    inline.setdefault(card.name, []).append(cards[i:end])
                    i = end + 1
                    continue
            entry.append(card)
            i += 1

        job_exits = []

        def add(frontier, value):
            work.take(1 + len(frontier))
            return graph.add(frontier, value)

        def expand(member, local, inherited, supplied, exec_overrides, dd_overrides, path, callers,
                   seen, frontier, gates, jcllib=None, joblib=None, job_gate=None):
            if len(callers) > MAX_PROC_DEPTH:
                raise AnalysisLimit('jcl-expansion', 'JCL PROC expansion depth limit', callers[-1])
            work.take(1 + len(inherited) + len(supplied) + len(gates))
            symbols = inherited | supplied
            events = []
            dd = None
            last_dd = ''
            dd_ordinals = Counter()
            for raw in local:
                work.take(1 + len(raw.deck), site=raw.site)
                if raw.limited or len(raw.args) > MAX_STATEMENT_CHARS:
                    raise AnalysisLimit('jcl-expansion', 'normalized JCL statement length limit', raw.site)
                if raw.op == 'PROC':
                    defaults = params(raw.args)
                    work.take(len(symbols) + len(defaults), site=raw.site)
                    symbols = jcl_defaults(defaults, {k: v for k, v in symbols.items() if k not in defaults} | supplied,
                                           symbol_work, raw.site)
                elif raw.op == 'SET':
                    values = params(bounded_substitution(raw.args, JCL_SYMBOL, symbols.get, symbol_work, site=raw.site))
                    symbols.update(jcl_symbol_values(values, raw.site))
                else:
                    card = replace(raw, args=bounded_substitution(raw.args, JCL_SYMBOL, symbols.get, symbol_work, site=raw.site))
                    if card.op == 'JCLLIB':
                        jcllib = card
                    elif card.op in ('JOB', 'IF', 'ELSE', 'ENDIF', 'EXEC'):
                        dd = {} if card.op == 'EXEC' else None
                        last_dd = ''
                        dd_ordinals.clear()
                        work.take(len(symbols), site=card.site)
                        events.append((card, dd, symbols.copy(), jcllib, joblib))
                    elif card.op == 'DD':
                        if card.name == 'JOBLIB' and dd is None:
                            joblib = (card,)
                            last_dd = 'JOBLIB'
                        elif not card.name and dd is None and last_dd == 'JOBLIB':
                            work.take(len(joblib), site=card.site)
                            joblib = (*joblib, card)
                        elif dd is None:
                            last_dd = ''
                        else:
                            if card.name:
                                last_dd = card.name
                                dd[last_dd] = card
                            elif last_dd:
                                ordinal = max(2, dd_ordinals[last_dd] + 1)
                                while f'{last_dd}#{ordinal}' in dd:
                                    work.take(site=card.site)
                                    ordinal += 1
                                dd_ordinals[last_dd] = ordinal
                                dd[f'{last_dd}#{ordinal}'] = card

            stack = []
            gates = list(gates)
            for card, dd, symbols, jcllib, joblib in events:
                depth = sum(gate.kind == 'IF' for gate, _ in gates)
                if card.op == 'IF':
                    if depth >= MAX_PROC_DEPTH:
                        raise AnalysisLimit('jcl-expansion', 'JCL IF nesting limit', card.site)
                    gate = JclGate('IF', card.site, card.args, depth)
                    node = add(frontier, gate)
                    stack.append((node, gate, None))
                    gates.append((gate, 'true'))
                    frontier = [(node, 'true')]
                elif card.op == 'ELSE' and stack and stack[-1][2] is None:
                    node, gate, _ = stack[-1]
                    stack[-1] = node, gate, frontier
                    gates[-1] = gate, 'false'
                    frontier = [(node, 'false')]
                elif card.op == 'ENDIF' and stack:
                    node, _, first = stack.pop()
                    gates.pop()
                    frontier += [(node, 'false')] if first is None else first
                elif card.op == 'JOB':
                    if condition := params(card.args).get('COND'):
                        job_gate = JclGate('COND', card.site, condition, depth)
                elif card.op == 'EXEC':
                    marker = card.name or f'@{card.site.number}'
                    work.take(len(exec_overrides) + len(dd_overrides) + len(dd), site=card.site)
                    step_overrides = {key: (value, site) for (step, key), (value, site) in exec_overrides.items()
                                      if step == marker}
                    original = tuple(operands(card.args))
                    first = original[0] if original else ''
                    options = params(','.join(original[1:]))
                    for key, (value, _) in step_overrides.items():
                        if key in ('PGM', 'PROC'):
                            first = f'{key}={value}'
                        else:
                            options[key] = value
                    effective = replace(card, args=','.join((first, *(f'{k}={v}' for k, v in options.items()))))
                    if len(effective.args) > MAX_STATEMENT_CHARS:
                        raise AnalysisLimit('jcl-expansion', 'effective JCL EXEC statement length limit', card.site)
                    kind, name = execution(effective)
                    related = [site for _, site in step_overrides.values()]
                    dd_sites = {key: (entry.site,) for key, entry in dd.items()}
                    for key, (override, evidence) in dd_overrides.items():
                        prefix, _, selector = key.partition('.')
                        if prefix != marker or not selector:
                            continue
                        if kind == 'exec-pgm' and '.' in selector:
                            graph.unbound_dd.append((member, override))
                            continue
                        effective_dd = jcl_override_dd(dd.get(selector), override)
                        if len(effective_dd.args) > MAX_STATEMENT_CHARS:
                            raise AnalysisLimit('jcl-expansion', 'effective JCL DD statement length limit', override.site)
                        dd[selector] = effective_dd
                        dd_sites[selector] = tuple(dict.fromkeys((*dd_sites.get(selector, ()), *evidence)))
                    step_gates = tuple(gates)
                    bypass = []
                    if 'COND' in options and options['COND']:
                        site = step_overrides.get('COND', ('', card.site))[1]
                        gate = JclGate('COND', site, options['COND'], depth)
                        node = add(frontier, gate)
                        frontier, bypass = [(node, 'run')], [(node, 'bypass')]
                        step_gates += ((gate, 'run'),)
                    if kind == 'exec-pgm':
                        load = [entry for key, entry in dd.items() if key.split('#', 1)[0] == 'STEPLIB']
                        if not load and joblib:
                            load = joblib
                        library = self.batch_library(load)
                        related.extend(entry.site for entry in load)
                    else:
                        library = 'proc-default'
                        if jcllib:
                            order = params(jcllib.args).get('ORDER', '').strip('()')
                            library = 'proc:' + ','.join(dsn.strip(" '\"") for dsn in operands(order))
                            related.append(jcllib.site)
                    role = 'program' if kind == 'exec-pgm' else 'proc'
                    in_stream = inline.get(name, ()) if role == 'proc' else ()
                    target_scope = member if not jcllib else self.sources.get(jcllib.site.path, member)
                    if in_stream:
                        targets, competing = [source], len(in_stream) != 1
                    else:
                        targets, competing = (self.lookup(target_scope, role, name, library=library)
                                              if has_name(name) and '&' not in name else ([], False))
                    invocation = JclInvocation(member, effective, (*path, marker), callers, kind, name, dd,
                                               step_gates, tuple(targets), competing or len(targets) > 1,
                                               library, tuple(dict.fromkeys(related)), dd_sites)
                    graph.invocations.append(invocation)
                    proc = targets[0] if role == 'proc' and len(targets) == 1 and not competing else None
                    key = (proc.path, name) if in_stream and proc else (proc.path, '') if proc else None
                    if proc and key not in seen and (in_stream or proc.path in self.lines):
                        child = in_stream[0] if in_stream else jcl_cards(self.lines[proc.path])
                        scoped_exec = {}
                        proc_symbols = {}
                        for option, value in options.items():
                            param, dot, step = option.partition('.')
                            if dot:
                                scoped_exec[step, param] = value, step_overrides.get(option, ('', card.site))[1]
                            elif param not in ('COND', 'PGM', 'PROC'):
                                proc_symbols[param] = value
                        prefix = marker + '.'
                        scoped_exec.update({(step[len(prefix):], param): value for (step, param), value in exec_overrides.items()
                                            if step.startswith(prefix)})
                        jcl_symbol_values(proc_symbols, card.site)
                        frontier = expand(proc, child, symbols, proc_symbols, scoped_exec,
                                          {k: (v, dd_sites[k]) for k, v in dd.items()}, invocation.path,
                                          (*callers, card.site), seen | {key}, frontier, step_gates, jcllib, joblib, job_gate)
                    else:
                        if role == 'program':
                            graph.unbound_dd.extend((member, entry) for k, entry in dd.items() if '.' in k)
                        node = add(frontier, invocation)
                        frontier = [(node, 'next')]
                        if job_gate:
                            # A JOB condition can terminate the rest of the job
                            # after a step returns. It is one authored condition.
                            test = add(frontier, job_gate)
                            job_exits.append((test, 'end-job'))
                            frontier = [(test, 'continue-job')]
                    frontier += bypass
            for node, _, first in reversed(stack):
                frontier += [(node, 'false')] if first is None else first
            names_ = {card.name for card, *_ in events if card.op == 'EXEC'}
            graph.unbound_dd.extend((member, override) for k, (override, _) in dd_overrides.items()
                                    if '.' not in k or k.partition('.')[0] not in names_)
            return frontier

        frontier = expand(source, entry, {}, {}, {}, {}, (), (), {(source.path, '')}, [(0, 'next')], ())
        work.take(len(frontier) + len(job_exits))
        graph.connect(frontier + job_exits, 1)
        return graph

    def database_bindings(self, source, unit, lines):
        statements, objects = {}, set()
        for kind, site, records, body, complete in database_blocks(lines):
            line = records[0]
            if body is None:
                self.limit_analysis(source, AnalysisLimit('sql-statement', 'normalized SQL or DL/I statement length', line))
                continue
            if kind != 'SQL':
                continue
            names_, _, known = sql_statement(body)
            objects.update(names_)
            known = known and complete
            statements[site] = names_, known
            if known and names_ and sql_data_access(body) and not any(record.copy_hole for record in records):
                chain = database_use_chain(records)
                for key in names_:
                    self.database.uses[source.side][key][source.path].add(chain)
            if not known:
                self.database.open_sites['dynamic or incomplete SQL'].add(line.site)
            if unit:
                state = 'resolved:literal' if known else 'unknown:symbolic'
                unit.db.add(f'{SQL_STATEMENT}={state}@{site}')
                if not known:
                    unit.gaps.add(f'KEY:sql:{unit.id}@{site}')
        self.database.sql[source.path] = statements
        if unit:
            for kind, name in objects:
                present = self.database.present((kind, name))
                state = 'resolved' if present else 'missing'
                unit.db.add(f'{publish_sql_name(name, source._protected)}={state}:literal')
                if not present:
                    unit.gaps.add(pregap('sql-table', source=source, name=name))

    def data_bindings(self):
        """Resolve DDs and CICS resources; retain operation evidence independently of allocation."""
        self.dataset_gaps = {}
        self.dataset_evidence = defaultdict(set)
        self.dataset_open_modes = defaultdict(list)
        profiles = {}
        traces = {}
        program_lines = {}
        for source in self.universe.sources:
            if source.role != 'program' or source.path not in self.lines:
                continue
            unit = self.by_id.get(self.ids.get(source.path))
            program = unit
            if not program or not program.expanded:
                program = Unit(source, source.name, 'program', 1, len(source.lines), self.lines[source.path])
                if not self.copies(program, scoped=True):
                    continue
            if not program.procedure_copy_sites:
                program_lines[source.path] = program.expanded
            self.cics_bindings(source, unit)
            self.database_bindings(source, unit, program.expanded)

        def profile(source):
            if source.path not in program_lines or self.reference_limited(source):
                return None
            if source.path not in profiles:
                try:
                    profiles[source.path] = BatchProgram(source, program_lines[source.path])
                except AnalysisLimit as limit:
                    self.limit_analysis(source, limit)
                    return None
            return profiles[source.path]

        def resolve(source, name):
            if not name or name in PLATFORM:
                return None
            targets, competing = self.lookup(source, 'program', name)
            return profile(targets[0]) if len(targets) == 1 and not competing else None

        def program_ops(program, inputs, callers, seen, work, entry_site):
            site = callers[-1] if callers else entry_site
            if len(callers) > MAX_COBOL_NESTING:
                raise AnalysisLimit('batch-dataflow', 'COBOL batch CALL expansion depth limit', site)
            work.take(1 + len(inputs), site=site)
            if self.reference_limited(program.source):
                return [], [(program.source, site)]
            key = program.source.path, tuple(sorted(inputs.items()))
            if key not in traces:
                try:
                    traces[key] = program.trace(inputs, resolve)
                except AnalysisLimit as limit:
                    self.limit_analysis(program.source, limit)
                    return [], [(program.source, site)]
            native, calls, open_dispatch = traces[key]
            if open_dispatch:
                return [], [(program.source, site)]
            # A top-level SELECT/FD binds its own syntactic I/O sites to the
            # step. Only called uses need the caller's path and dispatch proof.
            if not callers:
                native = [use for items in program.uses.values() for use in items]
            work.take(len(native) + len(calls), site=site)
            uses = [replace(use, callers=callers) for use in native]
            unresolved = []
            for pc, values in calls.items():
                target, actuals = program.calls[pc]
                if target in PLATFORM:
                    continue
                site = program.flow.tokens[pc].line
                callee = resolve(program.source, target)
                if not callee or callee.source.path in seen:
                    unresolved.append((program.source, site))
                    continue
                mapping = program.argument_map(callee, actuals)
                if any(mapping.get(field) not in values for field in callee.required):
                    unresolved.append((program.source, site))
                    continue
                supplied = {formal: values[actual] for formal, actual in mapping.items() if actual in values}
                nested, gaps = program_ops(callee, supplied, (*callers, site), seen | {callee.source.path}, work, entry_site)
                work.take(len(nested) + len(gaps), site=site)
                uses.extend(nested)
                unresolved.extend(gaps)
            return uses, unresolved

        def unit_for(source):
            return self.by_id.get(self.ids.get(source.path))

        def run_job(root, root_unit, lines):
            graph = self.job_graph(root, lines, unit=root_unit)
            if graph is None:
                return
            call_work = WorkBudget(MAX_JCL_WORK, 'batch-dataflow', 'COBOL batch CALL expansion work limit')
            for _, override in graph.unbound_dd:
                self.add_dataset(root_unit, root, '', set(), override.site, detail=override.name)
            for invocation in graph.invocations:
                card, name, source = invocation.card, invocation.name, invocation.source
                dd_cards = {key: entry for key, entry in invocation.dd.items() if '.' not in key}
                if invocation.kind != 'exec-pgm':
                    # Only opaque proc calls retain DDs that cannot be tied to a step.
                    if any(node is invocation for node in graph.nodes):
                        for key, entry in invocation.dd.items():
                            dsn = params(entry.args).get('DSN', params(entry.args).get('DSNAME', ''))
                            if dsn:
                                self.add_dataset(root_unit, root, dsn, set(), entry.site, detail=key)
                            self.dataset_gap('dataset-binding', root_unit, root, entry.site,
                                             f'No proved proc step for DD {key}')
                    continue
                owners = {root_unit.id if root_unit else root.key: (root_unit, root)}
                for location in (*invocation.callers, card.site):
                    if (member := self.sources.get(location.path)) and member.role == 'proc':
                        proc = unit_for(member)
                        owners[proc.id if proc else member.key] = proc, member

                def record(dsn, directions, site, *, users=(), detail='', evidence=(), operations=()):
                    recipients = dict(owners)
                    for user in users:
                        if user:
                            unit = unit_for(user)
                            recipients[unit.id if unit else user.key] = unit, user
                    for unit, owner in recipients.values():
                        self.add_dataset(unit, owner, dsn, directions, site, detail=detail,
                                         origin=(root_unit, root), evidence=evidence, operations=operations)

                use_by_dd = defaultdict(list)
                controls = []
                for dd, entry in dd_cards.items():
                    if dd.split('#', 1)[0] not in ('SYSIN', 'SYSTSIN'):
                        continue
                    controls.extend(entry.deck)
                    args = params(entry.args)
                    dsn = args.get('DSN', args.get('DSNAME', ''))
                    member = re.search(rf'\(({NAME})\)', dsn)
                    if member:
                        defs, competing = self.lookup(source, 'control member', member[1])
                        if (len(defs) == 1 and not competing and defs[0].path in self.lines
                                and not re.search(r'[&*]', dsn)):
                            controls.extend(self.lines[defs[0].path])
                            for owner_unit, _ in owners.values():
                                if owner_unit:
                                    owner_unit.support.add(defs[0].path)
                        else:
                            self.dataset_gap('dataset-binding', root_unit, root, entry.site,
                                             f'Control member for DD {dd} not proved')
                text = logical(controls)

                def control_use(dd, action, pos=None):
                    site = card.site if pos is None else controls[text.count('\n', 0, pos)]
                    use_by_dd[dd].append(DatasetUse(None, dd, action, site))

                if name == 'IDCAMS':
                    for match in re.finditer(rf'\b(INFILE|OUTFILE)\s*\(\s*({NAME})', text):
                        control_use(match[2], 'read' if match[1] == 'INFILE' else 'write', match.start())
                    for match in re.finditer(rf'\b(INDATASET|OUTDATASET|DELETE)\s*\(?\s*[\'\"]?({DSN_VALUE})', text):
                        direction = {'INDATASET': 'read', 'OUTDATASET': 'write', 'DELETE': 'delete'}[match[1]]
                        record(match[2], {direction}, controls[text.count('\n', 0, match.start())])
                    for match in DSNAME.finditer(text):
                        record(match[1], {'create'}, controls[text.count('\n', 0, match.start())])
                elif name == 'SORT':
                    for dd in {d.split('#', 1)[0] for d in dd_cards}:
                        if re.fullmatch(r'SORTIN(?:\d\d)?', dd):
                            control_use(dd, 'read')
                        if dd == 'SORTOUT':
                            control_use(dd, 'write')
                    for match in re.finditer(rf'\b(?:FNAMES|FILES)\s*=\s*(\([^()]+\)|{NAME})', text):
                        for dd in re.findall(NAME, match[1]):
                            if dd != 'SORTOUT':
                                control_use(dd, 'write', match.start())
                elif name == 'IEBGENER':
                    control_use('SYSUT1', 'read')
                    control_use('SYSUT2', 'write')
                elif name == 'DFHCSDUP':
                    for verb, action in ((r'DEFINE|ALTER|DELETE|COPY|ADD|REMOVE|RENAME|APPEND', 'update'),
                                         (r'LIST|EXTRACT', 'read')):
                        if match := re.search(rf'(?m)^\s*(?:{verb})\b', text):
                            control_use('DFHCSD', action, match.start())
                elif not invocation.competing and len(invocation.targets) == 1 and (program := profile(invocation.targets[0])):
                    try:
                        uses, uncertain = program_ops(program, {}, (), {program.source.path}, call_work, card.site)
                    except AnalysisLimit as limit:
                        self.limit_analysis(root, limit, unit=root_unit)
                        uses, uncertain = (), ()
                    for use in uses:
                        use_by_dd[use.dd].append(use)
                    for caller, site in uncertain:
                        key = self.dataset_gap('dataset-call-binding', root_unit, root, site,
                                               'No unique CALL target/USING layout or reaching dispatch value')
                        if (caller_unit := unit_for(caller)):
                            caller_unit.gaps.add(key)
                for dd, uses in use_by_dd.items():
                    if dd not in dd_cards:
                        for use in uses:
                            record('', set(), use.callers[-1] if use.callers else use.site, detail=dd,
                                   users=(use.source,), evidence=(card.site, use.site, *use.callers))
                for dd, entry in dd_cards.items():
                    args = params(entry.args)
                    dsn = args.get('DSN', args.get('DSNAME', ''))
                    first = next(operands(entry.args), '')
                    if not dsn and (first in ('*', 'DATA', 'DUMMY') or entry.deck or 'SYSOUT' in args
                                    or 'DSN' not in args and 'DSNAME' not in args and 'SPACE' in args):
                        continue
                    if not dsn and dd in {'SYSPRINT', 'SYSOUT'} and 'DSN' not in args and 'DSNAME' not in args and not entry.args:
                        continue
                    uses = use_by_dd.get(dd.split('#', 1)[0], ())
                    by_consumer = defaultdict(set)
                    for use in uses:
                        if use.action.startswith('open:'):
                            self.dataset_open_modes[root.scope, dsn, use.dd].append(use)
                        elif use.action != 'close':
                            by_consumer[use.source.path if use.source else ''].add(use.action)
                    directions = set().union(*by_consumer.values())
                    disposition = args.get('DISP', '')
                    if name == 'IEFBR14' and re.match(r'\([^,]+,\s*DELETE(?:,|\))', disposition):
                        directions.add('delete')
                    if re.match(r'\(?NEW\b', disposition):
                        directions.add('create')
                    if 'write' in directions and not re.match(r'\(?NEW\b|\(MOD,\s*DELETE\b', disposition) and (
                            re.match(r'\(?MOD\b', disposition) or any(use.action == 'open:EXTEND' for use in uses)):
                        directions.add('append')
                    proof = (*invocation.callers, card.site, *invocation.dd_provenance.get(dd, (entry.site,)))
                    record(dsn, directions, entry.site, detail=dd, evidence=proof, operations=uses)
                    for path, user in {use.source.path: use.source for use in uses if use.source}.items():
                        consumer = unit_for(user)
                        actions = by_consumer[path]
                        consumer_uses = tuple(use for use in uses if use.source and use.source.path == path)
                        self.add_dataset(consumer, user, dsn, actions, entry.site, detail=dd,
                                         origin=(root_unit, root), allocation_known='create' in directions,
                                         evidence=proof, operations=consumer_uses)
        for unit in self.units:
            if unit.kind in ('job', 'proc') and unit.end is not None:
                run_job(unit.source, unit, unit.lines)
        for source in self.universe.sources:
            if source.side == 'OUTSIDE' and source.role in ('job', 'proc') and source.path in self.lines:
                run_job(source, None, self.lines[source.path])
            elif source.side == 'OUTSIDE' and source.path in self.lines and shell_source(source):
                # A deployment script names data files only through a folder, so each copy is one open reference.
                for line in self.lines[source.path]:
                    if copy := re.match(r'\s*cp\s+(?:-\S+\s+)*(\S+/data/\S+)\s+\S', line.text):
                        self.add_dataset(None, source, copy[1], {'write'}, line, detail='copy')
        self.reconcile_dataset_samples()

    def reconcile_dataset_samples(self):
        """Corroborate names from the EBCDIC inventory, without treating data as source definitions."""
        defined = {name for item in self.datasets['base'] if (name := dataset_name(item))}
        referenced = {name for unit in self.units for item, (_, binding) in unit.dsns.items()
                      if binding == 'literal' and (name := dataset_name(unquote(item)))}
        self.dataset_samples = {}
        for sample in self.universe.sources:
            if sample.side != 'INSIDE' or sample.role != 'data' or not sample.path.startswith('app/data/EBCDIC/'):
                continue
            name = dataset_name(PurePosixPath(sample.private_member).name)
            if not name:
                continue
            self.dataset_samples[sample.path] = name, name in defined, name in referenced
            if name not in defined and name not in referenced:
                self.dataset_gap('dataset-sample', None, sample, None,
                                 'EBCDIC inventory filename has no matching base catalogue, definition or dataset reference',
                                 name=name)

    def dataset_gap(self, kind, unit, source, site, reason, *, name='', origin=None):
        root_unit, root = origin or (unit, source)
        key = pregap(kind, source=root, name=name, caller=root_unit.id if root_unit else root.key, site=site)
        self.__dict__.setdefault('dataset_gaps', {}).setdefault(key, set()).add((site.site if site else source.path, reason))
        if unit:
            unit.gaps.add(key)
        return key

    def add_dataset(self, unit, source, name, directions, site, *, detail='', origin=None,
                    allocation_known=False, evidence=(), operations=()):
        normalized, binding = dataset_operand(name)
        if binding in ('dataset-placeholder', 'dataset-skipped'):
            self.dataset_gap(binding, unit, source, site, 'Not a countable persistent dataset',
                             name=normalized, origin=origin)
            return
        published_detail = source.publish_name(detail)
        reference_name = encode_identity(normalized) if normalized else (
            site.site + (f'#{published_detail}' if published_detail else ''))
        if not normalized:
            normalized = reference_name
        if binding == 'symbolic':
            state = 'unknown'
            self.dataset_gap('dataset-binding', unit, source, site,
                             f'Unproved dataset operand for {published_detail or "reference"}', origin=origin)
        elif allocation_known or 'create' in directions or any(normalized in names_ for names_ in self.datasets.values()):
            state = 'resolved'
        else:
            state = 'missing'
            self.dataset_gap('dataset', unit, source, site, 'No definition or catalogue entry', name=normalized,
                             origin=origin)
        if not directions:
            self.dataset_gap('dataset-direction', unit, source, site,
                             f'No proved record operation for {published_detail or "reference"}', origin=origin)
        if unit:
            old = unit.dsns.get(reference_name)
            if not old or old[0] != 'resolved':
                unit.dsns[reference_name] = state, binding
        elif source.side == 'OUTSIDE':
            reference = 'dataset', normalized
            present, known = self.peer_refs[source.path].get(reference, (False, False))
            self.peer_refs[source.path][reference] = present or state == 'resolved', known or binding == 'literal'
        owner = unit.id if unit else source.key
        for direction in directions or {'unknown'}:
            self.operations[source.scope, normalized].add((owner, direction, site.site))
            sites = self.__dict__.setdefault('dataset_evidence', defaultdict(set))
            associated = {direction} if direction != 'append' else {'write', 'open:EXTEND'}
            lines = (line for use in operations if use.action in associated for line in (*use.callers, use.site))
            sites[owner, normalized, direction].update(line.site for line in (site, *evidence, *lines))


@dataclass(frozen=True)
class Token:
    value: str
    line: Line
    boundary: str = ''


@dataclass
class Paragraph:
    name: str
    first: int
    last: int
    lines: list[Line]
    section: bool = False
    qualifier: str = ''
    decisions: int = 0
    nesting: int = 0


@dataclass
class Region:
    kind: str
    head: int
    end: int
    branches: list[int] = field(default_factory=list)
    depth: int = 0
    body: int = 0
    latch: int = -1


@dataclass(frozen=True)
class Loop:
    enter: bool
    bypass: bool
    repeat: bool
    finish: bool
    count: int | None = None


@dataclass(frozen=True)
class CountedLoop:
    head: int
    body: int
    latch: int
    join: int
    count: int
    end: int | None  # Inline scope; out-of-line calls suspend the counter until the range returns.


@dataclass(frozen=True)
class LoopProgress:
    remaining: tuple[tuple[int, int], ...]


CONTROL = frozenset(('ACCEPT', 'ADD', 'ALTER', 'CALL', 'CANCEL', 'CLOSE', 'COMPUTE',
                     'CONTINUE', 'DELETE', 'DISPLAY', 'DIVIDE', 'ELSE', 'EVALUATE', 'EXEC',
                     'EXIT', 'GO', 'GOBACK', 'IF', 'INITIALIZE', 'INSPECT', 'JSON', 'MERGE', 'MOVE',
                     'MULTIPLY', 'NEXT', 'OPEN', 'PERFORM', 'READ', 'RELEASE', 'RETURN',
                     'REWRITE', 'SEARCH', 'SET', 'SORT', 'START', 'STOP', 'STRING',
                     'SUBTRACT', 'UNSTRING', 'WHEN', 'WRITE', 'XML'))
SCOPE_END = frozenset('END-' + verb for verb in (
    'ACCEPT ADD CALL COMPUTE DELETE DISPLAY DIVIDE EVALUATE EXEC IF JSON MULTIPLY PERFORM '
    'READ RETURN REWRITE SEARCH START STRING SUBTRACT UNSTRING WRITE XML').split())
STATEMENT_BOUNDARY = CONTROL | SCOPE_END | {'.', ''}
CONDITION_BOUNDARY = STATEMENT_BOUNDARY | {'UNTIL', 'AFTER'}
IO_PHRASES = {('AT', 'END'): 'end', ('END',): 'end', ('INVALID', 'KEY'): 'key',
              ('ON', 'SIZE', 'ERROR'): 'size', ('SIZE', 'ERROR'): 'size',
              ('ON', 'OVERFLOW'): 'overflow', ('OVERFLOW',): 'overflow',
              ('ON', 'EXCEPTION'): 'exception', ('EXCEPTION',): 'exception'}
IO_VERBS = {
    'end': {'READ', 'RETURN', 'SEARCH'}, 'key': {'READ', 'WRITE', 'REWRITE', 'DELETE', 'START'},
    'size': {'ADD', 'COMPUTE', 'DIVIDE', 'MULTIPLY', 'SUBTRACT'},
    'overflow': {'STRING', 'UNSTRING', 'CALL'},
    'exception': {'ACCEPT', 'CALL', 'DISPLAY', 'JSON', 'XML'},
}
LITERAL_PREFIXES = frozenset(('B', 'BX', 'G', 'N', 'NX', 'U', 'UX', 'X', 'Z'))
CONDITION_WORDS = frozenset(('IS', 'NOT', 'NUMERIC', 'ALPHABETIC', 'POSITIVE', 'NEGATIVE', 'ZERO', 'ZEROS',
                            'ZEROES', 'EQUAL', 'GREATER', 'LESS', 'THAN', 'TO', 'OR', 'AND', 'TRUE', 'FALSE',
                            'SPACES', 'SPACE', 'ALL', 'HIGH-VALUES', 'LOW-VALUES', 'HIGH-VALUE', 'LOW-VALUE',
                            'OTHER', 'ALSO', 'THROUGH', 'THRU', 'QUOTES', 'QUOTE', 'NULL', 'NULLS'))
PARAGRAPH = re.compile(rf'^ {{0,3}}({NAME})(?:\s+(SECTION)(?:\s+\d+)?)?\s*\.(?:\s|$)')
PACKED = re.compile(r'(?<![\w-])(?:COMP(?:UTATIONAL)?(?:-[345])?|PACKED-DECIMAL|BINARY(?:-(?:CHAR|SHORT|LONG|DOUBLE))?)(?![\w-])')


class ReferenceModification:
    """Recognize colon selectors on data names and on balanced subscript suffixes."""

    @staticmethod
    def finditer(text):
        stack = []
        reference = False
        for token in TOKEN.finditer(text):
            word = token[0].upper()
            if word == '(':
                stack.append((reference, None))
                reference = False
            elif word == ':':
                if stack and stack[-1][0]:
                    stack[-1] = True, token
                reference = False
            elif word == ')':
                reference, colon = stack.pop() if stack else (False, None)
                if colon is not None:
                    yield colon
                    reference = False
            else:
                if word == '.':
                    stack.clear()
                reference = word not in STATEMENT_BOUNDARY and has_name(word) and not word.isdigit()

    def search(self, text):
        return next(self.finditer(text), None)


REFMOD = ReferenceModification()

CICS_FILE_OPS = dict.fromkeys(('READ', 'READNEXT', 'READPREV', 'STARTBR'), 'read') | {
    'WRITE': 'write', 'REWRITE': 'update', 'DELETE': 'delete',
}
CICS_FILE_SELECTORS = frozenset(('FILE', 'DATASET'))
CICS_FILE_INPUT = CICS_FILE_OPS.keys() | {'ENDBR', 'RESETBR', 'UNLOCK'}
CICS_OTHER_SELECTORS = {
    'DELETE': {'ACTIVITY', 'CHANNEL', 'CONTAINER', 'COUNTER', 'DCOUNTER', 'EVENT', 'TIMER'},
    'WRITE': {'JOURNALNAME', 'JOURNALNUM', 'OPERATOR'},
}
CICS_STATEMENT = STATEMENT_BOUNDARY | frozenset((
    'ALLOCATE AT COPY DISABLE ENABLE END-DISPLAY END-INVOKE END-PERFORM END-RECEIVE '
    'END-SEND ENTRY EXHIBIT FREE GENERATE GOTO IGNORE INVALID INVOKE JSON ON PURGE '
    'RAISE RECEIVE REPLACE RESUME SEND SERVICE SUPPRESS TERMINATE TRANSFORM VALIDATE XML'
).split())
CICS_DATA_ENTRY = re.compile(
    rf'(?m)(?:^|(?<=\.))[ \t]*(?:(WORKING-STORAGE|LOCAL-STORAGE|LINKAGE|FILE|REPORT|SCREEN)'
    rf'[ \t]+SECTION\s*\.|(0?[1-9]|[1-4][0-9]|66|77|78|88)[ \t]+({NAME})(?![\w-]))'
)
CICS_PIC = re.compile(rf'\s*PIC(?:TURE)?\s+(?:IS\s+)?(X+)(?:\s*\(\s*([0-9]{{1,9}})\s*\))?'
                      rf'(?:\s+VALUES?\s+(?:IS\s+)?({LITERAL}))?\s*\.?\s*')


def cics_options(words):
    """Read whole top-level options, including nested or invalid selector arguments."""
    options = defaultdict(list)
    i = 0
    while i < len(words):
        key = words[i]
        if not has_name(key) or key.isdecimal():
            return None
        i += 1
        start = i
        if words[i:i+1] != ['(']:
            options[key].append(())
            continue
        depth = 1
        i += 1
        while i < len(words) and depth:
            depth += (words[i] == '(') - (words[i] == ')')
            i += 1
        if depth:
            return None
        options[key].append(tuple(words[start+1:i-1]))
    return options


def single_cics_option(options, *keys):
    args = [arg for key in keys for arg in options.get(key, ())]
    return args[0][0] if len(args) == 1 and len(args[0]) == 1 else ''


def cics_storage(data, *, include_file=False):
    """Return simple unaliased display fields, literal defaults and write footprints."""
    entries = list(CICS_DATA_ENTRY.finditer(strip_quoted(data)))
    locations = {'WORKING-STORAGE', 'LOCAL-STORAGE'}
    if include_file:
        locations.add('FILE')
    location = ''
    subject = ''
    stack = []
    declared = Counter()
    affected = defaultdict(set)
    conditions = defaultdict(set)
    sizes, initial = {}, {}
    blocked = set()
    overlays = set()
    for i, entry in enumerate(entries):
        section, level, name = entry.groups()
        if section:
            location = section
            subject = ''
            stack.clear()
            continue
        level = int(level)
        declared[name] += 1
        body = data[entry.end():entries[i+1].start() if i+1 < len(entries) else len(data)]
        clauses = strip_quoted(body)
        if level == 88:
            if subject:
                conditions[name].add(subject)
            continue
        subject = name
        if level == 66:  # RENAMES can span any part of the enclosing record.
            if stack:
                overlays.add(stack[0][1])
        if level in (66, 78):
            subject = ''
            continue
        if level == 77:
            stack.clear()
        while stack and stack[-1][0] >= level:
            stack.pop()
        if overlay := re.search(rf'\bREDEFINES\s+({NAME})(?![\w-])', clauses):
            overlays.add(overlay[1])
        unsafe = (location not in locations or bool(
            re.search(r'\b(?:REDEFINES|OCCURS|EXTERNAL|GLOBAL|BASED)\b', clauses)) or
            bool(stack and stack[-1][2]))
        if unsafe:
            blocked.add(name)
        for _, group, _ in stack:
            affected[group].add(name)
        affected[name].add(name)
        if level != 77:
            stack.append((level, name, unsafe))
        file_end = clauses.find('.') if include_file and location == 'FILE' else -1
        if match := CICS_PIC.fullmatch(body[:file_end + 1] if file_end >= 0 else body):
            picture, count, token = match.groups()
            width = int(count) if count else len(picture)
            if width and (not count or picture == 'X'):
                sizes[name] = width
                if token:
                    initial[name] = token[1:-1][:width]
    blocked.update(name for name, count in declared.items() if count != 1)
    blocked.update(name for overlay in overlays for name in affected[overlay])
    # SET of a condition name writes its subject, including the group's descendants.
    for condition, subjects in conditions.items():
        affected[condition].update({name for subject in subjects for name in affected[subject]})
    return {name: width for name, width in sizes.items() if name not in blocked}, initial, affected


def cics_statements(tokens):
    """Split at procedure verbs and scope boundaries; keep EXEC bodies opaque."""
    i = 0
    while i < len(tokens):
        start = i
        i += 1
        if tokens[start].value == 'EXEC':
            while i < len(tokens) and tokens[i].value not in ('END-EXEC', 'EXEC', '.'):
                i += 1
            if i < len(tokens) and tokens[i].value == 'END-EXEC':
                i += 1
        else:
            while i < len(tokens):
                if tokens[i].value in CICS_STATEMENT:
                    break
                i += 1
        statement = tokens[start:i]
        yield [token.value for token in statement], statement[0].line, any(token.line.debug for token in statement)


def cics_data_operands(lines, *, complete):
    """Prove immutable VALUEs or simple MOVEs in an uninterrupted statement sequence.

    No reaching value is carried through a control boundary or inferred from a
    name, external input, uncertain layout, or incomplete source.
    """
    text = logical(lines)
    masked = strip_quoted(text)
    if not re.search(r'\bEXEC\s+CICS\b', masked):
        return
    headers = list(PROCEDURE.finditer(masked))
    header = headers[0] if headers else None
    first = masked.count('\n', 0, header.end()) if header else 0
    offset = header.end() - masked.rfind('\n', 0, header.end()) - 1 if header else 0
    tokens = [Token(word, line) for i, line in enumerate(lines[first:])
              for word in TOKEN.findall(line.text.upper()[offset if i == 0 else 0:])]
    if (complete and len(headers) == 1 and not any(line.debug for line in lines[:first+1])
            and not re.search(r'(?m)^\s*(?:>>|REPLACE\s|COPY\s)', masked)):
        sizes, initial, affected = cics_storage(text[:header.start()])
    else:
        sizes, initial, affected = {}, {}, {}

    def touched(words):
        return {name for word in words for name in affected.get(word, ())}

    events = []
    writes = set()
    escaped = set()
    for words, site, optional in cics_statements(tokens):
        verb = words[0]
        command = words[2] if words[:2] == ['EXEC', 'CICS'] and len(words) > 2 else ''
        args = cics_options(words[3:-1]) if command and words[-1] == 'END-EXEC' else None
        if args is not None:
            inputs = (CICS_FILE_SELECTORS if command in CICS_FILE_INPUT else
                      {'MAP', 'MAPSET'} if command in ('SEND', 'RECEIVE') else set())
            mutations = touched(word for key, values in args.items() for arg in values
                                if key not in inputs or len(arg) != 1 for word in arg)
        elif verb == 'MOVE' and words[2:3] == ['TO']:
            mutations = touched(words[3:])
        else:
            mutations = touched(words[1:])
        writes.update(mutations)
        for i in range(len(words) - 2):
            if words[i:i+2] == ['ADDRESS', 'OF']:
                escaped.update(touched(words[i+2:i+3]))
        if verb in ('CALL', 'INVOKE', 'ENTRY') or command in ('LINK', 'XCTL', 'START'):
            escaped.update(mutations)
        events.append((words, site, command, args, mutations, optional))

    stable = {name: value for name, value in initial.items() if name in sizes and name not in writes | escaped}
    local = {}

    def value_of(token):
        return token[1:-1] if re.fullmatch(LITERAL, token) else local.get(token, stable.get(token, ''))

    def resource_name(token):
        name = value_of(token).rstrip(' ')
        return name if has_name(name) and not name.isdecimal() else ''

    for words, site, command, args, mutations, optional in events:
        if command in CICS_FILE_OPS:
            options = args or {}
            alternative = options.keys() & CICS_OTHER_SELECTORS.get(command, ())
            if not alternative or options.keys() & CICS_FILE_SELECTORS:
                # Conflicting top-level selectors are not proof of a file operation.
                token = '' if alternative else single_cics_option(options, *CICS_FILE_SELECTORS)
                yield command, (resource_name(token),), site
        elif command in ('SEND', 'RECEIVE'):
            if args is None:
                # A malformed command still owes a gap for a mentioned map.
                if {'MAP', 'MAPSET'}.intersection(words[3:]):
                    yield command, ('', ''), site
            elif 'MAP' in args or 'MAPSET' in args:
                mapname = resource_name(single_cics_option(args, 'MAP'))
                mapset = resource_name(single_cics_option(args, 'MAPSET')) if 'MAPSET' in args else mapname
                yield command, (mapset, mapname), site
        verb = words[0]
        if verb == 'MOVE' and words[2:3] == ['TO']:
            value = value_of(words[1])
            for name in mutations:
                local.pop(name, None)
            receivers = words[3:]
            # A debug MOVE may clobber a prior value, but cannot establish a reaching value.
            if not optional and value and all(name in sizes and name not in escaped for name in receivers):
                for name in receivers:
                    local[name] = value[:sizes[name]]
        elif (verb == 'SET' and words[-2:] in (['TO', 'TRUE'], ['TO', 'FALSE']) or
              args is not None and command in CICS_FILE_OPS):
            for name in mutations:
                local.pop(name, None)
        else:
            local.clear()


def yes(condition):
    return 'yes' if condition else 'no'


def band(value, stops):
    return next((i for i, ceiling in enumerate(stops) if value <= ceiling), len(stops))


def tier(vg):
    return ('Low', 'Medium', 'High', 'Very high')[band(vg, (10, 20, 50))]


def pct(numerator, denominator):
    return 100 * numerator / denominator if denominator else None


def display_pct(value):
    return f'{value:.1f}' if value is not None else 'N/A'


def variable(tokens):
    """Test data operands, not function names, literal syntax or figurative constants."""
    non_operands = CONDITION_WORDS | {'ARE', 'OF', 'IN', 'THEN', 'ANY', 'LENGTH', 'ADDRESS',
                                     'FUNCTION', 'INFINITY', 'NAN', 'EXCEPTION', 'EXIT'}
    i = 0
    while i < len(tokens):
        word = tokens[i]
        if word == 'FUNCTION':
            i += 2  # Arguments, if any, are checked on their own.
            continue
        if tokens[i:i+2] in (['LENGTH', 'OF'], ['ADDRESS', 'OF']):
            i += 3
            while tokens[i:i+1] in (['OF'], ['IN']):
                i += 2
            continue
        if word in LITERAL_PREFIXES and i + 1 < len(tokens) and re.fullmatch(LITERAL, tokens[i + 1]):
            i += 2
            continue
        if (word not in non_operands and re.search('[A-Z]', word) and has_name(word)
                and not re.fullmatch(r'\d+E[+-]?\d+', word)):
            return True
        i += 1
    return False


def constant_condition(tokens):
    """Prove only simple literal truth values; leave collating and numeric options open."""
    if tokens in (['TRUE'], ['FALSE']):
        return tokens == ['TRUE']
    if tokens in (['NOT', 'TRUE'], ['NOT', 'FALSE']):
        return tokens[-1] == 'FALSE'
    if len(tokens) < 3:
        return None
    left, right = tokens[0], tokens[-1]
    if not all(re.fullmatch(r'[+-]?\d{1,38}', item) for item in (left, right)):
        return None
    op = [part for part in tokens[1:-1] if part not in ('IS', 'TO', 'THAN')]
    negate = op[:1] == ['NOT']
    if negate:
        op.pop(0)
    lhs, rhs = int(left), int(right)
    if op in (['='], ['EQUAL']):
        truth = lhs == rhs
    elif op in (['<'], ['LESS']):
        truth = lhs < rhs
    elif op in (['>'], ['GREATER']):
        truth = lhs > rhs
    elif op == ['<', '=']:
        truth = lhs <= rhs
    elif op == ['>', '=']:
        truth = lhs >= rhs
    elif op == ['<', '>']:
        truth = lhs != rhs
    else:
        return None
    return truth != negate


class CobolFlow:
    """Token-index graph with contextual PERFORM continuation frames."""

    EXACT_TIMES_LIMIT = 16

    def __init__(self, lines):
        self.tokens = []
        self.paragraphs = []
        self.paragraph_at = []
        self.labels = defaultdict(list)
        self.ranges = {}
        self.unresolved = set()
        self.regions = []
        self.anchors = {}
        self._reach = None
        self._exception_edges = defaultdict(set)
        self.decisions = Counter()
        self.floor_sites = set()
        self.floor_branches = set()
        self.jumps = {}
        self.handlers = {}
        self.handler_updates = {}
        self.handler_dispatch = {}
        self.performs = {}
        self.perform_sites = {}
        self.calls = {}
        self.counted_loops = {}
        self.counted_latches = {}
        self.widened_loops = set()
        self.exits = set()
        self.skip = {}
        self.resume = defaultdict(set)
        self.cognitive = 0
        self.nestings = []
        self.friction = dict.fromkeys(FRICTION, 0)
        text = logical(lines)
        procedure = re.search(r'(?m)^[ \t]*PROCEDURE\s+DIVISION(?:\s+(?:USING|CHAINING|RETURNING|RAISING)\b[^.]*)?\s*\.',
                              strip_quoted(text))
        if procedure and STATEMENT_BOUNDARY.intersection(TOKEN.findall(procedure[0][:-1])):
            procedure = None  # A missing header period cannot borrow a statement's period.
        self.has_procedure = procedure is not None
        data_end = procedure.start() if procedure else len(text)
        data = strip_quoted(text[:data_end])
        self.friction['redefines'] = len(re.findall(r'\bREDEFINES\b', data))
        self.friction['packed_binary'] = len(PACKED.findall(data))
        self.friction['odo'] = len(re.findall(r'\bOCCURS\b[^.]*?\bDEPENDING\s+ON\b', data))
        if procedure:
            first = text.count('\n', 0, procedure.end())
            offset = procedure.end() - (text.rfind('\n', 0, procedure.end()) + 1)
            rest = lines[first:]
            if offset and rest:
                line = rest[0]
                rest = [replace(line, text=line.text[offset:]), *rest[1:]]
                if not rest[0].text.strip() and line.end_number:
                    first_body = 1
                    while (first_body < len(rest) and rest[first_body].continuation
                           and rest[first_body].path == line.path and rest[first_body].number <= line.end_number):
                        first_body += 1
                    rest = rest[first_body:]
            self.blocks(rest)
        self.words = [token.value for token in self.tokens]
        self.stop = len(self.words)
        if self.tokens:
            self.exits.add(self.action(self.stop - 1, 'stop'))
            self.parse()

    def blocks(self, lines):
        current = Paragraph('(entry)', 0, 0, [])
        self.paragraphs.append(current)
        section = ''

        def token(value, line, boundary=''):
            if len(self.tokens) >= MAX_COBOL_TOKENS:
                raise AnalysisLimit('cobol-flow', 'COBOL flow token limit', line)
            self.tokens.append(Token(value, line, boundary))
            self.paragraph_at.append(current)

        def finish(line):
            token('', line, 'end')
            current.last = len(self.tokens)

        if lines:
            token('', lines[0], 'entry')
        for line in lines:
            text = line.text.upper()
            match = PARAGRAPH.match(text)
            if match and match[1] not in STATEMENT_BOUNDARY:
                finish(current.lines[-1] if current.lines else line)
                if match[2]:
                    section = match[1]
                current = Paragraph(match[1], len(self.tokens), 0, [], bool(match[2]),
                                    '' if match[2] else section)
                self.labels[current.name].append(current)
                self.paragraphs.append(current)
                token('', line, 'entry')
                text = text[match.end():]
            if text.strip() or match or line.continuation:
                current.lines.append(line)
            for value in TOKEN.findall(text):
                token(value, line)
        if lines:
            finish(current.lines[-1] if current.lines else lines[-1])
        section_end = len(self.tokens) - 1
        for paragraph in reversed(self.paragraphs):
            self.ranges[paragraph.first] = section_end if paragraph.section else paragraph.last - 1
            if paragraph.section:
                section_end = paragraph.first - 1

    def procedure_operand(self, start):
        """Read a procedure-name and any explicit section qualifier, without binding it."""
        words = self.words
        if start >= len(words) or not has_name(words[start]) or words[start] in STATEMENT_BOUNDARY:
            return (), start
        if words[start + 1:start + 2] in (['OF'], ['IN']):
            if start + 2 < len(words) and has_name(words[start + 2]) and words[start + 2] not in STATEMENT_BOUNDARY:
                return (words[start], words[start + 2]), start + 3
            return (words[start], '?'), start + 2
        return (words[start],), start + 1

    def procedure_target(self, reference, site):
        if reference:
            choices = self.labels[reference[0]]
            if len(reference) == 2:
                choices = [p for p in choices if p.qualifier == reference[1]]
            elif len(choices) > 1:
                current = self.paragraph_at[site]
                section = current.name if current.section else current.qualifier
                local = [p for p in choices if section and p.qualifier == section]
                choices = local or choices
            if len(choices) == 1:
                return choices[0].first
        self.unresolved.add((site, ' OF '.join(reference), 'ambiguous' if reference and choices else 'missing'))
        return None

    def action(self, site, kind):
        """Add a synthetic graph node with the statement's original source location."""
        pc = len(self.tokens)
        if pc >= MAX_COBOL_TOKENS:
            raise AnalysisLimit('cobol-flow', 'COBOL flow token limit', self.tokens[site].line)
        if kind != 'stop':
            self.anchors[pc] = site
        self.tokens.append(Token('', self.tokens[site].line, kind))
        self.words.append('')
        self.paragraph_at.append(self.paragraph_at[site])
        return pc

    def phrase(self, start):
        negative = self.words[start:start+1] == ['NOT']
        begin = start + negative
        for length in (3, 2, 1):
            kind = IO_PHRASES.get(tuple(self.words[begin:begin + length]))
            if kind:
                return kind, negative, begin + length
        return '', False, start

    def condition(self, start):
        end = start
        while end < self.stop and self.words[end] not in CONDITION_BOUNDARY and not self.phrase(end)[0]:
            end += 1
        return self.words[start:end], end

    def loop_header(self, start):
        end = start
        while end < self.stop and self.words[end] not in STATEMENT_BOUNDARY and not self.phrase(end)[0]:
            end += 1
            if self.words[end-1:end+1] == ['UNTIL', 'EXIT']:
                end += 1
        return self.words[start:end], end

    @staticmethod
    def test_after(header):
        return any(header[i:i+2] == ['TEST', 'AFTER'] for i in range(len(header)))

    @classmethod
    def loop_options(cls, header, conditions):
        truth = constant_condition(conditions[0]) if len(conditions) == 1 else None
        if 'FOREVER' in header or conditions == [['EXIT']] or truth is False:
            return Loop(True, False, True, False)
        if 'TIMES' in header:
            operand = ' '.join(header[:header.index('TIMES')])
            if match := re.fullmatch(r'([+-]?) ?([0-9]+)', operand):
                digits = match[2].lstrip('0')
                if match[1] == '-' or not digits:
                    return Loop(False, True, False, True)
                limit = str(cls.EXACT_TIMES_LIMIT)
                count = (cls.EXACT_TIMES_LIMIT + 1 if (len(digits), digits) > (len(limit), limit)
                         else int(digits))
                return Loop(True, False, count > 1, True, count)
            return Loop(True, True, True, True)
        after = cls.test_after(header)
        if truth is True:
            return Loop(after, not after, False, True)
        return Loop(True, not after, True, True)

    def connect_loop(self, head, latch, body, join, loop, end=None):
        self.branch_to(head, ([body] if loop.enter else []) + ([join] if loop.bypass else []))
        self.branch_to(latch, ([body] if loop.repeat else []) + ([join] if loop.finish else []))
        if loop.count is not None and loop.count > 1:
            counted = CountedLoop(head, body, latch, join, loop.count, end)
            self.counted_loops[head] = self.counted_latches[latch] = counted

    def branch_to(self, pc, targets):
        self.skip[pc] = -1
        self.resume[pc].update(targets)

    def add(self, site, count=1):
        self.decisions[site] += count
        self.paragraph_at[site].decisions += count

    def logical_decisions(self, i, condition):
        operators = [word for word in condition if word in ('AND', 'OR')]
        if operators:
            self.add(i, len(operators))
            self.cognitive += 1 + sum(a != b for a, b in zip(operators, operators[1:]))

    def cics_flow(self, site, command):
        verb = command[0]
        if verb in ('RETURN', 'XCTL', 'ABEND'):
            self.exits.add(site)
        if verb == 'HANDLE' and command[1:2] in (['ABEND'], ['CONDITION']):
            options = cics_options(command[2:]) or {}
            updates = {}

            def label(key, operand):
                reference = (operand[0],) if len(operand) == 1 else (
                    (operand[0], operand[2]) if len(operand) == 3 and operand[1] in ('IN', 'OF') else ())
                updates[key] = self.procedure_target(reference, site)
                self.add(site)
                self.friction['handler'] += 1

            if command[1] == 'ABEND':
                if options.keys() & {'CANCEL', 'RESET'}:
                    updates['ABEND'] = None
                elif options.get('LABEL'):
                    label('ABEND', options['LABEL'][0])
                elif any(options.get('PROGRAM', ())):
                    self.friction['handler'] += 1
                    updates['ABEND'] = None  # The handler is external to the procedure graph.
            else:
                for kind, args in options.items():
                    if kind in ('NOHANDLE', 'RESP', 'RESP2'):
                        continue
                    if args[0]:
                        label(kind, args[0])
                    else:
                        updates[kind] = None
            self.handler_updates[site] = updates
            self.handlers[site] = tuple(target for target in updates.values() if target is not None)
        elif verb == 'ABEND':
            if 'CANCEL' not in (cics_options(command[1:]) or {}):
                self.handler_dispatch[site] = 'abend'
        elif verb not in ('RETURN', 'XCTL'):
            options = cics_options(command[1:])
            if options is not None and not options.keys() & {'NOHANDLE', 'RESP', 'RESP2'}:
                self.handler_dispatch[site] = 'condition'

    def parse(self):
        words = self.words
        scope = []
        altered = defaultdict(set)
        unbound_jumps = defaultdict(set)
        structured = {'IF', 'EVALUATE', 'PERFORM'}
        regions_at = {}
        loops = {}
        exits_from = defaultdict(list)
        i = 0

        def open_region(kind):
            if len(scope) >= MAX_COBOL_NESTING:
                raise AnalysisLimit('cobol-nesting', 'COBOL statement nesting limit', self.tokens[i].line)
            region = Region(kind, i, self.stop, depth=depth)
            self.regions.append(region)
            regions_at[i] = region
            scope.append(region)
            if kind in structured:
                self.nestings.append(depth + 1)
                paragraph = self.paragraph_at[i]
                paragraph.nesting = max(paragraph.nesting, depth + 1)
            return region

        def close(region, at):
            region.end = at
            head = region.head
            explicit = words[at] == 'END-' + region.kind
            join = at + explicit
            if region.kind == 'IF':
                alternate = region.branches[0] if region.branches else at
                truth = constant_condition(self.condition(head + 1)[0])
                self.branch_to(head, ([region.body] if truth is not False else [])
                               + ([alternate + bool(region.branches)] if truth is not True else []))
                if region.branches:
                    self.skip[alternate] = at
                    inner = regions_at.get(alternate + 1)
                    if inner and inner.kind == 'IF' and (inner.end == at or
                            inner.end + 1 == at and words[inner.end] == 'END-IF'):
                        self.cognitive -= 1 + inner.depth  # ELSE and nested IF penalty
            elif region.kind in ('EVALUATE', 'SEARCH'):
                matches = [b for b in region.branches if words[b] == 'WHEN']
                # An arm reaching the next marker joins instead of falling into that arm.
                for branch in region.branches:
                    self.skip[branch] = at
                exhausted = next((self.phrase(b)[2] for b in region.branches if words[b] != 'WHEN'), at)
                cases = []
                shared_body = at
                for branch in reversed(matches):
                    cond, body = self.condition(branch + 1)
                    if body not in region.branches:
                        shared_body = body
                    cases.append((branch, cond, shared_body))
                if region.kind == 'SEARCH':
                    cases.reverse()
                    tests = [self.action(branch, 'when') for branch, _, _ in cases]
                    self.branch_to(head, [*tests[:1], exhausted])
                    serial = words[head+1:head+2] != ['ALL']
                    for idx, (_, _, target) in enumerate(cases):
                        alternate = tests[idx + 1] if idx + 1 < len(tests) else head if serial else exhausted
                        self.branch_to(tests[idx], (target, alternate))
                else:
                    subject = self.condition(head + 1)[0]
                    selector = variable(subject)
                    targets = []
                    for _, cond, target in reversed(cases):
                        if cond == ['OTHER'] or cond == ['ANY'] and 'ALSO' not in subject:
                            truth = True
                        elif subject in (['TRUE'], ['FALSE']):
                            test = constant_condition(cond)
                            truth = None if test is None else test == (subject == ['TRUE'])
                        else:
                            truth = constant_condition([*subject, '=', *cond]) if len(subject) == len(cond) == 1 else None
                        if truth is not False:
                            targets.append(target)
                        if truth is True:
                            break
                        if truth is None and target < at and (selector or variable(cond)):
                            self.floor_branches.add((head, target))
                    else:
                        targets.append(at)
                    self.branch_to(head, targets)
            elif region.kind == 'PERFORM':
                loop = loops.get(head)
                if loop:
                    self.connect_loop(head, region.latch, region.body, join, loop, end=at)
                    if explicit:
                        self.branch_to(at, (region.latch,))
                else:
                    self.branch_to(head, (region.body,))
                for site, cycle in exits_from[head]:
                    self.branch_to(site, (region.latch if cycle and loop else join,))
            else:
                clauses = [self.phrase(branch) for branch in region.branches]
                self.branch_to(head, (body for _, _, body in clauses))
                if {kind for kind, negative, _ in clauses if negative} != {kind for kind, negative, _ in clauses if not negative}:
                    self.resume[head].add(at)
                for branch in region.branches:
                    self.skip[branch] = at

        def select(kinds):
            for index in reversed(range(len(scope))):
                if scope[index].kind in kinds:
                    while len(scope) > index + 1:
                        close(scope.pop(), i)
                    return scope[-1]
            return None

        while i < self.stop:
            word = words[i]
            nxt = words[i+1:i+4]
            depth = sum(region.kind in structured for region in scope)
            phrase, negative, body = self.phrase(i)
            if word != 'SEARCH' and any(word in verbs for verbs in IO_VERBS.values()):
                operand_end = i + 1
                while (words[operand_end] not in STATEMENT_BOUNDARY
                       and not self.phrase(operand_end)[0]):
                    operand_end += 1
                if word in IO_VERBS.get(self.phrase(operand_end)[0], ()):
                    open_region(word)
            if word in ('.', ''):
                while scope:
                    close(scope.pop(), i)
            elif word in ('IF', 'EVALUATE'):
                region = open_region(word)
                self.cognitive += 1 + depth
                condition, region.body = self.condition(i + 1)
                self.logical_decisions(i, condition)
                if word == 'IF':
                    self.add(i)
                    if variable(condition):
                        self.floor_sites.add(i)
                i = region.body - 1
            elif word in SCOPE_END:
                if select({word[4:]}):
                    close(scope.pop(), i)
            elif word == 'ELSE':
                region = select({'IF'})
                if region:
                    region.branches.append(i)
                    self.cognitive += 1
            elif word == 'WHEN':
                region = select({'SEARCH', 'EVALUATE'})
                if region:
                    region.branches.append(i)
                    if region.kind == 'SEARCH':
                        self.add(i)
                        self.cognitive += 1 + region.depth
                    elif nxt[:1] != ['OTHER']:
                        self.add(i)
                condition, end = self.condition(i + 1)
                self.logical_decisions(i, condition)
                i = end - 1
            elif phrase:
                region = select(IO_VERBS[phrase])
                if region:
                    region.branches.append(i)
                    if not negative:
                        self.add(i)
                        self.cognitive += 1 + region.depth
                i = body - 1
            elif word == 'SEARCH':
                open_region(word)
            elif word == 'PERFORM':
                name = words[i + 1]
                reference, j = self.procedure_operand(i + 1)
                if name in ('WITH', 'TEST', 'UNTIL', 'VARYING', 'FOREVER') or words[j:j+1] in (['TIMES'], ['(']):
                    reference, j = (), i + 1
                entry = end = None
                if reference:
                    entry = self.procedure_target(reference, i)
                    end = self.ranges.get(entry)
                    if words[j:j+1] in (['THRU'], ['THROUGH']):
                        self.friction['perform_thru'] += 1
                        last, j = self.procedure_operand(j + 1)
                        destination = self.procedure_target(last, i)
                        end = self.ranges.get(destination)
                        if entry is not None and end is not None and end < entry:
                            self.unresolved.add((i, ' OF '.join(last), 'reversed THRU range'))
                            end = None
                header, k = self.loop_header(j)
                looping = any(w in ('UNTIL', 'TIMES', 'VARYING', 'FOREVER') for w in header)
                conditions = []
                for pos, marker in enumerate(header):
                    if marker in ('UNTIL', 'TIMES'):
                        self.add(i)
                    if marker == 'UNTIL':
                        until = header[pos + 1:]
                        condition = until[:until.index('AFTER')] if 'AFTER' in until else until
                        conditions.append(condition)
                        self.logical_decisions(i, condition)
                latch = i
                if looping:
                    self.cognitive += 1 + depth
                    loops[i] = self.loop_options(header, conditions)
                    latch = self.action(i, 'loop-test')
                    times = header[:header.index('TIMES')] if 'TIMES' in header else []
                    if variable(times) or any(map(variable, conditions)):
                        self.floor_sites.add(latch if self.test_after(header) and not times else i)
                if reference:
                    self.perform_sites[i] = entry, end
                    invoke = self.action(i, 'perform-call') if looping else i
                    if looping:
                        self.connect_loop(i, latch, invoke, k, loops[i])
                    self.skip[invoke] = -1
                    if entry is not None and end is not None and (not looping or loops[i].enter):
                        call = entry, end, latch if looping else k
                        self.calls[invoke] = call
                        self.performs[invoke] = (*call, False)  # bypasses are already explicit graph arcs
                else:
                    region = open_region(word)
                    region.body = k
                    region.latch = latch
                i = k - 1
            elif word == 'GO':
                targets = []
                written = 0
                j = i + 1 + (nxt[:1] == ['TO'])
                while j < len(words) and words[j] != 'DEPENDING':
                    reference, j = self.procedure_operand(j)
                    if not reference:
                        break
                    written += 1
                    target = self.procedure_target(reference, i)
                    if target is None:
                        unbound_jumps[i].add(reference)
                    else:
                        targets.append(target)
                if words[j:j+2] == ['DEPENDING', 'ON']:
                    self.add(i, written)
                    self.resume[i].add(self.condition(j + 2)[1])
                self.jumps[i] = targets
                self.cognitive += 1
                self.friction['goto'] += 1
            elif word == 'ALTER':
                j = i + 1
                while True:
                    reference, j = self.procedure_operand(j)
                    if not reference or words[j:j+3] != ['TO', 'PROCEED', 'TO']:
                        break
                    destination, j = self.procedure_operand(j + 3)
                    origin = self.procedure_target(reference, i)
                    target = self.procedure_target(destination, i)
                    if origin is not None:
                        altered[origin].add((destination, target))
                self.cognitive += 1
                self.friction['alter'] += 1
            elif word == 'NEXT' and nxt[:1] == ['SENTENCE']:
                self.jumps[i] = [next((j + 1 for j in range(i + 2, self.stop) if words[j] == '.'), self.stop)]
            elif (word == 'GOBACK' or (word, *nxt[:1]) in (('STOP', 'RUN'), ('EXIT', 'PROGRAM'))):
                self.exits.add(i)
            elif word == 'EXIT' and nxt[:1] in (['PERFORM'], ['PARAGRAPH'], ['SECTION']):
                if nxt[0] == 'PERFORM':
                    region = next((r for r in reversed(scope) if r.kind == 'PERFORM'), None)
                    if region:
                        exits_from[region.head].append((i, nxt[1:2] == ['CYCLE']))
                else:
                    paragraph = self.paragraph_at[i]
                    if nxt[0] == 'SECTION' and paragraph.qualifier:
                        paragraph = next(p for p in reversed(self.labels[paragraph.qualifier])
                                         if p.section and p.first <= paragraph.first)
                    end = self.ranges[paragraph.first] if nxt[0] == 'SECTION' else paragraph.last - 1
                    self.branch_to(i, (end,))
                i += 1 + (nxt[:2] == ['PERFORM', 'CYCLE'])
            elif word == 'EXEC':
                end = next((j for j in range(i + 1, self.stop) if words[j] == 'END-EXEC'), self.stop - 1)
                if nxt[:1] == ['CICS'] and i + 2 < end:
                    self.cics_flow(i, words[i+2:end])
                self.skip[i] = end + 1
                i = end
            elif word in ('INSPECT', 'STRING', 'UNSTRING'):
                self.friction[word.lower()] += 1
            elif word == 'CALL' and nxt:
                operand = nxt[0]
                prefixed_literal = operand in LITERAL_PREFIXES and len(nxt) > 1 and re.fullmatch(LITERAL, nxt[1])
                if has_name(operand) and not operand.isdecimal() and operand not in STATEMENT_BOUNDARY and not prefixed_literal:
                    self.friction['dynamic_call'] += 1
            i += 1
        while scope:
            close(scope.pop(), self.stop)
        for site, targets in self.jumps.items():
            start = self.paragraph_at[site].first
            if start in altered and words[site] == 'GO':
                options = set(targets)
                options.update(target for _, target in altered[start] if target is not None)
                names = unbound_jumps[site] | {name for name, target in altered[start] if target is None and name}
                self.add(site, max(0, len(options) + len(names) - 1))
                targets[:] = sorted(options)
            if words[site] == 'GO' and not targets and not unbound_jumps[site] and start not in altered:
                self.unresolved.add((site, '', 'missing ALTER destination'))
        procedure = logical([line for paragraph in self.paragraphs for line in paragraph.lines])
        self.friction['refmod'] = sum(1 for _ in REFMOD.finditer(procedure))

    def local_successors(self, pc):
        """Return ordinary, structured-branch and jump successors, without PERFORM or handler transfers."""
        if pc in self.exits:
            return set()
        targets = set(self.resume.get(pc, ()))
        if pc in self.jumps:
            targets.update(self.jumps[pc])
        else:
            proceed = self.skip.get(pc, pc + 1)
            if 0 <= proceed < len(self.tokens):
                targets.add(proceed)
        return targets

    def handler_successors(self, pc, enabled):
        active = dict(enabled)
        updates = self.handler_updates.get(pc, {})
        active.update(updates)
        enabled = tuple(sorted((key, target) for key, target in active.items() if target is not None))
        yield from ((target, enabled) for target in self.local_successors(pc))
        for key, target in enabled:
            registered = key in updates
            dispatch = self.handler_dispatch.get(pc)
            if registered or dispatch == ('abend' if key == 'ABEND' else 'condition'):
                # An abend exit cannot handle its own abend unless registered again.
                state = tuple(pair for pair in enabled if pair[0] != 'ABEND') if key == 'ABEND' else enabled
                yield target, state

    def loop_successors(self, pc, enabled, progress, *, widen=True):
        """Apply TIMES guards to the same local arcs used by the structural graph."""
        counted = self.counted_loops.get(pc)
        latch = self.counted_latches.get(pc)
        if not (progress or counted or latch):
            yield from ((target, state, progress) for target, state in self.handler_successors(pc, enabled))
            return
        remaining = dict(progress)
        allowed = None
        if counted:
            remaining[pc] = counted.count
        if latch:
            left = remaining.get(latch.head)
            if left is None:
                return
            if left > 1:
                remaining[latch.head] = left - 1
                allowed = (latch.body,)
            elif latch.count <= self.EXACT_TIMES_LIMIT:
                del remaining[latch.head]
                allowed = (latch.join,)
            elif widen:
                # The proven prefix is complete. Zero marks the widened tail, not an
                # exact zero count: either arc is possible, but neither proves reachability.
                self.widened_loops.add(latch.head)
                remaining[latch.head] = 0
                allowed = (latch.body, latch.join)
            else:
                return
        for target, state in self.handler_successors(pc, enabled):
            if allowed is not None and target not in allowed:
                continue
            anchor = self.anchors.get(target, target)
            next_progress = []
            for head, left in remaining.items():
                loop = self.counted_loops[head]
                if (target in (loop.body, loop.latch)
                        or loop.end is not None and head <= anchor <= loop.end):
                    next_progress.append((head, left))
            yield target, state, tuple(next_progress)

    def successor_steps(self, pc, frames=(), enabled=()):
        """Yield (token_index, PERFORM frames, enabled CICS handlers) for each modeled successor.

        Start at (0, (), ()). Frames carry local loop counters as well as range returns.
        Consumers interpreting values across recursion must summarize recursive calls
        themselves; a repeated range frame does not imply a successful return.
        """
        if not 0 <= pc < len(self.tokens):
            return
        if len(frames) > MAX_COBOL_NESTING:
            raise AnalysisLimit('cobol-flow', 'COBOL contextual frame depth limit', self.tokens[pc].line)
        loop_frame = bool(frames and isinstance(frames[-1], LoopProgress))
        parent = frames[:-1] if loop_frame else frames
        progress = frames[-1].remaining if loop_frame else ()
        if parent and pc == parent[-1][0]:
            yield parent[-1][1], parent[:-1], enabled
        elif pc in self.calls:
            start, end, resume = self.calls[pc]
            frame = end, resume
            if frame not in frames:
                yield start, (*frames, frame), enabled
        else:
            for target, state, counters in self.loop_successors(pc, enabled, progress):
                yield target, (*parent, LoopProgress(counters)) if counters else parent, state

    def reachable(self):
        """Return every possibly reachable token index, including structural nodes."""
        if self._reach is None:
            self._reach = frozenset(self.walk_reachable(widen=True))
        return set(self._reach)

    def walk_reachable(self, *, widen):
        reached = set()
        pending = []
        enqueued = set()
        waiters = defaultdict(set)
        returned = defaultdict(set)
        states = WorkBudget(MAX_COBOL_STATES, 'cobol-flow', 'COBOL contextual state limit')
        transitions = WorkBudget(MAX_COBOL_TRANSITIONS, 'cobol-flow', 'COBOL contextual transition limit')

        def enqueue(context, pc, enabled, progress):
            transitions.take()
            state = context, pc, enabled, progress
            if state not in enqueued:
                states.take()
                enqueued.add(state)
                pending.append(state)

        if self.tokens:
            enqueue((0, -1, ()), 0, (), ())
        while pending:
            context, pc, enabled, progress = pending.pop()
            reached.add(pc)
            if pc == context[1]:
                # Tabulate returns by range and entry handler state. The waiting caller
                # keeps its loop counters; a new invocation starts with none of its own.
                returned[context].add(enabled)
                for caller, continuation, saved in waiters[context]:
                    enqueue(caller, continuation, enabled, saved)
            elif pc in self.calls:
                start, end, continuation = self.calls[pc]
                callee = start, end, enabled
                waiters[callee].add((context, continuation, progress))
                enqueue(callee, start, enabled, ())
                for state in returned[callee]:
                    enqueue(context, continuation, state, progress)
            else:
                ordinary = self.local_successors(pc)
                for target, state, counters in self.loop_successors(pc, enabled, progress, widen=widen):
                    if target not in ordinary:
                        self._exception_edges[pc].add(target)
                    enqueue(context, target, state, counters)
        return reached

    def essential(self):
        """Reduce single-entry, single-exit regions of the statement graph, innermost first."""
        self.reachable()  # Populate the graph's enabled-handler transfers.
        work = WorkBudget(MAX_ESSENTIAL_WORK, 'cobol-essential', 'COBOL essential-flow reduction work limit')
        members = WorkBudget(MAX_ESSENTIAL_REGION_MEMBERS, 'cobol-essential', 'COBOL essential-flow region size limit')
        graph = {pc: self.local_successors(pc) | set(self.handlers.get(pc, ())) | self._exception_edges.get(pc, set())
                 for pc in range(len(self.tokens))}
        invocation_entries = defaultdict(set)
        for pc, (entry, _, continuation) in self.calls.items():
            # Summarize matched returns without hiding an alternate entry into a loop.
            graph[pc].add(continuation)
            invocation_entries[entry].add(pc)
        statement_regions = {(region.head, region.end + (region.kind == 'PERFORM' and self.words[region.end] == 'END-PERFORM'))
                             for region in self.regions if region.kind in ('IF', 'EVALUATE', 'PERFORM')}

        def interval(head, tail):
            work.take(tail - head + len(self.anchors))
            return set(range(head, tail)) | {pc for pc, anchor in self.anchors.items() if head <= anchor < tail}

        def region_members(nodes):
            members.take(len(nodes))
            return frozenset(nodes)

        def walk(links, start, allowed):
            seen = set()
            pending = [start]
            while pending:
                node = pending.pop()
                if node in allowed and node not in seen:
                    seen.add(node)
                    work.take(len(links[node]) + 1)
                    pending.extend(links[node])
            return seen

        predecessors = defaultdict(set)
        for pc, edges in graph.items():
            for target in edges:
                predecessors[target].add(pc)
        regions = {(head, tail, region_members(interval(head, tail))) for head, tail in statement_regions}
        for site, targets in self.jumps.items():
            if self.words[site] != 'GO':
                continue
            for target in targets:
                if target > site:
                    continue
                work.take(len(statement_regions) + 1)
                enclosing = {(head, end) for head, end in statement_regions if target <= head <= site < end}
                tail = max((end for _, end in enclosing), default=max(self.resume.get(site, ()), default=site + 1))
                allowed = interval(target, tail)
                # Only take nodes on paths round the back edge, plus the complete arms of
                # constructs that directly enclose it. Intervening routines are not loop bodies.
                cycle = walk(graph, target, allowed) & walk(predecessors, site, allowed)
                if target not in cycle:
                    continue
                for head, end in enclosing:
                    if head in cycle:
                        cycle.update(interval(head, end))
                regions.add((target, tail, region_members(cycle)))
        uncertain = {site for site, _, _ in self.unresolved}
        # Treat a jump to the last paragraph of its own performed range as
        # unstructured. This can overstate ev(G), so the estimate sets no rating floor.
        work.take(len(self.jumps) * len(self.perform_sites))
        range_end_jumps = {site for site, targets in self.jumps.items()
                           if any(start is not None and end is not None and start <= site <= end
                                  and self.paragraph_at[end].first in targets
                                  for start, end in self.perform_sites.values())}
        scoped = set().union(*(nodes for _, _, nodes in regions))
        residual = self.decisions.keys() & (scoped | self.jumps.keys() | self.handlers.keys())
        represented = {}  # A contracted head may not be split by an overlapping region.
        ordered = sorted(regions, key=lambda region: (len(region[2]), -region[0], region[1], sorted(region[2])))
        unstructured = uncertain | range_end_jumps
        for head, tail, nodes in ordered:
            work.take(len(nodes))
            member = nodes & graph.keys()
            if head not in member or unstructured & member:
                continue
            for part in represented.values():
                work.take(min(len(part), len(nodes)) + 1)
                if part & nodes and not part <= nodes:
                    break
            else:
                part = None
            if part is not None:
                continue
            incoming = {pc for pc in member if predecessors[pc] - member or invocation_entries[pc] - nodes}
            outgoing = {target for pc in member for target in graph[pc] if target not in member}
            if incoming - {head} or outgoing - {tail}:
                continue
            residual.difference_update(member)
            for pc in member:
                for target in graph.pop(pc):
                    predecessors[target].discard(pc)
                represented.pop(pc, None)
            graph[head] = outgoing
            for target in outgoing:
                predecessors[target].add(head)
            represented[head] = nodes
        return 1 + sum(self.decisions[site] for site in residual)

    def recursive_cycles(self):
        """Count simple directed PERFORM cycles once, from their lowest paragraph index."""
        recursive = defaultdict(set)
        for site, (entry, _, _) in self.calls.items():
            recursive[self.paragraph_at[site].first].add(entry)
        count = 0
        work = WorkBudget(MAX_PERFORM_CYCLE_WORK, 'cobol-cycles', 'COBOL recursive PERFORM cycle enumeration limit')
        for group in components((src, dest) for src, targets in recursive.items() for dest in targets):
            for root in sorted(group):
                path = {root}
                stack = [(root, iter(recursive[root]))]
                while stack:
                    work.take()
                    current, links = stack[-1]
                    neighbor = next(links, None)
                    if neighbor is None:
                        path.remove(current)
                        stack.pop()
                    elif neighbor == root:
                        count += 1
                    elif neighbor > root and neighbor in group and neighbor not in path:
                        path.add(neighbor)
                        stack.append((neighbor, iter(recursive[neighbor])))
        return count

    def values(self, *, on_limit=None):
        if not self.has_procedure:
            return {}
        live = self.reachable()
        if self.widened_loops:
            live = self.walk_reachable(widen=False)
        floor = len(self.floor_sites & live)
        floor += sum(head in live for head, _ in self.floor_branches)
        values = dict(vg=1 + sum(self.decisions.values()), vg_floor=1 + floor,
                      max_nesting=max(self.nestings, default=0),
                      avg_nesting=f'{sum(self.nestings) / len(self.nestings):.2f}' if self.nestings else '0.00',
                      **{'fr_' + key: value for key, value in self.friction.items()})
        for column, measure in (('evg', self.essential), ('cognitive', lambda: self.cognitive + self.recursive_cycles())):
            try:
                values[column] = measure()
            except AnalysisLimit as limit:
                if on_limit is None or limit.kind in REFERENCE_WORK_LIMITS:
                    raise
                on_limit(limit)
        return values


def components(edges):
    """Cyclic strongly connected components via two iterative depth-first passes."""
    links = defaultdict(set)
    inverse = defaultdict(set)
    for a, b in edges:
        links[a].add(b)
        inverse[b].add(a)
    nodes = set(links) | set(inverse)
    order = []
    visited = set()
    for root in sorted(nodes):
        stack = [(root, False)]
        while stack:
            node, finished = stack.pop()
            if finished:
                order.append(node)
            elif node not in visited:
                visited.add(node)
                stack.append((node, True))
                stack.extend((neighbor, False) for neighbor in sorted(links[node], reverse=True) if neighbor not in visited)
    visited.clear()
    cycles = []
    for root in reversed(order):
        if root in visited:
            continue
        members = set()
        stack = [root]
        while stack:
            node = stack.pop()
            if node not in visited:
                visited.add(node)
                members.add(node)
                stack.extend(inverse[node] - visited)
        if len(members) > 1 or root in links[root]:
            cycles.append(members)
    return cycles


@dataclass(frozen=True)
class JclGate:
    kind: str
    site: Line
    condition: str
    depth: int


@dataclass
class JclInvocation:
    source: Source                 # Member containing the lexical EXEC.
    card: Card                     # Effective EXEC, with its original site.
    path: tuple[str, ...]          # Enclosing proc step names, then this step.
    callers: tuple[Line, ...]      # Enclosing proc invocation sites.
    kind: str
    name: str
    dd: dict[str, Card]             # Effective DD cards in allocation order.
    gates: tuple[tuple[JclGate, str], ...]
    targets: tuple[Source, ...]
    competing: bool
    library: str
    related: tuple[Line, ...]       # Effective EXEC overrides and library evidence.
    dd_provenance: dict[str, tuple[Line, ...]]


@dataclass
class JclGraph:
    invocations: list[JclInvocation] = field(default_factory=list)
    unbound_dd: list[tuple[Source, Card]] = field(default_factory=list)
    nodes: list[JclGate | JclInvocation | None] = field(default_factory=lambda: [None, None])
    edges: dict[int, list[tuple[str, int]]] = field(default_factory=lambda: defaultdict(list))

    def connect(self, frontier, node):
        for parent, branch in frontier:
            self.edges[parent].append((branch, node))

    def add(self, frontier, value):
        node = len(self.nodes)
        self.nodes.append(value)
        self.connect(frontier, node)
        return node


JCL_SYMBOL = re.compile(r'&&[A-Z0-9@$#_.-]*|&([A-Z][A-Z0-9_@$#]*)\.?')


def bounded_substitution(text, pattern, lookup, work, *, site=None):
    work.take(len(text) + 1, site=site)
    chunks = []
    length = len(text)
    end = 0
    for match in pattern.finditer(text):
        value = lookup(match[1]) if match[1] else None
        replacement = match[0] if value is None else value.strip("'\"")
        if value is not None and len(replacement) > MAX_JCL_SYMBOL_CHARS:
            raise AnalysisLimit('jcl-symbol', 'JCL symbol length limit', site)
        work.take(len(replacement), site=site)
        length += len(replacement) - len(match[0])
        if length > MAX_STATEMENT_CHARS:
            raise AnalysisLimit('jcl-symbol', 'JCL substituted statement length limit', site)
        chunks.extend((text[end:match.start()], replacement))
        end = match.end()
    if length > MAX_STATEMENT_CHARS:
        raise AnalysisLimit('jcl-symbol', 'JCL substituted statement length limit', site)
    return ''.join((*chunks, text[end:]))


def jcl_symbol_values(values, site):
    if any(len(value) > MAX_JCL_SYMBOL_CHARS for value in values.values()):
        raise AnalysisLimit('jcl-symbol', 'JCL symbol length limit', site)
    return values


def jcl_defaults(defaults, inherited, work, site):
    def value(name, stack):
        if name in inherited:
            return inherited[name]
        if name not in defaults or name in stack:
            return None
        if len(stack) >= MAX_PROC_DEPTH:
            raise AnalysisLimit('jcl-symbol', 'JCL symbol dependency depth limit', site)
        return bounded_substitution(defaults[name], JCL_SYMBOL, lambda other: value(other, stack | {name}), work, site=site)

    return jcl_symbol_values({name: value(name, set()) for name in defaults}, site) | inherited


def jcl_override_dd(original, override):
    incoming = tuple(operands(override.args))
    if original is None or override.deck or any(v in ('*', 'DATA', 'DUMMY') for v in incoming):
        return override
    if not incoming:
        return original
    replacement = params(override.args)
    if any(key in replacement for key in ('DSN', 'DSNAME', 'SYSOUT')):
        excluded = {'DSN', 'DSNAME', 'SYSOUT'}
    else:
        excluded = set(replacement)
    kept = (v for v in operands(original.args) if v.partition('=')[0].strip() not in excluded
            and (not excluded & {'DSN', 'DSNAME', 'SYSOUT'} or v not in ('*', 'DATA', 'DUMMY')))
    deck = [] if excluded & {'DSN', 'DSNAME', 'SYSOUT'} else original.deck
    return replace(override, args=','.join((*kept, *incoming)), deck=deck)


@dataclass(frozen=True)
class DatasetUse:
    source: Source | None
    dd: str
    action: str
    site: Line
    callers: tuple[Line, ...] = ()


class BatchProgram:
    """SELECT/FD uses and a conservative forward proof for CALL dispatch operands."""

    MODES = {'INPUT', 'OUTPUT', 'I-O', 'EXTEND'}
    OPERATIONS = {'READ': 'read', 'START': 'read', 'RETURN': 'read', 'WRITE': 'write',
                  'REWRITE': 'update', 'DELETE': 'delete'}
    MUTATIONS = {'ACCEPT', 'ADD', 'COMPUTE', 'DIVIDE', 'INITIALIZE', 'INSPECT', 'MULTIPLY',
                 'STRING', 'SUBTRACT', 'UNSTRING', 'READ', 'RETURN', 'SEARCH'}

    def __init__(self, source, lines):
        self.source = source
        text = logical(lines)
        procedure = PROCEDURE.search(text)
        data = text[:procedure.start()] if procedure else text
        using = re.search(r'\bUSING\s+(.+?)(?=\bRETURNING\b|\.$)', procedure[0], re.S) if procedure else None
        self.formals = tuple(word for word in using[1].split() if word not in ('BY', 'REFERENCE')) if using else ()
        self.flow = CobolFlow(lines)
        self.uses = defaultdict(list)
        self.calls = {}
        self.effects = {}
        self.layout = {}
        self.descendants = defaultdict(set)
        self.pictures = {}
        self.conditions = {}
        self.initial = {}
        self.dispatch = {}
        self.writes = set()
        self.read_layouts(data)
        args = set(self.formals) | self.affected(self.formals)
        self.required = set()
        self.read_statements(data, args)
        actuals = {arg for _, names_ in self.calls.values() for arg in names_}
        self.tracked = args | self.affected(actuals) | self.forwarded_fields

    def read_layouts(self, data):
        entries = list(CICS_DATA_ENTRY.finditer(strip_quoted(data)))
        roots = defaultdict(list)
        unsupported = set()
        current = ''
        stack = []
        conditions = Counter(entry[3] for entry in entries if entry[2] == '88')
        definitions_ = Counter(entry[3] for entry in entries if entry[2] and entry[2] != '88')
        for i, entry in enumerate(entries):
            section, level, name = entry.groups()
            if section:
                current = ''
                stack.clear()
                continue
            body = data[entry.end():entries[i+1].start() if i+1 < len(entries) else len(data)]
            if level == '88':
                value = re.fullmatch(rf'\s+VALUES?\s+(?:IS\s+)?({LITERAL}|\d+)\s*\.?\s*', body)
                if value and conditions[name] == 1 and current:
                    self.conditions[name] = current, self.literal(value[1])
                continue
            level = int(level)
            if level in (1, 77):
                stack.clear()
            while stack and stack[-1][0] >= level:
                stack.pop()
            if level in (66, 78):
                if stack:
                    unsupported.add(stack[0][1])
                current = ''
                continue
            current = name
            stack.append((level, name))
            if (definitions_[name] != 1 or re.search(r'\b(?:EXTERNAL|GLOBAL|REDEFINES|OCCURS|BASED|RENAMES)\b', strip_quoted(body))
                    or re.search(r'\b(?:SIGN|SYNC|SYNCHRONIZED|JUSTIFIED)\b', strip_quoted(body))):
                unsupported.add(stack[0][1])
            pic = re.search(r'\bPIC(?:TURE)?\s+(?:IS\s+)?([A-Z0-9)(V+-]+)(?:\s+(?:(?:USAGE\s+(?:IS\s+)?)?(COMP(?:-[1-5])?|DISPLAY|BINARY|PACKED-DECIMAL)))?',
                            strip_quoted(body))
            if pic:
                picture = re.sub(r'\(0+(?=\d)', '(', pic[1])
                self.pictures[name] = picture
                for _, group in stack:
                    roots[group].append((stack[0][1], (name, (picture, pic[2] or 'DISPLAY'))))
                    self.descendants[group].add(name)
                value = re.search(rf'\bVALUES?\s+(?:IS\s+)?({LITERAL}|\d+)', body)
                if value and (initial := self.fit(name, self.literal(value[1]))) is not None:
                    self.initial[name] = initial
        for group, items in roots.items():
            if {root for root, _ in items}.isdisjoint(unsupported) and definitions_[group] == 1:
                self.layout[group] = tuple(item for _, item in items)

    @staticmethod
    def literal(token):
        if token.startswith(("'", '"')):
            return token[1:-1].replace(token[0] * 2, token[0]).rstrip()
        return token if token.isdecimal() else None

    def fit(self, name, value):
        if value is None:
            return None
        picture = self.pictures.get(name, '')
        if display := re.fullmatch(r'(X+)(?:\(([0-9]{1,8})\))?', picture):
            width = int(display[2]) if display[2] else len(display[1])
            return value[:width].rstrip()
        if value.isdecimal() and (numeric := re.fullmatch(r'S?(9+)(?:\(([0-9]{1,8})\))?', picture)):
            width = int(numeric[2]) if numeric[2] else len(numeric[1])
            return value[-width:].lstrip('0') or '0' if width else None
        return None

    def affected(self, names):
        return set().union(*(self.descendants[name] for name in names if name in self.descendants))

    def read_statements(self, data, arguments):
        selects = re.compile(rf'\bSELECT\s+(?:OPTIONAL\s+)?({NAME})\s+ASSIGN\s+(?:TO\s+)?({LITERAL}|{NAME})')
        files = {file: name.strip("'\"") for file, name in selects.findall(data) if name not in ('DYNAMIC', 'EXTERNAL')}
        records = {}
        predicates = {}
        dependencies = defaultdict(set)
        fds = re.compile(rf'\bFD\s+({NAME})\b[^.]*\.(.*?)(?=\b(?:FD|SD)\s+|\b{NAME}\s+SECTION\s*\.|$)', re.S)
        for fd in fds.finditer(data):
            records.update(dict.fromkeys(re.findall(rf'(?:^|\n)\s*01\s+({NAME})', fd[2]), fd[1]))
        words = self.flow.words
        i = 0
        while i < len(words):
            verb = words[i]
            token = self.flow.tokens[i]
            if verb == 'EXEC':
                end = next((j for j in range(i + 1, len(words)) if words[j] == 'END-EXEC'), len(words))
                touched = self.affected(words[i+1:end])
                if touched:
                    self.effects[i] = touched, {}
                i = end + 1
                continue
            end = i + 1
            if verb in self.OPERATIONS or verb in {'OPEN', 'CLOSE', 'CALL', 'MOVE', 'SET', 'IF', 'EVALUATE'} | self.MUTATIONS:
                while end < len(words) and words[end] and words[end] not in CICS_STATEMENT:
                    end += 1
            body = words[i+1:end]
            if verb in ('OPEN', 'CLOSE'):
                mode = 'close' if verb == 'CLOSE' else ''
                for word in body:
                    if verb == 'OPEN' and word in self.MODES:
                        mode = 'open:' + word
                    elif mode and word in files:
                        self.uses[i].append(DatasetUse(self.source, files[word], mode, token.line))
            elif verb in self.OPERATIONS and body and (file := records.get(body[0], body[0])) in files:
                self.uses[i].append(DatasetUse(self.source, files[file], self.OPERATIONS[verb], token.line))
            if verb == 'CALL' and body:
                if 'USING' in body:
                    names_ = body[body.index('USING')+1:]
                    names_ = names_[:min((names_.index(w) for w in ('RETURNING', 'GIVING', 'EXCEPTION') if w in names_), default=len(names_))]
                else:
                    names_ = []
                self.calls[i] = literal_name(body[0]), tuple(name for name in names_ if name not in ('BY', 'REFERENCE'))
                self.writes.update(self.affected(names_))
                if len(body) > 1 and any(w in body for w in ('RETURNING', 'GIVING')):
                    positions = [body.index(w) + 1 for w in ('RETURNING', 'GIVING') if w in body]
                    touched = self.affected(body[min(positions):])
                    self.effects[i] = touched, {}
            elif verb == 'MOVE' and 'TO' in body:
                split = body.index('TO')
                destinations = body[split+1:]
                source = body[0] if split == 1 else None
                touched = self.affected(destinations)
                # A partial/subscripted store does not prove the whole field.
                proved = {name: source for name in destinations
                          if source and self.layout.get(name) and self.layout[name][0][0] == name
                          and len(self.layout[name]) == 1} if all(has_name(w) for w in destinations) else {}
                self.effects[i] = touched, proved
                for name in touched:
                    dependencies[name].update(self.affected(body[:split]))
            elif verb == 'SET' and 'TO' in body:
                split = body.index('TO')
                assignments = [self.conditions[w] for w in body[:split] if w in self.conditions]
                self.effects[i] = ({name for name, _ in assignments} | self.affected(body[:split]),
                                   {name: value for name, value in assignments} if body[split+1:] == ['TRUE'] else {})
            elif verb in self.MUTATIONS:
                touched = self.affected(body)
                self.effects[i] = touched, {}
                for name in touched:
                    dependencies[name].update(touched - {name})
            elif verb in ('IF', 'EVALUATE'):
                condition, start = self.flow.condition(i + 1)
                predicates[i] = verb, tuple(condition), start
            i += 1
        self.writes.update(name for touched, _ in self.effects.values() for name in touched)
        # Trace simple field copies into dispatch tests. Any more complex
        # mutation still keeps its dependency, but cannot prove a value.
        forwarded = defaultdict(set, {name: {name} for name in arguments})
        dependents = defaultdict(set)
        for destination, sources in dependencies.items():
            for source in sources:
                dependents[source].add(destination)
        pending = deque(arguments)
        while pending:
            source = pending.popleft()
            for destination in dependents[source]:
                new = forwarded[source] - forwarded[destination]
                if new:
                    forwarded[destination].update(new)
                    pending.append(destination)
        for pc, (verb, condition, start) in predicates.items():
            fields_ = {self.conditions.get(w, (w, None))[0] for w in condition} & forwarded.keys()
            if fields_:
                self.required.update(*(forwarded[name] for name in fields_))
                self.dispatch[pc] = verb, condition, start, fields_
        self.forwarded_fields = set(forwarded)

    def native_record_width(self, name):
        layout = self.layout.get(name, ())
        if len(layout) == 1 and layout[0][0] == name and not layout[0][1][0].startswith('X'):
            return 0  # An elementary numeric or alphabetic destination cannot preserve a JOB card.
        width = 0
        for _, (picture, usage) in layout:
            field = re.fullmatch(r'([XA9]+)(?:\(([0-9]{1,8})\))?', picture)
            if not field or usage != 'DISPLAY':
                return 0
            width += int(field[2]) if field[2] else len(field[1])
        return width

    def native_writes(self, lines):
        """Yield each possibly reachable native WRITE and its binding, if known.

        Each result is (token_index, dd_name, source_operands, first_line, last_line, stream_width).
        The DD name is empty unless the WRITE resolves through one FD and one static SELECT.
        A positive stream width also requires plain fixed-record output on an unaliased DD.
        """
        text = logical(lines)
        procedure = PROCEDURE.search(strip_quoted(text))
        if not procedure:
            return
        data = text[:procedure.start()]
        masked = strip_quoted(data)
        assignments = defaultdict(list)
        selects = re.compile(rf'\bSELECT\s+(?:OPTIONAL\s+)?({NAME})\s+ASSIGN(?:\s+TO\b)?')
        for select in selects.finditer(masked):
            operand_ = re.match(rf'\s+({LITERAL}|{NAME})(?=\s|\.|$)', data[select.end():])
            raw = operand_[1] if operand_ else ''
            dd = literal_name(raw) if raw.startswith(("'", '"')) else raw
            assignments[select[1]].append(dd if dd not in ('DYNAMIC', 'EXTERNAL') else '')
        allocations = Counter(dd for choices in assignments.values() for dd in choices if dd)
        shared_area = re.search(r'\bSAME\s+(?:RECORD\s+)?AREA\b', masked)
        records = defaultdict(list)
        variable, declared_widths = set(), {}
        boundaries = list(re.finditer(rf'(?m)(?:^|(?<=\.))[ \t]*(?:(FD|SD)\s+({NAME})\b|{NAME}\s+SECTION\s*\.)',
                                      masked))
        for i, fd in enumerate(boundaries):
            if fd[1] != 'FD':
                continue
            body = masked[fd.end():boundaries[i+1].start() if i+1 < len(boundaries) else len(masked)]
            clauses, _, layouts = body.partition('.')
            names_ = re.findall(rf'(?m)(?:^|(?<=\.))[ \t]*01\s+({NAME})\b', layouts)
            if len(names_) != 1 or re.search(r'\b(?:VARYING|VARIABLE|DEPENDING)\b|\bCONTAINS\s+\d+\s+TO\b', clauses):
                variable.add(fd[2])
            if specified := re.search(r'\bRECORD\s+CONTAINS\s+(\d{1,8})\s+CHARACTERS\b', clauses):
                declared_widths[fd[2]] = int(specified[1])
            for name in names_:
                records[name].append(fd[2])

        flow = self.flow
        embedded = -1
        reached = flow.reachable()
        for pc, token in enumerate(flow.tokens):
            if pc <= embedded or token.boundary:
                continue
            if token.value == 'EXEC' and pc in flow.skip:
                embedded = flow.skip[pc] - 1
            if token.value != 'WRITE' or pc not in reached or pc + 1 >= len(flow.words):
                continue
            record = flow.words[pc+1]
            files = records.get(record, ())
            choices = assignments.get(files[0], ()) if len(files) == 1 else ()
            dd = choices[0] if len(choices) == 1 else ''
            end = pc + 2
            while end < len(flow.words) and flow.words[end] not in CICS_STATEMENT | {'BEFORE', 'AFTER', 'ADVANCING'}:
                end += 1
            args = flow.words[pc+2:end]
            if args[:1] == ['FROM']:
                value = tuple(args[1:])
            elif not args:
                value = (record,)
            else:
                value = ()  # A qualified or otherwise unsupported record selection is open.
            plain = end == len(flow.words) or flow.words[end] not in ('BEFORE', 'AFTER', 'ADVANCING')
            fixed = dd and allocations[dd] == 1 and files[0] not in variable and not shared_area
            width = self.native_record_width(record) if plain and fixed else 0
            if width and declared_widths.get(files[0], width) != width:
                width = 0
            yield pc, dd, value, token.line, flow.tokens[end-1].line, width

    def native_deck_sequences(self, writes, paths, lengths, native_display):
        """Prove complete ordered records on one output stream, using contextual WRITE operands."""
        outputs = {}
        for pc, dd, _, _, _, width in writes:
            name = self.flow.words[pc+1]
            layout = self.layout.get(name, ())
            if len(layout) == 1 and layout[0][0] == name and name not in native_display:
                width = 0  # An aliased or justified MOVE FROM is not a proved whole record.
            outputs[pc] = dd, width
        readers = {outputs[context[0]][0] for context, (_, operand, _) in paths.items()
                   if any(isinstance(value, NativeDeckRecord) for value in operand[0])} - {''}
        states = WorkBudget(MAX_COBOL_STATES, 'cobol-flow', 'COBOL reader sequence state limit')
        transitions = WorkBudget(MAX_COBOL_TRANSITIONS, 'cobol-flow', 'COBOL reader sequence transition limit')

        def complete(cursor):
            return cursor is not None and cursor[1] == lengths[cursor[0]]

        def prove(dd):
            decks = set()
            # No records can carry over a CLOSE, a reopen, or a different FD/DD.
            pending = [(((0, (), ()), False, None), False)]
            seen, ancestors = set(), set()
            while pending:
                state, leaving = pending.pop()
                if leaving:
                    ancestors.remove(state)
                    continue
                transitions.take()
                context, opened, cursor = state
                if state in seen:
                    if state in ancestors and cursor is not None and not complete(cursor):
                        return set()  # A partial stream can remain partial on this cycle.
                    continue
                states.take()
                seen.add(state)
                ancestors.add(state)
                pending.append((state, True))
                pc = context[0]
                following, (values, _, open_value), summarized = paths[context]
                debug = self.flow.tokens[pc].line.debug
                if summarized or (opened and pc in self.calls):
                    return set()  # The unmodeled body could write to the stream.
                for use in self.uses.get(pc, ()):
                    if use.dd != dd or use.action == 'write':
                        continue
                    if debug or use.action not in ('open:OUTPUT', 'open:EXTEND', 'close'):
                        return set()
                    if use.action == 'close':
                        if cursor is not None and not complete(cursor):
                            return set()
                        if complete(cursor):
                            decks.add(cursor[0])
                        opened, cursor = False, None
                    elif opened:
                        return set()
                    else:
                        opened = True
                if pc in outputs:
                    target_dd, width = outputs[pc]
                    if not target_dd:
                        return set()
                    if target_dd == dd:
                        if not opened or debug or open_value or len(values) != 1:
                            return set()
                        record, = values
                        if (not isinstance(record, NativeDeckRecord) or not width or width < record.minimum_width
                                or (record.target, record.position) != (cursor or (record.target, 0))):
                            return set()
                        cursor = record.target, record.position + 1
                if not following or any(successor not in paths for successor in following):
                    if cursor is not None and not complete(cursor):
                        return set()
                    if complete(cursor):
                        decks.add(cursor[0])
                pending.extend(((successor, opened, cursor), False) for successor in following if successor in paths)
            return decks

        return {(dd, identity) for dd in sorted(readers) for identity in prove(dd)}

    def argument_map(self, callee, actuals):
        if len(callee.formals) != len(actuals):
            return {}
        result = {}
        for actual, formal in zip(actuals, callee.formals):
            lhs, rhs = self.layout.get(actual, ()), callee.layout.get(formal, ())
            if not lhs or [pic for _, pic in lhs] != [pic for _, pic in rhs]:
                continue
            result.update((param, arg) for (arg, _), (param, _) in zip(lhs, rhs))
        return result

    def successors(self, pc, frames):
        """Traverse the shared contextual graph with the batch tracer's state shape."""
        targets = {(target, context) for target, context, _ in self.flow.successor_steps(pc, frames)}
        return sorted(targets, key=lambda successor: successor[0])

    def branch(self, pc, values):
        verb, condition, first, fields_ = self.dispatch[pc]
        if not fields_.issubset(values):
            return None
        if verb == 'IF':
            if len(condition) == 1 and condition[0] in self.conditions:
                name, value = self.conditions[condition[0]]
                test = values[name] == value
            elif len(condition) == 3 and condition[1] in ('=', 'EQUAL') and condition[0] in values:
                value = self.literal(condition[2])
                if value is None:
                    return None
                test = values[condition[0]] == value
            else:
                return None
            if test:
                return {pc + 1, first}
            return set(self.flow.resume.get(pc, ())) - {pc + 1, first}
        if len(condition) != 1 or condition[0] not in values:
            return None
        region = next((region for region in self.flow.regions if region.head == pc), None)
        if region is None:
            return None
        matched = False
        for pos, when in enumerate(region.branches):
            test, body = self.flow.condition(when + 1)
            if test != ['OTHER'] and (len(test) != 1 or self.literal(test[0]) is None):
                return None
            matched |= test == ['OTHER'] or self.literal(test[0]) == values[condition[0]]
            if matched and (pos + 1 == len(region.branches) or body != region.branches[pos + 1]):
                return {body}
        return {region.end}

    def trace(self, inputs, resolve):
        values_at = {(0, ()): {k: v for k, v in (self.initial | inputs).items() if k in self.tracked}}
        pending = deque(values_at)
        states = WorkBudget(MAX_COBOL_STATES, 'cobol-flow', 'COBOL batch dataflow state limit')
        transitions = WorkBudget(MAX_COBOL_TRANSITIONS, 'cobol-flow', 'COBOL batch dataflow transition limit')
        open_dispatch = False
        while pending:
            transitions.take()
            pc, frames = state = pending.popleft()
            if pc >= len(self.flow.words):
                continue
            values = values_at[state]
            outgoing = values.copy()
            touched, assigned = self.effects.get(pc, ((), {}))
            for name in touched:
                outgoing.pop(name, None)
            if not self.flow.tokens[pc].line.debug:
                for name, token in assigned.items():
                    if name in self.tracked:
                        value = values.get(token) if self.flow.words[pc] == 'MOVE' and self.literal(token) is None else (
                            self.literal(token) if self.flow.words[pc] == 'MOVE' else token)
                        if (value := self.fit(name, value)) is not None:
                            outgoing[name] = value
            if pc in self.calls:
                target, actuals = self.calls[pc]
                callee = resolve(self.source, target)
                mapping = self.argument_map(callee, actuals) if callee else {}
                stable = {actual for formal, actual in mapping.items() if formal not in callee.writes}
                for name in self.affected(actuals) - stable:
                    outgoing.pop(name, None)
            allowed = self.branch(pc, values) if pc in self.dispatch and inputs else None
            if pc in self.dispatch and inputs and allowed is None:
                open_dispatch = True
            successors = self.successors(pc, frames)
            if allowed is not None:
                if self.dispatch[pc][0] == 'EVALUATE':
                    # The selected WHEN body bypasses the graph's unresolved tests.
                    successors = [(target, frames) for target in sorted(allowed)]
                else:
                    successors = [successor for successor in successors if successor[0] in allowed]
            for successor in successors:
                transitions.take()
                old = values_at.get(successor)
                if old is None:
                    states.take(1 + len(outgoing) // 8)
                merged = outgoing if old is None else {k: v for k, v in old.items() if outgoing.get(k) == v}
                if old != merged:
                    values_at[successor] = merged
                    pending.append(successor)
        reached = set()
        calls = {}
        for (pc, _), values in values_at.items():
            reached.add(pc)
            if pc in self.calls:
                existing = calls.get(pc)
                calls[pc] = values if existing is None else {k: v for k, v in existing.items() if values.get(k) == v}
        return [use for pc in sorted(reached) for use in self.uses.get(pc, ())], calls, open_dispatch


def jcl_metrics(graph):
    # Parallel arms still count when both lead to one successor. Repeated
    # evaluations of the same JOB condition are one authored decision.
    gates = {id(node): node for i, node in enumerate(graph.nodes)
             if isinstance(node, JclGate) and len(graph.edges[i]) > 1}.values()
    vg = 1 + len(gates)
    nesting = [gate.depth + 1 if gate.kind == 'IF' else 1 for gate in gates]
    return dict(vg=vg, vg_floor=vg, evg=1, cognitive=sum(1 + gate.depth for gate in gates),
                max_nesting=max(nesting, default=0),
                avg_nesting=f'{sum(nesting) / len(nesting):.2f}' if nesting else '0.00',
                **{'fr_' + key: 0 for key in FRICTION})


def paragraph_rows(unit, flow):
    for paragraph in flow.paragraphs:
        if not paragraph.lines:
            continue
        spans = {}
        includes = {}
        for line in paragraph.lines:
            key = line.path, line.included_from
            spans.setdefault(key, [line, line])[1] = line
            includes.update(dict.fromkeys(line.copy_sites))
        primary, last = next(iter(spans.values()))
        evidence = dict.fromkeys(first.through(end) for first, end in spans.values())
        evidence.update(includes)
        line_count = len({(line.path, line.number, line.included_from) for line in paragraph.lines})
        reason = 'Fixed-format paragraph and keyword analysis'
        if not includes:
            reason += '; no procedure COPY origin applies to this paragraph'
        yield dict(unit_id=unit.id, paragraph=unit.source.publish_name(paragraph.name), path=primary.path,
                   line_start=primary.number, line_end=last.end_number or last.number, included_from=joined(includes),
                   vg=1 + paragraph.decisions, nesting=paragraph.nesting, lines=line_count,
                   flag_vg=yes(paragraph.decisions >= 10), flag_lines=yes(line_count > 100),
                   method='script', label='INFERRED', label_reason=reason,
                   evidence=joined(evidence), gap_id='')


def collect_metrics(model):
    technology(model, limits_only=True)
    model.source_edges()
    scenarios = model.activation()
    model.data_bindings()
    active = scenarios['documented']
    fan_in, fan_out = defaultdict(set), defaultdict(set)
    for edge in model.edges.values():
        if edge.established and edge.kind not in ('entry', 'return-transid') and edge.state != 'platform':
            fan_in[edge.target].add(edge.origin)
            fan_out[edge.origin].add(edge.target)
    rows, paragraphs = [], []
    for unit in model.units:
        metrics = {}
        evidence = [unit.evidence, *sorted(unit.root_sites)]
        label = 'INFERRED'
        reason = 'Keyword-based COBOL analysis; not compiler control flow' if unit.kind == 'program' else 'Static JCL statement analysis; execution is not observed'
        if unit.end is not None:
            length = 0 if unit.host else len(unit.lines)
            if unit.procedure_copy_sites:
                label = 'REQUIRES-SME'
                reason = 'Procedure COPY expansion is incomplete; complexity, friction and ranks are unknown'
                evidence.extend(sorted(unit.procedure_copy_sites))
            elif model.reference_limited(unit.source, unit=unit):
                reason = 'Analysis limit leaves complexity, references and ranks incomplete'
            elif unit.kind == 'program':
                flow = None
                try:
                    flow = CobolFlow(unit.expanded)
                    metrics = flow.values(on_limit=lambda limit: model.limit_analysis(unit.source, limit))
                except AnalysisLimit as limit:
                    model.limit_analysis(unit.source, limit)
                    flow = None
                if flow is not None and not flow.has_procedure:
                    label = 'REQUIRES-SME'
                    reason = 'No recognizable COBOL PROCEDURE DIVISION; complexity, friction and ranks are unknown'
                    unit.gaps.add(pregap('cobol-adapter', source=unit.source, name=unit.name))
                    warn(f'COBOL PROCEDURE DIVISION not recognized: {unit.source.path}')
                elif flow is not None and metrics['vg'] > 10:
                    paragraphs.extend(paragraph_rows(unit, flow))
                if flow is not None and flow.widened_loops:
                    reason += f'; TIMES counts above {flow.EXACT_TIMES_LIMIT} use a conservative tail; vg_floor excludes decisions reached only through it'
                    for pc in sorted(flow.widened_loops):
                        line = flow.tokens[pc].line
                        unit.gaps.add(pregap('procedure-loop-count', caller=unit.id, site=line))
                        evidence.extend((line.site, *line.copy_sites))
                if flow is not None and flow.unresolved:
                    locations = []
                    for pc, name, state in sorted(flow.unresolved):
                        line = flow.tokens[pc].line
                        unit.gaps.add(pregap('procedure-target', source=unit.source, name=name, caller=unit.id, site=line))
                        evidence.extend((line.site, *line.copy_sites))
                        locations.append(f'{state} at {line.site}')
                    reason += '; incomplete procedure target binding (' + ', '.join(dict.fromkeys(locations)) + ')'
            elif (graph := model.job_graph(unit.source, unit.lines, unit=unit)) is not None:
                metrics = jcl_metrics(graph)
            if metrics:
                metrics.update(density=f'{100 * metrics["vg"] / length:.4f}' if length else '',
                               tier=tier(metrics['vg']), friction_sum=sum(metrics['fr_' + key] for key in FRICTION),
                               flag_nesting=yes(metrics['max_nesting'] > 4),
                               fan_in=len(fan_in[unit.id]), fan_out=len(fan_out[unit.id]))
                if 'cognitive' in metrics:
                    metrics['flag_cognitive'] = yes(metrics['cognitive'] > 15)
            metrics['active_lines'] = length
        limits = model.unit_limits(unit)
        reference_open = model.reference_limited(unit.source, unit=unit)
        if limits:
            label = 'REQUIRES-SME'
            reason += '; analysis incomplete: ' + ', '.join(sorted({detail[2] for detail in limits.values()}))
            evidence.extend(sorted({detail[1] for detail in limits.values()}))
        if unit.host:
            reason += '; source lines belong to the generating program, so density is not applicable'
        if unit.end is None:
            label = 'REQUIRES-SME'
            reason = 'Member could not be read; measures and ranks are unknown'
        if unit.root_note:
            reason = f'{reason}; {unit.root_note}'
        rows.append(dict(unit_id=unit.id, name=unit.source.publish_name(unit.name), unit_type=unit.kind,
                         language='COBOL' if unit.kind == 'program' else 'JCL', path=unit.source.path,
                         line_start=unit.start, line_end=unit.end, component=unit.component, active=yes(unit.id in active),
                         root_evidence=joined(sorted(unit.roots)), dead_class='', lines_counted_in=unit.host,
                         copy_refs=joined(f'{unit.source.publish_name(name)}={state}'
                                          for name, state in sorted(unit.copies.items())),
                         dsn_refs='' if reference_open or 'batch-dataflow' in limits else joined(
                             f'{name}={state}:{binding}' for name, (state, binding) in sorted(unit.dsns.items())),
                         db_refs='' if 'copy-expansion' in limits or 'sql-statement' in limits else joined(sorted(unit.db)),
                         method='script', label=label,
                         label_reason=reason, evidence=joined(dict.fromkeys(evidence)), gap_id=joined(sorted(unit.gaps)), **metrics))
    for column in ('vg', 'cognitive', 'density'):
        def rank_value(row):
            # Density ties use the actual fraction, not the displayed approximation.
            return 100 * row['vg'] / row['active_lines'] if column == 'density' else row[column]
        ranked = sorted((r for r in rows if r.get(column, '') != ''),
                        key=lambda row: (-rank_value(row), -row['vg'], -row['active_lines'], row['unit_id']))
        for i, row in enumerate(ranked, 1):
            row[f'rank_{column}'] = i
    return {'units.csv': rows, 'paragraphs.csv': paragraphs, 'call-edges.csv': list(model.edge_rows())}


def gap_location(key, fallback=''):
    """Recover a source locator for diagnostics without printing an interim key."""
    _, _, scope = key.removeprefix('KEY:').partition(':')
    _, site = gap_site_parts(scope)
    if site:
        return site
    qualifier, _, _ = scope.rpartition(':')
    side, _, location = qualifier.partition(':')
    if side in ('INSIDE', 'OUTSIDE', UNATTRIBUTED) and location and location not in ('base', 'checkout'):
        return location
    return fallback or 'source location unavailable'


def map_gaps(rows, index):
    missing = set()
    for row in rows:
        for column in ('gap_id', 'from_unit', 'to_unit'):
            if column not in row:
                continue
            entries = []
            for value in fields(row[column]):
                if value.startswith('KEY:') and value not in index:
                    location = gap_location(value, row.get('path') or next(iter(fields(row.get('evidence', ''))), ''))
                    missing.add((value.split(':', 2)[1], location))
                entries.append(index.get(value, value))
            row[column] = joined(sorted(set(entries)) if column == 'gap_id' else entries)
    if missing:
        for kind, location in sorted(missing):
            warn(f'Unmapped {kind} gap at {location}')
        raise AssessmentError('gaps.csv has no GAP ID for one or more required mappings')


def report_analysis_gaps(model, index=None):
    """Report public diagnostics and flag unmapped measured analysis limits."""
    def report(key, message):
        if index is None:
            warn(message)
            return False
        identity = index.get(key)
        warn(f'{message}: {identity or "no registered GAP ID"}')
        return identity is None

    for key, locator in sorted(model.universe.attribution_gaps.items()):
        report(key, f'{VARIANT_ATTRIBUTION_LIMIT}: {locator}')
    scopes = (*model.analysis_gaps.values(), *model.generated_analysis_gaps.values())
    missing = False
    for key, site, reason in sorted(detail for limits in scopes for detail in limits.values()):
        missing |= report(key, f'Analysis limit at {site} ({reason})')
    return missing


def _cics_gap_diagnostics(model):
    """Return the private key/locator/reason triples used to register CICS gaps."""
    for key, description in sorted(model.cics_gaps.items()):
        site, sep, reason = description.partition(': ')
        if sep and SITE_ID.fullmatch(site):
            yield key, site, reason
        else:
            yield key, gap_location(key), description


def report_cics_gaps(model, index=None):
    missing = False
    for key, location, reason in _cics_gap_diagnostics(model):
        if index is None:
            warn(f'Unresolved CICS binding: {location} ({reason})')
        elif key in index:
            warn(f'Unresolved CICS binding: {index[key]} at {location} ({reason})')
        else:
            missing = True
            warn(f'Unmapped CICS binding in gaps.csv at {location} ({reason})')
    if missing:
        raise AssessmentError('gaps.csv has no GAP ID for one or more required CICS bindings')


def annotations(gaps):
    index = {}
    for row in gaps:
        if row['gap_key']:
            if not GAP_ID.fullmatch(row['gap_id']) or row['gap_key'] in index:
                raise AssessmentError('Invalid or duplicate key mapping in gaps.csv')
            index[row['gap_key']] = row['gap_id']
    return index


def annotate_dead_classes(model, units, gap_ids):
    """Import sound whole-unit findings and report whether annotation was incomplete."""
    roster = {row['unit_id']: row for row in units}
    basis = {(row['language'], row['unit_type']) for row in units}
    basis.update((LANGUAGES[source.role], source.role) for source in model.universe.inside()
                 if source.role in LANGUAGES and source.role not in UNITS)
    try:
        admitted, incomplete = read_register('dead-code.csv', dead_basis=basis)
    except AssessmentError as exc:
        # Keep the independently measured outputs when the annotation ledger cannot be read.
        warn(str(exc))
        return True
    findings = defaultdict(list)
    for row in admitted:
        if row['class'].strip().lower() not in DEAD_WHOLE_RULES or row['unit_class'] not in UNITS:
            continue
        unit_id = row['unit_id']
        location = f'dead-code.csv: {row["dead_id"]}, {unit_id}'
        if missing_gaps := set(fields(row['gap_id'])) - gap_ids:
            warn(f'{location}: gap_id: not in the admitted gaps.csv roster: {joined(sorted(missing_gaps))}')
            incomplete = True
            continue
        unit = roster.get(unit_id)
        if unit is None:
            warn(f'{location}: UNIT ID is not in the measured roster')
            incomplete = True
            continue
        problems = []
        if row['unit_class'] != unit['unit_type']:
            problems.append(f'unit class does not match measured type {unit["unit_type"]}')
        if row['language'] != unit['language']:
            problems.append(f'language does not match measured language {unit["language"]}')
        if row['member'].strip().upper() != unit['name'].upper():
            problems.append('member does not match the measured unit name')
        if unit['active'] == 'yes':
            problems.append('whole-unit finding refers to an active unit')
        if problems:
            for problem in problems:
                warn(f'{location}: {problem}')
            incomplete = True
            continue
        if REFERENCE_WORK_LIMITS.intersection(model.unit_limits(model.by_id[unit_id])):
            warn(f'{location}: whole-unit finding cannot be applied because reference analysis is incomplete')
            incomplete = True
            continue
        findings[unit_id].append(row)
    for unit_id, entries in findings.items():
        classifications = {entry['classification'] for entry in entries}
        if len(classifications) == 1:
            unit = roster[unit_id]
            lineage = joined(sorted(entry['dead_id'] for entry in entries))
            gaps = set(fields(unit['gap_id']))
            for entry in entries:
                gaps.update(fields(entry['gap_id']))
            unit.update(dead_class=entries[0]['classification'], label=weakest_label((unit, *entries)),
                        label_reason=f'{unit["label_reason"]}; dead_class lineage (dead-code.csv): {lineage}',
                        gap_id=joined(sorted(gaps)))
        else:
            details = ', '.join(f'{entry["dead_id"]} ({entry["classification"]})' for entry in entries)
            warn(f'dead-code.csv: {unit_id}: conflicting whole-unit classifications: {details}')
            incomplete = True
    return incomplete


QUERIES = {
    'relational_sql': r'EXEC\s+SQL|DCLGEN|CREATE\s+TABLE|DB2(CONN|ENTRY|TRAN)',
    'ims': r'EXEC\s+DLI|CBLTDLI|AIBTDLI|\bPSB\b|\bDBD\b',
    'mq': r'\bMQ(PUT1?|GET|OPEN|CONN|CLOSE)\b|\bCMQ[A-Z]*V\b',
    'cics_commands': r'EXEC\s+CICS',
    'cics_link_start': r'EXEC\s+CICS\s+(LINK|START)\b',
    'cics_conditions': r'EXEC\s+CICS\s+HANDLE\s+CONDITION',
    'bms_maps': r'DFHMSD|DFHMDI',
    'terminal_3270': r'DFHPF\d+|DFHENTER|DFHMDF',
    'vsam': r'DEFINE\s+CLUSTER|ORGANIZATION\s+IS\s+INDEXED',
    'sequential_files': r'ORGANIZATION\s+IS\s+SEQUENTIAL',
    'gdg': r'GENERATIONDATAGROUP',
    'vendor_routines': r'CALL\s+["\']CEE[A-Z0-9]+',
    'definition_lookup_cee': r'PROGRAM-ID\.?\s*["\']?CEE',
    'internal_reader': r'INTRDR|INREADER',
    'compiler': r'IGYCRCTL|SIGYCOMP',
    'operating_system': r'\bz/?OS\b|DFSMS|SMSDATA',
    'web_sockets': r'\b(WEB|INVOKE|WEBSERVICE|SOCKET|EZASOKET|URIMAP|PIPELINE)\b',
    'file_transfer': r'\b(FTP|SFTP|NDM|DMBATCH|CONNECT:DIRECT)\b',
    'security_manager': r'\bRACF\b|RACROUTE|VERIFY\s+(PASSWORD|USERID)',
    'scheduler_product': r'\b(CONTROL-?M|CTM[A-Z]*|CA-?7|OPC|TWS|ZEKE|AUTOSYS|JOBTRAC|SCHEDULE|CALENDAR)\b',
    'generator_4gl': r'\b(NATURAL|ADABAS|IDMS|TELON|EASYTRIEVE|EZTPA00|FOCUS|IKJEFT01|IRXJCL)\b',
    'code_page': r'\b(CCSID|CODEPAGE|CODE\s+PAGE)\b',
}
DIMENSIONS = (
    ('Active non-blank, non-comment lines in ACTIVE units, all languages', 5),
    ('Control flow', 10), ('Data', 10), ('Execution model', 5),
    ('Proprietary and platform layers beyond the base language', 10), ('Scheduled units / steps / gates', 10),
    ('Distinct external endpoints', 10), ('OUTSIDE calls', 15), ('Tables and IMS segments shared with OUTSIDE', 15),
    ('Dataset names shared with OUTSIDE', 10),
)
ENDPOINT_TYPES = frozenset(('system', 'queue', 'file-transfer', 'API', 'MQ-manager', 'partner'))
SHARED_TYPES = frozenset(('shared-dataset', 'shared-database-object'))
VOLUME_BANDS = (5000, 20000, 60000, 150000)
FLOW_BANDS = (1, 10, 25, 50)
SHARED_BANDS = (0, 1, 3, 10)


def cobol_search_statements(lines, *, typed=False):
    """Group lexical records by separator, statement verb and EXEC scope."""
    pending = []
    embedded = pseudo = sql = sql_comment = False
    previous = ''
    starters = CONTROL | SCOPE_END | {'COPY', 'GOTO', 'INVOKE', 'RECEIVE', 'SEND'}
    tokens = re.compile(rf'==|{TOKEN.pattern}', re.I) if typed else TOKEN
    for line in lines:
        text = line.text
        if not text.strip():
            continue
        start = position = 0
        while True:
            if sql_comment:
                close = text.find('*/', position)
                if close < 0:
                    text = text[:position]
                    break
                end = close + 2
                text = text[:position] + ' ' * (end - position) + text[end:]
                position, sql_comment = end, False
            token = tokens.search(text, position)
            if token is None:
                break
            word = token[0].upper()
            position = token.end()
            if sql and not word.startswith(("'", '"')):
                if text.startswith('/*', token.start()):
                    position, sql_comment = token.start(), True
                    continue
                if (comment := word.find('--')) >= 0:
                    position = token.start() + comment
                    text = text[:position]
                    word = word[:comment]
                    if not word:
                        break
            if typed and word == '==' and not embedded:
                pseudo = not pseudo
                continue
            if pseudo:
                continue
            if typed and word in ("'", '"'):
                break  # A complete literal is already one token; don't split an open literal into statements.
            if typed and embedded and previous == 'EXEC' and word == 'SQL':
                sql = True
            if (word == 'EXEC' and not typed) or (not embedded and word in starters):
                if text[start:token.start()].strip():
                    pending.append(replace(line, text=text[start:token.start()]))
                if pending:
                    yield pending
                    pending = []
                start = token.start()
                embedded = word == 'EXEC'
            if word == 'END-EXEC' or (word == '.' and previous != 'PROGRAM-ID' and not (typed and embedded)):
                pending.append(replace(line, text=text[start:position]))
                yield pending
                pending = []
                start = position
                embedded = sql = False
            previous = word
        if text[start:].strip():
            pending.append(replace(line, text=text[start:]))
    if pending:
        yield pending


def control_search_statements(lines, *, remove_comments=False, complete_only=False):
    """Keep IDCAMS and BMS explicit continuations inside their own statements."""
    pending = []
    block = False
    for line in lines:
        text = line.text
        if remove_comments:
            text, block = control_text(text, block)
        text = text.rstrip()
        if not text:
            continue
        continued = text.endswith('-')
        pending.append(replace(line, text=text[:-1] if continued else text))
        if not continued:
            yield pending
            pending = []
    if pending and not complete_only:
        yield pending


def sql_search_statements(lines):
    """Split standalone SQL at unquoted terminators after masking comments."""
    text = sql_mask('\n'.join(line.text for line in lines), comments_only=True)
    pending = []
    for line, code in zip(lines, text.split('\n')):
        start = 0
        for match in re.finditer(';', strip_quoted(code)):
            pending.append(replace(line, text=code[start:match.end()]))
            yield pending
            pending = []
            start = match.end()
        if code[start:].strip():
            pending.append(replace(line, text=code[start:]))
    if pending:
        yield pending


def search_source(source, lines, *, context=False):
    """Recover a text adapter without changing the source's attribution or indexed role."""
    suffix = PurePosixPath(source.private_member).suffix.lower()
    if suffix in SQL_MEMBER_SUFFIXES:
        adapter = replace(source, role='unattributed')
        return adapter, lines if source.role == adapter.role else list(code_lines(adapter))
    if source.role != 'unattributed' or source.side == 'INSIDE' and roster_candidate(source.private_member):
        # Rejected unit candidates remain searchable as text, not through a member adapter.
        return source, lines
    role = archive_role(source.private_member)
    if suffix in IMS_MEMBER_SUFFIXES:
        role = 'control member'
    elif role == 'unattributed':
        if re.search(r'(?im)^[ 0-9]{6} +PROGRAM-ID\b', source.text or ''):
            role = 'program'
        elif context and (record := next(jcl_records(lines), None)) and record[0] == 'card':
            role = {'JOB': 'job', 'PROC': 'proc', 'EXEC': 'job'}.get(record[2][1], role)
    if role in LANGUAGES:
        adapter = replace(source, role=role)
        return adapter, list(code_lines(adapter))
    if context and not shell_source(source):
        clean, block = [], False
        for line in lines:
            text, block = control_text(line.text.lstrip(), block)
            if text.strip():
                clean.append(replace(line, text=text))
        return source, clean
    return source, lines


def technology_statements(source, lines):
    if source.role in ('program', 'copybook'):
        yield from cobol_search_statements(lines)
    elif source.role in ('job', 'proc'):
        for card in jcl_cards(lines):
            last = card.last or card.site
            yield [replace(card.site, text=f'{card.op} {card.args}', end_number=last.end_number or last.number)]
            if next(operands(card.args), '') == 'DATA':
                yield from ([line] for line in card.deck)
            else:
                yield from control_search_statements(card.deck, remove_comments=True)
    elif source.role in ('map', 'CICS definition', 'control member'):
        yield from control_search_statements(lines)
    elif PurePosixPath(source.private_member).suffix.lower() in SQL_MEMBER_SUFFIXES:
        yield from sql_search_statements(lines)
    else:
        # For unstructured text a physical record is the only established boundary.
        yield from ([line] for line in lines)


RATED_TECHNOLOGIES = frozenset(('generator_4gl', 'cics_commands', 'bms_maps', 'ims', 'vsam', 'relational_sql'))
TECHNOLOGY_UPPER = str.maketrans('abcdefghijklmnopqrstuvwxyz', 'ABCDEFGHIJKLMNOPQRSTUVWXYZ')
JCL_PROGRAM_OPERAND = re.compile(rf'\s*PGM\s*=\s*({LITERAL}|{NAME})(?=\s*,|\s*$)')
TSO_PROGRAMS = ('IKJEFT01', 'IKJEFT1A', 'IKJEFT1B')
DB2_SQL_PROGRAMS = ('DSNTEP2', 'DSNTEP4', 'DSNTIAUL')
DSN_START = re.compile(rf'\s*DSN(?:\s+SYSTEM\s*\(\s*{NAME}\s*\))?(?:\s+RETRY\s*\(\s*\d+\s*\))?\s*')
DSN_RUN = re.compile(rf'\s*RUN\s+PROGRAM\s*\(\s*({LITERAL}|{NAME})\s*\)'
                     rf'(?:\s+(?:PLAN|LIB|LIBRARY|PARMS)\s*\('
                     rf'\s*(?:{LITERAL}\s*|[^()\'"\s][^()\'"]*)?\))*\s*')
DSN_DCLGEN = re.compile(r'\s*(DCLGEN)\s+TABLE\s*\(')
CONTROL_INPUTS = {
    ('IDCAMS', 'SYSIN'): 'idcams', ('DFHCSDUP', 'SYSIN'): 'csd',
    **{(program, 'SYSIN'): 'sort' for program in ('SORT', 'ICEMAN', 'SYNCSORT')},
    ('SDSF', 'ISFIN'): 'operator',
    **{(program, 'SYSTSIN'): 'tso' for program in TSO_PROGRAMS},
    **{(program, 'SYSIN'): 'sql' for program in DB2_SQL_PROGRAMS},
}


def tso_statements(lines):
    """Split unquoted TSO command separators, retaining physical evidence lines."""
    pending, block = [], False
    for line in lines:
        text, block = control_text(line.text, block)
        start = 0
        for pos, token, quote, depth in jcl_structure(text):
            if token != ';' or quote or depth:
                continue
            if text[start:pos].strip():
                pending.append(replace(line, text=text[start:pos]))
            if pending:
                yield pending
                pending = []
            start = pos + 1
        if text[start:].strip():
            tail = len(text.rstrip())
            continued = strip_quoted(text)[tail - 1] in '-+'
            pending.append(replace(line, text=text[start:tail - int(continued)]))
            if not continued:
                yield pending
                pending = []


def tso_source_statements(lines):
    """Distinguish TSO commands from subcommands of a complete DSN session."""
    session, nested = [], False
    for statement in tso_statements(lines):
        text = logical(statement)
        if session:
            session.append(statement)
            if text.strip() == 'END':
                if nested:
                    yield from ((command, 'unbound-tso') for command in session)
                else:
                    yield from ((command, 'dsn') for command in session[1:-1])
                session, nested = [], False
            elif re.match(r'\s*DSN(?=\s|$)', text):
                nested = True
        elif DSN_START.fullmatch(text):
            session = [statement]
        else:
            yield statement, 'tso'
    yield from ((command, 'unbound-tso') for command in session)


def db2_reads_sysin(tso_cards):
    """Prove one known Db2 processor, with no unresolved input or competing RUN."""
    if (not tso_cards or sum(bool(card.name) for card in tso_cards) != 1
            or any(card.limited or not card.deck or any(line.symbolic_fields for line in card.deck)
                   for card in tso_cards)):
        return False
    runs = []
    for statement, dialect in tso_source_statements(line for card in tso_cards for line in card.deck):
        text = logical(statement)
        if dialect == 'dsn' and (run := DSN_RUN.fullmatch(text)):
            runs.append(run[1].strip("'\""))
        elif not (dialect == 'dsn' and DSN_DCLGEN.match(text) or
                  dialect == 'tso' and not re.match(r'\s*(?:RUN|DSN)(?=\s|$)', text)):
            return False
    return len(runs) == 1 and runs[0] in DB2_SQL_PROGRAMS


def jcl_step_controls(cards, program, supplied=None):
    """Bind DDs to a proved consumer, including Db2 SYSIN reached via SYSTSIN.

    supplied holds the dialect of each DD that a procedure call passes to a step.
    """
    inputs = []
    dd = ''
    for card in cards:
        if card.op == 'DD' and card.name:
            dd = card.name
        inputs.append((card, dd if card.op == 'DD' else ''))
    db2 = (program in TSO_PROGRAMS and sum(dd == card.name == 'SYSIN' for card, dd in inputs) == 1
           and db2_reads_sysin([card for card, dd in inputs if dd == 'SYSTSIN']))
    for card, dd in inputs:
        if supplied and not program:
            dialect = supplied.get(card.site.site, '')
        else:
            dialect = 'sql' if db2 and dd == 'SYSIN' else CONTROL_INPUTS.get((program, dd), '')
        yield card, dialect, program if card.op == 'EXEC' else ''


def jcl_supplied_controls(model, source, lines, *, unit=None):
    """Name the dialect of each control DD that a job supplies to a procedure's step."""
    graph = model.job_graph(source, lines, unit=unit)
    readers = defaultdict(set)
    for call in graph.invocations if graph else ():
        if call.kind != 'exec-pgm' or not call.callers:
            continue
        groups = defaultdict(list)
        for dd, card in call.dd.items():
            # A numbered key continues the concatenation its base DD starts.
            base = dd.split('#', 1)[0]
            continued = base != dd and base in call.dd
            groups[base if continued else dd].append(replace(card, name='' if continued else dd))
        step = [call.card]
        for group in groups.values():
            step.extend(group)
        for card, dialect, _ in jcl_step_controls(step, call.name):
            if card.op == 'DD' and card.deck:
                readers[card.site.site].add(dialect)
    return {site: next(iter(dialects)) for site, dialects in readers.items() if len(dialects) == 1}


def jcl_control_cards(model, source, lines, *, unit=None):
    """Bind local SETs and supplied procedure DDs, not unknown symbols or overridable PROC defaults."""
    cards = list(jcl_cards(lines))
    supplied = (jcl_supplied_controls(model, source, lines, unit=unit)
                if any(card.op == 'DD' and '.' in card.name and card.deck for card in cards) else {})
    program, step, symbols = '', [], {}
    job_symbols = None
    work = WorkBudget(MAX_JCL_SYMBOL_WORK, 'jcl-symbol', 'JCL symbol substitution work limit')
    for card in cards:
        if card.op in ('JOB', 'PROC', 'PEND', 'EXEC'):
            yield from jcl_step_controls(step, program, supplied)
            program, step = '', []
        if card.op == 'JOB':
            symbols, job_symbols = {}, None
        elif card.op == 'PROC':
            job_symbols, symbols = symbols, {}
        elif card.op == 'PEND':
            symbols, job_symbols = job_symbols or {}, None
        elif card.op == 'SET' or card.op == 'EXEC':
            try:
                if card.limited:
                    symbols.clear()
                elif card.op == 'SET':
                    values = params(bounded_substitution(card.args, JCL_SYMBOL, symbols.get, work, site=card.site))
                    symbols.update(jcl_symbol_values(values, card.site))
                else:
                    fields_ = operands(card.args)
                    operand_ = next(fields_, '')
                    if re.match(r'\s*PGM\s*=', operand_) and not any(
                            re.match(r'(?:PGM|PROC)\s*=', field_) for field_ in fields_):
                        if JCL_SYMBOL.search(operand_):
                            operand_ = bounded_substitution(operand_, JCL_SYMBOL, symbols.get, work, site=card.site)
                        if target := JCL_PROGRAM_OPERAND.fullmatch(operand_):
                            name = target[1].strip("'\"")
                            if re.fullmatch(NAME, name):
                                program = name
            except AnalysisLimit as limit:
                model.limit_analysis(source, limit)
                symbols.clear()
            if card.op == 'EXEC':
                step = [card]
                continue
        if step:
            step.append(card)
        else:
            yield card, '', ''
    yield from jcl_step_controls(step, program, supplied)


def jcl_source_technology(model, source, lines, *, unit=None):
    for card, dialect, program in jcl_control_cards(model, source, lines, unit=unit):
        last = card.last or card.site
        record = replace(card.site, text=f'{card.op} {card.args}', end_number=last.end_number or last.number)
        target = JCL_PROGRAM_OPERAND.match(card.args) if program else None
        literal = target is not None and target[1].strip("'\"") == program
        yield [record], 'jcl' if literal else ''
        if program and not literal:
            # The bound target proves use, but it is not a textual hit at this EXEC site.
            yield [replace(record, text=program)], 'resolved-pgm'
        if dialect == 'tso' and not any(line.symbolic_fields for line in card.deck):
            yield from tso_source_statements(card.deck)
        elif dialect and dialect != 'tso':
            controls = sql_search_statements(card.deck) if dialect == 'sql' else control_search_statements(
                card.deck, remove_comments=True, complete_only=True)
            yield from ((statement, dialect) for statement in controls)


def bms_source_statements(lines):
    """A column-72 indicator makes the next record operand text, not another macro."""
    statement = []
    for line in lines:
        card = line.text
        statement.append(replace(line, text=card[15 if statement else 0:71]))
        if not card[71:72].strip():
            yield statement
            statement = []
    if statement:
        yield statement


def source_technology_statements(model, source, adapter, lines):
    if adapter.role in ('program', 'copybook'):
        yield from ((statement, 'cobol') for statement in cobol_search_statements(lines, typed=True))
        for _, identity, _, deck in model.decks.get(source.path, ()):
            yield from jcl_source_technology(model, source, deck, unit=model.by_id.get(identity))
    elif adapter.role in ('job', 'proc'):
        yield from jcl_source_technology(model, source, lines)
    elif adapter.role == 'map':
        yield from ((statement, 'bms') for statement in bms_source_statements(lines))
    else:
        dialect = {'CICS definition': 'csd', 'control member': 'control'}.get(adapter.role, '')
        if PurePosixPath(adapter.private_member).suffix.lower() in SQL_MEMBER_SUFFIXES:
            dialect = 'sql'
        yield from ((statement, dialect) for statement in technology_statements(adapter, lines))


def searched_technology_statements(model, source, adapter, lines, typed):
    """Pair each statement with its dialect, or with None where a query reads it as plain text.

    Every query searches a member once as written. In base source the rated
    technologies count from a second, typed reading instead.
    """
    yield from ((statement, None) for statement in technology_statements(adapter, lines))
    if typed:
        yield from source_technology_statements(model, source, adapter, lines)


def technology_operand(text, match, group):
    """Return the span of an exact program name, excluding its optional quotes."""
    start, end = match.span(group)
    if text[start:start + 1] in ("'", '"'):
        start, end = start + 1, end - 1
    return start, end


IMS_SELECTOR = re.compile(rf'(?<![\w@$#-])(PSB|DBD|SEGMENT)\s*\(\s*({LITERAL}|{NAME})\s*\)(?=[\s,;]|$)')
IMS_MACRO = re.compile(rf'\s*(?:{NAME}\s+)?(DBD|PSBGEN|SEGM|PCB|SENSEG)(?=\s|$)')


def dli_technology_spans(body, offset):
    """Prove actual selectors, not words inside their values or other operands."""
    access = DLI_SEGMENT_ACCESS.match(body)
    segment_access = bool(access and body[access.end():access.end() + 1].isspace())
    slots = {'DBD', 'SEGMENT'} if segment_access else {'PSB'} if re.match(r'SCHD(?=\s|$)', body) else set()
    if not slots:
        return
    for pos, token, quote, depth in jcl_structure(body):
        if quote or depth or token not in 'PDS' or not (selector := IMS_SELECTOR.match(body, pos)):
            continue
        name = selector[2].strip("'\"")
        if selector[1] in slots and re.fullmatch(NAME, name):
            bounds = (offset + selector.start(1), offset + selector.end(1))
            yield 'ims', bounds
            if segment_access:
                yield 'ims_store', bounds
                if selector[1] == 'SEGMENT':
                    yield 'hierarchical_segments', bounds


def ims_macro_spans(text):
    """Separate transaction configuration from database and segment definitions."""
    if not (macro := IMS_MACRO.match(text)):
        return
    args = params(text[macro.end():])
    kind = macro[1]
    bounds = macro.span(1)
    if kind == 'PCB' and args.get('TYPE') == 'TP':
        yield 'ims', bounds
        return
    name = args.get({'DBD': 'NAME', 'PSBGEN': 'PSBNAME', 'PCB': 'DBDNAME',
                     'SEGM': 'NAME', 'SENSEG': 'NAME'}[kind], '')
    if not re.fullmatch(NAME, name) or kind == 'PCB' and args.get('TYPE', 'DB') != 'DB':
        return
    # Some typed macros (PSBGEN, PCB, SEGM) prove use without a published regex hit.
    yield 'ims', bounds
    if kind != 'PSBGEN':
        yield 'ims_store', bounds
    if kind in ('SEGM', 'SENSEG'):
        yield 'hierarchical_segments', bounds


def rated_technology_spans(text, dialect, patterns):
    """Locate operation words or operands; a name elsewhere is only text."""
    target = None
    if dialect == 'jcl' and text.startswith('EXEC '):
        target = JCL_PROGRAM_OPERAND.match(text, len('EXEC '))
    elif dialect == 'cobol':
        # An unquoted CALL operand is a data name, not a resolved routine.
        target = re.match(rf'\s*CALL(?:\s|[,;](?=\s))+({LITERAL})(?=[\s.,;]|$)', text)
        head = re.match(r'\s*(EXEC\s+(CICS|DLI|SQL))(?=\s)', text)
        if head:
            code = sql_mask(text) if head[2] == 'SQL' else strip_quoted(text)
            body = re.fullmatch(r'\s*([A-Z][\s\S]*?)\s+(?<![\w-])END-EXEC\s*', code[head.end():])
            if body:
                yield {'CICS': 'cics_commands', 'DLI': 'ims', 'SQL': 'relational_sql'}[head[2]], head.span(1)
                start, end = (head.end() + position for position in body.span(1))
                if head[2] == 'SQL':
                    yield from sql_technology_spans(text[start:end], start)
                    if include := re.fullmatch(r'INCLUDE\s+(DCLGEN)', code[start:end]):
                        yield 'relational_sql', (start + include.start(1), start + include.end(1))
                elif head[2] == 'DLI':
                    yield from dli_technology_spans(text[start:end], start)
        if re.match(r'\s*SELECT\s+', text) and (indexed := re.search(
                r'(?<![\w-])ORGANIZATION\s+(?:IS\s+)?INDEXED(?=[\s.]|$)', strip_quoted(text))):
            yield 'vsam', indexed.span()
    elif dialect == 'tso':
        target = re.match(rf'\s*(?:CALL\s+({LITERAL}|{NAME})|%?({NAME}))(?=\s|$)', text)
    elif dialect == 'dsn':
        target = DSN_RUN.fullmatch(text)
        if dclgen := DSN_DCLGEN.match(text):
            yield 'relational_sql', dclgen.span(1)
    bounds = (0, len(text)) if dialect == 'resolved-pgm' else (
        technology_operand(text, target, target.lastindex) if target else None)
    if bounds:
        start, end = bounds
        if patterns['generator_4gl'].fullmatch(text, start, end):
            yield 'generator_4gl', bounds
        if text[start:end] in ('CBLTDLI', 'AIBTDLI'):
            yield 'ims', bounds
            yield 'ims_store', bounds

    if dialect == 'bms' and (macro := re.match(rf'(?:{NAME})?[ \t]+(DFHMSD|DFHMDI)(?=\s|$)', text)):
        yield 'bms_maps', macro.span(1)
    if dialect in ('idcams', 'control') and (cluster := re.match(r'\s*(DEFINE\s+CLUSTER)\s*\(', text)):
        yield 'vsam', cluster.span(1)
    if dialect in ('csd', 'control') and (db2 := re.match(
            rf'\s*(?:DEFINE|ALTER)\s+(DB2(?:CONN|ENTRY|TRAN))\s*\(\s*(?:{NAME}|{LITERAL})\s*\)', text)):
        yield 'relational_sql', db2.span(1)
    if dialect in ('sql', 'control'):
        yield from sql_technology_spans(text, standalone=dialect == 'sql')
    if dialect == 'control':
        yield from ims_macro_spans(text)


def sql_technology_spans(text, offset=0, *, standalone=False):
    """Accept named definitions and, in a SQL member, named data operations."""
    code = sql_mask(text, comments_only=True)
    if head := re.match(rf'\s*(?:{SQL_CREATE}TABLE\b|DECLARE\b)', code):
        _, declarations, _ = sql_statement(text)
        if any(kind == 'table' for kind, _ in declarations):
            # DECLARE TABLE and temporary tables can prove use without matching CREATE TABLE.
            yield 'relational_sql', (offset + head.start(), offset + head.end())
            return
    if standalone and (head := re.match(r'\s*[A-Z]+', code)) and sql_data_access(text):
        relations, _, known = sql_statement(text)
        if relations and known:
            # Data verbs establish use; entity names are never query hits.
            yield 'relational_sql', (offset + head.start(), offset + head.end())


def technology_scope(source):
    if source.side == 'INSIDE':
        if source.role in LANGUAGES and not scheduler_document(source):
            return 'source'
        if source.path == 'app/catlg/LISTCAT.txt':
            return 'catalogue'
    return 'outside'


def technology(model, *, limits_only=False):
    hits = {key: dict(source=0, catalogue=0, outside=0) for key in QUERIES}
    examples, source_uses = {}, {}
    patterns = {key: re.compile(pattern, re.I) for key, pattern in QUERIES.items()}
    for source in model.universe.sources:
        if source.text is None:
            continue
        scope = technology_scope(source)
        typed = scope == 'source' and not limits_only
        if scope == 'outside' and scheduler_document(source):
            # Member adapters can discard parts of prose, such as COBOL sequence columns.
            statements = (([Line(source.path, n, text)], None) for n, text in enumerate(source.lines, 1) if text.strip())
        else:
            adapter, lines = search_source(source, model.lines[source.path],
                                           context=model.universe.unresolved_attribution(source))
            # The plain reading comes first, so both modes record the same statement limits and gap keys.
            statements = searched_technology_statements(model, source, adapter, lines, typed)
        for statement, dialect in statements:
            if source.role != 'data' and sum(len(line.text) + 1 for line in statement) - 1 > MAX_STATEMENT_CHARS:
                model.limit_analysis(source, AnalysisLimit('technology-statement', 'normalized technology-query statement length',
                                                          statement[0]))
                continue
            if limits_only:
                continue
            text = '\n'.join(line.text for line in statement)
            spans = defaultdict(list)
            if dialect is not None:
                for key, bounds in rated_technology_spans(text.translate(TECHNOLOGY_UPPER), dialect, patterns):
                    spans[key].append(bounds)
                    source_uses.setdefault(key, statement[0].through(statement[-1]))
            if dialect == 'resolved-pgm':
                continue
            for key, pattern in patterns.items():
                rated = typed and key in RATED_TECHNOLOGIES
                if rated != (dialect is not None):
                    continue
                for start, end in spans[key] if rated else ((0, len(text)),):
                    for match in pattern.finditer(text, start, end):
                        hits[key][scope] += 1
                        if (key, scope) not in examples:
                            first = statement[text.count('\n', 0, match.start())]
                            last = statement[text.count('\n', 0, match.end() - 1)]
                            examples[key, scope] = first.through(last)
    return hits, examples, source_uses


def scheduler_product_sites(model):
    """Cite explicit product evidence tied to a typed definition for a base job."""
    jobs = {unit.name: unit for unit in model.units if unit.kind == 'job' and not unit.host}
    sites = set()
    for source in model.universe.inside():
        for name, line, _, product_site in scheduler_definitions(model.schedule_records(source).statements):
            if product_site and (unit := jobs.get(name)) and model.is_confirmed_schedule(source, unit):
                sites.update((line.through(line), product_site.through(product_site)))
    return sites


def parse_refs(value):
    for ref in fields(value):
        name, separator, metadata = ref.partition('=')
        if separator:
            value, _, site = metadata.partition('@')
            state, _, binding = value.partition(':')
            yield name, state, binding, site


def is_unit(value):
    return bool(re.fullmatch(r'UNIT-\d{4,}', value))


def transaction_defining_path(endpoint):
    path, separator, transaction = endpoint.removeprefix('TRAN:').rpartition(':')
    return path if endpoint.startswith('TRAN:') and separator and transaction else ''


def edge_endpoint_side(endpoint, model, *, state='present'):
    kind = endpoint_kind(endpoint)
    if kind == 'UNIT':
        return 'INSIDE'
    if kind == 'OUTSIDE' or kind == 'GAP' and state in ('missing', 'unknown'):
        return 'OUTSIDE'
    if kind == 'TRAN' and model is not None:
        source = model.sources.get(transaction_defining_path(endpoint))
        if source is not None:
            return source.side
    return ''


def is_inside_origin(endpoint, model=None):
    if is_unit(endpoint):
        return model is None or endpoint in model.by_id
    return edge_endpoint_side(endpoint, model) == 'INSIDE'


def unreadable_gap_path(gap, side='INSIDE'):
    prefix = f'KEY:unreadable:{side}:'
    key = gap.get('gap_key', '')
    return key[len(prefix):].rpartition(':')[0] if key.startswith(prefix) else ''


def reference_source_role(path, role):
    # Record samples corroborate definitions; their values do not name call sites.
    return role not in ('data', 'placeholder') and not is_known_binary(path, role)


def reference_source(source):
    return source.side == 'INSIDE' and reference_source_role(source.path, source.role)


def reference_coverage(model, units, gaps):
    sources = model.universe.sources
    unreadable = {source.path for source in sources if reference_source(source)
                  and (source.path in model.universe.unreadable or source.text is None)}
    # The ledger can be the only record of an inventory omission. A path now
    # classified as a variant is not an INSIDE omission.
    for gap in gaps:
        path = unreadable_gap_path(gap)
        if not path:
            continue
        source = model.sources.get(path)
        if source is not None:
            applicable = reference_source(source)
        else:
            applicable = reference_source_role(path, attribute(path)[1])
        if applicable:
            unreadable.add(path)
    unreadable.update(unit.source.path for unit in model.units if unit.end is None)
    expected = {unit.id: unit.source.path for unit in model.units}
    actual = {row['unit_id']: row['path'] for row in units}
    missing_units = sorted(key for key in expected.keys() | actual.keys() if expected.get(key) != actual.get(key))
    return sorted(unreadable), missing_units, any(reference_source(source) for source in sources)


def number(row, key):
    value = row.get(key, '')
    return int(value) if value != '' and value is not None else None


def raw_pairs(values):
    """Number sequences and escape percent and semicolon in values, not equals."""
    pairs = []
    for key, value in values.items():
        if isinstance(value, (list, tuple)):
            entries = ((f'{key}_{index}', item) for index, item in enumerate(value, 1))
        else:
            entries = ((key, value),)
        for name, item in entries:
            escaped = str(item).replace('%', '%25').replace(';', '%3B')
            pairs.append(f'{name}={escaped}')
    return joined(pairs)


def site_established(row):
    return bool(set(fields(row['resolution'])) & {'literal', 'resolved'})


def contains_dimension(gap, dimension):
    return any(int(match[1]) == dimension for token in register_list(gap['limits_dimensions'])
               if (match := gap_dimension_token(token)))


def representation(model, source_uses, *, citations=None):
    inside = {source.path: source for source in model.universe.inside()
              if source.text is not None and not scheduler_document(source)}
    declarations, pages, page_sites = {}, defaultdict(set), set()
    programs, layouts, copy_users = set(), set(), defaultdict(set)
    indexed, alternate = defaultdict(set), defaultdict(set)
    key_fields = set()
    byte_offsets = False
    unknown_key = 'unknown'
    page_option = re.compile(r'\b(?:CCSID|CODEPAGE|CODE\s+PAGE)(?:\s*\(\s*|\s*=\s*|\s+(?:IS\s+)?)'
                             r'[\'\"]?((?:(?:IBM[- ]?|CP)\s*)?\d{1,6}|UTF-?(?:8|16(?:BE|LE)?|32(?:BE|LE)?)'
                             r'|EBCDIC-[A-Z]{2,8}|ASCII)(?![\w-])')
    fixed_pic = re.compile(r'\bPIC(?:TURE)?\s+(?:IS\s+)?((?:[AX9SV](?:\(\d{1,9}\))?)+)(?=\s|\.|$)')
    fixed_part = re.compile(r'([AX9SV])(?:\((\d{1,9})\))?')
    fd_start = re.compile(rf'(?m)^[ \t]*FD\s+({NAME})(?![\w-])')
    layout_entry = re.compile(rf'(?m)(?:^[ \t]*|(?<=\.)[ \t]+)(0?[1-9]|[1-4][0-9]|66|78|88)\s+({NAME})(?![\w-])')
    select = re.compile(rf'\bSELECT\s+(?:OPTIONAL\s+)?({NAME})(?![\w-])\s+(?=[^.]*\bASSIGN\b)([^.]+)')
    key_field = re.compile(rf'\b(ALTERNATE\s+)?RECORD\s+KEY\s+(?:IS\s+)?({NAME})(?![\w-])')

    def span(lines, start, end, text):
        first = lines[text.count('\n', 0, start)]
        last = lines[text.count('\n', 0, max(start, end - 1))]
        return first.through(last) if first.path == last.path else first.site

    def record_keys(record):
        """Map fields to (width, relative offset) for provably fixed DISPLAY records."""
        entries = list(layout_entry.finditer(record))
        root = []
        stack = [(0, root)]
        for i, item in enumerate(entries):
            level = int(item[1])
            if level in (78, 88):
                continue  # Constants and condition names take no record space.
            clause = record[item.end():entries[i+1].start() if i + 1 < len(entries) else len(record)]
            while stack[-1][0] >= level:
                stack.pop()
            children = []
            stack[-1][1].append((item[2], clause, children))
            stack.append((level, children))
        facts = defaultdict(list)

        def measure(field, offset):
            name, clause, children = field
            picture = fixed_pic.search(clause)
            usage = re.search(r'\bUSAGE\s+(?:IS\s+)?([\w-]+)', clause)
            variable_width = (bool(usage and usage[1] != 'DISPLAY') or bool(re.search(
                r'\b(?:COMP[\w-]*|BINARY|PACKED-DECIMAL|NATIONAL|POINTER|REDEFINES|RENAMES|'
                r'SYNCHRONIZED|SYNC|OCCURS|SEPARATE|COPY)\b', clause)))
            if variable_width:
                width = None
            elif picture:
                width = sum(int(count or 1) for token, count in fixed_part.findall(picture[1]) if token not in 'SV')
            elif children:
                width = 0
                for child in children:
                    child_width = measure(child, offset + width if offset is not None and width is not None else None)
                    width = width + child_width if width is not None and child_width is not None else None
            else:
                width = None
            facts[name].append((width, offset))
            return width

        for record_root in root:
            measure(record_root, 0)
        return facts

    def clusters(lines, *, sort=True, define=True):
        nonlocal byte_offsets
        for statement in control_search_statements(lines, remove_comments=True):
            text = logical(statement)
            clean = strip_quoted(text)
            if sort and re.search(r'\b(?:FIELDS|BUILD|OVERLAY)\s*=\s*\(\s*\d+\s*,\s*\d+', clean):
                byte_offsets = True
            kind = re.match(r'^\s*DEFINE\s+(CLUSTER|ALTERNATEINDEX)\b', clean) if define else None
            if not kind:
                continue
            operands_text = re.split(r'\b(?:DATA|INDEX)\s*\(', text[kind.end():], maxsplit=1)[0]
            names = [re.search(rf'\b{operand_}\s*\(\s*[\'\"]?([A-Z0-9.$@#_-]+)[\'\"]?\s*\)', operands_text)
                     for operand_ in ('NAME', 'RELATE')]
            if not names[0]:
                continue
            name = names[0][1]
            keys = re.search(r'\bKEYS\s*\(\s*(\d+)\s*(?:,\s*|\s+)(\d+)\s*\)', clean)
            length, offset = keys.groups() if keys else (unknown_key, unknown_key)
            site = statement[0].through(statement[-1])
            if kind[1] == 'ALTERNATEINDEX':
                alternate[name, names[1][1] if names[1] else unknown_key, length, offset].add(site)
            elif not re.search(r'\b(?:NONINDEXED|NUMBERED|LINEAR)\b', clean) and (
                    keys or re.search(r'\bINDEXED\b', clean)):
                indexed[name, 'VSAM-KSDS', '-', length, offset].add(site)

    def control_layouts(source, lines, *, unit=None):
        for card, dialect, _ in jcl_control_cards(model, source, lines, unit=unit):
            if dialect in ('idcams', 'sort'):
                clusters(card.deck, sort=dialect == 'sort', define=dialect == 'idcams')

    for path, source in inside.items():
        lines = model.lines[path]
        if source.role in ('program', 'copybook'):
            text = logical(lines)
            clean = strip_quoted(text)
            proc = PROCEDURE.search(clean)
            declarations[path] = clean[:proc.start()] if proc else clean
            if layout_entry.search(declarations[path]) or fd_start.search(declarations[path]):
                layouts.add(path)
            for line in lines:
                record = line.text.upper()
                masked = strip_quoted(record)
                directive = source.role == 'program' and re.match(r'^\s*(?:CBL|PROCESS)\b', masked)
                field_encoding = re.match(r'^\s*(?:(?:\d{1,2}|FD)\s+[\w-]+\s+)?(?:CCSID|CODEPAGE|CODE\s+PAGE)\b', masked)
                if directive or field_encoding:
                    for setting in page_option.finditer(record):
                        if not masked[setting.start():setting.start() + 1].strip():
                            continue
                        token = re.sub(r'^(?:IBM[- ]?|CP)\s*', '', setting[1])
                        normalized = str(int(token)) if token.isdecimal() else re.sub(r'^UTF(?=\d)', 'UTF-', token)
                        if normalized != '0':
                            pages[path].add(normalized)
                            page_sites.add(line.site)
            if source.role != 'program':
                continue
            programs.add(path)
            byte_offsets |= bool(REFMOD.search(clean))
            program = Unit(source, source.name, 'program', 1, len(source.lines), lines)
            model.copies(program, scoped=True, exclude_documents=True)
            for book in program.support:
                copy_users[book].add(path)
            expanded = program.expanded
            expanded_text = strip_quoted(logical(expanded))
            definition = PROCEDURE.search(expanded_text)
            data = expanded_text[:definition.start()] if definition else expanded_text
            file_section = re.search(r'\bFILE\s+SECTION\s*\.', data)
            table = {}
            if file_section:
                begin = file_section.end()
                following = re.search(r'\b(?:WORKING-STORAGE|LOCAL-STORAGE|LINKAGE|REPORT|SCREEN)\s+SECTION\s*\.', data[begin:])
                section = data[begin:begin + following.start()] if following else data[begin:]
                files = list(fd_start.finditer(section))
                for i, fd in enumerate(files):
                    end = files[i+1].start() if i + 1 < len(files) else len(section)
                    table[fd[1]] = (record_keys(section[fd.end():end]), span(expanded, begin + fd.start(), begin + end, expanded_text))
            for declaration in select.finditer(data):
                clauses = declaration[2]
                if not re.search(r'\bORGANIZATION\s+(?:IS\s+)?INDEXED\b', clauses):
                    continue
                file = declaration[1]
                facts, layout_site = table.get(file, ({}, ''))
                site = span(expanded, declaration.start(), declaration.end(), expanded_text)
                keys = list(key_field.finditer(clauses))
                for key in keys or [None]:
                    name = key[2] if key else unknown_key
                    if key:
                        key_fields.add(name)
                    positions = set(facts.get(name, ()))
                    width, offset = next(iter(positions)) if len(positions) == 1 else (None, None)
                    kind = 'COBOL-alternate' if key and key[1] else 'COBOL-indexed'
                    indexed[file, kind, name, width if width is not None else unknown_key,
                            offset if offset is not None else unknown_key].update(filter(None, (site, layout_site)))
            for _, identity, _, deck in model.decks.get(path, ()):
                control_layouts(source, deck, unit=model.by_id.get(identity))
        elif source.role in ('job', 'proc'):
            control_layouts(source, lines)
        elif source.role == 'control member':
            clusters(lines)

    layout = '\n'.join(declarations.values())
    field_names = re.findall(rf'(?m)^\s*(?:0[1-9]|[1-4][0-9]|66|77)\s+({NAME})\b', layout)
    packed = len(PACKED.findall(layout))
    redefines = len(re.findall(r'\bREDEFINES\b', layout))
    occurs = len(re.findall(r'\bOCCURS\b', layout))
    unkeyed = len(re.findall(r'\bOCCURS\b[^.]*?(?:\.|$)', layout)) - len(re.findall(r'\bOCCURS\b[^.]*?\bKEY\s+IS\b', layout))
    stores = [name for name, present in (('vsam', indexed or 'vsam' in source_uses),
                                         ('relational_sql', 'relational_sql' in source_uses),
                                         ('ims', 'ims_store' in source_uses)) if present]
    ebcdic = any(path.upper().startswith('APP/DATA/EBCDIC/') and source.role == 'data' for path, source in inside.items())
    unbound = {path for path in layouts if not pages[path] and (
        not copy_users[path] or any(not pages[user] for user in copy_users[path]))}
    page_values = set().union(*pages.values())
    undefined_pages = bool(unbound) or ebcdic and (not programs or any(not pages[path] for path in programs))
    flags = [key for key, present in {'packed_binary': packed, 'redefines': redefines,
                                      'undefined_or_mixed_code_page': undefined_pages or len(page_values) > 1,
                                      'unkeyed_tables': unkeyed, 'byte_offsets': byte_offsets,
                                      'hierarchical_segments': 'hierarchical_segments' in source_uses}.items() if present]

    indexed_detail = [f'{name} (kind={kind}|key={key}|key_length={width}|key_offset={offset}|evidence={"|".join(sorted(sites))})'
                      for (name, kind, key, width, offset), sites in sorted(indexed.items(), key=lambda item: str(item[0]))]
    aix_detail = [f'{name} (kind=VSAM-AIX|base_cluster={base}|key_length={width}|key_offset={offset}|evidence={"|".join(sorted(sites))})'
                  for (name, base, width, offset), sites in sorted(alternate.items())]
    if citations is not None:
        citations.update(page_sites)
        for sites in (*indexed.values(), *alternate.values()):
            citations.update(sites)
    raw = dict(stores=stores or 'none', store_count=len(stores), flags=flags or 'none',
               flag_count=len(flags), tables=len({name for (kind, name), locations in model.database.definitions.items()
                                                  if kind == 'table' and any(path in inside for path, _ in locations)}),
               packed_fields=packed, redefines=redefines, occurs=occurs, unkeyed_tables=unkeyed,
               filler_fields=field_names.count('FILLER'), fields=len(field_names),
               filler_share=display_pct(pct(field_names.count('FILLER'), len(field_names))),
               code_page_state='mixed and undefined' if len(page_values) > 1 and undefined_pages else
                               'mixed' if len(page_values) > 1 else 'undefined' if undefined_pages else
                               'uniform' if page_values else 'not applicable',
               code_page_values=sorted(page_values) or 'none', code_page_unbound_layouts=sorted(unbound) or 'none',
               code_page_evidence=sorted(page_sites) or 'none', indexed_keys=sorted(key_fields) or 'none',
               indexed_file_layouts=indexed_detail or 'none', alternate_indexes=len({key[0] for key in alternate}),
               alternate_index_layouts=aix_detail or 'none')
    return max(3 if len(stores) == 1 else 4 if stores else 0, band(len(flags), (0, 1, 2, 4))), raw


def workflow_address(row):
    return f'{row["wf_id"]}/{row["step_order"]}'


DOCUMENT_SUFFIXES = frozenset(('.md', '.markdown', '.rst', '.adoc', '.asciidoc', '.htm', '.html', '.xhtml', '.rtf'))
DOCUMENT_NAMES = frozenset(('readme', 'changelog', 'contributing', 'license', 'notice'))
PLAIN_TEXT_SUFFIXES = frozenset(('', '.txt', '.text'))
DOCUMENT_MARKUP = re.compile(r'<(?:!doctype\s+html\b|!--|/?[a-z][\w:-]*(?=[ \t\r\n/>]))', re.I)
DOCUMENT_SENTENCE = re.compile(r"(?:[A-Za-z][\w'-]*[,;]?[ \t]+)+[\w'-]+[.!?]")
DOCUMENT_LABEL = re.compile(r"[A-Za-z][A-Za-z0-9'-]*(?:[ \t]+[A-Za-z][A-Za-z0-9'-]*)*")
DOCUMENT_BULLET = re.compile(r'(?:[-+•]|[0-9]+[.)])[ \t]+[A-Za-z]')
# Columns 1-6 of a COBOL record hold at most a sequence number or a change tag. Prose at the margin does not fit.
COBOL_SEQUENCE = re.compile(r'\s*[^a-z:\s]*\s*')
COBOL_ENTRY = re.compile(rf'\s*(?:\d{{1,2}}\s+[^\s.]|{NAME}\s+DIVISION\b)')
COBOL_OPENING = CONTROL | SCOPE_END | {'COPY', 'FD', 'REPLACE', 'SD', 'SELECT'}


def document_path(member):
    member = PurePosixPath(member)
    suffix = member.suffix.lower()
    return suffix in DOCUMENT_SUFFIXES or suffix in PLAIN_TEXT_SUFFIXES and member.stem.casefold() in DOCUMENT_NAMES


def cobol_member(source):
    """Recognize fixed-format COBOL by the statement that opens the member."""
    if declared_program_id(cobol_lines(source)):
        return True
    first = next(cobol_lines(source), None) if source.role == 'copybook' else None
    if first is None:
        return False
    text = first.text.upper()
    return bool(COBOL_ENTRY.match(text) or PARAGRAPH.match(text) or text.split()[0].rstrip('.') in COBOL_OPENING)


def scheduler_document(source: Source) -> bool:
    """Recognize documentary formats and plain-text prose without changing attribution."""
    if source.role in ('lead', 'governance') or document_path(source.private_member):
        return True
    if source.role == 'catalogue' or not source.text:
        return False
    first = source.text.lstrip()
    if DOCUMENT_MARKUP.match(first):
        return True
    if PurePosixPath(source.private_member).suffix.lower() not in PLAIN_TEXT_SUFFIXES:
        return False

    records = (Line(source.path, n, text) for n, text in enumerate(source.lines, 1))
    if source.role in ('job', 'proc') and first.startswith('//'):
        # Instream data is not prose outside a JCL deck.
        records = (line for kind, line, _ in jcl_records(records) if kind == 'other')
    block = False
    cobol = typed = None
    for record in records:
        # Match at the start of the uncommented record, not at each indentation offset.
        text, block = control_text(record.text.lstrip(), block)
        text = text.strip()
        if not text:
            continue
        label, colon, rest = text.partition(':')
        labelled = colon and not rest[:1].strip() and DOCUMENT_LABEL.fullmatch(label.rstrip())
        if not (DOCUMENT_BULLET.match(text) or labelled
                or text.endswith(('.', '!', '?')) and DOCUMENT_SENTENCE.fullmatch(text)
                and any('a' <= char <= 'z' for char in text)):
            continue
        # Lower-case COBOL statements and lines that start with an operator can read like notes.
        if cobol is None:
            cobol = cobol_member(source)
        if cobol and COBOL_SEQUENCE.fullmatch(record.text[:6]):
            continue
        # A scheduler option or continuation can read like a prose label. Use the
        # same typed spans as admission, including the physical lines they cover.
        if typed is None:
            typed = iter(control_scheduler_records(source).statements)
            statement = next(typed, None)
        while statement is not None and (statement.end_number or statement.number) < record.number:
            statement = next(typed, None)
        if statement is None or record.number < statement.number:
            return True
    return False


@dataclass(frozen=True)
class SchedulerRecords:
    statements: tuple[Line, ...] = ()
    complete: bool = False


def scheduler_statement_lines(source, lines=()):
    """Keep typed declarations as candidates when the rest of the deck cannot be verified."""
    if source.text is None or source.role in ('catalogue', 'data') or scheduler_document(source):
        return SchedulerRecords()
    if source.role in ('job', 'proc') and unit_member_format(source):
        commands = tuple(replace(card.site, text=card.args.strip(" '\""), end_number=(card.last or card.site).number)
                         for card in jcl_cards(lines) if card.op == 'COMMAND' and not card.limited)
        complete = bool(commands) and not any(kind == 'other' and not line.text.lstrip().startswith(('//', '/*'))
                                             for kind, line, _ in jcl_records(lines))
        return SchedulerRecords(commands, complete)
    return control_scheduler_records(source)


def control_scheduler_records(source):
    # Inspect physical records so adapters cannot hide untyped text or an incomplete continuation.
    statements, parts = [], []
    header = autosys = block = False
    complete = True
    size = 0
    for number, record in enumerate(source.lines, 1):
        text, block = control_text(record.lstrip(), block)
        text = text.rstrip()
        if not text:
            continue
        continued = text.endswith('-')
        if not size:
            start = number
        part = text[:-1].rstrip() if continued else text
        size += len(part) + 1
        if size - 1 <= MAX_STATEMENT_CHARS:
            parts.append(part)
        if continued:
            continue
        if size - 1 > MAX_STATEMENT_CHARS:
            complete = False
        else:
            statement = Line(source.path, start, ' '.join(parts), end_number=number)
            code = job_command(statement)
            if SCHEDULER_HEADER.fullmatch(code):
                header, autosys = True, False
                statements.append(statement)
            elif code in SCHEDULE_END and statements:
                header = autosys = False
                statements.append(statement)
            elif match := scheduler_job(code, header):
                autosys = match.re is AUTOSYS_JOB
                statements.append(statement)
            elif (SCHEDULE_SUCCESSOR.fullmatch(code) or autosys and AUTOSYS_ATTRIBUTE.fullmatch(code)
                  or header and SCHEDULE_CLAUSE.fullmatch(code)):
                statements.append(statement)
            else:
                complete = False
        parts.clear()
        size = 0
    return SchedulerRecords(tuple(statements), bool(statements) and complete and not size and not block)


def schedule_statements(model, source):
    """Index typed definitions and directed dependencies by job name and source span."""
    statements = model.schedule_records(source).statements
    indexed = defaultdict(list)
    for name, line, _, _ in scheduler_definitions(statements):
        indexed[(name,)].append(line)
    for line in statements:
        text = job_command(line)
        if match := SCHEDULE_SUCCESSOR.fullmatch(text):
            indexed[match['origin'], match['target']].append(line)
        elif (definition := SCHEDULED_JOB.match(text) or PRODUCT_JOB.match(text)) and (
                order := SCHEDULE_ORDER.fullmatch(text, definition.end())):
            first, second = definition['job'], order['peer']
            indexed[(second, first) if order['order'] == 'AFTER' else (first, second)].append(line)
    return indexed


def schedule_proof(model):
    """Match a readable locator to typed statements that bind to these base jobs."""
    @lru_cache(maxsize=None)
    def statements_at(path):
        return schedule_statements(model, model.sources[path])

    @lru_cache(maxsize=None)
    def binds(path, unit_id):
        return model.is_confirmed_schedule(model.sources[path], model.by_id[unit_id])

    def cited_statements(site, *jobs):
        path, start, end = locator_span(site)
        if any(not binds(path, job.id) for job in jobs):
            return
        for line in statements_at(path).get(tuple(job.name for job in jobs), ()):
            if start <= line.number and (line.end_number or line.number) <= end:
                yield line.through(line)

    return cited_statements


def has_schedule_citation(row, job, resolve, cited_statements):
    return any(proof for site in register_citations(row, resolve) for proof in cited_statements(site, job))


def recorded_schedule_successors(row, by_step, jobs, resolve, cited_statements):
    """Yield marked dependencies whose cited statement names both jobs in order.

    In evidence, record `scheduler-successor WF-NNN/<step_order> at path:line`
    and list that same address in successor. The marker also records same-day
    links: day_offset determines whether a proved link adds a gate.
    """
    origin = jobs.get(row['unit'])
    if origin is None or row['label'] != 'CONFIRMED':
        return
    successors = set(fields(row['successor']))
    for item in fields(row['evidence']):
        marker = re.fullmatch(rf'scheduler-successor (WF-[0-9]{{3,}}/{STEP_ID}) at (.+)', item.strip())
        if not marker or marker[1] not in successors or marker[1] not in by_step:
            continue
        target = jobs.get(by_step[marker[1]]['unit'])
        if target and (site := resolve(marker[2])):
            for proof in cited_statements(site, origin, target):
                yield marker[1], proof


def workflow_counts(rows, *, scheduled_jobs=(), scheduled_links=(), edges=(), call_keys=None, unit_keys=None,
                    proved_links=None):
    """Return workflow counts and unrepresented scheduled jobs; collect traversed proofs if requested."""
    batch_kinds = ('documented-batch', 'submitted-batch', 'single-job')
    batch_rows = [row for row in rows if row['wf_kind'] in batch_kinds]

    by_step = {workflow_address(row): row for row in batch_rows}

    def occurrence(row):
        # Dotted suffixes distinguish repeated steps within the same job run.
        return row['wf_id'], row['unit'], row['occurrence'].partition('.')[0]

    by_run = defaultdict(list)
    runs_by_job = defaultdict(set)
    for row in batch_rows:
        run = occurrence(row)
        if is_unit(run[1]) and run[2]:
            by_run[run].append(row)
            runs_by_job[run[1]].add(run)

    scheduled_runs = set()
    for job in scheduled_jobs:
        runs = runs_by_job[job]
        # A job definition does not identify an interior run when the job repeats.
        # Prefer the first run of an explicit entry over copies in other chains.
        entry_runs = {run for run in runs if run[2] == '1' and any(row['entry'] == job for row in by_run[run])}
        candidates = entry_runs or runs
        if len(candidates) == 1:
            scheduled_runs.update(candidates)

    pending_runs = list(scheduled_runs)
    if proved_links is None:
        proved_links = set()
    while pending_runs:
        origin = pending_runs.pop()
        links = defaultdict(list)
        for row in by_run[origin]:
            for key in fields(row['successor']):
                target = by_step.get(key)
                if target is None or (run := occurrence(target)) not in by_run or run[1:] == origin[1:]:
                    continue
                # A traced, confirmed successor identifies this exact expanded run.
                step = workflow_address(row)
                if (step, key) in scheduled_links:
                    links[run[1:]].append((step, key, run))
        for mappings in links.values():
            destinations = {run for _, _, run in mappings}
            if len(destinations) != 1:
                continue  # One dependency cannot establish multiple copies of the same run.
            proved_links.update((step, key) for step, key, _ in mappings)
            new = destinations - scheduled_runs
            scheduled_runs.update(new)
            pending_runs.extend(new)

    unrepresented = set(scheduled_jobs) - {run[1] for run in scheduled_runs}
    selections = {'scheduled': [row for row in batch_rows if occurrence(row) in scheduled_runs]}
    selections.update((kind, [row for row in batch_rows if row['wf_kind'] == kind]) for kind in batch_kinds)

    calls = defaultdict(set)
    for edge in edges:
        origin, target = edge['from_unit'], edge['to_unit']
        if (edge['kind'] == 'call' and edge['target_state'] == 'present'
                and 'literal' in fields(edge['resolution']) and is_unit(origin) and is_unit(target)):
            calls[origin].add(target)

    def day(row):
        value = row.get('day_offset', '')
        return int(value) if re.fullmatch(r'[+-]?[0-9]+', value) else None

    groups = {}
    for kind, selected in selections.items():
        if kind == 'scheduled' and not selected:
            groups[kind] = None
            continue
        units = {name for row in selected for name in (
            row['unit'], row['entry'] if kind != 'scheduled' else '',
            *fields(row['invokes']), *re.split(r'[/;]', row.get('proc_path', ''))
        ) if is_unit(name)}
        pending = list(units)
        while pending:
            origin = pending.pop()
            for target in calls.get(origin, ()):
                if call_keys is not None:
                    call_keys.add((origin, target, 'call'))
                if target not in units:
                    units.add(target)
                    pending.append(target)
        if unit_keys is not None:
            unit_keys.update(units)

        gates, derived_gates, represented_gates = set(), set(), set()
        conditional = unknown = 0
        for row in selected:
            job_run = occurrence(row)
            gate_types = register_list(row['gate_type'])
            types = set(gate_types)
            for slot, key in enumerate(register_list(row['gate_key'])):
                if kind == 'scheduled' and slot < len(gate_types) and gate_types[slot] == 'CROSS-DAY':
                    continue  # Recompute this scheduled gate only from a proved link.
                if key:
                    gates.add((job_run, key))
            conditional += bool(types & {'IF', 'COND'})
            wait = row['external_wait'].strip()
            wait_unknown = wait.lower() in ('', 'unknown', 'candidate')
            if not wait_unknown and wait.lower() not in ('no', '-'):
                wait_gate = (job_run, 'wait', wait)
                derived_gates.add(wait_gate)
                if 'WAIT' in types:
                    represented_gates.add(wait_gate)
            start_day = day(row)
            links = register_list(row['successor'])
            day_unknown = not links
            for key in links:
                if key == 'END':
                    continue
                if kind == 'scheduled' and (workflow_address(row), key) not in proved_links:
                    day_unknown = True
                    continue
                successor = by_step.get(key)
                end_day = day(successor) if successor is not None else None
                if start_day is None or end_day is None or occurrence(successor) not in by_run:
                    day_unknown = True
                elif start_day != end_day:
                    day_gate = (job_run, 'cross-day', occurrence(successor))
                    derived_gates.add(day_gate)
                    if kind != 'scheduled' and 'CROSS-DAY' in types:
                        represented_gates.add(day_gate)
            unknown += wait_unknown or day_unknown
        gate_floor = len(gates) + len(derived_gates - represented_gates)
        groups[kind] = len(units), len(selected), gate_floor, conditional, unknown
    return groups, unrepresented


def citation_chain(value, separator):
    """Split after line ranges, not on separator characters inside paths."""
    parts = re.split(r'(:[1-9][0-9]*(?:-[1-9][0-9]*)?(?:#[1-9][0-9]*)?)' + re.escape(separator), value)
    return [*(parts[i] + parts[i + 1] for i in range(0, len(parts) - 1, 2)), parts[-1]]


def register_citations(row, resolve):
    """Yield physical citations only; split a verified COPY site chain into its spans."""
    for column in ('evidence', 'sites'):
        for value in fields(row.get(column, '')):
            value = value.strip()
            if value.startswith('[') and value.endswith(']'):
                value = value[1:-1]
            chain = [resolve(part) for part in citation_chain(value, '@')]
            if all(chain):
                yield from chain


def rate(model, registers, *, coverage='standalone'):
    rows = []
    resolve = model.universe.evidence_locator
    endpoints = lineage_endpoints(model, registers.get('gaps.csv', ()))
    units = registers.get('units.csv', [])
    unit_register = 'units.csv' in registers
    unavailable = getattr(registers, 'unavailable', {})
    gaps = non_input_gap_rows(registers)
    store_gaps = model.variant_store_gap_ids(gaps)
    registered_edges = registers.get('call-edges.csv', ())
    edges = [row for row in registered_edges if row['sites'] and not model.variant_store_edge(row, store_gaps)]
    input_gaps = input_gap_rows(registers, diagnose=True)
    integrations = registers.get('integrations.csv', [])
    hits, examples, source_uses = technology(model)
    incomplete_technology = {technology_scope(model.sources[path]) for path, limits in model.analysis_gaps.items()
                             if 'technology-statement' in limits}
    def limited(kinds, side=None):
        return model.analysis_limits(kinds, side=side, gaps=gaps)

    inside_graph_limits = limited(REFERENCE_WORK_LIMITS, 'INSIDE')
    inside_graph_units = {key.split(':', 2)[2].partition('@')[0] for key in inside_graph_limits} & model.by_id.keys()
    catalogue_limits = limited(('catalogue-record',))
    source_query_limits = limited(('technology-statement',), 'INSIDE') if 'source' in incomplete_technology else {}
    dataset_union_limits = inside_graph_limits | limited(('catalogue-record', 'batch-dataflow'), 'INSIDE')
    query_limits = {
        1: inside_graph_limits,
        2: inside_graph_limits | limited(('cobol-essential',), 'INSIDE'),
        3: source_query_limits | limited(('sql-statement',), 'INSIDE'),
        4: inside_graph_limits,
        5: limited(('technology-statement',)),
        7: inside_graph_limits,
        8: limited(REFERENCE_WORK_LIMITS),
        10: catalogue_limits | limited(REFERENCE_WORK_LIMITS | {'batch-dataflow'}),
    }
    works = registers.get('workflows.csv', [])
    def rating_gap(gap, dimension):
        return dimension != 8 or gap['gap_id'] not in store_gaps

    inside_sources = {source.path: source for source in model.universe.inside()}
    inside_gaps = [gap for gap in gaps if unreadable_gap_path(gap) in inside_sources]
    unread_paths = inside_sources.keys() & model.universe.unreadable
    unread_paths |= {inside_sources[unreadable_gap_path(gap)].path for gap in inside_gaps}
    no_base = not any(source.text is not None for source in inside_sources.values())
    unknown_inventory = model.universe.unknown_inventory_entries
    attribution_gaps = model.universe.attribution_gaps
    attribution_sites = {site for locator in attribution_gaps.values() if (site := model.universe.evidence_locator(locator))}
    inventory_open = bool(unknown_inventory or attribution_gaps)
    inside_unreadable = bool(unread_paths) or no_base or bool(unknown_inventory)
    inside_incomplete = inside_unreadable or bool(attribution_gaps)

    # Model's inventory gives expected identities only. Score neither constructs nor runs the source graph.
    expected = {unit.id: (unit.source.path, unit.kind, unit.start) for unit in model.units}
    matched = [row for row in units if expected.get(row['unit_id']) ==
               (row['path'], row['unit_type'], number(row, 'line_start'))]
    identities_complete = unit_register and len(matched) == len(units) == len(expected)
    unknown_units = (inside_incomplete or not identities_complete
                     or any(number(row, 'active_lines') is None for row in matched))
    edge_register = 'call-edges.csv' in registers
    unit_kinds = {row['unit_id']: row['unit_type'] for row in matched}
    closure_edges = []
    successors = defaultdict(set)
    jcl_units = {id_ for id_, kind in unit_kinds.items() if kind in ('job', 'proc')}
    unscoped_proc_invocations = jcl_units.intersection(getattr(registers, 'unassigned_proc_roots', ()))
    for row in edges:
        caller, target, kind = row['from_unit'], row['to_unit'], row['kind']
        if row['target_state'] != 'present' or caller not in unit_kinds or target not in unit_kinds:
            continue
        literal_invocation = kind in ('call', 'exec-pgm', 'exec-proc') and 'literal' in fields(row['resolution'])
        program_submission = (kind == 'submit-jcl' and unit_kinds[caller] == 'program'
                              and unit_kinds[target] == 'job' and site_established(row))
        if not (literal_invocation or program_submission):
            continue
        if kind in ('exec-pgm', 'exec-proc') and unit_kinds[caller] == 'proc':
            details = [text.strip().removeprefix(JCL_INVOCATION_ROOTS) for text in fields(row['label_reason'])
                       if text.lstrip().startswith(JCL_INVOCATION_ROOTS)]
            if details == ['none']:
                continue  # Only invocations outside the base established this edge.
            contexts = set(details[0].split()) if len(details) == 1 else set()
            if not contexts or not contexts <= jcl_units:
                # Without valid invocation roots, a lexical PROC edge cannot
                # show which entry selected its defaults and overrides.
                unscoped_proc_invocations.add(caller)
                continue
            for context in contexts:
                successors[context].add((target, kind))
        else:
            successors[caller].add((target, kind))
        closure_edges.append(row)

    def root_units(*kinds):
        return {row['unit_id'] for row in matched if set(fields(row['root_evidence'])).intersection(kinds)}

    def close(roots, kinds=('call', 'exec-pgm', 'exec-proc', 'submit-jcl')):
        reached = set(roots)
        queue = deque(sorted(roots))
        while queue:
            new = {target for target, kind in successors[queue.popleft()] if kind in kinds} - reached
            reached.update(new)
            queue.extend(sorted(new))
        return reached

    transaction_roots = root_units('confirmed-transaction')
    job_ids = {id_ for id_, kind in unit_kinds.items() if kind == 'job'}
    job_members = {id_: model.by_id[id_] for id_ in job_ids if not model.by_id[id_].host}
    claimed_scheduled = root_units('confirmed-scheduler') & job_ids
    cited_schedule = schedule_proof(model)
    scheduled_roots = {row['unit_id'] for row in matched if row['unit_id'] in claimed_scheduled
                       and (job := job_members.get(row['unit_id']))
                       and has_schedule_citation(row, job, resolve, cited_schedule)}
    scenarios = {
        'confirmed': close(transaction_roots | scheduled_roots, ('call', 'exec-pgm', 'exec-proc')),
        'documented': close(transaction_roots | scheduled_roots | root_units('documented-daily', 'documented-setup')),
        'every_job': close(transaction_roots | scheduled_roots | job_ids),
    }
    live = scenarios['documented']
    registered_live = {row['unit_id'] for row in matched if row['active'] == 'yes'}
    definer = 'app/csd/CARDDEMO.CSD'
    entry_edges = [row for row in edges if row['kind'] == 'entry'
                   and row['from_unit'].rsplit(':', 1)[0] == f'TRAN:{definer}' and definer in inside_sources]
    live_missing_edges = [row for row in edges if row['target_state'] in ('missing', 'unknown')
                          and site_established(row) and (row['from_unit'] in live or row in entry_edges)]
    source_missing = bool(live_missing_edges)
    partial = coverage == 'partial'

    def basis_for(n):
        if n in (1, 2, 4):
            return [*units, *closure_edges]
        if n == 6:
            batch = [row for row in works if row['wf_kind'] != 'online']
            participants = {id_ for row in batch for id_ in (row['entry'], row['unit'], *fields(row['invokes']))}
            invoked = close(participants)
            return [*batch, *(row for row in units if row['unit_id'] in invoked),
                    *(row for row in closure_edges if row['from_unit'] in invoked and row['kind'] == 'call')]
        if n == 7:
            return [*(row for row in integrations if row['type'] in ENDPOINT_TYPES), *live_missing_edges]
        if n == 8:
            return [row for row in edges if row['target_state'] != 'platform']
        if n == 9:
            return [*(row for row in integrations if row['type'] == 'shared-database-object'),
                    *(row for row in units if row['db_refs']), *live_missing_edges]
        if n == 10:
            return [*(row for row in integrations if row['type'] == 'shared-dataset'),
                    *(row for row in units if row['dsn_refs'])]
        return []

    dependencies = {
        1: ('units.csv', 'call-edges.csv'), 2: ('units.csv', 'call-edges.csv'), 3: (),
        4: ('units.csv', 'call-edges.csv'), 5: (), 6: ('workflows.csv', 'units.csv', 'call-edges.csv'),
        7: ('integrations.csv', 'call-edges.csv', 'units.csv'), 8: ('call-edges.csv', 'units.csv'),
        9: ('integrations.csv', 'call-edges.csv', 'units.csv'), 10: ('integrations.csv', 'units.csv'),
    }

    def result(n, low, high, raw, reason, query_evidence, *, label_basis, source_sites=(), basis=None, needs=None,
               detail_inputs=(), limitations=(), causes=()):
        name, weight = DIMENSIONS[n - 1]
        contributors = basis_for(n) if basis is None else list(basis)
        known_limits = set(limit for row in contributors for limit in fields(row.get('gap_id', '')))
        analysis_open = query_limits.get(n, {})
        if n in (1, 2, 4, 7, 8, 10):
            analysis_open = analysis_open | model.analysis_limits(('copy-expansion',), side=None if n >= 8 else 'INSIDE')
        if analysis_open:
            if n != 1 and (n != 5 or source_query_limits):
                high = 4
            limitations = [*limitations, *(gap for gap in gaps if gap.get('gap_key') in analysis_open)]
            causes = (*causes, *(f'Incomplete analysis: {reason}' for reason in sorted(set(analysis_open.values()))))
            affected_counts = {
                7: ('confirmed_endpoints', 'candidate_endpoints'),
                8: ('neighbours', 'established_crossings', 'crossing_cycles',
                    'possible_crossings', 'possible_crossing_cycles'),
                10: ('shared_dataset_names',),
            }
            for key in affected_counts.get(n, ()):
                count = raw.get(key)
                if isinstance(count, int) and not key.startswith(('candidate_', 'possible_', 'definition_only_')):
                    raw[f'{key}_floor'] = count
                if key in raw:
                    raw[key] = 'unknown'
        known_limits.update(limit for row in limitations for limit in fields(row.get('gap_id', '')))
        missing = missing_score_inputs(registers, dependencies[n] if needs is None else needs)
        malformed = rating_field_issues(registers, n)
        gap_faults = [(gap, issues) for gap, issues in score_gap_limit_faults(registers, dimension=n, linked=known_limits)
                      if not is_input_gap(gap) and rating_gap(gap, n)]
        if gap_faults:
            malformed['gaps.csv'] = sorted({issue for _, issues in gap_faults for issue in issues})
        if missing or malformed or no_base or inventory_open or n == 10 and inside_unreadable:
            high = 4
        if n == 10 and inside_unreadable:
            known_limits.update(gap['gap_id'] for gap in inside_gaps)
        reasons = [str(cause) for cause in causes if cause]
        reasons.extend(cause for issues in malformed.values() for cause in issues)
        if no_base:
            reasons.append('No readable INSIDE evidence in the inventory')
        if unknown_inventory:
            reasons.append(INVENTORY_LIMIT)
        if attribution_gaps:
            reasons.append(VARIANT_ATTRIBUTION_LIMIT)
        if no_base or inventory_open:
            for key, value in raw.items():
                if not key.endswith('_floor') and value in (0, '0.0', 'none', 'no', 'not applicable'):
                    raw[key] = 'unknown'
            raw['evidence_coverage'] = 'unknown'
        if n == 10 and unread_paths:
            reasons.append('Unreadable INSIDE evidence may conceal dataset references')
        if low != high:
            if reason:
                reasons.append(reason)
            missing.update(missing_score_inputs(registers, ('gaps.csv',)))
        reasons.extend(missing.values())

        applicable = [gap for name, gap in input_gaps.items() if name in missing or name in detail_inputs]
        applicable.extend(gap for gap in gaps if rating_gap(gap, n) and GAP_ID.fullmatch(gap['gap_id']) and (
            any(gap is row for row, _ in gap_faults)
            or gap['gap_id'] in known_limits and (contains_dimension(gap, n) or gap in limitations
                                                  or n == 10 and gap in inside_gaps)
            or low != high and (gap.get('gap_key') in attribution_gaps or contains_dimension(gap, n))))
        gap_ids = sorted({gap['gap_id'] for gap in applicable})
        reason_text = '; '.join(dict.fromkeys(reasons))
        if low != high and not gap_ids:
            warn(f'Dimension {n}: no registered GAP ID for open bound ({reason_text})')
        if low == high and reason_text:
            raw['basis_limitation'] = reason_text.replace('; ', ' / ')
        label = weakest_label((*contributors, *applicable))
        if analysis_open or missing or no_base or inventory_open or low != high and not low:
            label = 'REQUIRES-SME'
        elif n == 2 and label == 'CONFIRMED':
            label = 'INFERRED'
        if label == 'REQUIRES-SME':
            if no_base or inventory_open:
                label_basis += '; the source inventory does not establish complete coverage'
            elif missing or malformed:
                label_basis += '; required register coverage is unavailable or unresolved'
            elif analysis_open:
                label_basis += '; static analysis could not complete the required checks'
            elif low != high:
                label_basis += '; the remaining uncertainty needs source or SME confirmation'
            else:
                label_basis += '; some contributing details still need verification'
        elif label == 'ASSUMED':
            label_basis += '; a contributing assumption is not backed by source'
        locators = {site for row in (*contributors, *applicable) for site in register_citations(row, resolve)}
        locators.update(site for value in source_sites if (site := resolve(value)))
        keys = {register_row_key(row, endpoints) for row in contributors} - {''}
        citations = [query_evidence, *sorted(locators | attribution_sites)]
        if keys:
            citations.append('Register lineage: ' + joined(sorted(keys)))
        rows.append(dict(number=n, name=name, weight=weight, rating_low=low, rating_high=high,
                         raw_metric=raw_pairs(raw), range_reason=reason_text if high != low else '',
                         method='script', label=label, label_reason=label_basis,
                         evidence=joined(filter(None, citations)), gap_id=joined(gap_ids)))

    def dim_gaps(n):
        return any(rating_gap(gap, n) and contains_dimension(gap, n) for gap in gaps)

    def sum_lines(selected):
        return sum(number(row, 'active_lines') or 0 for row in selected)

    def active_rows(scenario):
        return [row for row in matched if row['unit_id'] in scenarios[scenario]]

    def covered_lines(selected):
        return all(number(row, 'active_lines') is not None for row in selected)

    def show_total(value, complete, known=True):
        if complete:
            return value
        return f'>={value}' if known else 'unknown'

    # A nonempty edge register may still be partial: fan_out is the same producer's
    # distinct established non-platform destinations (excluding entry and return).
    registered_out = defaultdict(set)
    for row in edges:
        if row['kind'] not in ('entry', 'return-transid') and row['target_state'] != 'platform' and site_established(row):
            registered_out[row['from_unit']].add(row['to_unit'])
    incomplete_origins = {row['unit_id'] for row in matched if (number(row, 'fan_out') or 0)
                          > len(registered_out[row['unit_id']])}
    rejected_origins = {row['from_unit'] for row in registered_edges
                        if score_field_issues(registers, 'call-edges.csv', (*EDGE_SITE_FIELDS, 'to_unit', 'kind',
                                                                         'target_state', 'crosses_boundary'), row)}
    scenario_complete = {name: identities_complete and not no_base and not inventory_open and edge_register
                         and not ids & (inside_graph_units | incomplete_origins | unscoped_proc_invocations | rejected_origins)
                         and (name != 'documented' or live == registered_live)
                         for name, ids in scenarios.items()}
    unscoped_scenarios = {name: ids & unscoped_proc_invocations for name, ids in scenarios.items()
                          if ids & unscoped_proc_invocations}
    scenario_causes = tuple('call-edges.csv has unproved PROC invocation context for ' + name.replace('_', ' ')
                            + ': ' + ', '.join(sorted(ids)) for name, ids in unscoped_scenarios.items())
    selected_rows = {name: active_rows(name) for name in scenarios}
    scenario_lines = {name: sum_lines(selected) for name, selected in selected_rows.items()}
    scenario_line_complete = {name: scenario_complete[name] and covered_lines(selected)
                              for name, selected in selected_rows.items()}
    inventory_causes = []
    if unread_paths:
        inventory_causes.append('Unreadable INSIDE evidence: ' + ', '.join(sorted(unread_paths)))
    if unit_register and not identities_complete:
        inventory_causes.append('units.csv does not match expected INSIDE unit identities')
    if identities_complete and not covered_lines(matched):
        inventory_causes.append('units.csv has units with unknown active_lines')
    graph_causes = []
    if incomplete_origins:
        graph_causes.append('call-edges.csv does not cover the registered fan-out for ' + ', '.join(sorted(incomplete_origins)))
    if rejected_origins & unit_kinds.keys():
        graph_causes.append('call-edges.csv has rejected evidence from ' + ', '.join(sorted(rejected_origins & unit_kinds.keys())))
    if live != registered_live:
        graph_causes.append('Documented closure does not reproduce units.csv active flags')

    documented_rows = selected_rows['documented']
    support_sites = defaultdict(set)

    def support_at(path, *sites):
        if path in inside_sources:
            support_sites[path].update(sites)

    def add_cited_support(basis, roles):
        used = []
        for row in basis:
            cites_support = False
            for locator in register_citations(row, resolve):
                path = locator.rsplit(':', 1)[0]
                if path in inside_sources and inside_sources[path].role in roles:
                    support_at(path, locator)
                    cites_support = True
            if cites_support:
                used.append(row)
        return used

    support_edges = [row for row in entry_edges if row['to_unit'] in live and row['to_unit'] in transaction_roots]
    support_edges.extend(row for row in edges if row['from_unit'] in live and row['kind'] in ('submit-jcl', 'return-transid')
                         and row['target_state'] == 'present' and site_established(row))
    used_support_rows = add_cited_support(support_edges, {'CICS definition'})
    used_support_rows.extend(add_cited_support((row for row in works if row['wf_kind'] != 'online' and row['unit'] in live),
                                               {'control member'}))
    line_owners = getattr(registers, 'line_owners', {})
    support_scan_omissions = []
    for row in documented_rows:
        source = inside_sources[row['path']]
        if row['unit_type'] == 'program' and source.text is not None:
            # Expand only the COPYs of this active program to identify supporting members.
            # This is not activation, graph generation, or a data-operation binding pass.
            program = Unit(source, row['name'], 'program', 1, len(source.lines), model.lines[source.path])
            if not model.copies(program, scoped=True):
                support_scan_omissions.append(source.path)
                continue
            for path in program.support:
                support_at(path)
            for verb, names_, site in cics_data_operands(program.expanded, complete=not program.gaps):
                if verb in CICS_FILE_OPS:
                    providers = [item for item in model.file_defs.get((source.scope, names_[0]), ())
                                 if item[2] and item[0]]
                    if len(providers) == 1:
                        _, definition, _ = providers[0]
                        support_at(definition.path, site.site)
                else:
                    definitions_ = model.map_defs.get((source.scope, *names_), ())
                    if len(definitions_) == 1:
                        definition, = definitions_
                        support_at(definition.path, definition.site, site.site)
                        providers = {locator.rsplit(':', 1)[0]: locator for locator, installed in definition.csd_sites if installed}
                        if len(providers) == 1:
                            path, locator = next(iter(providers.items()))
                            support_at(path, locator)
        if row['unit_type'] == 'job':
            if owner := line_owners.get(row['unit_id']):
                support_scan_omissions.append(f'{row["unit_id"]} shares generated source with {owner}')
                continue
            # Read the measured deck, not the surrounding COBOL if its owner could not be verified.
            for card in jcl_cards(model.by_id[row['unit_id']].lines):
                if card.op != 'DD' or card.name not in ('SYSIN', 'SYSTSIN'):
                    continue
                arguments = params(card.args)
                dsn = arguments.get('DSN', arguments.get('DSNAME', '')).strip('\'"')
                member = re.fullmatch(rf'[A-Z0-9.$#@-]+\(({NAME})\)', dsn)
                if member:
                    candidates = [item for item in model.index['control member', member[1]] if item.side == 'INSIDE']
                    if len(candidates) == 1:
                        support_at(candidates[0].path, card.site.site)

    unverified_paths = model.universe.unverified_inventory_paths
    unverified_sides = {model.sources[path].side for path in unverified_paths}
    physical_paths = {source.path for source in model.universe.sources
                      if '!' not in source.path and source.path not in unverified_paths}
    unattributed = model.universe.unattributed_paths
    unattributed_files = physical_paths.intersection(unattributed)
    attribution = Counter(model.sources[path].side for path in physical_paths - unattributed_files)
    support_roles = ('copybook', 'map', 'CICS definition', 'control member')
    read_support = [source for source in inside_sources.values() if source.role in support_roles]
    support_complete = (scenario_complete['documented']
                        and not model.analysis_limits(('copy-expansion',), side='INSIDE')
                        and all(inside_sources[row['path']].text is not None for row in documented_rows)
                        and (not transaction_roots or edge_register))
    control_usage_known = ('workflows.csv' in registers or not any(row['unit_type'] == 'proc' for row in documented_rows)
                           or all(source.role != 'control member' or source.path in support_sites for source in read_support))
    support_lines_complete = support_complete and control_usage_known and all(path in model.lines for path in support_sites)
    support_causes = [cause for row in documented_rows
                      for cause in score_field_issues(registers, 'units.csv', ('lines_counted_in',), row)]
    support_inputs = []
    if transaction_roots and not edge_register:
        support_causes.append('CICS support providers are incomplete: ' + unavailable.get('call-edges.csv', 'call-edges.csv not provided'))
        support_inputs.append('call-edges.csv')
    if not control_usage_known:
        support_causes.append('Active proc control members are unproved: ' + unavailable.get('workflows.csv', 'workflows.csv not provided'))
        support_inputs.append('workflows.csv')
    lower_lines = scenario_lines['confirmed']
    upper_lines = sum_lines(matched)
    documented_lines = scenario_lines['documented']
    total_support = sum(len(model.lines[path]) for path in support_sites if path in model.lines)
    doc_and_support_complete = scenario_line_complete['documented'] and support_lines_complete
    raw = {'inside_files': show_total(attribution['INSIDE'], not no_base and not inventory_open
                                      and 'INSIDE' not in unverified_sides),
           'outside_files': show_total(attribution['OUTSIDE'], bool(physical_paths) and not inventory_open
                                       and 'OUTSIDE' not in unverified_sides),
           'unattributed_files': show_total(len(unattributed_files), bool(physical_paths)
                                            and not unknown_inventory and not unverified_paths),
           'unattributed_archive_members': sum('!' in path for path in unattributed),
           'unattributed_paths': unattributed,
           'unreadable_inside': len(unread_paths),
           'all_unit_lines': show_total(upper_lines, not unknown_units, bool(matched)),
           'active_support_lines': show_total(total_support, support_lines_complete, bool(support_sites)),
           'documented_with_support_lines': show_total(documented_lines + total_support, doc_and_support_complete,
                                                       bool(documented_rows or support_sites)),
           'documented_unit_band': band(documented_lines, VOLUME_BANDS) if scenario_line_complete['documented'] else 'unknown',
           'documented_with_support_band': band(documented_lines + total_support, VOLUME_BANDS) if doc_and_support_complete else 'unknown'}
    if unknown_inventory:
        raw['unknown_inventory_entries'] = unknown_inventory
    for index, omission in enumerate(support_scan_omissions, 1):
        raw[f'support_scan_omission_{index}'] = omission
    for scenario in scenarios:
        registered_ids = {row['unit_id'] for row in selected_rows[scenario]}
        raw[f'{scenario}_units'] = show_total(len(scenarios[scenario]), scenario_complete[scenario],
                                             bool(registered_ids) or bool(job_ids) and scenario == 'every_job')
        raw[f'{scenario}_lines'] = show_total(scenario_lines[scenario], scenario_line_complete[scenario], bool(registered_ids))
    for role in support_roles:
        tag = LANGUAGES[role].lower().replace(' ', '_')
        members = [source for source in read_support if source.role == role]
        for state in ('active', 'inactive'):
            selected = [source for source in members if (source.path in support_sites) == (state == 'active')]
            membership_known = (support_complete and (role != 'control member' or control_usage_known)
                                or not members and not no_base)
            lines_known = membership_known and all(source.path in model.lines for source in selected)
            count = sum(len(model.lines[source.path]) for source in selected if source.path in model.lines)
            prefix = f'{state}_support_{tag}'
            raw[f'{prefix}_members'] = show_total(len(selected), membership_known, state == 'active' and bool(selected))
            raw[f'{prefix}_lines'] = show_total(count, lines_known, bool(selected) and (state == 'active' or membership_known))
    variant_changes = model.universe.variants()
    for state in ('added', 'different', 'unknown'):
        paths = [path for path, outcome in sorted(variant_changes.items()) if outcome == state]
        raw[f'variant_{state}_count'] = len(paths) if physical_paths else 'unknown'
        for index, path in enumerate(paths, 1):
            raw[f'variant_{state}_member_{index}'] = path
    support_citations = set().union(*support_sites.values())
    support_citations.update(f'{source.path}:1-{len(source.lines)}' for source in read_support if source.lines)
    low = band(lower_lines, VOLUME_BANDS)
    high = low if not unknown_units and band(upper_lines, VOLUME_BANDS) == low else 4
    result(1, low, high, raw, 'Confirmed-root floor and all-unit cap do not establish one volume band',
           joined(filter(None, ['compute_metrics.py rate: count distinct fixed-format support and attributed inventory paths',
                                'Sum units.csv active_lines by registered root and activity' if unit_register else ''])),
           label_basis='Confirmed roots and all measured units bound volume; documented runs indicate activity, not execution',
           source_sites=support_citations, basis=[*matched, *closure_edges, *used_support_rows],
           limitations=inside_gaps, causes=(*inventory_causes, *graph_causes, *scenario_causes, *support_causes),
           needs=('units.csv',) if high == low else ('units.csv', 'call-edges.csv'), detail_inputs=support_inputs)

    confirmed = selected_rows['confirmed']
    b_top = sum_lines(row for row in confirmed if (number(row, 'vg_floor') or 0) > 10)
    b_floor = 0 if unknown_units else pct(b_top, upper_lines) or 0
    numerator_complete = scenario_line_complete['confirmed'] and all(number(row, 'vg_floor') is not None for row in confirmed)
    raw = dict(a_floor=display_pct(0), b_floor=display_pct(b_floor),
               b_floor_numerator=show_total(b_top, numerator_complete, bool(confirmed)),
               b_floor_denominator=upper_lines if not unknown_units else 'unknown')
    for scenario, selected in selected_rows.items():
        for metric, column, cutoff in (('a', 'evg', 1), ('b', 'vg', 10)):
            known = scenario_line_complete[scenario] and all(number(row, column) is not None for row in selected)
            top = sum_lines(row for row in selected if (number(row, column) or 0) > cutoff)
            raw[f'{scenario}_{metric}'] = display_pct(pct(top, scenario_lines[scenario])) if known else 'unknown'
    result(2, band(b_floor / 2, FLOW_BANDS), 4, raw, 'No adequate compiler control-flow graph; essential complexity is an estimate',
           joined(filter(None, ['compute_metrics.py rate: confirmed roots and literal register closure; all INSIDE unit lines as upper denominator',
                                'units.csv vg, vg_floor, evg and active_lines' if unit_register else ''])),
           label_basis='Keyword and graph-reduction estimates describe control flow; only proven decision sites support the floor',
           basis=[*matched, *closure_edges], limitations=inside_gaps,
           causes=(*inventory_causes, *graph_causes, *scenario_causes))

    layout_citations = {site for key, site in source_uses.items()
                        if key in ('vsam', 'relational_sql', 'ims_store', 'hierarchical_segments')}
    low, raw = representation(model, source_uses, citations=layout_citations)
    if raw['code_page_evidence'] != 'none':
        raw['code_page_evidence'] = [site for value in raw['code_page_evidence'] if (site := resolve(value))] or 'not available'
    for key in ('indexed_file_layouts', 'alternate_index_layouts'):
        if raw[key] == 'none':
            continue
        verified_layouts = []
        for entry in raw[key]:
            detail, separator, spans = entry.rpartition('|evidence=')
            sites = [site for value in citation_chain(spans.removesuffix(')'), '|') if (site := resolve(value))]
            verified_layouts.append(f'{detail}{separator}{"|".join(sites) or "not available"})')
        raw[key] = verified_layouts
    if query_limits[3]:
        for key in ('store_count', 'flag_count', 'tables'):
            raw[f'{key}_floor'], raw[key] = raw[key], 'unknown'
        raw['stores'] = raw['stores'] if raw['stores'] != 'none' else 'unknown'
        raw['flags'] = raw['flags'] if raw['flags'] != 'none' else 'unknown'
    result(3, low, 4 if inside_unreadable else low, raw, 'Some INSIDE source could not be read' if inside_unreadable else '',
           'compute_metrics.py representation: INSIDE fixed-format declarations, EBCDIC paths and SORT operands; '
           f'typed technology operations and definitions checked with {QUERIES["vsam"]} / '
           f'{QUERIES["relational_sql"]} / {QUERIES["ims"]}',
           label_basis='Source declarations and control operands indicate data stores and representation flags, not deployed encoding',
           source_sites=layout_citations, limitations=inside_gaps,
           causes=tuple(cause for cause in inventory_causes if cause.startswith('Unreadable INSIDE')))

    # Follow only registered online paths. Submission is a transition to batch, even within an ONLINE component.
    handlers = transaction_roots & live
    entry_targets = {row['from_unit']: row['to_unit'] for row in entry_edges
                     if row['target_state'] == 'present' and site_established(row) and row['to_unit'] in handlers}
    online_successors = defaultdict(set)
    program_ids = {id_ for id_, (_, kind, _) in expected.items() if kind == 'program'}
    for row in edges:
        if (row['kind'] in ('call', 'xctl') and row['from_unit'] in program_ids and row['to_unit'] in program_ids
                and row['target_state'] == 'present' and site_established(row)):
            online_successors[row['from_unit']].add(row['to_unit'])
    online_paths = set(handlers)
    queue = deque(sorted(handlers))
    while queue:
        new = online_successors[queue.popleft()] - online_paths
        online_paths.update(new)
        queue.extend(sorted(new))
    online_edges = [row for row in edges if row['from_unit'] in online_paths and row['kind'] in ('call', 'xctl', 'return-transid')]
    transfer_rows = [row for row in online_edges if row['kind'] == 'xctl'
                     and row['to_unit'] in program_ids and row['target_state'] == 'present' and site_established(row)]
    transfers = {(row['from_unit'], row['to_unit']) for row in transfer_rows}
    online_work = [row for row in works if row['wf_kind'] == 'online' and row['unit'] in online_paths
                   and row['tran_current'].startswith(f'TRAN:{definer}:')]
    returns = [row for row in online_edges if row['kind'] == 'return-transid' and row['from_unit'] in handlers]
    stateful_edges = [row for row in returns if site_established(row)
                      and STATEFUL_RETURN in map(str.strip, fields(row['label_reason']))]
    stateful_rows = [row for row in online_work if row['unit'] in handlers and row['tran_next'].startswith('TRAN:')
                     and re.match(rf'^RETURN:\s*{NAME}(?:\s|\(|$)', row['state_passed'], re.I)
                     and not re.match(r'^RETURN:\s*(?:NO|NONE|UNKNOWN|N/A)\b', row['state_passed'], re.I)]
    stateful = bool(stateful_edges or stateful_rows)

    # A menu needs alternate targets at one screen state or one proven table lookup.
    # A lexical XCTL, even on an online path, does not by itself prove a menu.
    choices = defaultdict(list)
    registered_transfers = set()
    for row in online_work:
        if not row['state_passed'].upper().startswith('XCTL:'):
            continue
        origin = row['unit']
        destination = entry_targets.get(row['tran_next'])
        targets = {destination} if destination else set(fields(row['invokes']))
        matched_transfers = {(origin, target) for target in targets} & transfers
        if len(matched_transfers) != 1:
            continue
        transfer, = matched_transfers
        if row['screen'].lower() not in ('', '-', 'unknown') and row['state_key']:
            registered_transfers.add(transfer)
            key = row['wf_id'], origin, row['tran_current'], row['state_key'], row['screen']
            choices[key].append((row, transfer))
    menu_transitions = [row for options in choices.values() for row, _ in options]
    table_sites = defaultdict(set)
    for row in transfer_rows:
        sites = register_list(row['sites'])
        resolutions = register_list(row['resolution'])
        if len(sites) != len(resolutions):
            continue
        reasons = {reason.strip() for reason in fields(row['label_reason'])}
        for site, resolution in zip(sites, resolutions):
            if site and resolution == 'resolved' and MENU_TABLE_TRANSFER_SITE + site in reasons:
                table_sites[row['from_unit'], site].add(row['to_unit'])
    multiple_paths = (any(len({transfer for _, transfer in options}) > 1 for options in choices.values())
                      or any(len(targets) > 1 for targets in table_sites.values()))

    # A daily or scheduled root proves an independent batch workload. Distinct
    # entry handlers or an inter-program XCTL show online structure beyond a
    # small online entry; ordinary CALLs only affect its footprint. Setup,
    # unlisted jobs and online-triggered jobs do not prove batch leadership.
    operating_batch = (root_units('documented-daily') | scheduled_roots) & job_ids
    batch_steps = [row for row in edges if row['from_unit'] in job_ids and row['kind'] in ('exec-pgm', 'exec-proc')
                   and row['target_state'] in ('present', 'platform') and site_established(row)]
    online_open = (not edge_register or bool(handlers - set(entry_targets.values()))
                   or any(row['from_unit'] not in entry_targets for row in entry_edges)
                   or any(row['target_state'] in ('missing', 'unknown') or 'candidate' in fields(row['resolution'])
                          for row in online_edges) or bool(online_paths & (incomplete_origins | rejected_origins)))
    online_complete = not (inside_incomplete or online_open or not identities_complete)
    # A RETURN site without explicit stateless evidence leaves state transfer unresolved.
    stateful_open = not stateful and any(
        {STATELESS_RETURN_SITE + site for site in fields(row['sites'])}
        - {text.strip() for text in fields(row['label_reason'])} for row in returns)
    transfer_counts = Counter(origin for origin, _ in transfers)
    menu_open = not multiple_paths and any(transfer_counts[origin] > 1 for origin, _ in transfers - registered_transfers)
    if stateful or multiple_paths:
        low = 4
    elif not handlers:
        low = 0  # Unresolved online entries cannot prove leadership or close band 0.
    elif operating_batch:
        expanded_online = len(set(entry_targets.values())) > 1 or any(start != target for start, target in transfers)
        low = 2 if expanded_online else 1
    else:
        low = 3 if identities_complete and not inside_incomplete else 1
    classification_known = (online_complete and not stateful_open and not menu_open
                            and bool(handlers or operating_batch or batch_steps))
    online = [row for row in documented_rows if row['unit_id'] in online_paths]
    batch = [row for row in documented_rows if row['unit_id'] not in online_paths]
    # Shares describe established paths among registered active units, not hypothetical
    # runtime targets. Their denominator still needs all local unit rows and lines.
    population_known = (edge_register and not inside_incomplete and scenario_complete['documented']
                        and not (online_paths & incomplete_origins) and not (handlers - set(entry_targets.values()))
                        and (bool(handlers) or not entry_edges))
    lines_known = population_known and scenario_line_complete['documented']
    raw = dict(online_units=show_total(len(online), population_known, bool(online)),
               batch_units=len(batch) if population_known else 'unknown',
               online_lines=show_total(sum_lines(online), lines_known, bool(online)),
               batch_lines=show_total(sum_lines(batch), lines_known, bool(batch) and population_known),
               online_unit_share=display_pct(pct(len(online), len(documented_rows))) if population_known else 'unknown',
               online_line_share=display_pct(pct(sum_lines(online), documented_lines)) if lines_known else 'unknown',
               batch_unit_share=display_pct(pct(len(batch), len(documented_rows))) if population_known else 'unknown',
               batch_line_share=display_pct(pct(sum_lines(batch), documented_lines)) if lines_known else 'unknown',
               stateful='yes' if stateful else 'no' if online_complete and not stateful_open else 'unknown',
               multi_path='yes' if multiple_paths else 'no' if online_complete and not menu_open else 'unknown',
               confirmed_online_handlers=show_total(len(handlers), online_complete, bool(handlers)))
    online_gaps = {id_ for edge in (*entry_edges, *online_edges) if not site_established(edge) or edge['target_state'] != 'present'
                   for id_ in (*fields(edge['gap_id']), edge['to_unit'])}
    d4_limits = [gap for gap in gaps if gap['gap_id'] in online_gaps]
    d4_causes = [*inventory_causes, *graph_causes]
    if online_open:
        d4_causes.append('Registered online entries or transfers have an unproved target or path')
    if low < 4 and stateful_open:
        d4_causes.append('Registered handler RETURN sites do not establish whether a COMMAREA is passed')
    if low < 4 and menu_open:
        d4_causes.append('Registered XCTL targets may be alternatives, but a common screen or menu lookup is unproved')
    d4_needs = (*dependencies[4], 'workflows.csv') if low < 4 and (stateful_open or menu_open) else dependencies[4]
    execution_shape = []
    if stateful:
        execution_shape.append('handler RETURN with COMMAREA shows state transfer')
    if multiple_paths:
        execution_shape.append('registered XCTL alternatives show branching')
    if not execution_shape:
        execution_shape.append('online entries and batch roots indicate execution shape, without proving additional state or paths')
    result(4, low, low if classification_known else 4, raw,
           'Online or batch leadership, or the upper execution shape, is not established',
           'compute_metrics.py rate: registered enabled base entries, handler RETURN with TRANSID and COMMAREA, '
           'same-screen or common menu-table XCTL alternatives, and daily or scheduled job roots',
           label_basis='Static execution model: ' + ' and '.join(execution_shape),
           basis=[*matched, *batch_steps, *entry_edges, *online_edges, *stateful_rows, *menu_transitions],
           needs=d4_needs, limitations=[*inside_gaps, *d4_limits], causes=d4_causes)

    confirmed_layers = [key for key in ('generator_4gl', 'cics_commands', 'bms_maps', 'ims') if key in source_uses]
    product_sites = scheduler_product_sites(model)
    if product_sites:
        confirmed_layers.append('scheduler_product')
    vendor_calls = defaultdict(set)
    vendor_names = {}
    program_definitions = set()
    vendor_name = re.compile(r'CEE[A-Z0-9]+')
    program_declaration = re.compile(rf'PROGRAM-ID\s*\.\s*({LITERAL}|{NAME})(?=\s|\.|$)')
    for source in model.universe.sources:
        if source.text is None or scheduler_document(source):
            continue
        adapter, lines = search_source(source, model.lines[source.path])
        if adapter.role not in ('program', 'copybook'):
            continue
        for statement in cobol_search_statements(lines):
            text = logical(statement).lstrip()
            if adapter.role == 'program' and (declaration := program_declaration.match(text)):
                token = declaration[1]
                program_definitions.add(literal_name(token) if token.startswith(('"', "'")) else token)
            if source.side == 'INSIDE' and source.role in ('program', 'copybook') and (call := CALL.match(text)):
                name_ = literal_name(call[1])
                if vendor_name.fullmatch(name_):
                    vendor_calls[name_].add(statement[0].through(statement[-1]))
                    vendor_names[name_] = source.publish_name(name_)
    source_less = vendor_calls.keys() - program_definitions
    low = band(len(confirmed_layers), (0, 1, 2, 4))
    high = 4 if inside_unreadable else band(len(confirmed_layers) + bool(source_less), (0, 1, 2, 4))
    raw = {'confirmed_layers': ','.join(confirmed_layers), 'vendor_runtime_or_layer': yes(bool(source_less)),
           'source_less_vendor_routines': len(source_less)}
    for i, name_ in enumerate(sorted(source_less), 1):
        raw[f'source_less_vendor_routine_{i}'] = vendor_names[name_]
    for key, scope_counts in hits.items():
        for scope, count in scope_counts.items():
            raw[f'{key}_{scope}_hits'] = (show_total(count, False, bool(count)) if scope in incomplete_technology else count)
            if site := resolve(examples.get((key, scope), '')):
                raw[f'{key}_{scope}_example'] = site
        raw[f'{key}_query'] = QUERIES[key]
        if key in source_uses and (site := resolve(source_uses[key])):
            raw[f'{key}_source_use_example'] = site
    layer_sites = product_sites.union(examples.values(), source_uses.values(), *(vendor_calls[name_] for name_ in source_less))
    result(5, low, high, raw, 'Source-less vendor routines may be part of the base language runtime; unreadable source, if any, limits coverage',
           'Python technology regexes in raw_metric over readable source, catalogue and OUTSIDE evidence; '
           'rated source hits require typed operations or definitions, which can also show use without a query match; '
           'scheduler_definitions checks explicit product markers on definitions that bind to base jobs; '
           'literal CEE CALL operands matched to complete COBOL PROGRAM-ID names across both sides, including archives',
           label_basis=('Source shows platform use, but source-less vendor calls may belong to the base runtime'
                        if source_less else 'Platform layers are counted only when commands or definitions show use'),
           source_sites=layer_sites, limitations=inside_gaps)

    workflow_rows = [row for row in works if row['wf_kind'] in ('documented-batch', 'submitted-batch', 'single-job')]
    by_step = {workflow_address(row): row for row in workflow_rows}
    scheduled_links = defaultdict(set)
    for row in workflow_rows:
        for successor, site in recorded_schedule_successors(row, by_step, job_members, resolve, cited_schedule):
            scheduled_links[workflow_address(row), successor].add(site)
    workflow_calls, workflow_units, proved_links = set(), set(), set()
    work, unrepresented_jobs = workflow_counts(workflow_rows, scheduled_jobs=scheduled_roots, scheduled_links=scheduled_links,
                                               edges=edges, call_keys=workflow_calls, unit_keys=workflow_units,
                                               proved_links=proved_links)
    raw = {}
    for kind, counts in work.items():
        prefix = kind.replace('-', '_')
        if counts is None or 'workflows.csv' not in registers:
            raw.update((f'{prefix}_{key}', 'unknown') for key in (
                'units', 'steps', 'gates', 'known_gate_floor', 'conditional_steps', 'unknown_wait_or_day_rows'))
            continue
        unit_count, steps, gate_floor, conditional, unknown = counts
        unit_fields = ('wf_kind', 'entry', 'unit', 'invokes', 'proc_path')
        gate_fields = ('wf_kind', 'occurrence', 'gate_key', 'gate_type', 'gate_condition', 'external_wait',
                       'day_offset', 'successor')
        units_known = not score_field_issues(registers, 'workflows.csv', unit_fields)
        gates_known = not score_field_issues(registers, 'workflows.csv', gate_fields)
        steps_known = not score_field_issues(registers, 'workflows.csv', ('wf_kind',))
        raw.update({f'{prefix}_units': unit_count if units_known else 'unknown',
                    f'{prefix}_steps': steps if steps_known else 'unknown',
                    f'{prefix}_gates': gate_floor if not unknown and gates_known else 'unknown',
                    f'{prefix}_known_gate_floor': gate_floor,
                    f'{prefix}_conditional_steps': conditional if gates_known else 'unknown',
                    f'{prefix}_unknown_wait_or_day_rows': unknown if gates_known else 'unknown'})
        if steps and 'call-edges.csv' not in registers:
            raw[f'{prefix}_unit_count_basis'] = 'lower bound without registered literal calls'
    scheduled = work['scheduled']
    low = max(band(value, stops) for value, stops in zip(scheduled[:3], (
        (5, 20, 75, 200), (25, 100, 500, 2000), (0, 3, 10, 25)))) if scheduled else 0
    work_reasons = []
    if not scheduled:
        work_reasons.append('No confirmed scheduled workflow could be established')
    if unrepresented_jobs:
        work_reasons.append('No unambiguous expanded occurrence for scheduled jobs: ' + ', '.join(sorted(unrepresented_jobs)))
    if untraced_jobs := claimed_scheduled - scheduled_roots:
        work_reasons.append('No valid scheduler citation for registered roots: ' + ', '.join(sorted(untraced_jobs)))
    if scheduled and scheduled[-1]:
        work_reasons.append('At least one scheduled wait, successor, or day link is unknown')
    if dim_gaps(6):
        work_reasons.append('Registered schedule or calendar limitations remain')
    workflow_units.update(scheduled_roots)
    work_basis = [*workflow_rows, *(row for row in units if row['unit_id'] in workflow_units),
                  *(row for row in edges if (row['from_unit'], row['to_unit'], row['kind']) in workflow_calls)]
    result(6, low, 4 if work_reasons or 'gaps.csv' not in registers else low, raw, '',
           joined(('units.csv confirmed-scheduler roots; workflows.csv expanded batch steps, gate keys by occurrence, '
                   'and successor addresses paired with scheduler citations; admitted literal INSIDE CALL closure',
                   *recorded_scheduler_searches(gaps))),
           label_basis=('Verified scheduler roots and expanded executions support the schedule measure' if scheduled else
                        'Manual run lists and generated submissions do not establish a confirmed schedule'),
           source_sites={site for link in proved_links for site in scheduled_links[link]},
           basis=work_basis, causes=work_reasons)

    confirmed_endpoints = {r['endpoint'] for r in integrations if r['type'] in ENDPOINT_TYPES and r['d7_scope'] == 'confirmed'}
    candidates = {r['endpoint'] for r in integrations if r['type'] in ENDPOINT_TYPES and r['d7_scope'] == 'candidate'} - confirmed_endpoints
    found = 'integrations.csv' in registers
    low = band(len(confirmed_endpoints), (1, 5, 15, 50))
    result(7, low, 4 if not found or 'gaps.csv' not in registers or source_missing or dim_gaps(7) else low,
           dict(confirmed_endpoints=len(confirmed_endpoints) if found else 'unknown',
                candidate_endpoints=len(candidates) if found else 'unknown'),
           'A missing integration input, source, or dataset producer/consumer can hide further endpoints',
           joined(filter(None, ['compute_metrics.py rate: count distinct allowed endpoint types with d7_scope=confirmed',
                                'Endpoint rows from integrations.csv' if found else '',
                                'D7 limitations from gaps.csv' if 'gaps.csv' in registers else ''])),
           label_basis=('Definitions support the endpoint floor; candidate targets lack a confirmed kind or owner' if candidates else
                        'Only definition-backed external endpoints enter the count; dataset gaps are not endpoints'))

    crossing = set()
    possible = set()
    peers = set()
    established_pairs = set()
    all_pairs = set()
    boundary_rows = []
    graph_rows = []

    for row in edges:
        origin, target = pair = row['from_unit'], row['to_unit']
        if (row['target_state'] == 'platform' or target.startswith('PLATFORM:')
                or score_field_issues(registers, 'call-edges.csv', ('crosses_boundary',), row)):
            continue
        graph_rows.append(row)
        established = site_established(row)
        all_pairs.add(pair)
        if established:
            established_pairs.add(pair)
        if row['crosses_boundary'] != 'yes':
            continue
        boundary_rows.append(row)
        if established:
            # Keep transactions distinct in the graph, but count their defining member as the peer.
            origin_side = edge_endpoint_side(origin, model)
            target_side = edge_endpoint_side(target, model, state=row['target_state'])
            peer = origin if origin_side == 'OUTSIDE' or target_side == 'INSIDE' else target
            peers.add(transaction_defining_path(peer) or peer.removeprefix('OUTSIDE:'))
            crossing.add(pair)
        else:
            possible.add(pair)
    possible -= crossing

    def crossing_components(pairs, boundary):
        membership = {}
        for group in components(pairs):
            identity = frozenset(group)
            membership.update((member, identity) for member in group)
        return {group for a, b in boundary if (group := membership.get(a)) is not None and b in group}

    established_cycles = crossing_components(established_pairs, crossing)
    combined_cycles = crossing_components(all_pairs, crossing | possible)
    cycle_count = len(established_cycles)
    # Possible edges can expand or merge established groups without increasing their count.
    maybe_cycles = len(combined_cycles - established_cycles)
    low = max(band(len(peers), (0, 1, 3, 6)), band(len(crossing), (0, 1, 5, 15)), 4 if cycle_count else 0)
    found_edges = 'call-edges.csv' in registers
    unknown_peers = any(row['peer_readiness'] == 'unknown' for row in boundary_rows)
    outside_sources = {source.path: source for source in model.universe.sources
                       if source.side == 'OUTSIDE' and source.path not in model.variant_store_paths}
    outside_gaps = [gap for gap in gaps if unreadable_gap_path(gap, 'OUTSIDE') in outside_sources]
    opaque_paths = outside_sources.keys() & model.universe.unreadable
    opaque_paths.update(source.path for source in outside_sources.values() if source.text is None
                        and (source.role == 'binary module' or is_compiled_module(source.path.rsplit('!', 1)[-1])))
    opaque_paths.update(outside_sources[unreadable_gap_path(gap, 'OUTSIDE')].path for gap in outside_gaps)
    result(8, low, 4 if (partial or not found_edges or 'gaps.csv' not in registers or source_missing or unknown_peers
                         or inside_unreadable or opaque_paths or possible or dim_gaps(8)) else low,
           dict(neighbours=len(peers) if found_edges else 'unknown', established_crossings=len(crossing) if found_edges else 'unknown',
                possible_crossings=len(possible) if found_edges else 'unknown', crossing_cycles=cycle_count if found_edges else 'unknown',
                possible_crossing_cycles=maybe_cycles if found_edges else 'unknown', opaque_outside_evidence=yes(bool(opaque_paths)),
                estate_coverage=coverage),
           'Missing or ambiguous peer source, a possible crossing, or incomplete estate coverage can change the band',
           'Python directed-pair and strongly-connected-component tests over registered non-platform edges, including returns; '
           'peer attribution and opaque-module checks over inventoried OUTSIDE files and ZIP members',
           label_basis='Established source bindings count as OUTSIDE crossings; possible bindings and opaque peers do not prove additional edges',
           basis=graph_rows, limitations=[*outside_gaps, *inside_gaps],
           causes=[f'Opaque OUTSIDE evidence: {path}' for path in sorted(opaque_paths)])

    db_rows = [row for row in integrations if row['type'] == 'shared-database-object']
    shared_db, shared_db_sites = set(), set()
    unresolved_db_rows = []
    db_owners = database_owner_paths(matched, model)
    for row in db_rows:
        identity = shared_database_key(row)
        covered = set()
        if identity:
            for index, inside_sites, outside_sites in registered_database_uses(row, db_owners, model):
                if outside_sites:
                    covered.add(index)
                    shared_db_sites.update(inside_sites | outside_sites)
        if covered:
            shared_db.add(identity)
        if not covered or any(peer != '-' and index not in covered
                              for index, peer in enumerate(register_list(row['outside_peers']))):
            warn(f'integrations.csv: {row["int_id"]}: aligned citations do not establish the same '
                 'database object use on both sides for every listed peer')
            unresolved_db_rows.append(row)
    db_units = [row for row in matched if row['db_refs']]
    open_db_units = [row for row in db_units if any(binding == 'symbolic' or state not in ('resolved', 'present', 'platform')
                     or site and not all(resolve(part) for part in citation_chain(site, '@'))
                     for _, state, binding, site in parse_refs(row['db_refs']))]
    db_open_sites = defaultdict(set)
    for facts in (model.database, *(facts for facts in model.database_copy_facts.values() if facts is not model.database)):
        for reason, sites in facts.open_sites.items():
            db_open_sites[reason].update(sites)
    db_coverage_open = bool(open_db_units or unresolved_db_rows or db_open_sites)
    db_causes = []
    if db_open_sites:
        db_causes.append('Database statements leave indirection or coverage unresolved: ' + ', '.join(sorted(db_open_sites)))
    if open_db_units:
        db_causes.append('Registered symbolic or unproved database references: ' + ', '.join(row['unit_id'] for row in open_db_units))
    if unresolved_db_rows:
        db_causes.append('Matching database use not established at aligned owner and peer citations: '
                         + ', '.join(row['int_id'] for row in unresolved_db_rows))
    low = band(len(shared_db), SHARED_BANDS)
    search_counts, search_evidence = recorded_database_searches(gaps)
    if not shared_db and not db_units and not db_rows and not all(value == 0 for value in search_counts.values()):
        db_causes.append('No recorded database search establishes absence')
    db_raw = dict(shared_database_objects=len(shared_db) if found and not db_coverage_open else 'unknown')
    for key, count in search_counts.items():
        db_raw[f'{key}_source_hits'] = count
        db_raw[f'{key}_query'] = QUERIES[key]
    if db_coverage_open:
        db_raw['shared_database_objects_floor'] = len(shared_db)
    if db_rows:
        search_evidence.insert(0, DATABASE_QUERY)
    result(9, low, 4 if (partial or not found or 'gaps.csv' not in registers or source_missing
                         or not identities_complete or any(not row['line_end'] for row in matched)
                         or db_causes or dim_gaps(9)) else low,
           db_raw,
           'Missing source or unresolved database objects can change the band',
           joined(('integrations.csv database identities and aligned use citations; units.csv db_refs; gaps.csv D9 limits',
                   *search_evidence)),
           label_basis='Traced uses on both sides enter the shared-object measure; recorded gaps can hide other uses',
           source_sites=shared_db_sites.union(*db_open_sites.values()), basis=[*db_rows, *db_units, *live_missing_edges],
           limitations=[*inside_gaps, *integration_reference_gaps(gaps, unresolved_db_rows)], causes=db_causes)

    dataset_rows = [row for row in integrations if row['type'] == 'shared-dataset']
    shared_dsn = [row for row in dataset_rows if dataset_name(row['endpoint'])]
    names_ = {dataset_name(row['endpoint']) for row in shared_dsn}
    dsn_join_issues = {row['int_id']: issues for row in dataset_rows if (issues := score_field_issues(
        registers, 'integrations.csv', ('owning_unit', 'outside_peers', 'gap_id'), row))}
    incomplete_peers = [row for row in shared_dsn if row['other_side_missing'] not in ('no', '-')
                        or any(GAP_ID.fullmatch(value) for column in ('owning_unit', 'outside_peers')
                               for value in register_list(row[column]))
                        or '' in row['outside_peers'].split(';')]
    proved, unproved = [], []
    for row in shared_dsn:
        handoff_state, identity = row['fragile_handoff'], row['int_id']
        if handoff_state in ('yes', 'proved') and identity not in dsn_join_issues:
            proved.append(identity)
        elif handoff_state not in ('no', '-'):
            unproved.append(identity)
    proved.sort()
    unproved.sort()
    handoff = 'unknown' if not found else 'proved' if proved else 'unproved' if unproved else 'no'

    dsn_units = [row for row in units if row['dsn_refs']]
    unit_dsn = {canonical for row in dsn_units for name_, _, binding, _ in parse_refs(row['dsn_refs'])
                if binding == 'literal' and (canonical := dataset_name(unquote(name_)))}
    catalogue = model.catalogue_names
    cics = {canonical for files in model.file_defs.values() for raw_name, source, _ in files
            if source.side == 'INSIDE' and source.role in ('CICS definition', 'job') and (canonical := dataset_name(raw_name))}
    references_only = sorted((catalogue | cics) - unit_dsn)
    has_unit_dsns = unit_register and not score_field_issues(registers, 'units.csv', ('dsn_refs',))
    raw = dict(shared_dataset_names=len(names_) if found else 'unknown',
               unit_dataset_names=len(unit_dsn) if has_unit_dsns else 'unknown',
               definition_only_names=len(references_only) if has_unit_dsns else 'unknown',
               dataset_names=len(catalogue | cics | unit_dsn) if has_unit_dsns else 'unknown', fragile_handoff=handoff)
    if dataset_union_limits or model.analysis_limits(('copy-expansion',), side='INSIDE'):
        raw['dataset_names_floor'] = len(catalogue | cics | unit_dsn)
        raw['dataset_names'] = raw['definition_only_names'] = 'unknown'
        if inside_graph_limits or limited(('batch-dataflow',), 'INSIDE'):
            raw['unit_dataset_names_floor'], raw['unit_dataset_names'] = len(unit_dsn), 'unknown'
    elif has_unit_dsns:
        raw.update((f'definition_only_literal_{i}', name_) for i, name_ in enumerate(references_only, 1))
        if unknown_units:
            raw['dataset_count_basis'] = ('Known union only',
                                          'Definition-only membership may change with complete unit references')
    for state, ids in (('proved', proved), ('unproved', unproved)):
        raw.update((f'{state}_handoff_{i}', id_) for i, id_ in enumerate(ids, 1))
    low = max(band(len(names_), SHARED_BANDS), 3 if proved else 0)
    # Each contributor retains its ID and gaps without duplicating every use's locator from integrations.csv.
    dsn_basis = [dict(row, evidence=next(register_citations(row, resolve), ''))
                 for row in (*shared_dsn, *dsn_units)]
    dsn_causes = sorted({issue for issues in dsn_join_issues.values() for issue in issues})
    if unproved:
        dsn_causes.append('Unproved fragile hand-offs: ' + ', '.join(unproved))
    result(10, low, 4 if (partial or not found or 'gaps.csv' not in registers or inside_unreadable
                          or incomplete_peers or dsn_causes or dim_gaps(10)) else low,
           raw, 'Unresolved hand-off, dataset definition, or other side can change the band',
           f'{CATALOGUE_QUERY} over readable INSIDE catalogue members; '
           'DEFINE FILE DSNAME operands from INSIDE CICS definitions and instream CICS decks; '
           'registered literal unit dsn_refs and shared-dataset integrations, normalized to the GDG base',
           label_basis='Matching literal dataset references indicate sharing, not observed runtime use',
           basis=dsn_basis, limitations=[*inside_gaps, *integration_reference_gaps(gaps, incomplete_peers)],
           causes=dsn_causes)
    return rows


ARTIFACT_TOPICS = {
    'scheduler definitions': r'\b(?:scheduler|scheduling)\s+definitions?\b|\bconfirmed schedules?\b',
    'transaction definitions': r'\btransactions?\s+(?:definitions?|mappings?)\b|\bCICS\s+definitions?\b',
    'calendars': r'\bcalendars?\b',
    'database definitions': r'\b(?:(?:database|db|table|schema|ims|db2)\s+definitions?|dclgen)\b',
    'DDL': r'\b(?:DDL|data definition language)\b',
}
DECISION_TOPICS = {
    'data code page': r'\b(?:code[ -]?page|ccsid)\b',
    'compiler level': r'\bcompiler\s+(?:level|release|version)\b',
    'numeric options': r'\bnumeric\s+options?\b',
    'scheduler': r'\b(?:scheduler|scheduling)\b',
    'calendar': r'\bcalendars?\b',
    'security manager': r'\bsecurity\s+manager\b',
}


def names_readiness(value, category):
    return any(int(match[1]) == category for token in register_list(value) if (match := readiness_token(token)))


def backlog_measure(backlog, category, *, database_present=False):
    artifact = category == 3
    topics = ARTIFACT_TOPICS if artifact else DECISION_TOPICS
    mandatory = set(topics)
    if artifact and not database_present:
        mandatory.difference_update(('database definitions', 'DDL'))
    kinds = ('artifact', 'required-artifact') if artifact else ('decision', 'platform-decision')
    values, contributors = {}, []
    for row in backlog:
        if row['kind'].lower() not in kinds or not names_readiness(row['affects'], category):
            continue
        item = row['item'].strip()
        matched = {name for name, pattern in topics.items() if re.search(pattern, item, re.I)}
        if artifact:
            matched &= mandatory
        elif not matched and item:
            # Readiness 6 includes recorded project-specific platform decisions
            # in addition to the required minimum topics.
            matched = {' '.join(item.casefold().split())}
        if matched:
            contributors.append(row)
        for name in matched:
            values[name] = values.get(name, True) and row['state'] == 'resolved'
    return values, sorted(mandatory - values.keys()), contributors


def recorded_database_searches(gaps):
    """Report recorded technology counts without rerunning searches for D9."""
    counts, evidence = {}, []
    for technology in ('relational_sql', 'ims'):
        prefix = f'Python 3 re.I {QUERIES[technology]} over comment-stripped logical statements in readable INSIDE app/ source => '
        records = {part for row in gaps if contains_dimension(row, 9) for part in fields(row['evidence'])
                   if part.startswith(prefix) and re.fullmatch(r'[0-9]{1,9} hits?', part[len(prefix):])}
        values = {int(part[len(prefix):].split()[0]) for part in records}
        counts[technology] = next(iter(values)) if len(values) == 1 else 'unknown'
        if len(values) == 1:
            evidence.extend(sorted(records))
    return counts, evidence


def recorded_scheduler_searches(gaps):
    """Return the scheduler searches that D6 gap rows record, each with its tool, scope, query and hits."""
    query = QUERIES['scheduler_product']
    searches = set()
    for row in gaps:
        if not contains_dimension(row, 6):
            continue
        parts = [part.strip() for part in fields(row['evidence'])]
        for scope, part in zip(['', *parts], parts):
            if query not in part or not re.search(r' => [0-9]{1,9} hits?$', part):
                continue
            # A row can give the tool and scope in the item before the query.
            searches.add(f'{scope}; {part}' if part.startswith(query) and scope.startswith('Python 3 re.I ') else part)
    return sorted(searches)


def has_inside_database(model, units, integrations, artifact_rows):
    resolve = model.universe.evidence_locator
    owners = {}
    for row in units:
        measured = model.by_id.get(row['unit_id'])
        if not measured or row['path'] != measured.source.path or measured.host:
            continue
        owners[row['unit_id']] = row['path']
        if any(state != 'platform' and (not site or all(resolve(part) for part in citation_chain(site, '@')))
               for _, state, _, site in parse_refs(row['db_refs'])):
            return True
    if any(inside for row in integrations if row['type'] == 'shared-database-object'
           for _, inside, _ in registered_database_uses(row, owners, model)):
        return True
    return any(row['state'] == 'resolved' and row['label'] in ('CONFIRMED', 'INFERRED')
               and any(re.search(ARTIFACT_TOPICS[topic], row['item'], re.I) for topic in ('database definitions', 'DDL'))
               and any(model.sources[locator_span(site)[0]].side == 'INSIDE' for site in register_citations(row, resolve))
               for row in artifact_rows)


def peer_has_known_readiness(value):
    if value == 'N/A':
        return True  # A readable member with no references.
    match = re.fullmatch(r'present=(N/A|[0-9]+/[0-9]+)\|static=(N/A|[0-9]+/[0-9]+)', value)
    if match is None:
        return False
    for ratio in match.groups():
        if ratio != 'N/A':
            top, bottom = ratio.split('/')
            if not (valid_count(top) and valid_count(bottom, minimum=1) and int(top) <= int(bottom)):
                return False
    return True


def valid_peer_readiness(value):
    return value in ('-', 'unknown') or peer_has_known_readiness(value)


def integration_reference_gaps(gaps, rows):
    references = {value for row in rows for column in ('owning_unit', 'outside_peers')
                  for value in register_list(row[column]) if GAP_ID.fullmatch(value)}
    return [gap for gap in gaps if gap['gap_id'] in references]


def shared_object_peers(row, model):
    """Yield the use positions and sources for present OUTSIDE peers."""
    if row['other_side_missing'] != 'no':
        return
    for index, peer in enumerate(register_list(row['outside_peers'])):
        side, _, path = peer.partition(':')
        source = model.sources.get(path)
        if (endpoint_kind(peer) == 'OUTSIDE' and source is not None and source.side == side
                and path not in model.universe.unreadable):
            yield index, source


def database_proof_facts(source, model):
    """Expand each cited COBOL program at most once using its own source scope."""
    cached = model.database_copy_facts
    if source.path not in cached:
        facts = model.database
        if ((member := database_member(source, model)) and member[0] == 'program'
                and next(copy_directives(member[1]), None) is not None):
            facts = DatabaseFacts()
            lines = [line for line in member[1] if not line.debug]
            program = Unit(source, source.name, 'program', 1, len(source.lines), lines)

            def limited(limit):
                # This bounds proof of a use, not the shared-object roster or other score inputs.
                facts.open_sites[str(limit)].add(limit.site.site if limit.site else f'{source.path}:1')

            if model.copies(program, scoped=True, on_limit=limited):
                scan_database_member(model, facts, source, program.expanded, on_limit=limited)
        cached[source.path] = facts
    return cached[source.path]


def database_use_sites(key, source, spans, model):
    """Return matching operation sites only if every fragment and COPY invocation is cited."""
    if not spans.get(source.path):
        return set()
    facts = database_proof_facts(source, model)
    # A source-shaped OUTSIDE peer can be in the context bucket without changing its attribution.
    uses = facts.uses[database_side(source, model)].get(key, {}).get(source.path, ())
    if not uses:
        return set()
    if key[0] == 'table':
        for scanned in (facts, model.database):
            for definitions in (scanned.definitions, scanned.unattributed_definitions):
                for kind in ('view', 'synonym', 'alias'):
                    for path, _ in definitions.get((kind, key[1]), ()):
                        definition = model.sources[path]
                        if (definition.scope, definition.side) == (source.scope, source.side):
                            return set()  # Same-scope indirection does not prove use of a table.

    def cited(site):
        path, first, last = locator_span(site)
        return any(start <= last and first <= end for start, end in spans.get(path, ()))

    return {site for chain in uses if all(map(cited, chain)) for site in chain}


def database_owner_paths(units, model):
    """Use reconciled source members, not generated jobs sharing their host's path."""
    owners = {}
    for row in units:
        unit = model.by_id.get(row['unit_id'])
        if (unit and not unit.host and (row['path'], row['unit_type'], number(row, 'line_start'))
                == (unit.source.path, unit.kind, unit.start)):
            owners[unit.id] = unit.source.path
    return owners


def registered_database_uses(row, owner_paths, model):
    """Trace the owning and OUTSIDE use within each aligned integration slot."""
    if row['label'] not in ('CONFIRMED', 'INFERRED') or not (key := shared_database_key(row)):
        return
    owners, slots, mechanisms, peers = (register_list(row[column]) for column in (
        'owning_unit', 'evidence', 'mechanism', 'outside_peers'))
    if not (len(owners) == len(slots) == len(mechanisms) == len(peers)):
        return
    peer_sources = dict(shared_object_peers(row, model))
    resolve = model.universe.evidence_locator
    for index, (owner, slot, mechanism) in enumerate(zip(owners, slots, mechanisms, strict=True)):
        if owner not in owner_paths or not mechanism.strip() or mechanism.strip() == '-':
            continue
        spans = defaultdict(set)
        for citation in slot.split(' | '):
            if site := resolve(citation.strip().removeprefix('[').removesuffix(']')):
                path, first, last = locator_span(site)
                spans[path].add((first, last))
        owner_source = model.sources[owner_paths[owner]]
        if inside := database_use_sites(key, owner_source, spans, model):
            peer = peer_sources.get(index)
            outside = database_use_sites(key, peer, spans, model) if peer else set()
            yield index, inside, outside


def shared_object_visible(row, model, database_owners):
    owner = row['owner'].strip().casefold()
    if owner in ('', '-', 'unknown', 'unresolved', 'n/a'):
        return False
    if row['type'] == 'shared-database-object':
        return any(outside for _, _, outside in registered_database_uses(row, database_owners, model))
    return any(shared_object_peers(row, model))


LABEL_STRENGTH = ('CONFIRMED', 'INFERRED', 'ASSUMED', 'REQUIRES-SME')
# Assessment registers are on neither side of the application boundary.
SCORE_INPUT_GAP_KEYS = {name: pregap('score-input', side=f'ASSESSMENT:{OUT.as_posix()}', name=name)
                        for name in INPUT_FIELDS}


def weakest_label(rows, *, default='INFERRED'):
    return max((row.get('label', '') for row in rows if row.get('label') in LABEL_STRENGTH),
               key=LABEL_STRENGTH.index, default=default)


def lineage_endpoints(model, gaps):
    """Return public endpoint identities established by source or the admitted gap roster."""
    return (set(model.by_id)
            | {source.key for source in model.sources.values()
               if source.side == 'OUTSIDE' and source.path not in model.variant_store_paths}
            | {transaction_endpoint(source, name) for (_, name), entries in model.trans.items()
               for source, *_ in entries}
            | {f'PLATFORM:{name}' for name in PLATFORM}
            | {row['gap_id'] for row in gaps
               if GAP_ID.fullmatch(row['gap_id']) and not model.variant_store_gap(row.get('gap_key', ''))})


def register_row_key(row, endpoints):
    if 'number' in row:
        return f'D{row["number"]}' if row['number'] in range(1, len(DIMENSIONS) + 1) else ''
    if 'from_unit' in row:
        origin, target, kind = row['from_unit'], row['to_unit'], row['kind']
        if (origin in endpoints and target in endpoints and kind in
                ('call', 'xctl', 'entry', 'exec-pgm', 'exec-proc', 'submit-jcl', 'return-transid')):
            return f'edge({origin} -> {target} / {kind})'
        return ''
    if 'wf_id' in row:
        workflow, step = row['wf_id'], row['step_order']
        return f'{workflow}/{step}' if WORKFLOW_ID.fullmatch(workflow) and re.fullmatch(STEP_ID, step) else ''
    for key, prefix in (('int_id', 'INT'), ('bl_id', 'BL'), ('dead_id', 'DEAD'), ('unit_id', 'UNIT'), ('gap_id', 'GAP')):
        if re.fullmatch(rf'{prefix}-[0-9]{{4,}}', row.get(key, '')):
            return row[key]
    return ''


def register_lineage(name, rows, endpoints):
    keys = sorted({register_row_key(row, endpoints) for row in rows} - {''})
    return f'Register lineage ({name}): {joined(keys)}' if keys else ''


def missing_score_inputs(registers, names):
    unavailable = getattr(registers, 'unavailable', {})
    return {name: unavailable.get(name) or f'{name} was not supplied to score'
            for name in names if name not in registers}


def input_gap_rows(registers, *, diagnose=False):
    """Return admitted ledger rows keyed by the missing score input basename."""
    missing = missing_score_inputs(registers, SCORE_INPUT_GAP_KEYS)
    if not missing:
        return {}
    if 'gaps.csv' in missing:
        if diagnose:
            warn('gaps.csv: gap ledger unavailable; supply the completed ledger via --read to link missing score inputs')
        return {}
    by_key = {row['gap_key']: row for row in registers['gaps.csv']
              if row.get('gap_key') and GAP_ID.fullmatch(row.get('gap_id', ''))}
    matches = {}
    for name in missing:
        key = SCORE_INPUT_GAP_KEYS[name]
        if key in by_key:
            matches[name] = by_key[key]
        elif diagnose:
            warn(f'{name}: register gap_key {key} in gaps.csv with an assigned GAP ID before publishing dependent results')
    return matches


def is_input_gap(row):
    return row.get('gap_key', '') in SCORE_INPUT_GAP_KEYS.values()


def non_input_gap_rows(registers):
    """Keep input-scoped rows out of generic evidence-limit matching."""
    return [row for row in registers.get('gaps.csv', ()) if not is_input_gap(row)]


class ReadinessCounts(list):
    """Six count pairs, with contributing rows and separate denominator blockers."""

    def __init__(self):
        super().__init__()
        self.basis = defaultdict(list)
        self.blockers = {}
        self.limits = {}


def registered_fan_out_bounds(registers, edges, unit_ids):
    """Distinct generator-grain targets; malformed rows cannot prove a deficit."""
    established, possible = defaultdict(set), defaultdict(set)
    unbound = Counter()
    for edge in edges:
        origin, target = edge['from_unit'], edge['to_unit']
        if (origin not in unit_ids or edge['kind'] in ('entry', 'return-transid')
                or edge['target_state'] == 'platform'):
            continue
        if site_established(edge):
            established[origin].add(target)
        elif score_field_issues(registers, 'call-edges.csv', EDGE_MEASURES, edge):
            if target:
                possible[origin].add(target)
            else:
                unbound[origin] += 1
    return {unit: (len(established[unit]), len(established[unit] | possible[unit]) + unbound[unit])
            for unit in unit_ids}


def readiness(registers, model):
    units = registers.get('units.csv', [])
    edges = registers.get('call-edges.csv', [])
    integrations = registers.get('integrations.csv', [])
    backlog = registers.get('backlog.csv', [])
    gaps = non_input_gap_rows(registers)
    input_gaps = input_gap_rows(registers)
    result = ReadinessCounts()
    basis = defaultdict(lambda: defaultdict(list))
    invalid = defaultdict(lambda: defaultdict(set))
    presence, static = {}, {}
    unattributed = set()

    def usable(category, name, row, *columns):
        issues = score_field_issues(registers, name, columns, row)
        if issues:
            invalid[category][name].update(issues)
        return not issues

    for edge in edges:
        origin = edge['from_unit']
        state = edge['target_state']
        if state == 'platform':
            continue
        transfer = edge['kind'] in ('call', 'xctl', 'return-transid')
        if not origin:
            usable(1, 'call-edges.csv', edge, 'from_unit')
            if transfer:
                usable(2, 'call-edges.csv', edge, 'from_unit')
            continue
        if not is_inside_origin(origin, model):
            if is_unit(origin) or (path := transaction_defining_path(origin)) and path not in model.sources:
                unattributed.add(origin)
            continue
        usable(1, 'call-edges.csv', edge, *EDGE_MEASURES)
        if transfer:
            usable(2, 'call-edges.csv', edge, *EDGE_MEASURES)
        if not edge['sites']:
            continue
        basis[1]['call-edges.csv'].append(edge)
        if state == 'unknown':
            for site in fields(edge['sites']):
                presence['unknown-target-site', site] = False
        else:
            target = ('target', edge['to_unit'])
            presence[target] = presence.get(target, False) or state == 'present'
        if transfer:
            basis[2]['call-edges.csv'].append(edge)
            for site, resolution in zip(fields(edge['sites']), fields(edge['resolution']), strict=True):
                key = 'transfer', site
                static[key] = static.get(key, True) and resolution in ('literal', 'resolved')
    for row in units:
        for category in (1, 2):
            usable(category, 'units.csv', row, 'path')
        has_presence = has_static = False
        for kind, column in (('copy', 'copy_refs'), ('dataset', 'dsn_refs')):
            known = usable(1, 'units.csv', row, column)
            if kind == 'dataset':
                usable(2, 'units.csv', row, column)
            if not known:
                continue
            for name, state, binding, _ in parse_refs(row[column]):
                if state == 'platform':
                    continue
                key = kind, name
                presence[key] = presence.get(key, False) or state in ('resolved', 'present')
                has_presence = True
                if kind == 'dataset':
                    static[key] = static.get(key, True) and binding == 'literal'
                    has_static = True
        known_db = usable(1, 'units.csv', row, 'db_refs')
        usable(2, 'units.csv', row, 'db_refs')
        tables, statements = database_ref_counts(row['db_refs']) if known_db else ({}, {})
        for table, present in tables.items():
            key = 'object', table
            presence[key] = presence.get(key, False) or present
        for site, resolved in statements.items():
            key = 'sql', site
            static[key] = static.get(key, True) and resolved
        if has_presence or tables:
            basis[1]['units.csv'].append(row)
        if has_static or statements:
            basis[2]['units.csv'].append(row)

    def applicable_backlog(category, kinds):
        for row in backlog:
            if (usable(category, 'backlog.csv', row, 'kind') and row['kind'] in kinds
                    and usable(category, 'backlog.csv', row, 'affects') and names_readiness(row['affects'], category)
                    and usable(category, 'backlog.csv', row, 'item', 'state')):
                yield row

    artifacts = list(applicable_backlog(3, ('artifact', 'required-artifact')))
    required, absent_artifacts, basis[3]['backlog.csv'] = backlog_measure(
        artifacts, 3, database_present=has_inside_database(model, units, integrations, artifacts))
    decisions, absent_decisions, basis[6]['backlog.csv'] = backlog_measure(
        applicable_backlog(6, ('decision', 'platform-decision')), 6)
    good = {'CONFIRMED', 'INFERRED'}
    signals = {}
    for row in backlog:
        if (usable(4, 'backlog.csv', row, 'kind') and row['kind'] == 'signal'
                and usable(4, 'backlog.csv', row, 'signal_type', 'unit_id', 'label', 'gap_id', 'occurrences', 'evidence')):
            key = row['signal_type'], row['unit_id']
            signals[key] = signals.get(key, True) and row['label'] in good
            basis[4]['backlog.csv'].append(row)
    confidence = list(signals.values())
    confidence_registers = ('units.csv', 'call-edges.csv', 'dead-code.csv', 'integrations.csv', 'workflows.csv')
    reference_columns = {'call-edges.csv': EDGE_MEASURES, 'workflows.csv': ('successor', 'gap_id'),
                         'integrations.csv': ('owning_unit', 'outside_peers', 'gap_id', 'evidence')}
    usable(4, 'workflows.csv', None, *WORKFLOW_ROW_FIELDS)  # Also accounts for excluded rows.
    for name in confidence_registers:
        columns = reference_columns.get(name, ())
        for row in registers.get(name, []):
            if name == 'dead-code.csv' and row['row_kind'] != 'finding':
                continue
            if (name == 'call-edges.csv' and row['from_unit'] and not is_inside_origin(row['from_unit'], model)
                    and is_inside_origin(row['to_unit'], model)):
                continue
            if usable(4, name, row, 'label', *columns):
                basis[4][name].append(row)
                confidence.append(row['label'] in good)
    shared_joins = ('owning_unit', 'outside_peers')
    visibility_inputs = ['integrations.csv']
    for row in integrations:
        if not usable(5, 'integrations.csv', row, 'type') or row['type'] not in SHARED_TYPES:
            continue
        if usable(5, 'integrations.csv', row, *shared_joins, 'owner', 'other_side_missing'):
            basis[5]['integrations.csv'].append(row)
        elif ('units.csv' not in visibility_inputs
              and score_field_issues(registers, 'integrations.csv', shared_joins, row, missing_roster='units.csv')):
            visibility_inputs.append('units.csv')
    database_owners = database_owner_paths(units, model)
    visibility = [shared_object_visible(row, model, database_owners) for row in basis[5]['integrations.csv']]

    unreadable, missing_units, has_source = reference_coverage(model, units, gaps)
    roster_gaps = {ident for row in units if row['path'] in unreadable or row['unit_id'] in missing_units
                   for ident in fields(row.get('gap_id', ''))}
    ref_blockers = []
    if unreadable:
        ref_blockers.append('Unreadable INSIDE reference evidence: ' + ', '.join(unreadable))
    if missing_units and 'units.csv' in registers:
        ref_blockers.append('units.csv does not cover the INSIDE unit inventory: ' + ', '.join(missing_units))
    if unattributed:
        ref_blockers.append('call-edges.csv has origins not reconciled to the evidence inventory: '
                            + ', '.join(sorted(unattributed)))
    if not has_source:
        ref_blockers.append('No INSIDE reference evidence in the inventory')

    edge_deficits = []
    if 'units.csv' in registers and 'call-edges.csv' in registers:
        fan_out = registered_fan_out_bounds(registers, edges, {row['unit_id'] for row in units})
        for row in units:
            known = usable(1, 'units.csv', row, 'fan_out')
            usable(2, 'units.csv', row, 'fan_out')
            reported = number(row, 'fan_out') if known else None
            if reported is None:
                continue
            minimum, maximum = fan_out[row['unit_id']]
            if not minimum <= reported <= maximum:
                checked = str(minimum) if minimum == maximum else f'{minimum}–{maximum}'
                edge_deficits.append(f'{row["unit_id"]} (units.csv {reported}, edge targets {checked})')
                result.basis['units.csv'].append(row)
    if edge_deficits:
        ref_blockers.append('call-edges.csv disagrees with registered fan-out (units.csv fan_out): '
                            + ', '.join(sorted(edge_deficits)))

    dependencies = (('units.csv', 'call-edges.csv'), ('units.csv', 'call-edges.csv'), ('backlog.csv',),
                    ('backlog.csv', *confidence_registers), visibility_inputs, ('backlog.csv',))
    values = (presence.values(), static.values(), required.values(), confidence, visibility, decisions.values())
    missing_topics = {3: (absent_artifacts, ARTIFACT_TOPICS), 6: (absent_decisions, DECISION_TOPICS)}
    attribution_gaps = model.universe.attribution_gaps
    attribution_limits = {gap['gap_id']: gap for gap in gaps if gap.get('gap_key') in attribution_gaps}
    for index, (measure, needed) in enumerate(zip(values, dependencies, strict=True), 1):
        missing = missing_score_inputs(registers, needed)
        bad_fields = invalid[index]
        blockers = [*missing.values(), *(cause for causes in bad_fields.values() for cause in sorted(causes))]
        if model.universe.unknown_inventory_entries:
            blockers.append(INVENTORY_LIMIT)
        limits = {input_gaps[name]['gap_id']: input_gaps[name] for name in missing if name in input_gaps}
        if attribution_gaps and index <= 5:
            blockers.append(VARIANT_ATTRIBUTION_LIMIT)
            limits.update(attribution_limits)
        for gap, issues in score_gap_limit_faults(registers, category=index):
            if is_input_gap(gap):
                continue
            limits[gap['gap_id']] = gap
            blockers.extend(cause for cause in issues if cause not in blockers)
        analysis_kinds = {1: REFERENCE_WORK_LIMITS | {'sql-statement', 'catalogue-record', 'batch-dataflow'},
                          2: REFERENCE_WORK_LIMITS | {'sql-statement', 'batch-dataflow'},
                          3: ('sql-statement', 'copy-expansion'),
                          5: REFERENCE_WORK_LIMITS | {'sql-statement', 'catalogue-record', 'batch-dataflow'}}
        analysis_limits = model.analysis_limits(analysis_kinds.get(index, ()),
                                                side=None if index == 5 else 'INSIDE', gaps=gaps)
        if analysis_limits:
            blockers.extend(f'Incomplete analysis: {reason}' for reason in sorted(set(analysis_limits.values())))
            limits.update((gap['gap_id'], gap) for gap in gaps if gap.get('gap_key') in analysis_limits)
        if index in (1, 2):
            blockers.extend(ref_blockers)
            for gap in gaps:
                ident = gap['gap_id']
                if (unreadable_gap_path(gap) in unreadable
                        or ident in roster_gaps and names_readiness(gap.get('limits_classifications', ''), index)):
                    limits[ident] = gap
        if index in missing_topics and not missing:
            absent, patterns = missing_topics[index]
            if absent:
                blockers.append('backlog.csv lacks applicable rows for ' + ', '.join(absent))
                for gap in gaps:
                    if (names_readiness(gap.get('limits_classifications', ''), index)
                            and any(re.search(patterns[topic], gap.get('item', ''), re.I) for topic in absent)):
                        limits[gap['gap_id']] = gap
        for name, rows in basis[index].items():
            result.basis[name].extend(rows)
        if blockers:
            blockers.extend(missing_score_inputs(registers, ('gaps.csv',)).values())
            result.blockers[index] = blockers
            result.limits[index] = [gap for ident, gap in sorted(limits.items()) if GAP_ID.fullmatch(ident)]
        elif index != 4:
            # A gap informs a known percentage only when a counted row links it
            # and it explains that category, not every other use of the row.
            references = {ident for rows in basis[index].values() for row in rows
                          for ident in fields(row.get('gap_id', ''))}
            result.basis['gaps.csv'].extend(gap for gap in gaps if gap['gap_id'] in references
                                           and names_readiness(gap.get('limits_classifications', ''), index))
        result.append((None, None) if blockers else (sum(measure), len(measure)))
    return result


def score_row(dimensions, readiness_counts, gaps, snapshot, run_date, *, model, coverage='standalone'):
    low = sum(row['weight'] * row['rating_low'] for row in dimensions) / 4
    high = sum(row['weight'] * row['rating_high'] for row in dimensions) / 4
    exact = sum(row['weight'] for row in dimensions if row['rating_low'] == row['rating_high'])
    row = dict(score_low=f'{low:.2f}', score_high=f'{high:.2f}', width=f'{high - low:.2f}',
               status='PROVISIONAL' if low != high or coverage == 'partial' else 'FINAL', evidence_assessed=f'{exact:.1f}')
    unknown = []
    percentages = []
    for i, (stem, (resolved, applicable)) in enumerate(zip(READINESS, readiness_counts, strict=True), 1):
        value = pct(resolved, applicable) if applicable else None
        if applicable is None:
            unknown.append(i)
        if value is not None:
            percentages.append(value)
        row[stem] = 'unknown' if applicable is None else display_pct(value)
        row[f'{stem}_resolved'] = '' if resolved is None else resolved
        row[f'{stem}_applicable'] = '' if applicable is None else applicable
    headline = min(percentages, default=None)
    readiness_band = ('Low' if headline is not None and headline < 60 else 'unknown' if unknown or headline is None
                      else 'Medium' if headline < 90 else 'High')
    gap_ids = {ident for dimension in dimensions if dimension['rating_low'] != dimension['rating_high']
               for ident in fields(dimension['gap_id']) if GAP_ID.fullmatch(ident)}
    basis = defaultdict(list, {name: list(rows) for name, rows in getattr(readiness_counts, 'basis', {}).items()})
    limits = getattr(readiness_counts, 'limits', {})
    reasons = ['Weighted rating bounds and minimum known readiness from the cited register rows']
    unknown_bases = ('source and definition references', 'call sites, SQL statements, and dataset names',
                     'required artifacts', 'labelled findings and signal types',
                     'shared objects and their owners', 'required platform decisions')
    for index in unknown:
        matching = [gap for gap in limits.get(index, ()) if GAP_ID.fullmatch(gap['gap_id'])]
        ids = sorted({gap['gap_id'] for gap in matching})
        cause = f'coverage of applicable {unknown_bases[index - 1]} could not be established'
        reasons.append(f'Readiness {index} ({READINESS[index - 1]}) unknown: {cause}'
                       + (f' ({", ".join(ids)})' if ids else ''))
        if not ids:
            warn(f'Readiness {index}: no registered GAP ID for unknown denominator ({cause})')
        gap_ids.update(ids)
        basis['gaps.csv'].extend(matching)
    basis['gaps.csv'].extend(gap for gap in gaps if gap['gap_id'] in gap_ids)
    basis['dimensions.csv'] = dimensions
    label = ('REQUIRES-SME' if unknown else weakest_label(row for rows in basis.values() for row in rows))
    endpoints = lineage_endpoints(model, gaps)
    evidence = ['compute_metrics.py score: weighted dimension bounds and minimum known readiness']
    evidence.extend(register_lineage(name, rows, endpoints) for name, rows in sorted(basis.items()))
    row.update(headline=f'{headline:.1f}' if headline is not None else 'unknown',
               headline_status='PROVISIONAL' if unknown else 'FINAL' if headline is not None else 'unknown',
               band=readiness_band, snapshot_id=snapshot, run_date=run_date, method='script',
               label=label, label_reason='; '.join(reasons), gap_id=joined(sorted(gap_ids)),
               evidence=joined(filter(None, evidence)))
    return row


class ScoreInputs(dict):
    """Registers with trustworthy identities and field-local validation diagnostics."""

    def __init__(self):
        super().__init__()
        self.unavailable = {}
        self.invalid_fields = {}
        self.line_owners = {}
        self.unassigned_proc_roots = set()
        self._issues = {}

    def admit(self, name, rows, issues, *, evidence_line_count=None):
        self[name] = rows
        if name == 'call-edges.csv':
            identity_fields = {'from_unit', 'to_unit', 'kind', 'target_state', 'crosses_boundary'}
            rejected = {id(issue.row) for issue in issues if identity_fields.intersection(issue.columns)}
            for row in rows:
                triples = tuple(zip(*(register_list(row[column]) for column in EDGE_SITE_FIELDS)))
                admitted = [triple for triple in triples if id(None) not in rejected and id(row) not in rejected
                            and not edge_site_faults(*triple, evidence_line_count)]
                if any(len(admitted) != len(register_list(row[column])) for column in EDGE_SITE_FIELDS):
                    # Pooled citations, RETURN annotations and PROC contexts cannot be assigned to surviving sites.
                    row['evidence'] = ''
                    retained = []
                    for value in register_list(row['label_reason']):
                        detail = value.strip()
                        if detail.startswith(JCL_INVOCATION_ROOTS):
                            if row['kind'] in ('exec-pgm', 'exec-proc'):
                                self.unassigned_proc_roots.update(
                                    root for root in detail.removeprefix(JCL_INVOCATION_ROOTS).split() if is_unit(root))
                        elif detail != STATEFUL_RETURN:
                            retained.append(value)
                    row['label_reason'] = joined(retained)
                for position, column in enumerate(EDGE_SITE_FIELDS):
                    row[column] = joined(triple[position] for triple in admitted)
        if not issues:
            return
        by_column = defaultdict(list)
        for issue in issues:
            warn(issue.message)
            for column in issue.columns:
                by_column[column].append(issue)
                preserve_positions = (name == 'call-edges.csv' and column in EDGE_SITE_FIELDS
                                      or name == 'integrations.csv' and column in ('owning_unit', 'outside_peers'))
                preserve_limits = name == 'gaps.csv' and column.startswith('limits_')
                joined_gaps = name == 'integrations.csv' and column == 'gap_id'
                if issue.row is not None and not (preserve_positions or preserve_limits or joined_gaps):
                    issue.row[column] = ''
        self._issues[name] = by_column
        self.invalid_fields[name] = frozenset(by_column)

    def field_issues(self, name, columns, row=None, *, missing_roster=None):
        """Return safe causes for fields used by a calculation, optionally at one row."""
        indexed = self._issues.get(name, {})
        return tuple(sorted({issue.summary or issue.message for column in columns for issue in indexed.get(column, ())
                             if (row is None or issue.row is None or issue.row is row)
                             and (missing_roster is None or issue.missing_roster == missing_roster)}))


def score_field_issues(registers, name, columns, row=None, *, missing_roster=None):
    return (registers.field_issues(name, columns, row, missing_roster=missing_roster)
            if isinstance(registers, ScoreInputs) else ())


EDGE_REFERENCES = ('from_unit', 'to_unit', 'gap_id')
EDGE_MEASURES = (*EDGE_REFERENCES, *EDGE_SITE_FIELDS, 'kind', 'target_state', 'crosses_boundary')
UNIT_ROSTER = ('path', 'unit_type', 'line_start', 'root_evidence')
RATING_FIELDS = {
    1: {'units.csv': (*UNIT_ROSTER, 'active_lines')},
    2: {'units.csv': (*UNIT_ROSTER, 'active', 'active_lines', 'vg', 'vg_floor', 'evg', 'fan_out'),
        'call-edges.csv': EDGE_MEASURES},
    4: {'units.csv': (*UNIT_ROSTER, 'active', 'active_lines', 'fan_out'), 'call-edges.csv': EDGE_MEASURES},
    5: {'units.csv': ('unit_type', 'root_evidence')},
    6: {'units.csv': ('unit_type', 'root_evidence'), 'call-edges.csv': EDGE_MEASURES,
        'workflows.csv': (*WORKFLOW_ROW_FIELDS, 'occurrence', 'gap_id',
                          'gate_key', 'gate_type', 'gate_condition', 'external_wait', 'day_offset', 'successor')},
    7: {'units.csv': ('active',), 'call-edges.csv': EDGE_MEASURES,
        'integrations.csv': ('type', 'endpoint', 'd7_scope')},
    8: {'units.csv': ('active',), 'call-edges.csv': (*EDGE_MEASURES, 'peer_readiness')},
    9: {'units.csv': ('active', 'db_refs'), 'call-edges.csv': EDGE_MEASURES,
        'integrations.csv': ('type',)},
    10: {'units.csv': ('dsn_refs',), 'integrations.csv': ('type', 'endpoint', 'other_side_missing', 'fragile_handoff')},
}


def rating_field_issues(registers, dimension):
    return {name: issues for name, columns in RATING_FIELDS.get(dimension, {}).items()
            if (issues := score_field_issues(registers, name, columns))}


def score_gap_limit_faults(registers, *, dimension=None, category=None, linked=()):
    """Keep an unreadable limit open without attributing it to a different gap."""
    faults = []
    measures = ('item', 'evidence', 'method', 'label', 'label_reason', 'band_effect',
                'limits_dimensions', 'limits_classifications')
    for gap in registers.get('gaps.csv', ()):
        issues = score_field_issues(registers, 'gaps.csv', measures, gap)
        if not issues:
            continue
        if dimension is not None:
            unread_limit = (score_field_issues(registers, 'gaps.csv', ('limits_dimensions',), gap)
                            or not gap['limits_dimensions']
                            and score_field_issues(registers, 'gaps.csv', ('band_effect',), gap))
            relevant = (contains_dimension(gap, dimension)
                        or unread_limit and (dimension >= 6 or gap['gap_id'] in linked))
        else:
            unread_limit = score_field_issues(registers, 'gaps.csv', ('limits_classifications',), gap)
            relevant = names_readiness(gap['limits_classifications'], category) or unread_limit
        if relevant:
            faults.append((gap, issues))
    return faults


def empty_register_reason(name, model, admitted):
    if model is None:
        return ''
    if name == 'units.csv' and model.units:
        return 'the evidence inventory contains units'
    if name in ('workflows.csv', 'call-edges.csv'):
        units = admitted.get('units.csv', [])
        if any('confirmed-transaction' in fields(row['root_evidence']) for row in units):
            return 'units.csv registers confirmed online roots'
        if name == 'workflows.csv':
            if any(row['unit_type'] == 'job' and (fields(row['root_evidence']) or valid_count(row['fan_out'], minimum=1))
                   for row in units):
                return 'units.csv registers batch roots or job invocations'
            if any(row['kind'] in ('exec-pgm', 'exec-proc') and is_unit(row['from_unit'])
                   or row['kind'] == 'entry' and row['from_unit'].rsplit(':', 1)[0] == 'TRAN:app/csd/CARDDEMO.CSD'
                   for row in admitted.get('call-edges.csv', [])):
                return 'call-edges.csv registers base online entries or batch invocations'
        if name == 'call-edges.csv' and (
                any(valid_count(row['fan_out'], minimum=1) or valid_count(row['fan_in'], minimum=1) for row in units)
                or any(row['invokes'] for row in admitted.get('workflows.csv', []))):
            return 'other registers establish calls or step invocations'
    if name == 'integrations.csv' and any(scope == 'base' for scope, _ in model.queue_defs):
        return 'an installed base queue establishes an endpoint'
    if name == 'gaps.csv':
        if model.universe.attribution_gaps:
            return 'application-like packages have unresolved attribution'
        if model.universe.unreadable or any(row.get('gap_id') for register in admitted if register != name
                                           for row in admitted[register]):
            return 'unreadable evidence or a register already establishes gaps'
    if name == 'backlog.csv' and model.units:
        return 'required artifact and platform decision rows are absent'
    return ''


def score_gap_links(name, rows, index, issues):
    """Use available first-pass measures without exporting interim identifiers."""
    ledger_missing = index is None
    reason = 'gaps.csv ledger unavailable' if ledger_missing else 'no GAP ID in gaps.csv for scoped key'
    index = index or {}

    def report(position, row, column):
        summary = f'{name}: {column}: {reason}' if ledger_missing else ''
        issues.append(RegisterIssue((column,), f'{name}: row {position}, {column}: {reason}', row, summary))

    for position, row in enumerate(rows, 2):
        value = row.get('to_unit', '')
        if scoped_gap_key(value):
            if value in index:
                row['to_unit'] = index[value]
            else:
                report(position, row, 'to_unit')
        ids = set()
        for value in register_list(row['gap_id']):
            if value in index:
                ids.add(index[value])
            elif scoped_gap_key(value):
                report(position, row, 'gap_id')
            else:
                ids.add(value)
        row['gap_id'] = joined(sorted(ids))


SCORE_REFERENCES = {
    'call-edges.csv': ('from_unit', 'to_unit'),
    'workflows.csv': ('entry', 'unit', 'invokes', 'proc_path', 'successor'),
    'integrations.csv': ('owning_unit', 'outside_peers'),
    'backlog.csv': ('unit_id',),
}


def score_register_joins(admitted, problems, model):
    """Resolve references after first-pass keys, without using unapproved CSVs."""
    roster_names = {'UNIT': 'units.csv', 'GAP': 'gaps.csv'}
    ids = {kind: {row[f'{kind.lower()}_id'] for row in admitted[name]} if name in admitted else None
           for kind, name in roster_names.items()}
    transactions = (None if model is None else
                    {transaction_endpoint(source, name) for (_, name), entries in model.trans.items()
                     for source, *_ in entries})
    admitted_units = set()
    if model is not None:
        for row in admitted.get('units.csv', ()):
            unit = model.by_id.get(row['unit_id'])
            if unit and (row['path'], row['unit_type'], number(row, 'line_start')) == (unit.source.path, unit.kind, unit.start):
                admitted_units.add(unit.id)

    def report(name, position, row, column, reason, *, shared_cause='', missing_roster=''):
        summary = f'{name}: {column}: {shared_cause}' if shared_cause else ''
        problems[name].append(RegisterIssue((column,), f'{name}: row {position}, {column}: {reason}',
                                            row, summary, missing_roster))

    def unresolved(value):
        kind = endpoint_kind(value)
        if kind in ids:
            if ids[kind] is None:
                return f'{kind} roster unavailable'
            if value not in ids[kind]:
                return f'dangling {kind} reference {value}'
        elif kind == 'OUTSIDE' and model is not None:
            source = model.sources.get(value.partition(':')[2])
            if source is None or source.side != 'OUTSIDE':
                return 'OUTSIDE reference has no matching OUTSIDE member in the evidence inventory'
        elif kind == 'TRAN' and transactions is not None and value not in transactions:
            return 'TRAN reference has no matching transaction definition in the evidence inventory'
        return ''

    aligned_unknowns = {'workflows.csv': ('gate_key', ('gate_condition',)),
                        'integrations.csv': ('owning_unit', INTEGRATION_UNKNOWNS)}
    for name in (*SCORE_REFERENCES, 'units.csv'):
        for position, row in enumerate(admitted.get(name, ()), 2):
            for column in (*SCORE_REFERENCES.get(name, ()), 'gap_id'):
                values = re.split(r'[/;]', row[column]) if column == 'proc_path' else register_list(row[column])
                for slot, value in enumerate(values, 1):
                    if reason := unresolved(value):
                        kind = endpoint_kind(value)
                        missing_roster = roster_names[kind] if ids.get(kind, ()) is None else ''
                        report(name, position, row, column, f'item {slot}: {reason}',
                               shared_cause=reason if missing_roster else '', missing_roster=missing_roster)
            if name == 'call-edges.csv':
                for column in ('from_unit', 'to_unit'):
                    value = row[column]
                    if model is not None and is_unit(value) and value in (ids['UNIT'] or ()) and value not in admitted_units:
                        report(name, position, row, column, 'UNIT reference does not identify an admitted member')
                if model is not None and row['target_state'] == 'present' and endpoint_kind(row['to_unit']) == 'OUTSIDE':
                    peer = model.sources.get(row['to_unit'].partition(':')[2])
                    if peer is not None and peer.role == 'binary module':
                        report(name, position, row, 'target_state', 'compiled-only target has no source member')
                origin = edge_endpoint_side(row['from_unit'], model)
                target = edge_endpoint_side(row['to_unit'], model, state=row['target_state'])
                platform = row['target_state'] == 'platform' or endpoint_kind(row['to_unit']) == 'PLATFORM'
                expected = 'no' if platform else yes(origin != target) if origin and target else ''
                if expected and row['crosses_boundary'] in ('yes', 'no') and row['crosses_boundary'] != expected:
                    report(name, position, row, 'crosses_boundary', 'stored crossing flag contradicts endpoint sides')
            if name in aligned_unknowns:
                key, columns = aligned_unknowns[name]
                arity = len(register_list(row[key]))
                gap_ids = {value for value in register_list(row['gap_id']) if GAP_ID.fullmatch(value)}
                if arity and gap_ids and not gap_ids.intersection(ids['GAP'] or ()):
                    for column in columns:
                        slots = row[column].split(';')
                        if len(slots) == arity and '' in slots:
                            if ids['GAP'] is None:
                                report(name, position, row, column, 'cannot validate unknown slot: GAP roster unavailable',
                                       shared_cause='cannot validate unknown slots: GAP roster unavailable',
                                       missing_roster='gaps.csv')
                            else:
                                report(name, position, row, column, 'unknown slot has no registered GAP ID')
            if name == 'integrations.csv':
                # Retain registered limitations even if another ID in the same list is invalid.
                row['gap_id'] = joined(value for value in register_list(row['gap_id']) if value in (ids['GAP'] or ()))

    signals = [(position, row) for position, row in enumerate(admitted.get('backlog.csv', ()), 2)
               if row['kind'] == 'signal' and row['signal_type'] in SIGNAL_TYPES and UNIT_ID.fullmatch(row['unit_id'])]
    signal_keys = ('signal_type', 'unit_id', 'label')
    signal_counts = Counter(tuple(row[column] for column in signal_keys) for _, row in signals)
    for position, row in signals:
        if signal_counts[tuple(row[column] for column in signal_keys)] > 1:
            report('backlog.csv', position, row, 'signal_type', 'duplicate signal type/unit/label key')

    name = 'workflows.csv'
    if name not in admitted:
        return
    rows = admitted[name]
    keys = Counter((row['wf_id'], row['step_order']) for row in rows)
    kinds = defaultdict(set)
    for row in rows:
        kinds[row['wf_id']].add(row['wf_kind'])
    for position, row in enumerate(rows, 2):
        if keys[row['wf_id'], row['step_order']] > 1:
            report(name, position, row, 'step_order', 'duplicate workflow step ID')
        if len(kinds[row['wf_id']]) > 1:
            report(name, position, row, 'wf_kind', 'workflow ID has conflicting kinds')
    rejected, roster_available = workflow_rejections(problems[name])
    recorded, admitted_destinations = set(), set()
    for row in rows:
        online = row['wf_kind'] == 'online'
        key = online, row['wf_id'], row['state_key'] if online else row['step_order']
        recorded.add(key)
        if roster_available and id(row) not in rejected:
            admitted_destinations.add(key)
    for position, row in enumerate(rows, 2):
        online = row['wf_kind'] == 'online'
        key_pattern = STATE_ID if online else STEP_ID
        for value in register_list(row['successor']):
            workflow, separator, key = value.partition('/')
            if not (separator and WORKFLOW_ID.fullmatch(workflow) and re.fullmatch(key_pattern, key)):
                continue
            destination = online, workflow, key
            if destination in admitted_destinations:
                continue
            if not roster_available:
                reason, shared = 'workflow successor roster unavailable', True
            elif destination in recorded:
                reason, shared = 'workflow successor refers to an unadmitted destination', True
            else:
                reason, shared = f'dangling workflow successor {value}', False
            report(name, position, row, 'successor', reason, shared_cause=reason if shared else '')


def score_line_owners(rows, issues, model):
    """Only a measured generated job and its enclosing registered program can share lines."""
    roster = {row['unit_id']: row for row in rows}
    owners = {}

    def matches_span(row, measured):
        return all(valid_count(row[column], minimum=1) and int(row[column]) == bound
                   for column, bound in (('line_start', measured.start), ('line_end', measured.end)))

    for position, row in enumerate(rows, 2):
        unit = model.by_id.get(row['unit_id']) if model is not None else None
        owner_id = row['lines_counted_in']
        if not owner_id and not (unit and unit.host):
            continue
        if owner_id and not UNIT_ID.fullmatch(owner_id):
            continue  # The row validator already diagnosed the malformed ID.
        owner = roster.get(owner_id)
        if not owner_id:
            reason = 'generated job has no line owner'
        elif owner is None:
            reason = f'line owner {owner_id} unavailable in units.csv'
        elif model is None:
            reason = 'measured generating unit unavailable'
        else:
            measured_owner = model.by_id.get(owner_id)
            if (unit and measured_owner and unit.host == owner_id and row['unit_type'] == unit.kind == 'job'
                    and owner['unit_type'] == measured_owner.kind == 'program' and not owner['lines_counted_in']
                    and row['path'] == owner['path'] == unit.source.path == measured_owner.source.path
                    and matches_span(row, unit) and matches_span(owner, measured_owner)
                    and measured_owner.start <= unit.start <= unit.end <= measured_owner.end):
                owners[row['unit_id']] = owner_id
                continue
            reason = f'{owner_id} is not the enclosing measured generator of this job'
        issues.append(RegisterIssue(('lines_counted_in',), f'units.csv: row {position}, lines_counted_in: {reason}', row))
    return owners


def workflow_rejections(issues):
    affected_rows = {id(issue.row) for issue in issues if any(column in WORKFLOW_ROW_FIELDS for column in issue.columns)}
    return affected_rows, id(None) not in affected_rows


def load_score_inputs(requested, model=None, *, universe=None):
    registers = ScoreInputs()
    admitted, problems = {}, {}
    evidence = universe if universe is not None else getattr(model, 'universe', None)

    @lru_cache(maxsize=MAX_REGISTER_ROWS)
    def evidence_line_count(path):
        source = evidence.by.get(path)
        return len(source.lines) if source is not None else 0

    for name in INPUT_FIELDS:
        try:
            if name not in requested:
                raise AssessmentError(f'Score input not authorized: {name}')
            issues = []
            admitted[name] = read_register(name, issues=issues,
                                           evidence_line_count=evidence_line_count if evidence is not None else None)
            problems[name] = issues
        except AssessmentError as exc:
            warn(str(exc))
            registers.unavailable[name] = str(exc)
    gaps = admitted.get('gaps.csv', ())
    if universe is not None:
        if 'gaps.csv' in admitted:
            gaps = admitted['gaps.csv'] = universe.restore_unreadable(gaps)
        model = registers.model = Model(universe)
    if model is not None and 'call-edges.csv' in admitted:
        # Older registers may still name variant-only stores. Exclude those rows
        # before reference checks so their field issues cannot limit a rating.
        name = 'call-edges.csv'
        store_gaps = model.variant_store_gap_ids(gaps)
        excluded = {id(row) for row in admitted[name] if model.variant_store_edge(row, store_gaps)}
        if excluded:
            admitted[name] = [row for row in admitted[name] if id(row) not in excluded]
            problems[name] = [issue for issue in problems[name] if id(issue.row) not in excluded]
    empty_reasons = {name: empty_register_reason(name, model, admitted)
                     for name, rows in admitted.items() if not rows}
    for name, reason in empty_reasons.items():
        if reason:
            message = f'{name}: header-only register; {reason}'
            warn(message)
            registers.unavailable[name] = message
            del admitted[name]
    index = ({row['gap_key']: row['gap_id'] for row in gaps if row['gap_key']}
             if 'gaps.csv' in admitted else None)
    for name in ('units.csv', 'call-edges.csv'):
        if name in admitted:
            score_gap_links(name, admitted[name], index, problems[name])
    score_register_joins(admitted, problems, model)
    if 'units.csv' in admitted:
        registers.line_owners = score_line_owners(admitted['units.csv'], problems['units.csv'], model)
    for name, rows in admitted.items():
        if name == 'workflows.csv':
            rejected, roster_available = workflow_rejections(problems[name])
            rows = [row for row in rows if roster_available and id(row) not in rejected]
        registers.admit(name, rows, problems[name],
                        evidence_line_count=evidence_line_count if evidence is not None else None)
    return registers


def run(args):
    """Publish authorized registers; callers serialize ownership and receipts on docs."""
    require_safe_filesystem()
    require_safe_publication()
    selected = args.write
    with ExitStack() as stack:
        try:
            directory = stack.enter_context(open_directory(OUT))
        except (AssessmentError, OSError) as exc:
            raise AssessmentError(f'Output directory blocked for {joined(selected)}: {OUT} ({type(exc).__name__})') from None
        targets = {}
        for name in selected:
            try:
                targets[name] = stack.enter_context(output_target(directory, name))
            except AssessmentError as exc:
                warn(str(exc))
            except OSError as exc:
                warn(f'{name}: cannot open destination for writing ({type(exc).__name__})')
        if not targets:
            return 1
        outputs, incomplete = prepare_outputs(args, tuple(targets))
        published = 0
        for name, target in targets.items():
            if name not in outputs:
                continue
            try:
                cleaned = publish_register(directory, name, target, outputs[name])
            except AssessmentError as exc:
                warn(str(exc))
            except (OSError, UnicodeError, csv.Error, ValueError) as exc:
                cause = getattr(exc, 'strerror', None) or type(exc).__name__
                warn(f'{name}: publication failed ({cause})')
            else:
                incomplete |= not cleaned
                print(f'published\t{name}', flush=True)
                published += 1
    return int(incomplete or published != len(selected))


def prepare_outputs(args, selected):
    universe = Universe.load(args.evidence)
    incomplete = False
    if args.mode == 'metrics':
        if universe.lost_roster_entries:
            locations = ', '.join(map(str, sorted(universe.lost_roster_entries)))
            raise AssessmentError(f'Metrics roster cannot be verified: unavailable --evidence list lines {locations}')
        gap_map = None
        if args.pass_number == 2:
            gaps = universe.restore_unreadable(read_register('gaps.csv'))
            gap_map = annotations(gaps)
            # A newly opaque member could eliminate a UNIT ID or hide generated jobs.
            unmapped = [source.path for source in universe.unreadable_sources
                        if source.path in universe.roster_evidence_paths
                        and pregap('unreadable', source=source, name=source.member_name) not in gap_map]
            if unmapped:
                for path in unmapped:
                    warn(f'{path}: listed roster evidence unavailable without a registered unreadable gap')
                raise AssessmentError('Metrics roster cannot be verified against the frozen inventory')
        model = Model(universe)
        outputs = collect_metrics(model)
        incomplete = report_analysis_gaps(model, gap_map)
        if gap_map is not None:
            gap_ids = {row['gap_id'] for row in gaps}
            if annotate_dead_classes(model, outputs['units.csv'], gap_ids):
                del outputs['units.csv']
                selected = tuple(name for name in selected if name != 'units.csv')
                incomplete = True
        try:
            report_cics_gaps(model, gap_map)
        except AssessmentError as exc:
            # Report the ledger failure without discarding outputs that map all their keys.
            warn(str(exc))
            incomplete = True
        if gap_map is not None:
            for name in selected:
                try:
                    map_gaps(outputs[name], gap_map)
                except AssessmentError as exc:
                    warn(f'{name}: {exc}')
                    del outputs[name]
                    continue
                if name == 'call-edges.csv':
                    outputs[name].sort(key=lambda row: (row['from_unit'], row['to_unit'], row['kind']))
    else:
        registers = load_score_inputs(args.read, universe=universe)
        model = registers.model
        dimensions = rate(model, registers)
        report_analysis_gaps(model, {gap['gap_key']: gap['gap_id'] for gap in registers.get('gaps.csv', ())})
        outputs = {'dimensions.csv': dimensions}
        if 'score.csv' in selected:
            outputs['score.csv'] = [score_row(dimensions, readiness(registers, model),
                                              registers.get('gaps.csv', []), args.snapshot, args.run_date, model=model)]
    return outputs, incomplete


def parse_cli(argv):
    parser = cli()
    options = {'--evidence', '--write'} | ({'--pass'} if argv[:1] == ['metrics']
                                           else {'--read', '--snapshot', '--run-date'})
    positions = defaultdict(list)
    unrecognized = []
    arguments = iter(enumerate(argv[1:], 2))
    for position, token in arguments:
        option, equals, _ = token.partition('=')
        if option not in options:
            unrecognized.append(position)
            continue
        positions[option].append(position)
        # Long options may take a separate value, including a negative number.
        if not equals and position < len(argv):
            value = argv[position]
            if not value.startswith('--') and value not in ('-h',):
                next(arguments)
    try:
        args, unknown = parser.parse_known_args(argv)
    except argparse.ArgumentError as exc:
        option = exc.argument_name
        if option in options:
            slots = ', '.join(map(str, positions[option]))
            cause = exc.__context__
            if isinstance(cause, argparse.ArgumentTypeError):
                reason = str(cause)  # Only the fixed validators for these options use this exception.
            elif exc.message == 'expected one argument':
                reason = 'missing value'
            else:
                reason = 'invalid value'
            parser.reject(f'{option} (argument {slots}): {reason}')
        required = 'the following arguments are required: '
        if exc.message.startswith(required):
            missing = [name for name in exc.message[len(required):].split(', ') if name in options]
            if missing:
                parser.reject('missing required option: ' + ', '.join(missing))
        parser.reject('command (argument 1): expected metrics or score')
    if unknown:
        position = unrecognized[0] if unrecognized else 2
        args.command_parser.reject(f'argument {position}: unrecognized option or extra argument')
    return args


def main():
    args = parse_cli(sys.argv[1:])
    try:
        return run(args)
    except AssessmentError as exc:
        warn(str(exc))
    except (OSError, UnicodeError, csv.Error, ValueError) as exc:
        warn(f'{args.mode} blocked: {type(exc).__name__}')
    return 1


if __name__ == '__main__':
    sys.exit(main())
