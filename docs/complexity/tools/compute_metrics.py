#!/usr/bin/env python3
"""Measure CardDemo source and rate it using complexity model v2.2.

Run at the repository root; the caller inventories evidence and authorizes
registers before invoking either command:

    python3 -B docs/complexity/tools/compute_metrics.py metrics --pass 1 \
        --evidence "$E" --write units.csv,paragraphs.csv,call-edges.csv
    python3 -B docs/complexity/tools/compute_metrics.py score --evidence "$E" \
        --read "$REG" --write dimensions.csv,score.csv --snapshot "$SNAP" \
        --run-date "$DATE"

Use --pass 2 only after gaps.csv and dead-code.csv are finished. ZIP evidence is
read in memory. No source, control deck, or vendor executable is run.

All adapters are static scripts. Count nonblank physical lines once: COBOL code
is columns 8–72, with * and / in column 7 marking comments; JCL omits //* and
instream control comments; BMS omits column-1 *; CSD/control omit column-1 *
and /* ... */ comments. COPY expands procedure text, not physical line totals.
Generated JCL belongs to its hosting program for line counts. COBOL flow uses
keyword decisions and contextual paragraph reachability, not a compiler CFG.
Essential complexity is approximate (including jumps to a performed range's
end); it never provides a rating floor. Source bindings do not prove execution.
CICS data bindings use same-build definitions (a CSD, or an archive's own file
table joined to its cluster catalogue) and conservative literal proof; metrics
prints scoped unresolved CICS keys, including sites with no unit row.
"""

import argparse
from collections import Counter, defaultdict, deque
import csv
from contextlib import ExitStack
from dataclasses import dataclass, field, replace
from datetime import date
import json
from pathlib import Path, PurePosixPath
import os
import re
import stat
import sys
from zipfile import BadZipFile, ZipFile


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
    'gaps.csv': 'gap_id gap_key item limits_dimensions limits_classifications band_effect'.split(),
    'workflows.csv': ('wf_id wf_kind entry unit invokes occurrence gate_key gate_type '
                      'external_wait day_offset label').split(),
    'integrations.csv': 'endpoint type d7_scope other_side_missing fragile_handoff owner outside_peers label'.split(),
    'dead-code.csv': 'row_kind class unit_id language unit_class classification label'.split(),
    'backlog.csv': 'item kind signal_type unit_id affects state label'.split(),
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


class AssessmentError(Exception):
    """A blocked input or unsafe operation; diagnostic text contains no records."""


def warn(message):
    print(message, file=sys.stderr)


def fields(value):
    return tuple(x for x in value.split(';') if x)


def joined(values):
    return ';'.join(str(value) for value in values)


def guarded(path, *, missing=False):
    """Reject links at every component and reject non-regular leaf files."""
    absolute = path.absolute()
    current = Path(absolute.anchor)
    for part in absolute.parts[1:-1]:
        if part == '..':
            raise AssessmentError(f'Unsafe path: {path}')
        current /= part
        if not stat.S_ISDIR(current.lstat().st_mode):
            raise AssessmentError(f'Unsafe directory: {current}')
    if absolute.name == '..':
        raise AssessmentError(f'Unsafe path: {path}')
    try:
        mode = absolute.lstat().st_mode
    except FileNotFoundError:
        if missing:
            return
        raise
    if not stat.S_ISREG(mode):
        raise AssessmentError(f'Not a regular file: {path}')


def open_regular(path, mode, **options):
    guarded(path, missing='w' in mode)

    def opener(name, flags):
        absolute = Path(name).absolute()
        with ExitStack() as stack:
            parent = os.open(absolute.anchor, os.O_RDONLY | os.O_DIRECTORY)
            stack.callback(os.close, parent)
            for part in absolute.parts[1:-1]:
                parent = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                stack.callback(os.close, parent)
            fd = os.open(absolute.name, (flags & ~os.O_TRUNC) | os.O_NOFOLLOW | os.O_NONBLOCK,
                         mode=0o666, dir_fd=parent)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise AssessmentError(f'Not a regular file: {path}')
            if flags & os.O_TRUNC:
                os.ftruncate(fd, 0)
        except BaseException:
            os.close(fd)
            raise
        return fd

    return open(path, mode, opener=opener, **options)


def names(value, allowed, *, empty=False):
    parts = value.split(',') if value else []
    if (not parts and not empty) or len(set(parts)) != len(parts) or set(parts) - allowed:
        raise AssessmentError('CSV list must contain distinct, permitted exact basenames')
    return parts


def read_register(name):
    try:
        with open_regular(OUT / name, 'r', encoding='utf-8', newline='') as stream:
            reader = csv.DictReader(stream, strict=True)
            header = reader.fieldnames or []
            if len(header) != len(set(header)) or set(INPUT_FIELDS[name]) - set(header):
                raise AssessmentError(f'Invalid header: {name}')
            rows = list(reader)
            if any(None in row or None in row.values() for row in rows):
                raise AssessmentError(f'Invalid row width: {name}')
            return rows
    except (OSError, UnicodeError, csv.Error) as exc:
        raise AssessmentError(f'Cannot read register {name}: {type(exc).__name__}') from None


def write_register(name, rows):
    with open_regular(OUT / name, 'w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, HEADERS[name] + COMMON, lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


@dataclass
class Source:
    path: str
    scope: str
    side: str
    role: str
    text: str | None
    language: str = ''

    @property
    def name(self):
        return PurePosixPath(self.path.rsplit('!', 1)[-1]).stem.upper()

    @property
    def key(self):
        return f'{self.side}:{self.path}'

    @property
    def lines(self):
        return self.text.splitlines() if self.text is not None else []


def safe_relative(value):
    return bool(value and not value.startswith('/') and '\\' not in value
                and not any(p in ('', '.', '..') for p in value.split('/'))
                and not any(ord(c) < 32 for c in value))


def attribute(path):
    p = PurePosixPath(path)
    parts = p.parts
    extension = p.suffix.lower()
    if extension == '.zip':
        return 'OUTSIDE', 'variant archive', path
    if parts[0] == 'app' and len(parts) > 2:
        if p.name == '.gitkeep':
            return 'INSIDE', 'placeholder', 'base'
        if parts[1] in ROLES:
            return 'INSIDE', ROLES[parts[1]], 'base'
        if extension in EXTENSIONS and any(x.lower() in ROLES for x in parts[2:-1]):
            return 'OUTSIDE', EXTENSIONS[extension], '/'.join(parts[:2])
        return 'INSIDE', 'unattributed', 'base'
    if parts[0] in ('diagrams',) or path == 'README.md':
        return 'OUTSIDE', 'lead', 'checkout'
    if path in ('LICENSE', 'NOTICE', 'CONTRIBUTING.md', 'CODE_OF_CONDUCT.md'):
        return 'OUTSIDE', 'governance', 'checkout'
    return 'OUTSIDE', EXTENSIONS.get(extension, 'unattributed'), 'checkout'


def decode(data, role):
    if role in ('data', 'placeholder') or b'\0' in data:
        return None
    return data.decode('utf-8-sig', errors='replace')


@dataclass
class Universe:
    sources: list[Source] = field(default_factory=list)
    unreadable: set[str] = field(default_factory=set)

    def add(self, path, scope, side, role, text):
        self.sources.append(Source(path, scope, side, role, text, LANGUAGES.get(role, '')))

    def archive(self, source_path):
        with open_regular(Path(source_path), 'rb') as stream, ZipFile(stream) as archive:
            seen = set()
            for info in sorted(archive.infolist(), key=lambda item: item.filename):
                member = info.filename
                if info.is_dir() or member.startswith('__MACOSX/'):
                    continue
                path = f'{source_path}!{member}'
                if (not safe_relative(member) or '!' in member or member in seen
                        or stat.S_ISLNK(info.external_attr >> 16)):
                    self.unreadable.add(source_path)
                    warn(f'Archive entry excluded: {source_path} (unsafe or duplicate member)')
                    continue
                seen.add(member)
                components = PurePosixPath(member)
                role = EXTENSIONS.get(components.suffix.lower(), 'unattributed')
                if (role == 'unattributed' and len(components.parts) > 2
                        and components.parts[0] in ('catalog', 'migrated_app')
                        and not components.name.startswith('.')):
                    role = ROLES.get(components.parent.name.lower(), role)
                if member.endswith(('/catlg/tpe/pct.lst', '/catlg/tpe/fct.lst')):
                    role = 'CICS definition'
                if role == 'unattributed' and 'catalog' in components.parts and 'listcat' in member.lower():
                    role = 'catalogue'
                if any(p.lower() in ('data', 'datasets', 'records') for p in components.parts[:-1]):
                    role = 'data'
                try:
                    text = decode(archive.read(info), role)
                except (OSError, RuntimeError, BadZipFile, NotImplementedError) as exc:
                    self.unreadable.add(path)
                    warn(f'Archive evidence unavailable: {path} ({type(exc).__name__})')
                    text = None
                self.add(path, source_path, 'OUTSIDE', role, text)

    @classmethod
    def load(cls, inventory):
        universe = cls()
        with open_regular(inventory, 'r', encoding='utf-8') as stream:
            paths = sorted(set(stream.read().splitlines()))
        for raw in paths:
            path = raw.removeprefix('./')
            if not safe_relative(path) or '!' in path:
                raise AssessmentError('Evidence inventory contains an invalid relative path')
            if path == '.git' or path.startswith('.git/') or path == str(OUT) or path.startswith(f'{OUT}/'):
                continue
            side, role, scope = attribute(path)
            text = None
            try:
                if role == 'variant archive':
                    universe.archive(path)
                elif role not in ('data', 'placeholder'):
                    with open_regular(Path(path), 'rb') as stream:
                        text = decode(stream.read(), role)
                    if role in LANGUAGES and text is None:
                        universe.unreadable.add(path)
                else:
                    guarded(Path(path))
            except (OSError, AssessmentError, BadZipFile) as exc:
                universe.unreadable.add(path)
                warn(f'Evidence unavailable: {path} ({type(exc).__name__})')
            universe.add(path, scope, side, role, text)
        return universe

    def inside(self):
        return (s for s in self.sources if s.side == 'INSIDE')

    def variants(self):
        base = {(s.role, s.name): s for s in self.inside()}
        compared = {'job', 'proc', 'program', 'copybook', 'map'}
        changes = {}
        for source in self.sources:
            if '!' not in source.path or source.role not in compared:
                continue
            member = source.path.split('!', 1)[1]
            if not member.startswith(('catalog/jcl/', 'catalog/proc/', 'migrated_app/')):
                continue
            original = base.get((source.role, source.name))
            normalized = [line.rstrip() for line in source.lines]
            if source.text is None or original is not None and original.text is None:
                changes[source.path] = 'unknown'
            elif original is None:
                changes[source.path] = 'added'
            elif normalized != [line.rstrip() for line in original.lines]:
                changes[source.path] = 'different'
        return changes


def cli():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest='mode', required=True)
    metrics = commands.add_parser('metrics')
    metrics.add_argument('--pass', dest='pass_number', type=int, choices=(1, 2), required=True)
    score = commands.add_parser('score')
    score.add_argument('--read', required=True)
    score.add_argument('--snapshot', required=True)
    score.add_argument('--run-date', required=True)
    for command in (metrics, score):
        command.add_argument('--evidence', required=True, type=Path)
        command.add_argument('--write', required=True)
    return parser


@dataclass(frozen=True)
class Line:
    path: str
    number: int
    text: str
    included_from: str = ''
    debug: bool = False

    @property
    def site(self):
        return f'{self.path}:{self.number}'

    @property
    def copy_sites(self):
        """COPY statements that brought this line in, outermost first; '@' joins them so a site stays one list item."""
        return tuple(filter(None, self.included_from.split('@')))

    def through(self, last):
        return self.site if self.number == last.number else f'{self.site}-{last.number}'


INLINE_COMMENT = re.compile(rf'{LITERAL}|\*>.*$')
COPY = re.compile(rf'\bCOPY\s+({LITERAL}|{NAME})(?=[\s.])(?:\s+REPLACING\s+(.*?))?\s*\.', re.I | re.S)
REPLACE = re.compile(rf'(==.*?==|{LITERAL}|\S+)\s+BY\s+(==.*?==|{LITERAL}|\S+)', re.I | re.S)
PROGRAM_ID = re.compile(rf'\bPROGRAM-ID\s*\.\s*[\'\"]?({NAME})', re.I)
PROCEDURE = re.compile(r'\bPROCEDURE\s+DIVISION\b[^.]*\.', re.I)
JCL_CARD = re.compile(r'^//(?:(?P<name>[\w@$#.-]+)\s+|\s+)(?P<op>[A-Z]+)(?:\s+(?P<args>.*))?$', re.I)
JCL_OPS = frozenset(('SET', 'JOB', 'EXEC', 'PROC', 'PEND', 'DD', 'JCLLIB', 'IF', 'ELSE', 'ENDIF', 'INCLUDE', 'OUTPUT', 'COMMAND', 'EXPORT'))
TOKEN = re.compile(rf'{LITERAL}|[+-]?\d+\.\d+|[A-Z0-9_$@#-]+|[^\s]', re.I)


def strip_quoted(text):
    return re.sub(LITERAL, lambda m: ' ' * len(m[0]), text)


def code_lines(source):
    role = source.role
    block = False
    for number, line in enumerate(source.lines, 1):
        debug = False
        if role in ('program', 'copybook'):
            indicator = line[6:7]
            if indicator in ('*', '/'):
                continue
            debug = indicator.upper() == 'D'
            line = INLINE_COMMENT.sub(lambda m: '' if m[0].startswith('*>') else m[0], line[7:72])
        elif role == 'map':
            if line.startswith('*'):
                continue
        elif role in ('CICS definition', 'control member', 'job', 'proc'):
            jcl = role in ('job', 'proc')
            if jcl and line.startswith('//'):
                if line.startswith('//*'):
                    continue
                line = line[:72]
            else:
                if line.startswith('*'):
                    continue
                if jcl and line.strip() in ('/*', '/*EOF'):
                    yield Line(source.path, number, line)
                    continue
                if block:
                    _, close, line = line.partition('*/')
                    if not close:
                        continue
                    block = False
                while '/*' in line:
                    left, _, right = line.partition('/*')
                    _, close, rest = right.partition('*/')
                    line = left + rest
                    if not close:
                        block = True
                        break
        if line.strip():
            yield Line(source.path, number, line, debug=debug)


def logical(lines):
    return '\n'.join(line.text for line in lines).upper()


@dataclass
class Card:
    name: str
    op: str
    args: str
    site: Line
    deck: list[Line] = field(default_factory=list)


def jcl_cards(lines):
    card = None
    instream = False
    for line in lines:
        text = line.text.rstrip().upper()
        if text in ('//', '/*', '/*EOF'):
            if card:
                yield card
                card = None
            instream = False
            continue
        match = JCL_CARD.match(text)
        if match and match['op'] in JCL_OPS:
            if card:
                yield card
            card = Card(match['name'] or '', match['op'], match['args'] or '', line)
            instream = card.op == 'DD' and card.args.startswith(('*', 'DATA'))
        elif text.startswith('//') and card:
            continuation = text[2:].strip()
            # An explicitly named operand on a continuation remains identifiable after stray text.
            boundary = ', ' if re.match(r'^(?:DSN|DSNAME)\s*=', continuation) and not card.args.endswith(',') else ' '
            card.args += boundary + continuation
            instream = card.op == 'DD' and card.args.startswith(('*', 'DATA'))
        elif instream and not text.startswith('/*'):
            card.deck.append(line)
    if card:
        yield card


def operands(text):
    """Split comma-delimited operands, keeping parenthesized/quoted groups."""
    start = depth = 0
    quote = ''
    for pos, token in enumerate(text):
        if quote:
            if token == quote:
                quote = ''
        elif token in "'\"":
            quote = token
        elif token == '(':
            depth += 1
        elif token == ')':
            depth = max(0, depth - 1)
        elif token == ',' and not depth:
            yield text[start:pos].strip()
            start = pos + 1
    if text[start:].strip():
        yield text[start:].strip()


def params(text):
    return {key.strip(): value.strip() for operand in operands(text)
            for key, mark, value in [operand.partition('=')] if mark}


def substitute(text, symbols):
    for _ in range(len(symbols) + 1):
        updated = re.sub(r'&([A-Z][A-Z0-9_]*)(\.)?',
                         lambda m: symbols.get(m[1], m[0]).strip("'\""), text)
        if updated == text:
            break
        text = updated
    return text


def execution(card):
    first = next(operands(card.args), '')
    if first.startswith('PGM='):
        return 'exec-pgm', first[4:].strip("'\"")
    return 'exec-proc', first.removeprefix('PROC=').strip("'\"")


def definitions(lines):
    text = logical(lines)
    starts = list(re.finditer(rf'(?<![\w-])DEFINE\s+(?P<kind>TRANSACTION|PROGRAM|MAPSET|FILE|TDQUEUE)\s*\(\s*(?P<name>{NAME})\s*\)',
                              strip_quoted(text)))
    for i, match in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
        body = text[match.end():end]
        start_site = lines[text.count('\n', 0, match.start())]
        operand_match = re.search(r'\bPROGRAM\s*\([^)]*\)', body) if match['kind'] == 'TRANSACTION' else None
        end_site = lines[text.count('\n', 0, match.end() + operand_match.end() - 1)] if operand_match else start_site
        yield match['kind'], match['name'], body, start_site, end_site


def generated_jobs(source, lines):
    """Yield each deck's source start separately from its literal lines."""
    data_item = rf'\s*(?:0?[1-9]|[1-4][0-9]|77)\s+{NAME}'
    item_start = re.compile(rf'{data_item}(?=\s|$)', re.I)
    value_declaration = re.compile(rf"""{data_item}\s+(?:[^'".]*\s+)?VALUE(?:\s+IS)?\s*""")
    current = []
    for index, line in enumerate(lines):
        literal = re.fullmatch(rf'\s*({LITERAL})\s*\.?\s*', line.text)
        if not literal:
            continue
        text = literal[1][1:-1]
        match = JCL_CARD.match(text)
        if match and match['op'] == 'JOB':
            start = line.number
            for previous in reversed(range(index)):
                candidate = lines[previous]
                if '.' in candidate.text:
                    break
                if item_start.match(candidate.text):
                    if value_declaration.fullmatch(logical(lines[previous:index])):
                        start = candidate.number
                    break
            current = [Line(source.path, line.number, text)]
        elif current:
            if text == '/*EOF':
                yield start, [*current, Line(source.path, line.number, text)]
                current = []
            elif text.startswith('//') and not text.startswith('//*'):
                current.append(Line(source.path, line.number, text))
    if current:
        yield start, current


def has_name(value):
    return bool(re.fullmatch(NAME, value))


def pregap(kind, *, source=None, name='', caller='', site=None, side='OUTSIDE'):
    if name:
        return f'KEY:{kind}:{source.key if source else side}:{name}'
    return f'KEY:{kind}:{caller}@{site.site}'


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
    copies: dict[str, str] = field(default_factory=dict)
    support: set[str] = field(default_factory=set)
    dsns: dict[str, tuple[str, str]] = field(default_factory=dict)
    db: set[str] = field(default_factory=set)
    gaps: set[str] = field(default_factory=set)
    expanded: list[Line] = field(default_factory=list)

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
    sites: set[tuple[str, int, str, str, str]] = field(default_factory=set)
    gaps: set[str] = field(default_factory=set)
    evidence: set[str] = field(default_factory=set)

    @property
    def established(self):
        return any(site[-1] != 'candidate' for site in self.sites)

    @property
    def literal(self):
        return any(site[-2:] == ('static', 'literal') for site in self.sites)


def manual_roots(source):
    if source is None:
        return [], []
    # README's job-purpose tables have two contiguous runs of bare member rows.
    tables = []
    rows = []
    for text in source.lines + ['']:
        match = re.match(r'^\s*\|\s*([A-Z][A-Z0-9]{2,7})\s*\|[^|]+\|', text)
        if match:
            rows.append(match[1])
        elif rows:
            tables.append(rows)
            rows = []
    tables = [rows for rows in tables if 'CLOSEFIL' in rows and 'OPENFIL' in rows]
    setup = next((rows for rows in tables if 'DEFGDGB' in rows), [])
    daily = next((rows for rows in tables if 'POSTTRAN' in rows), [])
    return setup, daily


COMPONENTS = {
    'ONLINE-NAV': 'CC00 CM00 CA00', 'ONLINE-ACCOUNT': 'CAVW CAUP',
    'ONLINE-CARD': 'CCLI CCDL CCUP CDV1', 'ONLINE-TRANSACTION': 'CT00 CT01 CT02 CB00',
    'ONLINE-REPORT': 'CR00', 'ONLINE-USER': 'CU00 CU01 CU02 CU03',
}
TRAN_COMPONENT = {name: group for group, names_ in COMPONENTS.items() for name in names_.split()}
COMMAND = re.compile(r'\bEXEC\s+CICS\s+(.*?)\bEND-EXEC\b', re.S)
CALL = re.compile(rf'\bCALL\s+({LITERAL}|{NAME})', re.I)
VALUE = re.compile(rf'(?m)^[ \t]*\d{{1,2}}\s+({NAME})\s+[^.]*?\bVALUE\s+(?:IS\s+)?({LITERAL})')
MOVE = re.compile(rf'\bMOVE\s+({LITERAL}|{NAME})\s+TO\s+({NAME})')
# Anything after a MOVE that can end its path, merge another in, or change the field by other means.
DIVERSION = re.compile(r'(?m)\.(?=\s|$)|\b(?:IF|ELSE|EVALUATE|WHEN|PERFORM|GO|CALL|COPY|EXEC|INITIALIZE|ACCEPT|READ|'
                       r'RETURN|SEARCH|STRING|UNSTRING|NEXT\s+SENTENCE|END-[A-Z]+)\b')
DSN_VALUE = r"[A-Z0-9&*@$#_.-]+(?:\([A-Z0-9@$#+-]+\))?"
CATALOGUE = re.compile(rf'^\s*[01 -]*(?:NONVSAM|CLUSTER|DATA|INDEX|PATH|AIX|GDG|ALTERNATEINDEX|USERCATALOG)\s+-+\s+({DSN_VALUE})', re.M)
DSNAME = re.compile(rf"\b(?:DSNAME|NAME)\s*\(\s*['\"]?({DSN_VALUE})")


def dataset_name(value):
    name = value.strip("'\" ").upper()
    name = re.sub(r'\([+-]?\d+\)$', '', name)
    if (name == 'NULLFILE' or name.startswith(('&&', '*', '&')) or not re.fullmatch(DSN_VALUE, name) or '(' in name
            or re.search(r'(?:^|\.)(?:LOADLIB|LINKLIB|PROCLIB|SDFHLOAD|SIGYCOMP|PARMLIB|CNTL|JCL|PROC)(?:\.|$)', name)):
        return ''
    return name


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


class Model:
    def __init__(self, universe):
        self.universe = universe
        self.sources = {s.path: s for s in universe.sources}
        self.lines = {s.path: list(code_lines(s)) for s in universe.sources if s.text is not None}
        self.index = defaultdict(list)
        self.ids = {}
        self.units = []
        self.by_id = {}
        self.edges = {}
        self.trans = defaultdict(list)
        self.file_defs = defaultdict(list)
        self.mapsets = Counter()
        self.map_defs = defaultdict(list)
        self.cics_gaps = {}
        self.queue_defs = {}
        self.archive_libraries = defaultdict(lambda: defaultdict(list))
        self.archive_library_sites = defaultdict(list)
        self.datasets = defaultdict(set)
        self.operations = defaultdict(set)
        self.peer_refs = defaultdict(dict)
        self.peer_sites = defaultdict(dict)
        self.setup, self.daily = manual_roots(self.sources.get('README.md'))
        for source in universe.sources:
            if source.role in LANGUAGES:
                names_ = {source.name}
                if source.role == 'program':
                    match = PROGRAM_ID.search(logical(self.lines.get(source.path, [])))
                    if match:
                        names_.add(match[1])
                for name in names_:
                    self.index[source.role, name].append(source)
            elif re.search(r'!loadlib/[^/]+\.(?:so|mod)$', source.path, re.I):
                self.index['program', source.name].append(source)
        self.inventory()
        self.read_archive_libraries()
        self.read_definitions()

    def read_archive_libraries(self):
        for source in self.universe.sources:
            if source.text is None or '!' not in source.path:
                continue
            member = source.path.split('!', 1)[1]
            if member == 'app_config.json':
                try:
                    definition = json.loads(source.text)['definition']
                    batch_jcl = definition['batch-settings']['jcl-file-location']
                    cics_load = definition['cics-settings']['binary-file-location']
                except (TypeError, KeyError, json.JSONDecodeError):
                    continue
                for role, location, key in (('job', batch_jcl, 'jcl-file-location'),
                                            ('program', cics_load, 'binary-file-location')):
                    if isinstance(location, str):
                        location = re.sub(r'^\$\{[^}]+\}/', '', location).rstrip('/')
                        if safe_relative(location):
                            self.archive_libraries[source.scope][role].append(location)
                            for line in self.lines[source.path]:
                                if f'"{key}"' in line.text:
                                    self.archive_library_sites[source.scope, role].append(line.site)
                                    break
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

    def inventory(self):
        for source in self.universe.inside():
            if source.role not in UNITS:
                continue
            lines = self.lines.get(source.path, [])
            self.units.append(Unit(source, source.name, source.role, 1,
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

    def read_definitions(self):
        for source in self.universe.sources:
            lines = self.lines.get(source.path, [])
            if source.role == 'catalogue':
                self.datasets[source.scope].update(CATALOGUE.findall(logical(lines)))
            elif source.role == 'map':
                mapset = ''
                for line in lines:
                    text = line.text.upper()
                    if re.match(rf'^(?:{NAME})?\s+DFHMSD\s+TYPE\s*=\s*FINAL\b', text):
                        mapset = ''
                        continue
                    label = re.match(rf'^({NAME})\s+(DFHMSD|DFHMDI)\b', text)
                    if not label:
                        continue
                    if label[2] == 'DFHMSD':
                        mapset = label[1]
                        self.mapsets[source.scope, mapset] += 1
                    elif mapset:
                        self.map_defs[source.scope, mapset, label[1]].append(source)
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
                        program = operand(body, 'PROGRAM').strip("'\"")
                        if program:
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

    def archive_files(self, table):
        """Yield each file of an archive's CICS file table with its dataset name.

        The table names files only. The cluster catalogue beside it names the
        dataset behind a file. A file with no single dataset there gets ''.
        """
        catalogue = f'{PurePosixPath(table.path).parents[1]}/bpe/BPECAT.cluster.csv'
        clusters = defaultdict(set)
        for name, dsn in catalogue_rows(self.lines.get(catalogue, [])):
            clusters[name].add(dsn)
        for columns in csv.reader(line.text for line in self.lines.get(table.path, [])):
            name = columns[0].strip().upper()
            if has_name(name):
                yield name, next(iter(clusters[name])) if len(clusters[name]) == 1 else ''

    def lookup(self, source, role, name, *, library=''):
        options = self.index[role, name]
        if source.scope == 'base':
            local = [s for s in options if s.scope == 'base']
            return (local or options), len(local or options) > 1
        local = [s for s in options if s.scope == source.scope]
        if ('!' in source.path and role == 'proc'
                and re.search(r"\bJCLLIB\s+ORDER\s*=\s*\(?[\s']*[A-Z0-9.]+\.PROC(?:LIB)?\b",
                              logical(self.lines.get(source.path, [])))):
            proc_folder = source.path.split('!', 1)[1].split('/', 1)[0] + '/proc/'
            labs = [option for option in local if option.path.split('!', 1)[1].startswith(proc_folder)]
            if labs:
                return labs, False
        # Only a step that searches the default JOBLIB is known to use the folder
        # the archive's build fills. A STEPLIB or CICS search stays unproved.
        held = 'built-program' if role == 'program' and library == 'default' else role
        folders = tuple(folder + '/' for folder in self.archive_libraries[source.scope].get(held, ()))
        scoped = [option for option in local
                  if folders and option.path.split('!', 1)[1].startswith(folders)]
        if scoped and (library or role in ('copybook', 'proc') or source.role == 'CICS definition'):
            return scoped, len(scoped) > 1
        return options, len({s.scope for s in options}) > 1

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
        if source.side == 'OUTSIDE':
            refs, sites = self.peer_refs[source.path], self.peer_sites[source.path]
            key = role, name or site.site
            refs[key] = (refs.get(key, (False, False))[0] or present, False)
            occurrence = (site.site, site.included_from)
            sites[occurrence] = sites.get(occurrence, True) and known

    def link(self, source, origin, kind, name, site, resolution='literal', binding='static',
             *, end=None, related=(), library=''):
        role = 'proc' if kind == 'exec-proc' else 'job' if kind == 'submit-jcl' else 'program'
        inside = source.side == 'INSIDE'
        options, competing = self.lookup(source, role, name, library=library) if name else ([], False)
        if name in PLATFORM and role == 'program' and not (
                library and options and all(option.scope == source.scope for option in options)):
            self.record(origin, f'PLATFORM:{name}', kind, 'platform', False, site, binding, resolution,
                        end=end, related=related)
            return
        self.peer_transfer(source, role, name, site,
                           present=any(option.text is not None for option in options),
                           known=bool(name) and not competing and resolution != 'candidate')
        if not options:
            gap = pregap(role if name else kind, name=name, caller=origin, site=site, side=f'OUTSIDE:{source.scope}')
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
            if competing or resolution == 'candidate' and crossing:
                gap = pregap('crossing', source=target, name=name)
            if actual == 'candidate' and not gap:
                gap = pregap(kind, caller=origin, site=site)
            if target.text is None:
                gap = pregap('unreadable', source=target, name=name)
            library_sites = []
            if source.scope == target.scope and source.side == 'OUTSIDE' and not competing:
                library_sites.extend(self.archive_library_sites[source.scope, role])
                if library == 'default':
                    for default in ('built-program', 'joblib', 'linklib'):
                        library_sites.extend(self.archive_library_sites[source.scope, default])
            self.record(origin, identity, kind, 'present' if target.text is not None else 'missing',
                        crossing, site, binding, actual, gap, end=end, related=(*related, *library_sites))

    def copies(self, unit, *, scoped=False):
        source = unit.source

        def expand(lines, stack, procedural=False):
            text = logical(lines)
            header = PROCEDURE.search(text)
            procedure_start = header.end() if header else len(text) + 1
            result = []
            cursor = 0
            unquoted = strip_quoted(text)
            for match in COPY.finditer(text):
                if not unquoted.startswith('COPY', match.start()):
                    continue
                i = text.count('\n', 0, match.start())
                j = text.count('\n', 0, match.end())
                name = match[1].strip("'\"")
                if scoped:
                    before = text[text.rfind('\n', 0, match.start()) + 1:match.start()]
                    after = text[match.end():].split('\n', 1)[0]
                    if before.strip() or after.strip() or match[2] and not (procedural or match.start() >= procedure_start):
                        # Inline text or data replacements need a full COBOL preprocessor.
                        unit.gaps.add(pregap('copybook', source=source, name=name))
                        continue
                    options = [s for s in self.index['copybook', name] if s.scope == source.scope]
                    competing = len(options) > 1
                else:
                    options, competing = self.lookup(source, 'copybook', name)
                    if source.side == 'OUTSIDE' and name not in PLATFORM:
                        self.peer_refs[source.path]['copybook', name] = any(s.text is not None for s in options), False
                target = options[0] if len(options) == 1 else None
                unit.copies[name] = 'platform' if name in PLATFORM else 'resolved' if target and target.text is not None else 'missing'
                result.extend(lines[cursor:i])
                if target and target.text is not None and target.path not in stack and not competing:
                    unit.support.add(target.path)
                    copied = expand(self.lines[target.path], stack | {target.path}, procedural or match.start() >= procedure_start)
                    if scoped and any(line.debug for line in lines[i:j+1]):
                        copied = [replace(line, debug=True) for line in copied]
                    if procedural or match.start() >= procedure_start:
                        call_site = lines[i].through(lines[j])
                        replacements = [(a.removeprefix('==').removesuffix('=='), b.removeprefix('==').removesuffix('=='))
                                        for a, b in REPLACE.findall(match[2] or '')]
                        for line in copied:
                            content = line.text
                            for before, after in replacements:
                                if before:
                                    pattern = re.escape(before).replace(r'\ ', r'\s+')
                                    # Punctuation edges can abut identifier characters.
                                    if re.fullmatch(r'[\w-]', before[0]):
                                        pattern = r'(?<![\w-])' + pattern
                                    if re.fullmatch(r'[\w-]', before[-1]):
                                        pattern += r'(?![\w-])'
                                    content = re.sub(pattern, lambda _: after, content, flags=re.I)
                            result.append(replace(line, text=content,
                                                  included_from='@'.join(filter(None, (call_site, line.included_from)))))
                    elif scoped:
                        result.extend(copied)
                elif name not in PLATFORM:
                    unit.gaps.add(pregap('copybook', source=target, name=name))
                cursor = j + 1
            result.extend(lines[cursor:])
            return result

        unit.expanded = expand(unit.lines, {source.path})

    def edge_rows(self):
        for edge in sorted(self.edges.values(), key=lambda e: (e.origin, e.target, e.kind)):
            sites = sorted(edge.sites)
            peer = next((end.removeprefix('OUTSIDE:') for end in (edge.origin, edge.target)
                         if end.startswith('OUTSIDE:')), '')
            if not peer and edge.crossing:
                peer = next((end.rsplit(':', 1)[0].removeprefix('TRAN:') for end in (edge.origin, edge.target)
                             if end.startswith('TRAN:') and self.sources[end.rsplit(':', 1)[0].removeprefix('TRAN:')].side == 'OUTSIDE'), '')
            yield dict(from_unit=edge.origin, to_unit=edge.target, kind=edge.kind, target_state=edge.state,
                       crosses_boundary=yes(edge.crossing), peer_readiness=self.peer_readiness(peer) if peer else ('unknown' if edge.crossing and edge.state != 'present' else ''),
                       sites=joined(s[2] for s in sites), binding=joined(s[3] for s in sites), resolution=joined(s[4] for s in sites),
                       method='script', label='INFERRED', label_reason='Static source binding; execution is not observed' if edge.established else 'Scope or dynamic value cannot be closed',
                       evidence=joined(sorted(edge.evidence)), gap_id=joined(sorted(edge.gaps)))

    def peer_readiness(self, path):
        source = self.sources.get(path)
        if not source or source.text is None:
            return 'unknown'
        refs = self.peer_refs[path]
        static = list(self.peer_sites[path].values()) + [known for (role, _), (_, known) in refs.items()
                                                        if role in ('dataset', 'sql')]
        if not refs and not static:
            return 'N/A'
        presence = f'{sum(p for p, _ in refs.values())}/{len(refs)}' if refs else 'N/A'
        certainty = f'{sum(static)}/{len(static)}' if static else 'N/A'
        return f'present={presence}|static={certainty}'

    def source_edges(self):
        programs = {}
        for unit in self.units:
            if unit.kind == 'program' and unit.end is not None:
                self.copies(unit)
                programs[unit.source.path] = unit
        for source in self.universe.sources:
            if source.role == 'program' and source.path not in programs and source.text is not None:
                program = Unit(source, source.name, 'program', 1, len(source.lines), self.lines[source.path])
                self.copies(program)
                programs[source.path] = program

        assignments = {}
        for path, program in programs.items():
            text = logical(program.expanded)
            unquoted = strip_quoted(text)
            menu = defaultdict(set)
            menu_evidence = defaultdict(set)
            for copied in sorted(program.support):
                for line in self.lines[copied]:
                    group = re.fullmatch(rf'\s*\d{{2}}\s+({NAME})\s+PIC\s+X\(0?8\)\s*\.', line.text.upper())
                    if not group or 'PGMNAME' not in group[1]:
                        continue
                    for candidate in self.lines[copied]:
                        value = re.search(r"\bPIC\s+X\(0?8\)\s+VALUE\s+'([A-Z][A-Z0-9]{6,7})'", candidate.text.upper())
                        if value:
                            menu[group[1]].add(value[1])
                            menu_evidence[group[1], value[1]].add(candidate.site)
            vals = defaultdict(set)
            for key, value in VALUE.findall(text):
                if (name := literal_name(value)):
                    vals[key].add(name)
            declared = defaultdict(set, {key: set(values) for key, values in vals.items()})
            moves = [match for match in MOVE.finditer(text) if unquoted.startswith('MOVE', match.start())]
            passed_fields = {'CDEMO-FROM-PROGRAM'}
            for _ in range(len(moves) + 1):
                size = len(passed_fields)
                for match in moves:
                    if match[1] in passed_fields:
                        passed_fields.add(match[2])
                if size == len(passed_fields):
                    break
            for _ in range(len(moves) + 1):
                before = sum(map(len, vals.values()))
                for match in moves:
                    src, dest = match.groups()
                    if (name := literal_name(src)):
                        vals[dest].add(name)
                    elif src not in passed_fields:
                        vals[dest].update(vals[src])
                if sum(map(len, vals.values())) == before:
                    break
            commands = []
            for match in COMMAND.finditer(text):
                if not unquoted.startswith('EXEC', match.start()):
                    continue
                tokens = match[1].split(None, 1)
                if tokens:
                    commands.append((tokens[0], tokens[1] if len(tokens) > 1 else '', match))
            # A MOVE on the straight path to an XCTL is the only value there. Control then leaves the
            # program, so that value reaches no other transfer.
            local, departed = {}, set()
            opaque = {move[2] for move in moves if not literal_name(move[1]) and not vals[move[1]]}
            for verb, body, match in commands:
                token = operand(body, 'PROGRAM') if verb == 'XCTL' else ''
                previous = [move for move in moves if move.start() < match.start() and move[2] == token]
                if (previous and not re.search(r'\b(?:RESP|NOHANDLE)\b', body)
                        and not DIVERSION.search(unquoted[previous[-1].end():match.start()])):
                    source_field = previous[-1][1]
                    values = {literal_name(source_field)} if literal_name(source_field) else (
                        set() if source_field in passed_fields | opaque else vals[source_field])
                    if values:
                        local[match.start()] = values
                        departed.add(previous[-1].start())
            remaining = [move for move in moves if move.start() not in departed]

            def reaching(token, match, local=local, remaining=remaining, vals=vals, declared=declared,
                         passed_fields=passed_fields):
                if match.start() in local:
                    return local[match.start()]
                result = set(declared[token])
                for move in remaining:
                    if move[2] == token:
                        name = literal_name(move[1])
                        result |= {name} if name else set() if move[1] in passed_fields else vals[move[1]]
                return result

            assignments[path] = (text, unquoted, moves, vals, menu, menu_evidence, commands, passed_fields,
                                 local, reaching)

        passed = defaultdict(set)
        for path, (_, unquoted, moves, vals, menu, _, commands, _, _, reaching) in assignments.items():
            source = self.sources[path]
            previous_exit = 0
            for verb, body, match in commands:
                if verb == 'XCTL' and operand(body, 'COMMAREA'):
                    token = operand(body, 'PROGRAM')
                    targets = {literal_name(token)} if literal_name(token) else menu[token] or reaching(token, match)
                    local = [assignment for assignment in moves
                             if previous_exit <= assignment.start() < match.start() and assignment[2] == 'CDEMO-FROM-PROGRAM']
                    if local:
                        assignment = local[-1]
                        between = unquoted[assignment.end():match.start()]
                        # A transfer with no reaching field assignment is not a caller identity.
                        if not re.search(r'(?m)(?:^ {0,2}[A-Z0-9][A-Z0-9-]+\.\s*$|\b(?:WHEN|END-EVALUATE|INITIALIZE)\b)', between):
                            names = {literal_name(assignment[1])} if literal_name(assignment[1]) else vals[assignment[1]]
                            for target in targets:
                                passed[source.scope, target].update(names)
                if verb in ('XCTL', 'RETURN', 'ABEND'):
                    previous_exit = match.end()

        submitted = defaultdict(list)
        for path, program in programs.items():
            lines = program.expanded
            source = self.sources[path]
            origin = self.ids.get(path, source.key)
            text, unquoted, moves, vals, menu, menu_evidence, commands, inherited, local, reaching = assignments[path]
            incoming = defaultdict(set)
            incoming['CDEMO-FROM-PROGRAM'].update(passed[source.scope, source.name])
            for _ in range(len(moves) + 1):
                before = sum(map(len, incoming.values()))
                for match in moves:
                    src, dest = match.groups()
                    incoming[dest].update(incoming[src])
                if sum(map(len, incoming.values())) == before:
                    break

            def locator(index):
                return lines[text.count('\n', 0, index)]

            def bind(kind, token, match):
                site, end = locator(match.start()), locator(match.end() - 1)
                library = 'cics' if kind == 'xctl' else ''
                copy_libraries = self.archive_library_sites[source.scope, 'copybook']
                same_archive = source.scope + '!'
                related = tuple(copy_libraries) if site.included_from and site.path.startswith(same_archive) else ()
                if (name := literal_name(token)):
                    self.link(source, origin, kind, name, site, end=end, library=library, related=related)
                elif token:
                    closed = menu[token] or reaching(token, match)
                    if match.start() in local and not menu[token]:
                        for name_ in sorted(closed):
                            self.link(source, origin, kind, name_, site, 'resolved', 'dynamic', end=end,
                                      library=library, related=related)
                        return
                    clobbered = any(a[2] == token and not literal_name(a[1]) and not vals[a[1]] for a in moves)
                    for name_ in sorted(closed | incoming[token]):
                        resolved = name_ in closed and (not clobbered or token in inherited)
                        values = menu_evidence[token, name_]
                        menu_libraries = copy_libraries if any(value.startswith(same_archive) for value in values) else ()
                        self.link(source, origin, kind, name_, site,
                                  'resolved' if resolved else 'candidate', 'dynamic', end=end, library=library,
                                  related=(*related, *values, *menu_libraries))
                    if not closed or clobbered or token in inherited:
                        self.link(source, origin, kind, '', site, 'candidate', 'dynamic', end=end, related=related)

            def return_to(token, site, end):
                known = literal_name(token)
                binding = 'static' if known else 'dynamic'
                candidates = {known} if known else vals[token]
                for name in sorted(candidates):
                    entries = self.trans[source.scope, name]
                    self.peer_transfer(source, 'transaction', name, site, present=bool(entries),
                                       known=not entries or len(entries) == 1 and entries[0][-1])
                    for resource, _, tran_site, _, _, defined in entries:
                        resolution = ('literal' if known else 'resolved') if defined else 'candidate'
                        gap = '' if defined else pregap('transaction-set', source=resource, name=name)
                        self.record(origin, f'TRAN:{resource.path}:{name}', 'return-transid', 'present',
                                    False, site, binding, resolution, gap, end=end, related=(tran_site.site,))
                    if not entries:
                        gap = pregap('transaction', name=name, side=f'OUTSIDE:{source.scope}')
                        self.record(origin, gap, 'return-transid', 'missing', True, site,
                                    binding, 'literal' if known else 'resolved', gap, end=end)
                if not candidates or token in inherited:
                    self.peer_transfer(source, 'transaction', '', site, present=False, known=False)
                    gap = pregap('return-transid', caller=origin, site=site)
                    self.record(origin, gap, 'return-transid', 'unknown', True, site,
                                binding, 'candidate', gap, end=end)

            for match in CALL.finditer(text):
                if unquoted.startswith('CALL', match.start()):
                    bind('call', match[1], match)
            for verb, body, match in commands:
                site, end = locator(match.start()), locator(match.end() - 1)
                if verb == 'XCTL':
                    bind('xctl', operand(body, 'PROGRAM'), match)
                elif verb == 'RETURN' and (token := operand(body, 'TRANSID')):
                    return_to(token, site, end)
                elif verb == 'WRITEQ' and re.match(r'^TD\b', body):
                    queue = literal_name(operand(body, 'QUEUE'))
                    data = operand(body, 'FROM')
                    if data and (definition := self.queue_defs.get((source.scope, queue))):
                        if re.search(rf'\bMOVE\s+JOB-LINES\s*\([^)]*\)\s+TO\s+{re.escape(data)}\b', unquoted):
                            submitted[origin].append((site, end, definition.site))

        for (scope, tran), entries in sorted(self.trans.items()):
            for source, program, site, end, enabled, defined in entries:
                origin = f'TRAN:{source.path}:{tran}'
                self.link(source, origin, 'entry', program, site, 'literal' if defined else 'candidate', end=end)
                if scope == 'base' and enabled:
                    for edge in self.edges.values():
                        if edge.origin == origin and edge.literal and edge.target in self.by_id:
                            self.by_id[edge.target].roots.add('confirmed-transaction')
                            self.by_id[edge.target].component = TRAN_COMPONENT.get(tran, 'ONLINE-NAV')

        sources = [(unit.source, unit.id, unit.lines) for unit in self.units if unit.kind in ('job', 'proc')]
        sources += [(s, s.key, self.lines[s.path]) for s in self.universe.sources
                    if s.side == 'OUTSIDE' and s.role in ('job', 'proc') and s.path in self.lines]
        for source, origin, lines in sources:
            symbols = {}
            steps = []
            for card in jcl_cards(lines):
                if card.op in ('SET', 'PROC'):
                    symbols.update(params(substitute(card.args, symbols)))
                elif card.op == 'EXEC':
                    steps.append((card, symbols.copy(), []))
                elif card.op == 'DD' and steps:
                    steps[-1][2].append(card)
            for card, symbols, dd in steps:
                kind, name = execution(card)
                name = substitute(name, symbols)
                load = next((entry for entry in dd if entry.name == 'STEPLIB' and
                             re.search(r'\bDSN\s*=\s*[^,]+\.LOADLIB\b', substitute(entry.args, symbols))), None)
                library = ''
                if kind == 'exec-pgm':
                    if load:
                        library = 'loadlib'
                    elif not any(entry.name == 'STEPLIB' for entry in dd) and all(
                            self.archive_library_sites[source.scope, item] for item in ('joblib', 'linklib')):
                        library = 'default'
                self.link(source, origin, kind, name if has_name(name) else '', card.site,
                          'literal' if has_name(name) else 'candidate', 'static' if has_name(name) else 'dynamic',
                          library=library, related=(load.site.site,) if load else ())
                if (kind, name) != ('exec-pgm', 'IEBGENER'):
                    continue
                reader = next((entry for entry in dd if entry.name == 'SYSUT2' and re.search(r'\bINTRDR\b', entry.args)), None)
                if reader is not None:
                    for entry in dd:
                        match = re.search(rf'\bDSN\s*=\s*[^,()]+\(({NAME})\)', entry.args)
                        if entry.name == 'SYSUT1' and match:
                            self.link(source, origin, 'submit-jcl', match[1], entry.site,
                                      related=(card.site.site, reader.site.site), library='jcl')
            if origin in self.by_id and (host := self.by_id[origin].host):
                for site, end, queue in submitted[host]:
                    self.record(host, origin, 'submit-jcl', 'present', False, site, end=end,
                                related=(self.by_id[origin].evidence, queue))

    def activation(self):
        for unit in self.units:
            if unit.kind == 'job' and not unit.host:
                if unit.name in self.daily:
                    unit.roots.add('documented-daily')
                    unit.component = 'BATCH-DAILY'
                elif unit.name in self.setup:
                    unit.roots.add('documented-setup')
                    unit.component = 'BATCH-SETUP'
                else:
                    unit.component = 'BATCH-UNLISTED'
                    unit.gaps.add(pregap('job-schedule', source=unit.source, name=unit.name))
        activated_by = defaultdict(set)
        for edge in self.edges.values():
            if (edge.literal and edge.kind in ('call', 'exec-pgm', 'exec-proc', 'submit-jcl')
                    and edge.origin in self.by_id and edge.target in self.by_id):
                activated_by[edge.origin].add(edge.target)

        def close(roots, include_submission=True):
            active = set(roots)
            queue = deque(sorted(active))
            while queue:
                for unit in sorted(activated_by[queue.popleft()] - active):
                    if not include_submission and self.by_id[unit].host:
                        continue
                    active.add(unit)
                    queue.append(unit)
            return active

        confirmed = close((u.id for u in self.units if 'confirmed-transaction' in u.roots), include_submission=False)
        documented = close(u.id for u in self.units if u.roots)
        every = close(u.id for u in self.units if u.roots or u.kind == 'job')
        for unit in self.units:
            if unit.host and unit.id in documented:
                unit.roots.add('active-submission')
        callers = defaultdict(set)
        for edge in self.edges.values():
            if edge.established and edge.kind in ('call', 'exec-pgm', 'exec-proc', 'submit-jcl') and edge.origin in self.by_id:
                callers[edge.target].add(edge.origin)
        fixed = {unit.id: unit.component for unit in self.units if unit.component}
        groups = {unit.id: ({fixed[unit.id]} if unit.id in fixed else set()) for unit in self.units}
        for _ in self.units:
            changed = False
            for unit in self.units:
                if unit.id in fixed:
                    continue
                incoming = callers[unit.id]
                preferred = incoming & documented or incoming
                new = set().union(*(groups[origin] for origin in preferred))
                if new != groups[unit.id]:
                    groups[unit.id] = new
                    changed = True
            if not changed:
                break
        for unit in self.units:
            group = groups[unit.id]
            unit.component = 'SHARED' if len(group) > 1 else next(iter(group), 'BATCH-UNLISTED')
        return {'confirmed': confirmed, 'documented': documented, 'every_job': every}

    def cics_bindings(self, source, unit):
        # Keep the provenance analysis and same-build COPY lookup independent of transfer edges.
        program = Unit(source, source.name, 'program', 1, len(source.lines), self.lines[source.path])
        self.copies(program, scoped=True)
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
                    if unit:
                        unit.support.add(definitions_[0].path)
                else:
                    reason = ('MAP/MAPSET operand not proved' if not mapset or not mapname else
                              'same-scope BMS map or mapset missing or ambiguous')
                    unresolved('cics-map', site, reason)

    def data_bindings(self):
        """Resolve DDs and CICS resources; retain operation evidence independently of allocation."""
        selects = re.compile(rf'\bSELECT\s+(?:OPTIONAL\s+)?({NAME})\s+ASSIGN\s+(?:TO\s+)?({LITERAL}|{NAME})')
        sql = re.compile(r'\bEXEC\s+SQL\s+(.*?)\bEND-EXEC\b', re.S)
        programs = {}
        for source in self.universe.sources:
            if source.role != 'program' or source.path not in self.lines:
                continue
            unit = self.by_id.get(self.ids.get(source.path))
            lines = unit.expanded if unit else self.lines[source.path]
            text = logical(lines)
            file_names = {fname: dd.strip("'\"") for fname, dd in selects.findall(text)}
            records = {}
            for fd in re.finditer(rf'(?m)^\s*FD\s+({NAME})\b[^.]*\.\s*01\s+({NAME})', text):
                records[fd[2]] = fd[1]
            ops = defaultdict(set)
            # EXEC CICS operations are handled separately, never as native COBOL file verbs.
            native_code = COMMAND.sub(' ', strip_quoted(text))
            for match in re.finditer(rf'\b(READ|START|RETURN|WRITE|REWRITE|DELETE)\s+({NAME})', native_code):
                fname = records.get(match[2], match[2])
                if fname in file_names:
                    ops[file_names[fname]].add({'READ': 'read', 'START': 'read', 'RETURN': 'read', 'WRITE': 'write',
                                                'REWRITE': 'update', 'DELETE': 'delete'}[match[1]])
            for match in re.finditer(rf'\bOPEN\s+(INPUT|OUTPUT|I-O|EXTEND)\s+({NAME})', native_code):
                if match[2] in file_names:
                    mode = {'INPUT': 'read', 'OUTPUT': 'create', 'I-O': 'update', 'EXTEND': 'append'}[match[1]]
                    ops[file_names[match[2]]].add(mode)
            calls = []
            for match in CALL.finditer(text):
                name = literal_name(match[1])
                if name and name not in PLATFORM:
                    # A DD selector passed via a call area names one DD, not all DDs in the step.
                    prefix = text[:match.start()]
                    selected = list(re.finditer(rf'\bMOVE\s+({LITERAL})\s+TO\s+({NAME}-DD)\b', prefix))
                    destination = literal_name(selected[-1][1]) if selected else ''
                    action = re.findall(rf'\bSET\s+{NAME}-(OPEN|READ-K|READ|WRITE|REWRITE|CLOSE)\s+TO\s+TRUE', prefix)
                    calls.append((name, destination, action[-1] if action else ''))
            programs[source.path] = ops, calls
            self.cics_bindings(source, unit)
            if unit:
                for match in sql.finditer(text):
                    dynamic = bool(re.match(r'\s*(?:PREPARE|EXECUTE\s+IMMEDIATE)\b', match[1]))
                    site = lines[text.count('\n', 0, match.start())]
                    tokens = re.findall(rf'\b(?:FROM|JOIN|INTO|UPDATE|TABLE)\s+({NAME}(?:\.{NAME})?)', match[1])
                    for name in tokens:
                        unit.db.add(f'{name}=missing:literal@{site.site}')
                    if dynamic:
                        unit.db.add(f'{site.site}=unknown:symbolic@{site.site}')
                        unit.gaps.add(pregap('sql', caller=unit.id, site=site))

        def program_ops(source, name, selected='', action='', seen=frozenset()):
            result = defaultdict(set)
            pp, _ = self.lookup(source, 'program', name)
            for program in pp:
                if program.path in seen or program.path not in programs:
                    continue
                ops, calls = programs[program.path]
                for dd, actions in ops.items():
                    if not selected or selected == dd:
                        if action in ('READ', 'READ-K', 'WRITE', 'REWRITE'):
                            result[dd].update(actions & {{'READ': 'read', 'READ-K': 'read', 'WRITE': 'write', 'REWRITE': 'update'}[action]})
                        elif not action or action == 'OPEN':
                            result[dd].update(actions)
                for target, dd, operation in calls:
                    for bound_dd, directions in program_ops(program, target, dd, operation, seen | {program.path}).items():
                        result[bound_dd].update(directions)
            return result

        def run_job(source, owner, unit, lines, inherited, overrides, seen):
            cards = list(jcl_cards(lines))
            symbols = dict(inherited)
            steps = []
            current = None
            last_dd = ''
            for card in cards:
                if card.op == 'PROC':
                    symbols = params(card.args) | symbols
                elif card.op == 'SET':
                    symbols.update(params(substitute(card.args, symbols)))
                elif card.op == 'EXEC':
                    current = [card, {}, symbols.copy()]
                    steps.append(current)
                    last_dd = ''
                elif card.op == 'DD' and current:
                    if card.name:
                        last_dd = card.name
                        current[1][last_dd] = card
                    elif last_dd:
                        ordinal = 2
                        while f'{last_dd}#{ordinal}' in current[1]:
                            ordinal += 1
                        current[1][f'{last_dd}#{ordinal}'] = card
            for card, dd_cards, symbols in steps:
                kind, name = execution(card)
                name = substitute(name, symbols)
                prefix = card.name + '.'
                for key, override in overrides.items():
                    if not key.startswith(prefix):
                        continue
                    dd = key[len(prefix):]
                    original = dd_cards.get(dd)
                    if original and not override.args.startswith(('*', 'DATA', 'DUMMY')) and not original.deck:
                        dd_cards[dd] = Card(dd, 'DD', f'{original.args},{override.args}', override.site)
                    else:
                        dd_cards[dd] = override
                if kind == 'exec-proc':
                    options, _ = self.lookup(source, 'proc', name)
                    for proc in options:
                        if proc.path in self.lines and proc.path not in seen:
                            option_params = params(substitute(card.args, symbols))
                            nested = {key: dd for key, dd in dd_cards.items()}
                            run_job(proc, owner, unit, self.lines[proc.path], symbols | option_params, nested, seen | {proc.path})
                    continue
                ops = program_ops(source, name)
                controls = []
                for dd, entry in dd_cards.items():
                    if dd.split('#', 1)[0] not in ('SYSIN', 'SYSTSIN'):
                        continue
                    controls.extend(entry.deck)
                    dsn = params(substitute(entry.args, symbols)).get('DSN', '')
                    member = re.search(r'\(([A-Z][A-Z0-9]+)\)', dsn)
                    if member:
                        defs, _ = self.lookup(source, 'control member', member[1])
                        for control in defs:
                            controls.extend(self.lines.get(control.path, []))
                            if unit:
                                unit.support.add(control.path)
                text = logical(controls)
                if name == 'IDCAMS':
                    for direction, dd in re.findall(r'\b(INFILE|OUTFILE)\s*\(\s*([A-Z0-9_]+)', text):
                        ops[dd].add('read' if direction == 'INFILE' else 'write')
                    for direction, dsn in re.findall(rf'\b(INFILE|OUTFILE|INDATASET|OUTDATASET|DELETE)\s*\(?\s*({DSN_VALUE})', text):
                        if direction.endswith('DATASET') or direction == 'DELETE':
                            self.add_dataset(unit, owner, dsn, {'delete' if direction == 'DELETE' else 'read' if direction.startswith('IN') else 'write'}, card.site)
                    for dsn in DSNAME.findall(text):
                        self.add_dataset(unit, owner, dsn, {'create'}, card.site)
                elif name in ('SORT', 'IEBGENER'):
                    for allocated in dd_cards:
                        dd = allocated.split('#', 1)[0]
                        if name == 'SORT' and dd.startswith('SORTIN') or name == 'IEBGENER' and dd == 'SYSUT1':
                            ops[dd].add('read')
                        if name == 'SORT' and (dd.startswith('SORTOUT') or re.search(rf'\b(?:FNAMES|FILES)\s*=\s*\(?{re.escape(dd)}\b', text)) or name == 'IEBGENER' and dd == 'SYSUT2':
                            ops[dd].add('write')
                for dd, entry in dd_cards.items():
                    args = params(substitute(entry.args, symbols))
                    dsn = args.get('DSN', args.get('DSNAME', ''))
                    if not dsn:
                        continue
                    directions = set(ops.get(dd.split('#', 1)[0], ()))
                    disposition = args.get('DISP', '')
                    if name == 'IEFBR14' and re.match(r'\([^,]+,DELETE(?:,|\))', disposition):
                        directions.add('delete')
                    if re.match(r'\(?NEW\b', disposition):
                        directions.add('create')
                    if re.match(r'\(?MOD\b', disposition) and 'write' in directions and not re.match(r'\(MOD,DELETE\b', disposition):
                        directions.add('append')
                    self.add_dataset(unit, owner, dsn, directions, entry.site)
        for unit in self.units:
            if unit.kind in ('job', 'proc') and unit.end is not None:
                run_job(unit.source, unit.source, unit, unit.lines, {}, {}, {unit.source.path})
        for source in self.universe.sources:
            if source.side == 'OUTSIDE' and source.role in ('job', 'proc') and source.path in self.lines:
                run_job(source, source, None, self.lines[source.path], {}, {}, {source.path})

    def add_dataset(self, unit, source, name, directions, site):
        normalized = dataset_name(name)
        if not normalized:
            if unit:
                raw = name.strip("'\"")
                kind = 'dataset-placeholder' if raw == 'NULLFILE' else 'dataset-skipped'
                if raw and re.fullmatch(DSN_VALUE, raw):
                    unit.gaps.add(pregap(kind, source=source, name=raw))
            return
        binding = 'symbolic' if '&' in normalized or '*' in normalized else 'literal'
        resolved = normalized in self.datasets[source.scope]
        if 'create' in directions or resolved:
            state = 'resolved'
        else:
            state = 'missing' if binding == 'literal' else 'unknown'
        if unit:
            old = unit.dsns.get(normalized)
            if not old or old[0] != 'resolved':
                unit.dsns[normalized] = state, binding
            if state != 'resolved':
                unit.gaps.add(pregap('dataset', source=source, name=normalized))
            if not directions and state == 'resolved':
                unit.gaps.add(pregap('dataset-direction', caller=unit.id, site=site))
        elif binding == 'literal':
            self.peer_refs[source.path]['dataset', normalized] = state == 'resolved', True
        for direction in directions or {'unknown'}:
            self.operations[source.scope, normalized].add((unit.id if unit else source.key, direction, site.site))


@dataclass(frozen=True)
class Token:
    value: str
    line: Line


@dataclass
class Paragraph:
    name: str
    first: int
    last: int
    lines: list[Line]
    section: bool = False
    decisions: int = 0
    nesting: int = 0


@dataclass
class Region:
    kind: str
    head: int
    end: int
    branches: list[int] = field(default_factory=list)


CONTROL = frozenset(('ACCEPT', 'ADD', 'ALTER', 'CALL', 'CANCEL', 'CLOSE', 'COMPUTE',
                     'CONTINUE', 'DELETE', 'DISPLAY', 'DIVIDE', 'ELSE', 'EVALUATE', 'EXEC',
                     'EXIT', 'GO', 'GOBACK', 'IF', 'INITIALIZE', 'INSPECT', 'MERGE', 'MOVE',
                     'MULTIPLY', 'NEXT', 'OPEN', 'PERFORM', 'READ', 'RELEASE', 'RETURN',
                     'REWRITE', 'SEARCH', 'SET', 'SORT', 'START', 'STOP', 'STRING',
                     'SUBTRACT', 'UNSTRING', 'WHEN', 'WRITE'))
SCOPE_END = frozenset('END-' + verb for verb in (
    'ACCEPT ADD CALL COMPUTE DELETE DISPLAY DIVIDE EVALUATE EXEC IF JSON MULTIPLY PERFORM '
    'READ RETURN REWRITE SEARCH START STRING SUBTRACT UNSTRING WRITE XML').split())
STATEMENT_BOUNDARY = CONTROL | SCOPE_END | {'.'}
CONDITION_BOUNDARY = STATEMENT_BOUNDARY | {'UNTIL', 'AFTER'}
CONDITION_WORDS = frozenset(('IS', 'NOT', 'NUMERIC', 'ALPHABETIC', 'POSITIVE', 'NEGATIVE', 'ZERO', 'ZEROS',
                            'ZEROES', 'EQUAL', 'GREATER', 'LESS', 'THAN', 'TO', 'OR', 'AND', 'TRUE', 'FALSE',
                            'SPACES', 'SPACE', 'ALL', 'HIGH-VALUES', 'LOW-VALUES', 'HIGH-VALUE', 'LOW-VALUE',
                            'OTHER', 'ALSO', 'THROUGH', 'THRU', 'QUOTES', 'QUOTE', 'NULL', 'NULLS'))
PARAGRAPH = re.compile(rf'^ {{0,3}}({NAME})(?:\s+(SECTION)(?:\s+\d+)?)?\s*\.(?:\s|$)')
PACKED = re.compile(r'(?<![\w-])(?:COMP(?:UTATIONAL)?(?:-[345])?|PACKED-DECIMAL|BINARY(?:-(?:CHAR|SHORT|LONG|DOUBLE))?)(?![\w-])')
REFMOD = re.compile(rf'\b{NAME}\s*\([^():]*:[^()]*\)')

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


def cics_storage(data):
    """Return simple private display fields, literal defaults and write footprints."""
    entries = list(CICS_DATA_ENTRY.finditer(strip_quoted(data)))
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
        unsafe = (location not in ('WORKING-STORAGE', 'LOCAL-STORAGE') or bool(
            re.search(r'\b(?:REDEFINES|OCCURS|EXTERNAL|GLOBAL|BASED)\b', clauses)) or
            bool(stack and stack[-1][2]))
        if unsafe:
            blocked.add(name)
        for _, group, _ in stack:
            affected[group].add(name)
        affected[name].add(name)
        if level != 77:
            stack.append((level, name, unsafe))
        if match := CICS_PIC.fullmatch(body):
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
    return any(re.search('[A-Z]', token) and has_name(token) and token not in CONDITION_WORDS for token in tokens)


class CobolFlow:
    """Token-index graph with contextual PERFORM continuation frames."""

    def __init__(self, lines):
        self.tokens = []
        self.paragraphs = []
        self.paragraph_at = []
        self.starts = {}
        self.ranges = {}
        self.regions = []
        self.decisions = Counter()
        self.floor_sites = set()
        self.jumps = {}
        self.handlers = {}
        self.performs = {}
        self.exits = set()
        self.skip = {}
        self.resume = defaultdict(set)
        self.cognitive = 0
        self.nestings = []
        self.friction = dict.fromkeys(FRICTION, 0)
        text = logical(lines)
        procedure = PROCEDURE.search(text)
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
                rest = [Line(line.path, line.number, line.text[offset:], line.included_from), *rest[1:]]
            self.blocks(rest)
        self.words = [token.value for token in self.tokens]
        self.parse()

    def blocks(self, lines):
        current = Paragraph('(entry)', 0, 0, [])
        self.paragraphs.append(current)
        for line in lines:
            text = line.text.upper()
            match = PARAGRAPH.match(text)
            if match and match[1] not in STATEMENT_BOUNDARY:
                current.last = len(self.tokens)
                current = Paragraph(match[1], len(self.tokens), 0, [], bool(match[2]))
                self.starts.setdefault(current.name, len(self.tokens))
                self.paragraphs.append(current)
                text = text[match.end():]
            if line.text.strip():
                current.lines.append(line)
            for value in TOKEN.findall(text):
                self.tokens.append(Token(value, line))
                self.paragraph_at.append(current)
        current.last = len(self.tokens)
        for i, paragraph in enumerate(self.paragraphs):
            end = paragraph.last
            if paragraph.section:
                end = next((following.first for following in self.paragraphs[i + 1:] if following.section), len(self.tokens))
            self.ranges[paragraph.name] = end

    def condition(self, start):
        end = start
        while end < len(self.words) and self.words[end] not in CONDITION_BOUNDARY:
            end += 1
        return self.words[start:end], end

    def add(self, site, count=1):
        self.decisions[site] += count
        self.paragraph_at[site].decisions += count

    def logical_decisions(self, i, condition):
        operators = [word for word in condition if word in ('AND', 'OR')]
        if operators:
            self.add(i, len(operators))
            self.cognitive += 1 + sum(a != b for a, b in zip(operators, operators[1:]))

    def parse(self):
        words = self.words
        scope = []
        altered = defaultdict(set)
        skips = []
        search = False
        prev_else = False
        i = 0

        def close(region, at, period=False):
            region.end = at
            if region.kind == 'IF':
                self.resume[region.head].add(region.branches[0] + 1 if region.branches else at)
                if region.branches:
                    self.skip[region.branches[0]] = at
            elif region.kind == 'EVALUATE':
                for j, branch in enumerate(region.branches):
                    cond, body = self.condition(branch + 1)
                    if j + 1 < len(region.branches) and body == region.branches[j + 1]:
                        continue
                    preceding = j
                    while preceding and self.condition(region.branches[preceding - 1] + 1)[1] == region.branches[preceding]:
                        preceding -= 1
                    self.resume[region.head].add(body)
                    if cond != ['OTHER'] and body < at and (variable(self.condition(region.head + 1)[0]) or variable(cond)):
                        self.floor_sites.add(region.branches[preceding])
                    if j + 1 < len(region.branches):
                        skips.append((region.branches[j + 1], at))
                if not any(words[b + 1:b + 2] == ['OTHER'] for b in region.branches):
                    self.resume[region.head].add(at)
                self.skip[region.head] = -1  # only take one of the alternatives
            return at + int(not period)

        while i < len(words):
            word = words[i]
            nxt = words[i+1:i+4]
            depth = len(scope)
            if word == '.':
                for region in reversed(scope):
                    close(region, i, True)
                scope.clear()
                search = False
            elif word in ('IF', 'EVALUATE'):
                ancestor_else_if = prev_else and word == 'IF'
                if ancestor_else_if:
                    self.cognitive -= 1  # ELSE IF has no increment for ELSE
                region = Region(word, i, len(words))
                self.regions.append(region)
                scope.append(region)
                self.nestings.append(depth + 1)
                self.paragraph_at[i].nesting = max(self.paragraph_at[i].nesting, depth + 1)
                self.cognitive += 1 if ancestor_else_if else 1 + depth
                condition, _ = self.condition(i + 1)
                self.logical_decisions(i, condition)
                if word == 'IF':
                    self.add(i)
                    if variable(condition):
                        self.floor_sites.add(i)
            elif word.startswith('END-') and word[4:] in ('IF', 'EVALUATE', 'PERFORM'):
                if scope and scope[-1].kind == word[4:]:
                    close(scope.pop(), i)
            elif word == 'ELSE':
                if scope and scope[-1].kind == 'IF':
                    scope[-1].branches.append(i)
                    self.cognitive += 1
            elif word == 'SEARCH':
                search = True
            elif word == 'END-SEARCH':
                search = False
            elif word == 'WHEN':
                if search:
                    self.add(i)
                    self.cognitive += 1 + depth
                elif scope and scope[-1].kind == 'EVALUATE':
                    scope[-1].branches.append(i)
                    if nxt[:1] != ['OTHER']:
                        self.add(i)
                self.logical_decisions(i, self.condition(i + 1)[0])
            elif word == 'PERFORM':
                name = nxt[0] if nxt else ''
                out_of_line = name in self.starts
                entry = self.starts.get(name)
                end_name = name
                j = i + (2 if out_of_line else 1)
                if out_of_line and nxt[1:2] in (['THRU'], ['THROUGH']) and len(nxt) == 3:
                    self.friction['perform_thru'] += 1
                    end_name = nxt[2]
                    j += 2
                header = []
                k = j
                while k < len(words) and words[k] not in STATEMENT_BOUNDARY:
                    header.append(words[k])
                    k += 1
                looping = any(w in ('UNTIL', 'TIMES', 'VARYING') for w in header)
                for pos, marker in enumerate(header):
                    if marker in ('UNTIL', 'TIMES'):
                        self.add(i)
                    if marker == 'UNTIL':
                        self.logical_decisions(i, self.condition(j + pos + 1)[0])
                if looping:
                    self.cognitive += 1 + depth
                    if 'VARYING' in header or 'TIMES' in header or any(
                            word_ == 'UNTIL' and variable(self.condition(j + pos + 1)[0]) for pos, word_ in enumerate(header)):
                        self.floor_sites.add(i)
                if out_of_line and end_name in self.ranges:
                    self.performs[i] = (entry, self.ranges[end_name], k, looping)
                elif not out_of_line and (looping or name in CONTROL or name in ('WITH', 'FOREVER')):
                    region = Region('PERFORM', i, len(words))
                    self.regions.append(region)
                    scope.append(region)
                    self.nestings.append(depth + 1)
                    self.paragraph_at[i].nesting = max(self.paragraph_at[i].nesting, depth + 1)
            elif word == 'GO' and nxt[:1] == ['TO']:
                targets = []
                j = i + 2
                while j < len(words) and words[j] in self.starts:
                    targets.append(self.starts[words[j]])
                    j += 1
                computed = words[j:j+2] == ['DEPENDING', 'ON']
                if computed:
                    self.add(i, len(targets))
                    targets.append(min(j + 3, len(words)))
                self.jumps[i] = targets
                self.cognitive += 1
                self.friction['goto'] += 1
            elif word == 'ALTER':
                j = i + 1
                while j + 4 < len(words) and words[j + 1:j + 4] == ['TO', 'PROCEED', 'TO']:
                    if words[j] in self.starts and words[j + 4] in self.starts:
                        altered[self.starts[words[j]]].add(self.starts[words[j + 4]])
                    j += 5
                self.cognitive += 1
                self.friction['alter'] += 1
            elif word == 'NEXT' and nxt[:1] == ['SENTENCE']:
                self.jumps[i] = [next((j + 1 for j in range(i + 2, len(words)) if words[j] == '.'), len(words))]
            elif (word == 'GOBACK' or (word, *nxt[:1]) in (('STOP', 'RUN'), ('EXIT', 'PROGRAM'))):
                self.exits.add(i)
            elif word == 'EXEC':
                end = next((j for j in range(i + 1, len(words)) if words[j] == 'END-EXEC'), len(words))
                if nxt[:1] == ['CICS']:
                    if nxt[1:2] in (['RETURN'], ['XCTL'], ['ABEND']):
                        self.exits.add(i)
                    elif nxt[1:3] in (['HANDLE', 'ABEND'], ['HANDLE', 'CONDITION']) and 'CANCEL' not in words[i+2:end]:
                        body = words[i+2:end]
                        labels = [body[j + 2] for j in range(len(body) - 3)
                                  if body[j + 1] == '(' and body[j + 3] == ')' and body[j] not in ('PROGRAM', 'RESP')]
                        if labels:
                            self.handlers[i] = [self.starts[label] for label in labels if label in self.starts]
                            self.friction['handler'] += len(labels)
                            self.add(i, len(labels))
                self.skip[i] = min(end + 1, len(words))
                i = end
            elif ((word, *nxt[:1]) in (('AT', 'END'), ('INVALID', 'KEY'))
                  or word == 'ON' and nxt[:1] in (['SIZE'], ['OVERFLOW'], ['EXCEPTION'])):
                if words[i-1:i] not in (['NOT'], ['END']):
                    self.add(i)
                    self.cognitive += 1 + depth
            elif word in ('INSPECT', 'STRING', 'UNSTRING'):
                self.friction[word.lower()] += 1
            elif word == 'CALL' and nxt and not literal_name(nxt[0]):
                self.friction['dynamic_call'] += 1
            prev_else = word == 'ELSE'
            i += 1
        for region in reversed(scope):
            close(region, len(words))
        for start, end in skips:
            self.skip[start] = end
        for site, targets in self.jumps.items():
            start = self.paragraph_at[site].first
            if start in altered and words[site] == 'GO':
                options = set(targets) | altered[start]
                self.add(site, len(options - set(targets)))
                targets[:] = sorted(options)
        procedure = '\n'.join(strip_quoted(line.text.upper()) for p in self.paragraphs for line in p.lines)
        self.friction['refmod'] = len(REFMOD.findall(procedure))

    def reachable(self):
        reached = set()
        pending = [(0, (), False)]
        visited = set()
        while pending:
            pc, frames, jumped = state = pending.pop()
            if state in visited:
                continue
            visited.add(state)
            # Running off a range's end returns to its caller; a jump to the paragraph after it leaves the range open.
            if frames and pc == frames[-1][0] and not jumped:
                pending.append((frames[-1][1], frames[:-1], False))
                continue
            if pc >= len(self.words):
                continue
            reached.add(pc)
            if pc in self.exits:
                continue
            if pc in self.performs:
                start, end, resume, looping = self.performs[pc]
                frame = end, resume
                if start < end and frame not in frames:
                    pending.append((start, frames + (frame,), False))
                else:
                    pending.append((resume, frames, False))
                if looping:
                    pending.append((resume, frames, False))
                continue
            if pc in self.jumps:
                # NEXT SENTENCE is also kept in jumps, but it only moves on within ordinary flow.
                pending.extend((nxt, frames, self.words[pc] == 'GO') for nxt in self.jumps[pc])
                continue
            targets = set(self.resume.get(pc, ()))
            proceed = self.skip.get(pc, pc + 1)
            if proceed >= 0:
                targets.add(proceed)
            pending.extend((nxt, frames, False) for nxt in targets)
            pending.extend((nxt, frames, True) for nxt in self.handlers.get(pc, ()))
        return reached

    def essential(self):
        """Count the decisions that stay: each belongs to its innermost region, because nested structured regions collapse first."""
        regions = self.regions + [Region('loop', target, site) for site, targets in self.jumps.items()
                                  for target in targets if target < site]
        broken = {id(region) for region in regions
                  if any((region.head <= site < region.end and not region.head <= target <= region.end)
                         or (not region.head <= site <= region.end and region.head < target < region.end)
                         for site, targets in self.jumps.items() for target in targets)}

        def stays(site):
            if site in self.jumps or site in self.handlers:
                return True
            # A loop can start at the token that heads a statement region; max() then keeps the statement region, listed first.
            owner = max((region for region in regions if region.head <= site <= region.end),
                        key=lambda region: region.head, default=None)
            return id(owner) in broken

        return 1 + sum(count for site, count in self.decisions.items() if stays(site))

    def values(self):
        live = {self.paragraph_at[pc].first for pc in self.reachable()}
        recursive = defaultdict(set)
        for site, (entry, _, _, _) in self.performs.items():
            if entry < len(self.paragraph_at):
                recursive[self.paragraph_at[site].name].add(self.paragraph_at[entry].name)
        cycles = components((src, dest) for src, targets in recursive.items() for dest in targets)
        return dict(vg=1 + sum(self.decisions.values()), vg_floor=1 + sum(self.paragraph_at[site].first in live for site in self.floor_sites),
                    evg=self.essential(), cognitive=self.cognitive + len(cycles),
                    max_nesting=max(self.nestings, default=0), avg_nesting=f'{sum(self.nestings) / len(self.nestings):.2f}' if self.nestings else '0.00',
                    **{'fr_' + key: value for key, value in self.friction.items()})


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


def jcl_metrics(lines):
    decisions = cognitive = depth = 0
    nesting = []
    for card in jcl_cards(lines):
        if card.op == 'IF':
            depth += 1
            decisions += 1
            cognitive += depth
            nesting.append(depth)
        elif card.op == 'ENDIF':
            depth = max(0, depth - 1)
        elif card.op in ('EXEC', 'JOB') and 'COND' in params(card.args):
            decisions += 1
            cognitive += 1 + depth
            nesting.append(1)
    return dict(vg=1 + decisions, vg_floor=1 + decisions, evg=1, cognitive=cognitive,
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
        yield dict(unit_id=unit.id, paragraph=paragraph.name, path=primary.path,
                   line_start=primary.number, line_end=last.number, included_from=joined(includes),
                   vg=1 + paragraph.decisions, nesting=paragraph.nesting, lines=len(paragraph.lines),
                   flag_vg=yes(paragraph.decisions >= 10), flag_lines=yes(len(paragraph.lines) > 100),
                   method='script', label='INFERRED', label_reason='Fixed-format paragraph and keyword analysis',
                   evidence=joined(evidence), gap_id='')


def collect_metrics(model):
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
        if unit.end is not None:
            length = 0 if unit.host else len(unit.lines)
            if unit.kind == 'program':
                flow = CobolFlow(unit.expanded)
                metrics = flow.values()
                if metrics['vg'] > 10:
                    paragraphs.extend(paragraph_rows(unit, flow))
            else:
                metrics = jcl_metrics(unit.lines)
            metrics.update(active_lines=length, density=f'{100 * metrics["vg"] / length:.4f}' if length else '',
                           tier=tier(metrics['vg']), friction_sum=sum(metrics['fr_' + key] for key in FRICTION),
                           flag_nesting=yes(metrics['max_nesting'] > 4), flag_cognitive=yes(metrics['cognitive'] > 15),
                           fan_in=len(fan_in[unit.id]), fan_out=len(fan_out[unit.id]))
        reason = 'Keyword-based COBOL analysis; not compiler control flow' if unit.kind == 'program' else 'Static JCL statement analysis; execution is not observed'
        if unit.host:
            reason += '; source lines belong to the generating program, so density is not applicable'
        if unit.end is None:
            reason = 'Member could not be read; measures and ranks are unknown'
        rows.append(dict(unit_id=unit.id, name=unit.name, unit_type=unit.kind,
                         language='COBOL' if unit.kind == 'program' else 'JCL', path=unit.source.path,
                         line_start=unit.start, line_end=unit.end, component=unit.component, active=yes(unit.id in active),
                         root_evidence=joined(sorted(unit.roots)), dead_class='', lines_counted_in=unit.host,
                         copy_refs=joined(f'{name}={state}' for name, state in sorted(unit.copies.items())),
                         dsn_refs=joined(f'{name}={state}:{binding}' for name, (state, binding) in sorted(unit.dsns.items())),
                         db_refs=joined(sorted(unit.db)), method='script', label='INFERRED' if unit.end is not None else 'REQUIRES-SME',
                         label_reason=reason, evidence=unit.evidence, gap_id=joined(sorted(unit.gaps)), **metrics))
    for column in ('vg', 'cognitive', 'density'):
        def rank_value(row):
            # Density ties use the actual fraction, not the displayed approximation.
            return 100 * row['vg'] / row['active_lines'] if column == 'density' else row[column]
        ranked = sorted((r for r in rows if r.get(column, '') != ''),
                        key=lambda row: (-rank_value(row), -row['vg'], -row['active_lines'], row['unit_id']))
        for i, row in enumerate(ranked, 1):
            row[f'rank_{column}'] = i
    return {'units.csv': rows, 'paragraphs.csv': paragraphs, 'call-edges.csv': list(model.edge_rows())}


def map_gaps(rows, index):
    missing = set()
    for row in rows:
        for column in ('gap_id', 'from_unit', 'to_unit'):
            if column not in row:
                continue
            entries = []
            for value in fields(row[column]):
                if value.startswith('KEY:') and value not in index:
                    missing.add(value)
                entries.append(index.get(value, value))
            row[column] = joined(entries)
    if missing:
        for key in sorted(missing):
            warn(f'Unmapped first-pass gap: {key}')
        raise AssessmentError('Second pass blocked for this register: unresolved gap mappings')


def annotations(gaps, dead):
    index = {}
    for row in gaps:
        if row['gap_key']:
            if not GAP_ID.fullmatch(row['gap_id']) or row['gap_key'] in index:
                raise AssessmentError('Invalid or duplicate key mapping in gaps.csv')
            index[row['gap_key']] = row['gap_id']
    classes = {}
    priority = {'DEAD-CONFIRMED': 0, 'DEAD-LIKELY': 1, 'POSSIBLY-LIVE': 2}
    for row in dead:
        unit, classification = row['unit_id'], row['classification']
        if (row['row_kind'] == 'finding' and unit and classification in priority
                and row.get('unit_class', '') in ('program', 'job', 'proc')
                and ('unit' in row.get('class', '').lower() or 'unreferenced' in row.get('class', '').lower()
                     and row.get('language', '') in ('COBOL', 'JCL'))):
            previous = classes.get(unit, classification)
            classes[unit] = max(previous, classification, key=priority.get)
    return index, classes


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
    ('Active volume', 5), ('Control flow', 10), ('Data', 10), ('Execution model', 5),
    ('Proprietary and platform layers', 10), ('Scheduled workflows', 10),
    ('External endpoints', 10), ('Outside calls', 15), ('Shared database objects', 15),
    ('Shared datasets', 10),
)
ENDPOINT_TYPES = frozenset(('system', 'queue', 'file-transfer', 'API', 'MQ-manager', 'partner'))
SHARED_TYPES = frozenset(('shared-dataset', 'shared-database-object'))
VOLUME_BANDS = (5000, 20000, 60000, 150000)
FLOW_BANDS = (1, 10, 25, 50)
SHARED_BANDS = (0, 1, 3, 10)


def technology(model):
    hits = {key: dict(source=0, catalogue=0, outside=0) for key in QUERIES}
    examples = {}
    patterns = {key: re.compile(pattern, re.I) for key, pattern in QUERIES.items()}
    for source in model.universe.sources:
        if source.text is None:
            continue
        if source.side == 'OUTSIDE':
            scope = 'outside'
        elif source.role == 'catalogue':
            scope = 'catalogue'
        elif source.role in LANGUAGES:
            scope = 'source'
        else:
            continue
        lines = model.lines[source.path]
        if source.role in ('job', 'proc'):
            cards = list(jcl_cards(lines))
            lines = [line for card in cards for line in (Line(card.site.path, card.site.number, f'{card.op} {card.args}'), *card.deck)]
        text = logical(lines)
        for key, pattern in patterns.items():
            matches = list(pattern.finditer(text))
            hits[key][scope] += len(matches)
            if matches and (key, scope) not in examples:
                examples[key, scope] = lines[text.count('\n', 0, matches[0].start())].site
    return hits, examples


def parse_refs(value):
    for ref in fields(value):
        name, separator, metadata = ref.partition('=')
        if separator:
            value, _, site = metadata.partition('@')
            state, _, binding = value.partition(':')
            yield name, state, binding, site


def is_unit(value):
    return bool(re.fullmatch(r'UNIT-\d{4,}', value))


def is_inside_origin(endpoint):
    return is_unit(endpoint) or endpoint.startswith(('TRAN:app/', 'INSIDE:'))


def number(row, key):
    value = row.get(key, '')
    return int(value) if value != '' and value is not None else None


def raw_pairs(values):
    return joined(f'{key}={value}' for key, value in values.items())


def site_established(row):
    return bool(set(fields(row['resolution'])) & {'literal', 'resolved'})


def contains_dimension(gap, dimension):
    return bool(re.search(rf'(?<![A-Z0-9])(?:D|DIMENSION\s+)?{dimension}(?!\d)', gap['limits_dimensions'], re.I))


def missing_live(edges, live):
    return any(row['target_state'] == 'missing' and site_established(row)
               and (row['from_unit'] in live or row['kind'] == 'entry' and row['from_unit'].startswith('TRAN:app/csd/'))
               for row in edges)


def representation(model, hits):
    declarations = []
    jcl = []
    for source in model.universe.inside():
        text = logical(model.lines.get(source.path, []))
        if source.role in ('program', 'copybook'):
            declarations.append(PROCEDURE.split(text, 1)[0])
        elif source.role in ('job', 'proc'):
            jcl.append(text)
    layout = strip_quoted('\n'.join(declarations))
    field_names = re.findall(rf'(?m)^\s*(?:0[1-9]|[1-4][0-9]|66|77)\s+({NAME})\b', layout)
    packed = len(PACKED.findall(layout))
    redefines = len(re.findall(r'\bREDEFINES\b', layout))
    occurs = len(re.findall(r'\bOCCURS\b', layout))
    unkeyed = len(re.findall(r'\bOCCURS\b[^.]*?(?:\.|$)', layout)) - len(re.findall(r'\bOCCURS\b[^.]*?\bKEY\s+IS\b', layout))
    byte_offsets = any(REFMOD.search(strip_quoted(logical(model.lines.get(s.path, []))))
                       for s in model.universe.inside() if s.role == 'program') or any(
        re.search(r'\b(?:FIELDS|BUILD|OVERLAY)\s*=\s*\(\s*\d+\s*,\s*\d+', text) for text in jcl)
    stores = [name for name in ('vsam', 'relational_sql', 'ims') if hits[name]['source']]
    code_page_undefined = any(s.path.upper().startswith('APP/DATA/EBCDIC/') and s.role == 'data'
                              for s in model.universe.inside()) and not hits['code_page']['source']
    flags = [key for key, present in {'packed_binary': packed, 'redefines': redefines,
                                      'undefined_or_mixed_code_page': code_page_undefined,
                                      'unkeyed_tables': unkeyed, 'byte_offsets': byte_offsets,
                                      'hierarchical_segments': 'ims' in stores}.items() if present]
    raw = dict(stores=','.join(stores) or 'none', store_count=len(stores), flags=','.join(flags) or 'none',
               flag_count=len(flags), tables=len({name for s in model.universe.inside() if s.role == 'program'
                    for name in re.findall(r'\bCREATE\s+TABLE\s+([A-Z0-9_.]+)', logical(model.lines.get(s.path, [])))}),
               packed_fields=packed, redefines=redefines, occurs=occurs, unkeyed_tables=unkeyed,
               filler_fields=field_names.count('FILLER'), fields=len(field_names),
               filler_share=display_pct(pct(field_names.count('FILLER'), len(field_names))),
               indexed_keys=','.join(sorted(set(re.findall(rf'\b(?:ALTERNATE\s+)?RECORD\s+KEY\s+IS\s+({NAME})', layout)))) or 'none',
               alternate_indexes=len({name for text in jcl for name in
                                      re.findall(r'\bDEFINE\s+ALTERNATEINDEX\s*\(\s*NAME\s*\(\s*([^\s)]+)', text)}))
    return max(3 if len(stores) == 1 else 4 if stores else 0, band(len(flags), (0, 1, 2, 4))), raw


def workflow_counts(rows):
    groups = {}
    for kind in ('scheduled', 'documented-batch', 'submitted-batch', 'single-job'):
        selected = [row for row in rows if row['wf_kind'] == kind]
        if not selected:
            groups[kind] = None if kind == 'scheduled' else (0, 0, 0, 0, 0)
            continue
        units = {name for row in selected for name in (row['unit'], row['entry'], *fields(row['invokes'])) if is_unit(name)}
        units.update(name for row in selected for name in re.findall(r'UNIT-\d{4,}', row.get('proc_path', '')))
        gates = {(row['wf_id'], row['unit'], row['occurrence'], key) for row in selected for key in fields(row['gate_key'])}
        # Distinguish additional gates, even if they share a source statement.
        for row in selected:
            id_ = row['wf_id'], row['unit'], row['occurrence']
            if row['external_wait'] and row['external_wait'].lower() not in ('no', '-', 'unknown'):
                gates.add((*id_, f'wait:{row["external_wait"]}'))
            if row['day_offset'] and row['day_offset'] not in ('0', '-', 'unknown') and row.get('successor'):
                gates.update((*id_, f'cross-day:{key}') for key in fields(row['successor']))
        conditional = sum(bool(re.search(r'\b(?:IF|COND)\b', row['gate_type'], re.I)) for row in selected)
        groups[kind] = len(units), len(selected), len(gates), conditional, sum(not row['external_wait'] or not row['day_offset'] for row in selected)
    return groups


def rate(model, registers, *, coverage='standalone'):
    rows = []
    units = registers.get('units.csv', [])
    unit_register = 'units.csv' in registers
    edges = registers.get('call-edges.csv', [])
    gaps = registers.get('gaps.csv', [])
    integrations = registers.get('integrations.csv', [])
    hits, examples = technology(model)
    model.source_edges()
    scenarios = model.activation()
    model.data_bindings()
    inside_unreadable = any(path.startswith('app/') for path in model.universe.unreadable)
    unknown_units = (inside_unreadable or not unit_register
                     or {u.id for u in model.units} != {u['unit_id'] for u in units}
                     or any(number(row, 'active_lines') is None for row in units))
    live = {row['unit_id'] for row in units if row['active'] == 'yes'}
    source_missing = missing_live(edges, live) or any(edge.state == 'missing' and edge.literal
                        and (edge.origin in scenarios['documented'] or edge.kind == 'entry' and edge.origin.startswith('TRAN:app/csd/'))
                        for edge in model.edges.values())
    partial = coverage == 'partial'

    def result(n, low, high, raw, reason, evidence):
        name, weight = DIMENSIONS[n - 1]
        gap_ids = sorted({g['gap_id'] for g in gaps if contains_dimension(g, n) and GAP_ID.fullmatch(g['gap_id'])}) if high != low else []
        if high != low and not gap_ids:
            warn(f'Dimension {n}: no registered GAP ID for open bound ({reason})')
        rows.append(dict(number=n, name=name, weight=weight, rating_low=low, rating_high=high,
                         raw_metric=raw_pairs(raw), range_reason=reason if high != low else '',
                         method='script', label='INFERRED' if high == low or low else 'REQUIRES-SME',
                         label_reason='Static observations and computed bounds; no runtime observation',
                         evidence=evidence, gap_id=joined(gap_ids)))

    def dim_gaps(n):
        return any(contains_dimension(gap, n) for gap in gaps)

    def sum_lines(selected):
        return sum(number(row, 'active_lines') or 0 for row in selected)

    def active_rows(scenario):
        return [row for row in units if row['unit_id'] in scenarios[scenario]]

    attribution = Counter(s.side for s in model.universe.sources if '!' not in s.path)
    support = {path for unit in model.units if unit.id in scenarios['documented'] for path in unit.support}
    if scenarios['documented'] & {u.id for u in model.units if 'confirmed-transaction' in u.roots}:
        support.update(s.path for s in model.universe.inside() if s.role == 'CICS definition')
    breakdown = Counter()
    support_counts = Counter()
    for source in model.universe.inside():
        if source.role in UNITS or source.role not in LANGUAGES:
            continue
        prefix = 'active' if source.path in support else 'inactive'
        tag = re.sub(r'[^a-z]+', '_', source.language.lower())
        support_counts[f'{prefix}_support_{tag}_members'] += 1
        if source.text is not None:
            breakdown[f'{prefix}_support_{tag}_lines'] += len(model.lines[source.path])
    lower_lines = sum_lines(active_rows('confirmed'))
    upper_lines = sum_lines(units)
    documented_lines = sum_lines(active_rows('documented'))
    total_support = sum(v for key, v in breakdown.items() if key.startswith('active_'))
    raw = {'inside_files': attribution['INSIDE'], 'outside_files': attribution['OUTSIDE'],
           'unattributed_files': sum(s.role == 'unattributed' for s in model.universe.sources if '!' not in s.path),
           'unreadable_inside': sum(p.startswith('app/') for p in model.universe.unreadable),
           'all_unit_lines': upper_lines if unit_register else 'unknown',
           'active_support_lines': total_support, 'documented_with_support_lines': documented_lines + total_support if unit_register else 'unknown',
           'documented_unit_band': band(documented_lines, VOLUME_BANDS) if unit_register else 'unknown',
           'documented_with_support_band': band(documented_lines + total_support, VOLUME_BANDS) if unit_register else 'unknown'}
    for scenario in scenarios:
        raw[f'{scenario}_units'] = len(scenarios[scenario])
        raw[f'{scenario}_lines'] = sum_lines(active_rows(scenario)) if unit_register else 'unknown'
    raw.update(sorted((support_counts + breakdown).items()))
    variant_changes = model.universe.variants()
    for state in ('added', 'different', 'unknown'):
        paths = [path for path, outcome in sorted(variant_changes.items()) if outcome == state]
        raw[f'variant_{state}_count'] = len(paths)
        raw[f'variant_{state}_members'] = ','.join(paths)
    low = band(lower_lines, VOLUME_BANDS)
    result(1, low, low if not unknown_units and band(upper_lines, VOLUME_BANDS) == low else 4, raw,
           'Unit lines or scheduled activity do not establish one volume band',
           'Summed units.csv active_lines by activation closure; distinct supporting members counted once via fixed-format readers')

    confirmed = active_rows('confirmed')
    b_top = sum_lines(row for row in confirmed if (number(row, 'vg_floor') or 0) > 10)
    b_floor = 0 if unknown_units else pct(b_top, upper_lines) or 0
    raw = dict(a_floor=0, b_floor=display_pct(b_floor), b_floor_numerator=b_top if unit_register else 'unknown',
               b_floor_denominator=upper_lines if not unknown_units else 'unknown')
    for scenario in scenarios:
        selected = active_rows(scenario)
        known = unit_register and all(number(row, 'active_lines') is not None and number(row, 'vg') is not None and number(row, 'evg') is not None for row in selected)
        raw[f'{scenario}_a'] = display_pct(pct(sum_lines(row for row in selected if (number(row, 'evg') or 0) > 1), sum_lines(selected))) if known else 'unknown'
        raw[f'{scenario}_b'] = display_pct(pct(sum_lines(row for row in selected if (number(row, 'vg') or 0) > 10), sum_lines(selected))) if known else 'unknown'
    result(2, band(b_floor / 2, FLOW_BANDS), 4, raw, 'No adequate compiler control-flow graph; essential complexity is an estimate',
           'units.csv vg, vg_floor, evg and active_lines; confirmed-root fixed point with all INSIDE unit lines as upper denominator')

    low, raw = representation(model, hits)
    result(3, low, 4 if inside_unreadable else low, raw, 'Some INSIDE source could not be read',
           f'INSIDE fixed-format declarations, EBCDIC paths and SORT operands; regexes {QUERIES["vsam"]} / {QUERIES["relational_sql"]} / {QUERIES["ims"]}')

    # Online means run by a transaction. A component also holds the batch programs of a job it submits.
    online = [u for u in active_rows('confirmed') if u['unit_type'] == 'program']
    doc = active_rows('documented')
    online_code = [logical(model.lines.get(s.path, [])) for s in model.universe.inside() if s.role == 'program']
    stateful = any(re.search(r'\bEXEC\s+CICS\s+RETURN\b(?:(?!END-EXEC).)*\bCOMMAREA\s*\(', text, re.S) for text in online_code)
    multiple_paths = any(edge.kind == 'xctl' and edge.established and is_unit(edge.origin) for edge in model.edges.values())
    tx_roots = sum('confirmed-transaction' in u.roots for u in model.units)
    batch = any(unit.kind == 'job' for unit in model.units)
    low = 4 if tx_roots and (stateful or multiple_paths) else (2 if batch else 3) if tx_roots else 0
    raw = dict(online_units=len(online) if unit_register else 'unknown', batch_units=len(doc) - len(online) if unit_register else 'unknown',
               online_lines=sum_lines(online) if unit_register else 'unknown', batch_lines=documented_lines - sum_lines(online) if unit_register else 'unknown',
               online_unit_share=display_pct(pct(len(online), len(doc))) if unit_register else 'unknown',
               online_line_share=display_pct(pct(sum_lines(online), documented_lines)) if unit_register else 'unknown',
               batch_unit_share=display_pct(pct(len(doc) - len(online), len(doc))) if unit_register else 'unknown',
               batch_line_share=display_pct(pct(documented_lines - sum_lines(online), documented_lines)) if unit_register else 'unknown',
               stateful=yes(stateful), multi_path=yes(multiple_paths), confirmed_online_handlers=tx_roots)
    result(4, low, 4 if inside_unreadable or not (tx_roots or batch) else low, raw,
           'Execution paths could not be established from all source',
           'Enabled INSIDE CICS transaction entries and the programs they call, EXEC CICS RETURN with COMMAREA, XCTL targets, and JCL JOB members')

    confirmed_layers = [key for key in ('generator_4gl', 'cics_commands', 'bms_maps', 'ims') if hits[key]['source']]
    vendor = bool(hits['vendor_routines']['source'] and not any(hits['definition_lookup_cee'].values()))
    low = band(len(confirmed_layers), (0, 1, 2, 4))
    high = 4 if inside_unreadable else band(len(confirmed_layers) + vendor, (0, 1, 2, 4))
    raw = {'confirmed_layers': ','.join(confirmed_layers), 'vendor_runtime_or_layer': yes(vendor)}
    for key, scope_counts in hits.items():
        for scope, count in scope_counts.items():
            raw[f'{key}_{scope}_hits'] = count
            if (key, scope) in examples:
                raw[f'{key}_{scope}_example'] = examples[key, scope]
        raw[f'{key}_query'] = QUERIES[key]
    result(5, low, high, raw, 'Source-less vendor routines may be part of the base language runtime; unreadable source, if any, limits coverage',
           joined(sorted(set(examples.values()))) or 'Scoped case-insensitive technology queries in raw_metric over logical evidence statements')

    work = workflow_counts(registers.get('workflows.csv', []))
    raw = {}
    for kind, counts in work.items():
        for index, key in enumerate(('units', 'steps', 'gates', 'conditional_steps', 'unknown_wait_or_day_rows')):
            raw[f'{kind.replace("-", "_")}_{key}'] = counts[index] if counts is not None and 'workflows.csv' in registers else 'unknown'
    scheduled = work['scheduled']
    low = max(band(scheduled[i], stops) for i, stops in enumerate(((5, 20, 75, 200), (25, 100, 500, 2000), (0, 3, 10, 25)))) if scheduled else 0
    result(6, low, 4 if not scheduled or scheduled[-1] or dim_gaps(6) else low, raw,
           'Confirmed schedule, calendar or workflow gating is not fully established',
           f'workflows.csv grouped by wf_kind and job occurrence; scheduler query {QUERIES["scheduler_product"]} over evidence')

    endpoints = {r['endpoint'] for r in integrations if r['type'] in ENDPOINT_TYPES and r['d7_scope'] == 'confirmed'}
    candidates = {r['endpoint'] for r in integrations if r['type'] in ENDPOINT_TYPES and r['d7_scope'] == 'candidate'} - endpoints
    found = 'integrations.csv' in registers
    low = band(len(endpoints), (1, 5, 15, 50))
    result(7, low, 4 if not found or 'gaps.csv' not in registers or source_missing or dim_gaps(7) else low,
           dict(confirmed_endpoints=len(endpoints) if found else 'unknown', candidate_endpoints=len(candidates) if found else 'unknown'),
           'A missing integration input, source, or dataset producer/consumer can hide further endpoints',
           'integrations.csv distinct endpoint where allowed endpoint type and d7_scope=confirmed; gaps.csv D7 limits')

    crossing = set()
    possible = set()
    peers = set()
    established_pairs = set()
    all_pairs = set()
    for row in edges:
        if row['target_state'] == 'platform' or row['kind'] == 'return-transid':
            continue
        pair = row['from_unit'], row['to_unit']
        established = site_established(row)
        all_pairs.add(pair)
        if established:
            established_pairs.add(pair)
        if row['crosses_boundary'] == 'yes':
            if established:
                peers.update(end for end in pair if not is_inside_origin(end))
                crossing.add(pair)
            else:
                possible.add(pair)
    possible -= crossing

    def crossing_components(pairs, boundary):
        return {frozenset(group) for group in components(pairs)
                if any(a in group and b in group for a, b in boundary)}

    established_cycles = crossing_components(established_pairs, crossing)
    combined_cycles = crossing_components(all_pairs, crossing | possible)
    cycle_count = len(established_cycles)
    # Possible edges can expand or merge established groups without increasing their count.
    maybe_cycles = len(combined_cycles - established_cycles)
    low = max(band(len(peers), (0, 1, 3, 6)), band(len(crossing), (0, 1, 5, 15)), 4 if cycle_count else 0)
    found_edges = 'call-edges.csv' in registers
    unknown_peers = any(row['crosses_boundary'] == 'yes' and row['peer_readiness'] == 'unknown' for row in edges)
    opaque = any(not path.startswith('app/') or '!' in path for path in model.universe.unreadable) or any(
        source.text is None and re.search(r'!loadlib/[^/]+\.(?:so|mod)$', source.path, re.I)
        for source in model.universe.sources)
    result(8, low, 4 if partial or not found_edges or 'gaps.csv' not in registers or source_missing or unknown_peers or opaque or possible or dim_gaps(8) else low,
           dict(neighbours=len(peers) if found_edges else 'unknown', established_crossings=len(crossing) if found_edges else 'unknown',
                possible_crossings=len(possible) if found_edges else 'unknown', crossing_cycles=cycle_count if found_edges else 'unknown',
                possible_crossing_cycles=maybe_cycles if found_edges else 'unknown', opaque_outside_evidence=yes(opaque), estate_coverage=coverage),
           'Missing or ambiguous peer source, a possible crossing, or incomplete estate coverage can change the band',
           'call-edges.csv distinct directed crossing pairs; literal/resolved sites establish the edge; strongly connected components span the boundary')

    shared_db = {r['endpoint'] for r in integrations if r['type'] == 'shared-database-object'}
    db_open = any('symbolic' in row.get('db_refs', '') for row in units) or any(
        re.search(r'\bCREATE\s+(?:VIEW|SYNONYM)\b', text) for text in online_code)
    low = band(len(shared_db), SHARED_BANDS)
    result(9, low, 4 if partial or not found or 'gaps.csv' not in registers or source_missing or db_open or dim_gaps(9) else low,
           dict(shared_database_objects=len(shared_db) if found else 'unknown', relational_sql_source_hits=hits['relational_sql']['source'],
                ims_source_hits=hits['ims']['source'], relational_sql_query=QUERIES['relational_sql'], ims_query=QUERIES['ims']),
           'Missing source or unresolved database objects can change the band',
           f'INSIDE regexes {QUERIES["relational_sql"]} / {QUERIES["ims"]}; integrations.csv shared-database-object; gaps.csv D9 limits')

    shared_dsn = [r for r in integrations if r['type'] == 'shared-dataset'
                  and dataset_name(r['endpoint']) and not re.search(r'[&*]', r['endpoint'])]
    names_ = {dataset_name(r['endpoint']) for r in shared_dsn}
    weak = any(r['other_side_missing'].lower() in ('yes', 'true', 'unknown') or r['fragile_handoff'].lower() in ('unknown', 'candidate') for r in shared_dsn)
    fragile = any(r['fragile_handoff'].lower() == 'yes' for r in shared_dsn)
    unit_dsn = {name for row in units for name, _, _, _ in parse_refs(row['dsn_refs']) if dataset_name(name)}
    references_only = {dataset_name(name) for name in model.datasets['base']} - unit_dsn - {''}
    low = max(band(len(names_), SHARED_BANDS), 3 if fragile else 0)
    result(10, low, 4 if partial or not found or 'gaps.csv' not in registers or weak or dim_gaps(10) else low,
           dict(shared_dataset_names=len(names_) if found else 'unknown', unit_dataset_names=len(unit_dsn) if unit_register else 'unknown',
                definition_only_names=len(references_only) if unit_register else 'unknown', dataset_names=len(references_only | unit_dsn) if unit_register else 'unknown',
                fragile_handoff=yes(fragile)), 'Unresolved hand-off, dataset definition, or other side can change the band',
           'integrations.csv shared-dataset; units.csv dsn_refs; catalogue entry and CICS DSNAME scans over INSIDE evidence')
    return rows


def readiness(registers, model):
    units = registers.get('units.csv', [])
    edges = registers.get('call-edges.csv', [])
    integrations = registers.get('integrations.csv', [])
    backlog = registers.get('backlog.csv', [])
    available = set(registers)
    presence, static = {}, {}
    for edge in edges:
        if not is_inside_origin(edge['from_unit']) or edge['target_state'] == 'platform':
            continue
        rowsites, resolutions = fields(edge['sites']), fields(edge['resolution'])
        if edge['target_state'] == 'unknown':
            for site in rowsites:
                presence['unknown-target-site', site] = False
        else:
            target = ('target', edge['to_unit'])
            presence[target] = presence.get(target, False) or edge['target_state'] == 'present'
        if edge['kind'] in ('call', 'xctl', 'return-transid'):
            for site, resolution in zip(rowsites, resolutions, strict=True):
                key = 'transfer', site
                static[key] = static.get(key, True) and resolution != 'candidate'
    for row in units:
        for kind, column in (('copy', 'copy_refs'), ('dataset', 'dsn_refs'), ('object', 'db_refs')):
            for name, state, binding, site in parse_refs(row[column]):
                if state == 'platform':
                    continue
                key = kind, name
                presence[key] = presence.get(key, False) or state in ('resolved', 'present')
                if column in ('dsn_refs', 'db_refs'):
                    # Dataset names deduplicate across sites; SQL deduplicates by statement.
                    static_key = kind, name if kind == 'dataset' else site or name
                    static[static_key] = static.get(static_key, True) and binding == 'literal'
    required, decisions = {}, {}
    good = {'CONFIRMED', 'INFERRED'}
    confidence = []
    signals = {}
    for row in backlog:
        affects = row['affects'].lower()
        if re.search(r'\b(?:readiness[ :_-]*|r)3\b', affects) or row['kind'].lower() in ('artifact', 'required-artifact'):
            required[row.get('item', '')] = row['state'] == 'resolved'
        if re.search(r'\b(?:readiness[ :_-]*|r)6\b', affects) or row['kind'].lower() in ('decision', 'platform-decision'):
            decisions[row.get('item', '')] = row['state'] == 'resolved'
        if row['signal_type'] and row['unit_id']:
            key = row['signal_type'], row['unit_id']
            signals[key] = signals.get(key, True) and row['label'] in good
    confidence.extend(signals.values())
    for name in ('units.csv', 'call-edges.csv', 'dead-code.csv', 'integrations.csv', 'workflows.csv'):
        confidence.extend(row['label'] in good for row in registers.get(name, [])
                          if (name != 'dead-code.csv' or row['row_kind'] == 'finding') and
                          (name != 'call-edges.csv' or row['crosses_boundary'] != 'yes' or is_inside_origin(row['from_unit'])))
    visibility = []
    for row in integrations:
        if row['type'] not in SHARED_TYPES:
            continue
        owner = row['owner'].strip().lower()
        peer_paths = [peer.removeprefix('OUTSIDE:') for peer in fields(row['outside_peers'])]
        other_side = any(path in model.sources and (model.sources[path].text is not None
                         or model.sources[path].role == 'data' and path not in model.universe.unreadable) for path in peer_paths)
        visibility.append(owner not in ('', '-', 'unknown', 'unresolved', 'n/a') and other_side
                          and row['other_side_missing'].strip().lower() == 'no')
    complete_refs = {'units.csv', 'call-edges.csv'} <= available and all(
        u.end is not None for u in model.units) and {u.id for u in model.units} == {row['unit_id'] for row in units}
    complete_artifacts = 'backlog.csv' in available and bool(required)
    complete_decisions = 'backlog.csv' in available and bool(decisions)
    complete_findings = {'backlog.csv', 'units.csv', 'call-edges.csv', 'dead-code.csv', 'integrations.csv', 'workflows.csv'} <= available
    return [(sum(values), len(values)) if known else (None, None) for values, known in (
        (list(presence.values()), complete_refs), (list(static.values()), complete_refs),
        (list(required.values()), complete_artifacts), (confidence, complete_findings),
        (visibility, 'integrations.csv' in available), (list(decisions.values()), complete_decisions),
    )]


def score_row(dimensions, readiness_counts, gaps, snapshot, run_date, *, coverage='standalone'):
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
    gap_ids = {ident for dimension in dimensions for ident in fields(dimension['gap_id'])}
    for index in unknown:
        matching = {gap['gap_id'] for gap in gaps if GAP_ID.fullmatch(gap['gap_id']) and re.search(
                    rf'\b(?:readiness[ :_-]*|r){index}\b|{READINESS[index - 1]}', gap['limits_classifications'], re.I)}
        if not matching:
            warn(f'Readiness {index}: denominator cannot be established and no corresponding GAP ID was supplied')
        gap_ids.update(matching)
    labels = {dimension['label'] for dimension in dimensions}
    if unknown:
        labels.add('REQUIRES-SME')
    # Computing a bound does not strengthen the evidence behind it.
    label = next(value for value in ('REQUIRES-SME', 'ASSUMED', 'INFERRED', 'CONFIRMED') if value in labels)
    reason = 'Weighted rating bounds and minimum known readiness; no runtime execution inferred'
    if label in ('REQUIRES-SME', 'ASSUMED'):
        reason += '; retains the weakest label of the rating or readiness basis'
    if unknown:
        reason += '; unknown readiness denominators: ' + ', '.join(READINESS[i - 1] for i in unknown)
    row.update(headline=f'{headline:.1f}' if headline is not None else 'unknown',
               headline_status='PROVISIONAL' if unknown else 'FINAL' if headline is not None else 'unknown',
               band=readiness_band, snapshot_id=snapshot, run_date=run_date, method='script',
               label=label, label_reason=reason, gap_id=joined(sorted(gap_ids)),
               evidence=('In-run dimensions.csv weighted bounds; units.csv, call-edges.csv, backlog.csv, dead-code.csv, '
                         'integrations.csv and workflows.csv readiness inputs; gaps.csv limitations'))
    return row


def load_score_inputs(requested):
    registers = {}
    for name in INPUT_FIELDS:
        if name in requested:
            try:
                registers[name] = read_register(name)
            except AssessmentError as exc:
                warn(str(exc))
        else:
            warn(f'Score input not authorized or unavailable: {name}')
    return registers


def run(args):
    metric_mode = args.mode == 'metrics'
    selected = names(args.write, METRIC_FILES if metric_mode else SCORE_FILES)
    usable = []
    for name in selected:
        try:
            guarded(OUT / name, missing=True)
            usable.append(name)
        except (AssessmentError, OSError):
            warn(f'Output blocked: {name}')
    if not usable:
        return 1
    if metric_mode:
        if args.pass_number == 2:
            gap_map, dead_classes = annotations(read_register('gaps.csv'), read_register('dead-code.csv'))
    else:
        requested = names(args.read, set(INPUT_FIELDS), empty=True)
        if not re.fullmatch(r'(?:[a-f0-9]{40}|[a-f0-9]{64})(?:\+local)?', args.snapshot):
            raise AssessmentError('Snapshot must be a full Git hash with optional +local')
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', args.run_date):
            raise AssessmentError('Run date must use YYYY-MM-DD')
        try:
            date.fromisoformat(args.run_date)
        except ValueError:
            raise AssessmentError('Run date is not a valid calendar date') from None
    universe = Universe.load(args.evidence)
    model = Model(universe)
    failed = len(usable) != len(selected)
    if metric_mode:
        outputs = collect_metrics(model)
        for key, reason in sorted(model.cics_gaps.items()):
            warn(f'Unresolved CICS binding: {key} ({reason})')
    else:
        registers = load_score_inputs(requested)
        dimensions = rate(model, registers)
        outputs = {'dimensions.csv': dimensions}
        if 'score.csv' in usable:
            try:
                outputs['score.csv'] = [score_row(dimensions, readiness(registers, model),
                                                  registers.get('gaps.csv', []), args.snapshot, args.run_date)]
            except ValueError:
                usable.remove('score.csv')
                failed = True
                warn('score.csv: readiness input lists do not align')
    for name in usable:
        rows = outputs[name]
        try:
            if metric_mode and args.pass_number == 2:
                map_gaps(rows, gap_map)
                if name == 'units.csv':
                    for row in rows:
                        if row['active'] == 'no':
                            row['dead_class'] = dead_classes.get(row['unit_id'], '')
            write_register(name, rows)
        except (AssessmentError, OSError) as exc:
            failed = True
            warn(f'{name}: {exc if isinstance(exc, AssessmentError) else type(exc).__name__}')
    return int(failed)


def main():
    args = cli().parse_args()
    try:
        return run(args)
    except AssessmentError as exc:
        warn(str(exc))
    except (OSError, UnicodeError, csv.Error, ValueError) as exc:
        warn(f'{args.mode} blocked: {type(exc).__name__}')
    return 1


if __name__ == '__main__':
    sys.exit(main())
