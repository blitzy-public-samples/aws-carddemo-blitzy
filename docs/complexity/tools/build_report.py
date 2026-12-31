#!/usr/bin/env python3
"""Build the deterministic, offline CardDemo assessment report using Python 3.

Run ``python3 docs/complexity/tools/build_report.py --read units.csv,score.csv``
(or pass an empty list). Only named registers are opened; unavailable inputs
leave their views visibly incomplete. Use the assessment's guarded ``build``
helper to check ``can_write`` and ``have`` before invoking Python and call
``made`` only after success. When builds may overlap in one checkout, every
caller must run the unchanged helper under this lock:

    ( flock -x 9 && build ) 9< "$OUT/tools"

This serializes the ownership check, publication and recording together. Lock
``$OUT/tools``, not ``$OUT``: the builder locks the report directory itself when
replacing an existing report.

This builder stages and publishes only report.html beside the registers, never
through links. Builds need POSIX descriptor-relative no-follow I/O, hard links,
and directory locking; help is available without them. The builder uses no
source, clock, network resources, or third-party libraries. The nine views
describe static evidence; their native details disclose CSV lineage.
"""

import argparse
import csv
import errno
import math
import os
import re
import stat
import sys
import textwrap
from collections import defaultdict
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from html import escape
from itertools import count
from pathlib import Path

try:
    import fcntl
except ImportError:
    fcntl = None

REGISTERS = {
    'units.csv': ('unit_id', 'name'),
    'paragraphs.csv': ('unit_id', 'paragraph'),
    'call-edges.csv': ('from_unit', 'to_unit', 'kind'),
    'gaps.csv': ('gap_id',),
    'workflows.csv': ('wf_id', 'wf_kind', 'step_order'),
    'integrations.csv': ('int_id', 'endpoint', 'type'),
    'dead-code.csv': ('row_kind', 'dead_id'),
    'backlog.csv': ('bl_id',),
    'dimensions.csv': ('number', 'name'),
    'score.csv': ('snapshot_id', 'run_date', 'score_low', 'score_high', 'status'),
}


def safe_name(value, pattern):
    """Show short lowercase identifiers, not arbitrary command-line text."""
    return f' {value!r}' if len(value) <= 32 and re.fullmatch(pattern, value) else ''


class ReportParser(argparse.ArgumentParser):
    def reject(self, reason):
        self.print_usage(sys.stderr)
        self.exit(2, f'{self.prog}: error: {reason}\n')

    def read_list(self, value):
        names = []
        for name in value.split(',') if value else ():
            if name in names:
                reason = 'duplicate CSV basename'
            elif name not in REGISTERS:
                reason = 'CSV basename has surrounding whitespace' if name != name.strip() else 'unknown CSV basename'
            else:
                names.append(name)
                continue
            label = safe_name(name.strip(' '), r'[a-z]{1,12}(?:-[a-z]{1,12})*\.csv')
            self.reject(f'--read: {reason}{label}')
        return names

    def parse_read(self, argv):
        # Argparse formats help and usage; this exact grammar never echoes its raw argument errors.
        arguments = iter(sys.argv[1:] if argv is None else argv)
        requested = None
        for argument in arguments:
            if argument in ('-h', '--help'):
                self.print_help()
                self.exit()
            option, separator, value = argument.partition('=')
            if option != '--read':
                if option.startswith('-'):
                    label = safe_name(option, r'--?[a-z]{1,12}(?:-[a-z]{1,12})*')
                    self.reject(f'unrecognized option{label}; expected --read')
                self.reject('unexpected argument; expected --read')
            if requested is not None:
                self.reject('--read may be specified only once')
            if not separator:
                value = next(arguments, None)
                if value is not None and value.partition('=')[0] == '--read':
                    self.reject('--read may be specified only once')
                if value is None or value.startswith('-'):
                    self.reject('--read requires a comma-separated list or an empty string')
            requested = self.read_list(value)
        if requested is None:
            self.reject('--read is required')
        return requested


def supports_report_io():
    dir_fd = getattr(os, 'supports_dir_fd', ())
    nofollow = getattr(os, 'supports_follow_symlinks', ())
    return (all(getattr(os, flag, 0) for flag in ('O_DIRECTORY', 'O_NOFOLLOW', 'O_NONBLOCK'))
            and all(getattr(os, name, None) in dir_fd for name in ('open', 'stat', 'link', 'rename', 'unlink'))
            and all(getattr(os, name, None) in nofollow for name in ('stat', 'link'))
            and all(hasattr(os, name) for name in ('fchmod', 'fchown', 'fsync'))
            and all(hasattr(fcntl, name) for name in ('flock', 'LOCK_EX', 'LOCK_UN')))


def open_report_file(directory, name, flags, mode=0o666):
    return os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, mode, dir_fd=directory)


@contextmanager
def report_directory():
    """Walk the lexical directory chain, without resolving or following links."""
    if '..' in Path(__file__).parts:
        raise ValueError('parent traversal in script path')
    script = Path(os.path.abspath(__file__))
    if script.parent.name != 'tools' or script.parent.parent.name != 'complexity':
        raise ValueError('invalid script placement')
    out = script.parent.parent
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(out.anchor, directory_flags)
    try:
        for part in out.parts[1:]:
            child = os.open(part, directory_flags, dir_fd=directory)
            os.close(directory)
            directory = child
        tools = os.open('tools', directory_flags, dir_fd=directory)
        try:
            if not stat.S_ISREG(os.stat(script.name, dir_fd=tools, follow_symlinks=False).st_mode):
                raise ValueError('invalid script file')
        finally:
            os.close(tools)
        yield directory
    finally:
        os.close(directory)


class RegisterError(ValueError):
    """An unusable CSV with a diagnostic that contains no source data."""


def read_csv(directory, name):
    """Read one caller-selected register; reject structurally unusable files."""
    if name not in REGISTERS:
        raise RegisterError('not an allowed register')
    entry = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if not stat.S_ISREG(entry.st_mode):
        raise RegisterError('unsafe input: not a regular file')
    fd = open_report_file(directory, name, os.O_RDONLY)
    with os.fdopen(fd, encoding='utf-8', newline='') as source:
        opened = os.fstat(source.fileno())
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(entry, opened):
            raise RegisterError('unsafe input: file changed during open')
        # A field cannot have more decoded characters than the completed file has bytes.
        previous_limit = csv.field_size_limit(min(opened.st_size, sys.maxsize))
        try:
            reader = csv.DictReader(source, strict=True)
            fields = reader.fieldnames or []
            if (len(fields) != len(set(fields)) or '' in fields
                    or not set(REGISTERS[name]) <= set(fields)):
                raise RegisterError('malformed CSV: missing, blank or duplicate header')
            rows = list(reader)
        except csv.Error as error:
            if str(error).startswith('field larger than field limit'):
                raise RegisterError('CSV field exceeds the size limit') from error
            raise RegisterError('malformed CSV: invalid quoting or syntax') from error
        finally:
            csv.field_size_limit(previous_limit)
        if any(None in row or None in row.values() for row in rows):
            raise RegisterError('malformed CSV: row does not match header')
        if name == 'score.csv' and len(rows) != 1:
            raise RegisterError('malformed CSV: expected one score row')
        return rows


def load_registers(directory, requested):
    data, unavailable = {}, {}
    for name in sorted(requested):
        try:
            data[name] = read_csv(directory, name)
        except RegisterError as error:
            unavailable[name] = str(error)
        except UnicodeDecodeError:
            unavailable[name] = 'not valid UTF-8'
        except FileNotFoundError:
            unavailable[name] = 'file is missing'
        except PermissionError:
            unavailable[name] = 'permission denied'
        except OSError as error:
            unavailable[name] = ('unsafe input: not a regular file'
                                 if error.errno in {errno.ELOOP, errno.EISDIR} else 'file could not be read')
        if name in unavailable:
            print(f'Unavailable input: {name} ({unavailable[name]}).', file=sys.stderr)
    return data, unavailable


def target_state(info):
    # Reads can change atime; only identity, contents and write-relevant metadata matter.
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_uid, info.st_gid,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@contextmanager
def report_target(directory):
    """Snapshot the authorized target and keep its inode pinned until publication."""
    try:
        entry = os.stat('report.html', dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        entry = None
    if entry is None:
        yield None
        return
    if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
        raise ValueError('not a regular, singly linked target')
    # Require write access to the existing file, not just to its directory.
    fd = open_report_file(directory, 'report.html', os.O_WRONLY)
    try:
        if target_state(entry) != target_state(os.fstat(fd)):
            raise ValueError('target changed during open')
        yield entry
    finally:
        os.close(fd)


def stage_report(fd, page, original):
    """Complete the staging file (including permissions) before publication."""
    try:
        pending = memoryview(page.encode('utf-8'))
        while pending:
            written = os.write(fd, pending)
            if not written:
                raise OSError('short write')
            pending = pending[written:]
        if original is not None:
            staged = os.fstat(fd)
            if (staged.st_uid, staged.st_gid) != (original.st_uid, original.st_gid):
                os.fchown(fd, original.st_uid, original.st_gid)
            mode = stat.S_IMODE(original.st_mode)
            os.fchmod(fd, mode)
            if stat.S_IMODE(os.fstat(fd).st_mode) != mode:
                raise ValueError('target permissions could not be preserved')
        os.fsync(fd)
    finally:
        os.close(fd)


def write_report(directory, page, original):
    """Publish a complete page without clobbering a newly occupied path."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    mode = 0o666 if original is None else 0o600
    for sequence in count():
        temporary = f'.report.html.{os.getpid()}.{sequence}.tmp'
        try:
            fd = open_report_file(directory, temporary, flags, mode)
        except FileExistsError:
            continue
        break
    try:
        stage_report(fd, page, original)
        if original is None:
            # Linking is atomic and fails if another publisher acquired the free name.
            os.link(temporary, 'report.html', src_dir_fd=directory, dst_dir_fd=directory,
                    follow_symlinks=False)
        else:
            # Serialize verifiers and replacements made by builders in this directory.
            fcntl.flock(directory, fcntl.LOCK_EX)
            try:
                current = os.stat('report.html', dir_fd=directory, follow_symlinks=False)
                if target_state(original) != target_state(current):
                    raise ValueError('target changed during build')
                os.rename(temporary, 'report.html', src_dir_fd=directory, dst_dir_fd=directory)
                temporary = None
            finally:
                fcntl.flock(directory, fcntl.LOCK_UN)
    finally:
        if temporary is not None:
            os.unlink(temporary, dir_fd=directory)


def integer(row, field, low=0, high=2**53 - 1):
    value = row.get(field, '').strip()
    if not re.fullmatch(r'[0-9]{1,16}', value):
        return None
    number = int(value)
    return number if low <= number <= high else None


def decimal_value(value, low=0, high=100):
    if not re.fullmatch(r'[0-9]{1,16}(?:\.[0-9]{1,16})?', value):
        return None
    try:
        number = Decimal(value)
    except InvalidOperation:
        return None
    return number if low <= number <= high else None


def amount(row, field, places, percent=False):
    value = row.get(field, '').strip()
    if percent and value.casefold() in {'n/a', 'unknown'}:
        return 'N/A' if value.casefold() == 'n/a' else 'Unknown'
    number = decimal_value(value.removesuffix('%') if percent else value)
    return f'{number:.{places}f}' + ('%' if percent else '') if number is not None else 'Unknown'


def split_field(row, field):
    value = row.get(field, '')
    return [part.strip() for part in value.split(';')] if value else []


def aligned(row, fields):
    columns = [split_field(row, field) for field in fields]
    if not columns or not columns[0] or any(len(col) != len(columns[0]) for col in columns):
        return None
    return list(zip(*columns))


def main(argv=None):
    parser = ReportParser(prog='build_report.py', description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument('--read', required=True, metavar='BASENAMES',
                        help='comma-separated CSV basenames (or an empty string): ' + ', '.join(sorted(REGISTERS)))
    requested = parser.parse_read(argv)
    if not supports_report_io():
        print('Unsupported platform: building report.html requires POSIX no-follow directory-relative '
              'file operations, hard links and directory locking.', file=sys.stderr)
        return 1
    try:
        with report_directory() as directory:
            try:
                with report_target(directory) as original:
                    data, unavailable = load_registers(directory, requested)
                    write_report(directory, build_page(data, unavailable), original)
            except (OSError, ValueError):
                print('Write refused: report.html is not a safe, writable target.', file=sys.stderr)
                return 1
    except (OSError, ValueError):
        print('Report directory refused: use the regular script and its real directory chain.',
              file=sys.stderr)
        return 1
    return 0


CSS = '''
:root { color-scheme:light; --ink:#16283b; --muted:#4b5b6d; --rule:#ced8e0;
  --surface:#fff; --accent:#155069; --wash:#f2f6f8; }
* { box-sizing:border-box; }
body { margin:0; background:#e9eff3; color:var(--ink); font:16px/1.45 system-ui,sans-serif;
  overflow-wrap:anywhere; }
header, main, footer { width:min(100% - 2rem, 1140px); margin-inline:auto; }
header { padding:2.7rem 0 1.1rem; }
h1, h2, h3, h4, p { margin:0 0 .55em; }
h1 { font-size:clamp(1.9rem,4vw,3.1rem); line-height:1.1; letter-spacing:-.035em; }
h2 { font-size:1.55rem; letter-spacing:-.02em; }
h3 { font-size:1.12rem; }
h4 { font-size:1rem; }
.kicker { color:var(--accent); text-transform:uppercase; font-size:.78rem; font-weight:750;
  letter-spacing:.11em; }
.caption, .explanation, footer { color:var(--muted); }
nav { display:flex; flex-wrap:wrap; gap:.35rem 1rem; margin:1rem 0 .2rem; font-size:.9rem; }
a { color:var(--accent); }
nav a[aria-current="location"] { text-decoration-style:double; }
code { font-size:.88em; white-space:normal; }
.view { background:var(--surface); padding:clamp(.85rem,2.3vw,1.65rem); border:1px solid var(--rule);
  border-radius:.8rem; margin-bottom:1rem; }
.notice, .score { background:var(--wash); padding:.85rem 1rem; border-left:4px solid var(--accent);
  margin:.75rem 0; }
.score strong { font-size:1.45rem; }
svg.viz { width:100%; height:auto; display:block; }
svg text { fill:var(--ink); font-family:system-ui,sans-serif; font-variant-numeric:tabular-nums; }
.axis { stroke:#6e7e8a; stroke-width:1; }
.guide { stroke:#6e7e8a; stroke-dasharray:5 4; }
.strong { font-weight:700; }
.halo { paint-order:stroke; stroke:var(--surface); stroke-width:5px; stroke-linejoin:round; }
.arc { fill:none; stroke:#566b7b; stroke-width:1; opacity:.58; }
.arc.possible { stroke-dasharray:1 3; }
.arc.crossing { stroke:#58370d; stroke-width:2; stroke-dasharray:6 3; opacity:1; }
.arc.crossing.possible { stroke-dasharray:6 3 1 3; }
.arc-swatch { width:4.5rem; max-width:100%; height:auto; vertical-align:middle; margin-right:.4rem; }
.arc-swatch .arc { stroke-width:2; opacity:1; }
.crossing-routes th:nth-child(2) { width:18%; }
.crossing-routes :is(th,td):nth-child(2) { text-align:center; }
.crossing-route { display:block; width:100%; max-width:7.5rem; height:auto; margin-inline:auto; }
.legend { display:flex; flex-wrap:wrap; gap:.3rem 1rem; margin:.6rem 0; padding:0;
  list-style:none; font-size:.9rem; }
.legend li { min-width:0; }
.tag { border:1px solid #6f7984; padding:.08rem .34rem; border-radius:.3rem;
  background:var(--wash); font-size:.85em; font-weight:700; }
svg .band, svg .point { stroke:#163c52; fill:#b6dce9; }
svg .bar { fill:#a8ccd9; stroke:#234d65; }
.card-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,14rem),1fr));
  gap:.65rem; padding:0; margin:.65rem 0; list-style:none; }
.card { min-width:0; padding:.65rem .7rem; border:1px solid var(--rule); border-radius:.45rem;
  background:var(--wash); }
.card p:last-child { margin-bottom:0; }
.pair { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,22rem),1fr)); gap:1rem; }
.chunk { margin:1rem 0; }
.integration-handling { display:block; width:6rem; max-width:100%; height:auto; }
.integration-swatch { width:1.5rem; height:auto; flex:none; }
.dead-share-track { width:100%; height:1rem; display:flex; border:1px solid #555; background:#fff; }
.dead-share-segment { flex:none; }
.dead-share-locators { padding-inline:1px; }
.dead-share-locator { position:relative; height:1rem; }
.dead-share-locator span { position:absolute; border-left:1px solid #333; padding-inline:.25rem;
  font-size:.75rem; font-weight:700; line-height:1rem; }
.dead-share-locator .label-before { transform:translateX(-100%); border-left:0; border-right:1px solid #333; }
.segment-key { padding:0; margin:.3rem 0; display:flex; flex-wrap:wrap; gap:.25rem 1rem;
  list-style:none; font-size:.85rem; }
.segment-key li { display:flex; align-items:flex-start; gap:.35rem; min-width:0; }
.dead-share-swatch { flex:none; width:2rem; height:1rem; border:1px solid #555; }
.heat-0 { background:#f0f6f8; } .heat-1 { background:#d6e9ee; } .heat-2 { background:#b9d9e3; }
.heat-3 { background:#95c3d1; } .heat-4 { background:#6baabd; }
.unknown { color:#4b3540; background:#f1e8ea; }
.integration-lines { stroke:#53697c; fill:none; stroke-width:2; }
.integration-group-label { color:var(--ink); font-size:14px; font-weight:700;
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
details { margin-top:1rem; }
summary { cursor:pointer; font-weight:700; color:var(--accent); width:fit-content; }
:is(a[href^="#"], summary):hover { text-decoration:underline solid .16em; text-underline-offset:.18em; }
:is(a[href^="#"], summary):active { text-decoration:underline dashed .16em; text-underline-offset:.18em; }
:focus-visible { outline:2px solid #205e78; outline-offset:3px; }
.table-wrap { max-width:100%; margin:.6rem 0; }
table { border-collapse:collapse; table-layout:fixed; width:100%; font-size:.86rem;
  font-variant-numeric:tabular-nums; }
th, td { border:1px solid var(--rule); text-align:left; padding:.35rem; vertical-align:top;
  overflow-wrap:anywhere; white-space:pre-line; }
th { background:var(--wash); }
caption { text-align:left; font-weight:700; padding:0 0 .35rem; }
footer { padding:.5rem 0 2rem; font-size:.85rem; }
'''


TIERS = {'Low': 'L', 'Medium': 'M', 'High': 'H', 'Very high': 'V'}
SVG_PATTERNS = {
    'L': ('#e6f4f7', ''),
    'M': ('#cfe4ea', '<path d="M0 2H8 M0 6H8" stroke="#426776"/>'),
    'H': ('#bedbe4', '<path d="M-2 8L8 -2 M2 10L10 2" stroke="#426776"/>'),
    'V': ('#bfd2dd', '<path d="M4 0V8 M0 4H8" stroke="#3d5765"/>'),
    'D': ('#d1d4d6', '<circle cx="2" cy="2" r="1" fill="#515b61"/>'),
    'U': ('#fff', '<path d="M0 8L8 0" stroke="#85949f"/>'),
}
DEAD_GREY = '#d0d0d0'
TIER_HELP = ('L: Low (plain) · M: Medium (horizontal) · H: High (diagonal) · V: Very high (grid) · '
             '?: unknown tier. No suffix: active · /D: dead (grey, dashed outline) · '
             '/P: possibly live (dash-dot outline) · /U: unclassified (dotted outline)')


def text(value):
    """Escape a CSV value for HTML/SVG text or a quoted attribute."""
    return escape(str(value), quote=True).replace('\r', '&#13;').replace('\n', '&#10;')


def known(value):
    return value if value and value.strip() else 'Unknown'


def table(title, headers, rows):
    if not rows:
        return f'<p class="explanation">{text(title)}: no rows.</p>'
    head = ''.join(f'<th scope="col">{text(col)}</th>' for col in headers)
    body = '\n'.join('<tr>' + ''.join(f'<td>{text(known(str(cell)))}</td>' for cell in row)
                     + '</tr>' for row in rows)
    return (f'<div class="table-wrap"><table><caption>{text(title)}</caption>'
            f'<thead><tr>{head}</tr></thead><tbody>\n{body}\n</tbody></table></div>')


def values(row, fields):
    return '\n'.join(f'{label}: {known(row.get(key, ""))}' for label, key in fields)


def provenance(row):
    return (values(row, (('Method', 'method'), ('Label', 'label')))
            + (f'\nReason: {row["label_reason"]}' if row.get('label_reason') else ''))



def evidence(row):
    return '\n'.join(filter(None, (row.get('evidence'), row.get('gap_id'))))


def missing(row, reason):
    return ' · '.join(filter(None, (reason, row.get('label_reason'), row.get('gap_id'))))


def svg_graphic(title, height, content, width=1080, defs=''):
    return (f'<svg class="viz" role="img" aria-label="{text(title)}" '
            f'viewBox="0 0 {width} {height}">\n<title>{text(title)}</title>{defs}\n'
            f'{content}\n</svg>')


def svg_text(x, y, value, *, size=13, anchor='start', css=''):
    return (f'<text x="{x:.3f}" y="{y:.3f}" font-size="{size}" text-anchor="{anchor}" '
            f'class="{css}">{text(value)}</text>')


def pattern_defs(prefix, *, units=False):
    patterns = dict(SVG_PATTERNS)
    if units:
        # A dead tile changes tone and outline, but must keep its tier texture.
        patterns.update((f'D{code}', (DEAD_GREY, re.sub(r'#[0-9a-f]{6}', '#484848', pattern)))
                        for code, (_, pattern) in SVG_PATTERNS.items() if code != 'D')
    return '<defs>' + ''.join(
        f'<pattern id="{prefix}-{code}" width="8" height="8" patternUnits="userSpaceOnUse">'
        f'<rect width="8" height="8" fill="{colour}"/>{pattern}</pattern>'
        for code, (colour, pattern) in patterns.items()) + '</defs>'


def tier_code(row):
    return TIERS.get(row.get('tier'), 'U')


def unit_status(row):
    classification = row.get('dead_class')
    if classification in {'DEAD-LIKELY', 'DEAD-CONFIRMED'}:
        return 'D'
    if classification == 'POSSIBLY-LIVE':
        return 'P'
    return '' if row.get('active') == 'yes' else 'U'


def unit_classification(row):
    status = unit_status(row)
    if status in {'D', 'P'}:
        return row['dead_class']
    return 'Unclassified' if status == 'U' else 'Active'


def node_style(row):
    return ('D' if unit_status(row) == 'D' else '') + tier_code(row)


def unit_outline(row):
    dashes = {'D': '2 1', 'P': '5 2 1 2', 'U': '1 2'}.get(unit_status(row))
    return f' stroke-dasharray="{dashes}" stroke-width="1.3"' if dashes else ' stroke-width=".65"'


def mark_unit(row):
    tier = tier_code(row).replace('U', '?')
    status = unit_status(row)
    return f'{tier}/{status}' if status else tier


def render_section(index, title, inputs, data, unavailable, builder):
    absent = [name for name in inputs if name not in data]
    if absent:
        note = '; '.join(f'{name}: {unavailable.get(name, "not requested")}' for name in absent)
        chart = f'<p class="notice">Unavailable input: {text(note)}.</p>'
        plotted, omitted, details = 0, [], chart
    else:
        chart, plotted, omitted, details = builder(*(data[name] for name in inputs))
        if omitted:
            details += table('Omitted from this view', ('CSV row', 'Reason'), omitted)
    sources = ', '.join(inputs)
    caption = f'{sources} · {plotted:,} CSV rows plotted · {len(omitted):,} not plotted'
    if absent:
        caption += ' · source row count unavailable'
    return (f'<section class="view" id="view-{index}">\n<p class="kicker">View {index:02d}</p>'
            f'<h2>{text(title)}</h2>\n<p class="caption">{text(caption)}.</p>\n{chart}\n'
            f'<details><summary>Show data</summary>\n{details}\n</details>\n</section>')


def build_page(data, unavailable):
    score = data.get('score.csv', [{}])[0]
    nav = ''.join(f'<a href="#view-{i}">{i}. {text(title)}</a>'
                  for i, (title, _, _) in enumerate(VIEWS, 1))
    sections = '\n'.join(render_section(i, title, inputs, data, unavailable, builder)
                         for i, (title, inputs, builder) in enumerate(VIEWS, 1))
    return ('<!doctype html>\n<html lang="en"><head><meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            'script-src \'unsafe-inline\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">\n'
            f'<title>CardDemo modernization complexity</title><style>{CSS}</style></head>\n'
            '<body><header><p class="kicker">Application assessment · Model v2.2</p>'
            '<h1>CardDemo modernization complexity</h1>\n'
            f'<p>Snapshot: <code>{text(score.get("snapshot_id") or "Unavailable")}</code> '
            f'· Assessment date: {text(score.get("run_date") or "Unavailable")}</p>\n'
            '<p class="explanation">The base application, as measured from static evidence. '
            'A link, binding or chain is not proof of execution.</p>\n'
            f'<nav aria-label="Report views">{nav}</nav></header>\n<main>\n{sections}\n</main>\n'
            '<footer>Show data identifies the CSV rows behind each view. CSV lineage identifies '
            'the inputs to a visual; it does not independently verify the legacy source.</footer>\n'
            '<script>\n'
            '(() => {\n'
            '  const links = document.querySelectorAll("header nav a");\n'
            '  function updateCurrentView() {\n'
            '    for (const link of links) {\n'
            '      if (link.hash === window.location.hash) {\n'
            '        link.setAttribute("aria-current", "location");\n'
            '      } else {\n'
            '        link.removeAttribute("aria-current");\n'
            '      }\n'
            '    }\n'
            '  }\n'
            '  window.addEventListener("hashchange", updateCurrentView);\n'
            '  updateCurrentView();\n'
            '})();\n'
            '</script>\n'
            '</body></html>\n')


READINESS = (
    ('Source resolution', 'source_resolution'), ('Static constructs', 'static_constructs'),
    ('Required artifacts present', 'required_artifacts_present'),
    ('Finding confidence', 'finding_confidence'),
    ('Shared-object visibility', 'shared_object_visibility'), ('Decisions made', 'decisions_made'),
)


def compact(value, limit):
    return value if len(value) <= limit else value[:limit - 1] + '…'


def dimension_profile(dimensions, scores):
    score = scores[0]
    score_fields = ('score_low', 'score_high', 'width')
    low, high, width = (amount(score, field, 2) for field in score_fields)
    assessed = amount(score, 'evidence_assessed', 1, True)
    status = score.get('status')
    status = status if status in {'FINAL', 'PROVISIONAL'} else 'Unknown status'
    score_plotted = status != 'Unknown status' or any(
        value not in {'Unknown', 'N/A'} for value in (low, high, width, assessed))
    if score_plotted:
        header = (f'<p class="score"><strong>{low}–{high}</strong> · {status} · Width {width} '
                  f'· Evidence assessed {assessed}<br>')
    else:
        header = '<p class="notice">'
    headline = amount(score, 'headline', 1, True)
    band = known(score.get('band'))
    readiness_status = known(score.get('headline_status'))
    header += f'Readiness: {headline} · {text(band)} · {text(readiness_status)}</p>'
    chart = [svg_text(475, 23, 'Rating', anchor='end', css='strong')]
    chart.extend(svg_text(500 + 82 * n, 23, n, anchor='middle') for n in range(5))
    details, omitted, by_number = [], [], defaultdict(list)
    for row in dimensions:
        by_number[integer(row, 'number', 1, 10)].append(row)
    for number in range(1, 11):
        y = 26 + number * 32
        rows = by_number[number]
        chart.append(svg_text(12, y + 5, f'{number:02d}', css='strong'))
        if len(rows) != 1:
            chart.append(svg_text(44, y + 5, 'Rating unavailable'))
            omitted.extend((f'Dimension {number}', missing(row, 'Duplicate dimension number'))
                           for row in rows)
            continue
        row = rows[0]
        lo, hi = (integer(row, key, 0, 4) for key in ('rating_low', 'rating_high'))
        weight = integer(row, 'weight', 1, 100)
        name = known(row.get('name'))
        lines = textwrap.wrap(name, 55, max_lines=2, placeholder='…')
        chart.extend(svg_text(44, y + 5 + 14 * i - 7 * (len(lines) - 1), line) for i, line in enumerate(lines))
        if lo is None or hi is None or weight is None or lo > hi or not row.get('name'):
            chart.append(svg_text(500, y + 5, 'Rating or weight unknown'))
            omitted.append((f'Dimension {number}: {name}', missing(row, 'Invalid or blank rating or weight')))
            continue
        start, end = 500 + 82 * lo, 500 + 82 * hi
        chart.append(f'<line class="axis" x1="500" x2="828" y1="{y}" y2="{y}"/>')
        if lo == hi:
            chart.append(f'<circle class="band" cx="{start}" cy="{y}" r="6"/>')
        else:
            chart.append(f'<rect class="band" x="{start}" y="{y-5}" width="{end-start}" height="10"/>')
        weighted = f'{weight * lo / 4:.2f}–{weight * hi / 4:.2f}'
        chart.append(svg_text(850, y + 5, f'[{lo},{hi}] · {weighted} points'))
        details.append((f'Dimension {number}: {name}', weight, f'[{lo},{hi}]', weighted,
                        row.get('raw_metric', ''), row.get('range_reason', ''), provenance(row), evidence(row)))
    omitted.extend((f'Dimension {known(row.get("number"))}', missing(row, 'Invalid dimension number'))
                   for row in by_number[None])
    readiness = [(label, amount(score, field, 1, True),
                  count if (count := integer(score, field + '_resolved')) is not None else '',
                  base if (base := integer(score, field + '_applicable')) is not None else '')
                 for label, field in READINESS]
    row_plotted = (score_plotted or headline not in {'Unknown', 'N/A'}
                   or band in {'Low', 'Medium', 'High'} or readiness_status in {'FINAL', 'PROVISIONAL'}
                   or any(value != 'Unknown' or resolved != '' or applicable != ''
                          for _, value, resolved, applicable in readiness))
    detail = table('Dimension rows from dimensions.csv',
                   ('Key', 'Weight', 'Rating span', 'Points', 'Raw measure', 'Range reason', 'Method', 'Evidence'),
                   details)
    if row_plotted:
        score_summary = (f'{low}–{high} ({status})\nWidth {width}\nAssessed {assessed}'
                         if score_plotted else 'Not available')
        detail += table('The score.csv row', ('Snapshot / date', 'Score and width', 'Readiness headline', 'Evidence'),
                        [(f'{known(score.get("snapshot_id"))}\n{known(score.get("run_date"))}', score_summary,
                          f'{headline}\n{band}\n{readiness_status}', provenance(score) + '\n' + evidence(score))])
    else:
        omitted.append(('score.csv', missing(score, 'No usable score or readiness value or status')))
    detail += table('Published readiness inputs from score.csv', ('Category', 'Value', 'Resolved', 'Applicable'),
                    readiness)
    return header + svg_graphic('Rating spans and weighted contributions', 367, '\n'.join(chart)), \
        len(details) + int(row_plotted), omitted, detail


def unit_key(row):
    return f'{known(row.get("unit_id"))} · {known(row.get("name"))}'


def unit_order(row):
    return row.get('unit_id', ''), row.get('name', '')


def proportional_rectangles(items, x, y, width, height):
    """Squarify positive weights; omit edges shorter than one SVG unit without reallocating area."""
    ordered = sorted(items, key=lambda item: (-item[1], item[0]))
    remaining = sum(weight for _, weight in ordered)
    start = 0
    while start < len(ordered) and min(width, height) >= 1:
        horizontal = width >= height
        long, short = (width, height) if horizontal else (height, width)
        first = ordered[start][1]
        end, subtotal = start + 1, first

        def worst(last, band):
            factor = (short / long) * (remaining / band) / band
            return max(factor * first, 1 / (factor * last))

        while end < len(ordered):
            last = ordered[end][1]
            if worst(last, subtotal + last) > worst(ordered[end - 1][1], subtotal):
                break
            subtotal += last
            end += 1
        strip = long * (subtotal / remaining)
        offset = 0
        for key, weight in ordered[start:end]:
            length = short * (weight / subtotal)
            if min(strip, length) >= 1:
                if horizontal:
                    yield key, x, y + offset, strip, length
                else:
                    yield key, x + offset, y, length, strip
            offset += length
        # Use the remaining weight directly: subtracting a nearly full strip loses its tail.
        rest = long * ((remaining - subtotal) / remaining)
        if horizontal:
            x, width = x + strip, rest
        else:
            y, height = y + strip, rest
        remaining -= subtotal
        start = end


def treemap_locator(bounds, context, selected):
    """Show a rectangle's position in a miniature, off the area-encoded plot."""
    x, y, w, h = bounds
    scale = min(92 / w, 56 / h)
    left, top = (96 - w * scale) / 2, (60 - h * scale) / 2

    def position(rectangle):
        rx, ry, rw, rh = rectangle
        return left + (rx - x) * scale, top + (ry - y) * scale, rw * scale, rh * scale

    outlines = ''.join(f'M{a:.3f} {b:.3f}h{c:.3f}v{d:.3f}h{-c:.3f}z'
                       for a, b, c, d in map(position, context))
    a, b, c, d = position(selected)
    locator = (f'<circle cx="{a + c/2:.3f}" cy="{b + d/2:.3f}" r="1.5" fill="#222"/>'
               if min(c, d) < 2 else '')
    return ('<svg aria-hidden="true" width="96" height="60" viewBox="0 0 96 60" style="flex:none">'
            f'<path d="{outlines}" fill="none" stroke="#777" stroke-width=".6"/>'
            f'<rect x="{a:.3f}" y="{b:.3f}" width="{c:.3f}" height="{d:.3f}" fill="#222"/>'
            + locator + '</svg>')


def treemap(units):
    groups, omitted = defaultdict(dict), []
    for i, row in enumerate(sorted(units, key=unit_order)):
        lines = integer(row, 'active_lines')
        component = row.get('component')
        if not lines or not component or tier_code(row) == 'U':
            reason = ('No own lines' if lines == 0 else 'Own lines, component or tier unknown')
            if lines == 0 and row.get('lines_counted_in'):
                reason += f'; counted in {row["lines_counted_in"]}'
            omitted.append((unit_key(row), missing(row, reason)))
        else:
            groups[component][i] = lines, row
    weights = [(group, sum(lines for lines, _ in members.values())) for group, members in groups.items()]
    plot = (2, 2, 1076, 511)
    shapes, outlines, details, legend, callouts = [], [], [], [], []
    plotted = set()
    group_number = {group: i for i, group in enumerate(sorted(groups), 1)}
    for group, x, y, w, h in proportional_rectangles(weights, *plot):
        mark = f'C{group_number[group]:02d}'
        members = groups[group]
        bounds = (x, y, w, h)
        tiles = {i: (ux, uy, uw, uh) for i, ux, uy, uw, uh in proportional_rectangles(
            [(i, lines) for i, (lines, _) in members.items()], *bounds)}
        if not tiles:
            continue
        legend.append((mark, group, sum(members[i][0] for i in tiles), bounds))
        for i, (ux, uy, uw, uh) in tiles.items():
            lines, row = members[i]
            plotted.add(i)
            label = mark_unit(row)
            shape = (f'<rect x="{ux:.6f}" y="{uy:.6f}" width="{uw:.6f}" height="{uh:.6f}" '
                     f'fill="url(#tree-{node_style(row)})" stroke="#4c555d"{unit_outline(row)}>'
                     f'<title>{text(unit_key(row))}: {lines} own lines, {text(label)}, '
                     f'{mark} {text(group)}</title></rect>')
            if uw >= 8 + 10 * len(label) and uh >= 20:
                name = row['name']
                if name.isascii() and uw >= 8 + 13 * len(label + ' ' + name):
                    label += f' {name}'
                shape += ('<g pointer-events="none">'
                          + svg_text(ux + 4, uy + 15, label, size=13, css='strong') + '</g>')
            else:
                locator = treemap_locator(bounds, tiles.values(), tiles[i])
                callouts.append((mark, i, f'<li>{locator}<span><strong>{text(label)}</strong> · '
                                          f'{mark} · {text(unit_key(row))}</span></li>'))
            shapes.append(f'<g class="treemap-tile">{shape}</g>')
            details.append((mark, group, unit_key(row), lines, mark_unit(row), unit_classification(row),
                            provenance(row), evidence(row)))
        outlines.append(f'<rect x="{x:.6f}" y="{y:.6f}" width="{w:.6f}" height="{h:.6f}" '
                        f'fill="none" stroke="#16283b" stroke-width="2" pointer-events="none"/>')
    omitted.extend((unit_key(row), missing(row, 'Rectangle below rendering resolution'))
                   for members in groups.values() for i, (_, row) in members.items() if i not in plotted)
    chart = f'<p class="explanation">Area represents own lines. Heavy outlines separate components. {TIER_HELP}.</p>'
    if details:
        chart += svg_graphic('Units grouped by component and sized by own lines', 515,
                             '\n'.join(shapes + outlines), defs=pattern_defs('tree', units=True))
        component_bounds = [bounds for _, _, _, bounds in legend]
        group_text = ''.join(f'<li>{treemap_locator(plot, component_bounds, bounds)}<span>'
                             f'<strong>{mark}</strong> · {text(group)} · {lines:,} plotted lines</span></li>'
                             for mark, group, lines, bounds in sorted(legend))
        chart += ('<h3>Component key</h3><p class="explanation">Each thumbnail highlights the component '
                  f'in the whole treemap.</p><ul class="segment-key treemap-components">{group_text}</ul>')
        if callouts:
            items = ''.join(item for _, _, item in sorted(callouts))
            chart += ('<h3>Small-tile callouts</h3><p class="explanation">Each thumbnail highlights the '
                      f'unit inside its component.</p><ul class="segment-key treemap-callouts">{items}</ul>')
    else:
        chart += '<p>No drawable units.</p>'
    detail = table('Treemap rectangles from units.csv',
                   ('Group', 'Component', 'Unit', 'Own lines', 'Tier key', 'Unit status', 'Method', 'Evidence / gaps'),
                   sorted(details))
    return chart, len(details), omitted, detail


def scatter_circle(x, y, radius, label=''):
    title = f'<title>{text(label)}</title>' if label else ''
    return f'<circle class="point" cx="{x:.3f}" cy="{y:.3f}" r="{radius:.3f}">{title}</circle>'


def scatter_crowded(centres, groups):
    """Find coincident or touching marks in plot units, allowing for the outlines."""
    extents = {key: max(radius for _, _, radius in members) + 1 for key, members in groups.items()}
    widest = max(extents.values(), default=0)
    ordered = sorted(centres, key=centres.__getitem__)
    crowded = {key for key, members in groups.items() if len(members) > 1}
    for i, key in enumerate(ordered):
        x, y = centres[key]
        for j in range(i + 1, len(ordered)):
            other = ordered[j]
            ox, oy = centres[other]
            dx = ox - x
            if dx > extents[key] + widest:
                break
            if math.hypot(dx, oy - y) <= extents[key] + extents[other]:
                crowded.update((key, other))
    return crowded


def scatter_overlap_insets(groups, collisions, codes):
    """Label exact overlaps on linear zooms so even near-coincident counts can be traced."""
    captions = {key: f'{codes[key]} ×{len(groups[key])}' for key in collisions}
    badge_width = max(map(len, captions.values())) * 9 + 12
    left, right, top, bottom = 168, 962, 30, 142
    slots = max(1, (right - left) // badge_width)

    def panel(keys):
        low_vg, high_vg = min(key[0] for key in keys), max(key[0] for key in keys)
        low_lines, high_lines = keys[0][1], keys[-1][1]
        centres = [(left + (right - left) * ((lines - low_lines) / (high_lines - low_lines)
                                           if high_lines > low_lines else 0.5),
                    bottom - (bottom - top) * ((vg - low_vg) / (high_vg - low_vg) if high_vg > low_vg else 0.5))
                   for vg, lines in keys]
        # Split locally when a single zoom would still merge anchors or run out of label space.
        if len(keys) > slots or any(math.dist(a, b) < 6 for i, a in enumerate(centres) for b in centres[i+1:]):
            half = len(keys) // 2
            yield from panel(keys[:half])
            yield from panel(keys[half:])
            return
        axes = [f'<path class="axis" fill="none" d="M{left} {top}V{bottom}H{right}"/>',
                svg_text(left - 8, 15, 'V(G)', anchor='end'),
                svg_text((left + right) / 2, 214, 'Own lines', anchor='middle')]
        vg_ticks = {vg: y for (vg, _), (_, y) in zip(keys, centres) if vg in (low_vg, high_vg)}
        lines_ticks = {lines: x for (_, lines), (x, _) in zip(keys, centres) if lines in (low_lines, high_lines)}
        for value, y in sorted(vg_ticks.items()):
            axes.append(f'<line class="axis" x1="{left-4}" x2="{left}" y1="{y:.3f}" y2="{y:.3f}"/>')
            axes.append(svg_text(left - 8, y + 4, f'{value:,}', anchor='end'))
        for value, x in sorted(lines_ticks.items()):
            axes.append(f'<line class="axis" x1="{x:.3f}" x2="{x:.3f}" y1="{bottom}" y2="{bottom+4}"/>')
            axes.append(svg_text(x, 199, f'{value:,}', anchor='middle'))
        leaders, labels = [], []
        bx = left - 0.5 * badge_width
        for i, ((vg, lines), (x, y)) in enumerate(zip(keys, centres)):
            code = codes[vg, lines]
            bx = min(max(x, bx + badge_width), right - (len(keys) - i - 0.5) * badge_width)
            leaders.append(f'<line class="axis scatter-count-leader" x1="{x:.3f}" y1="{y:.3f}" '
                           f'x2="{bx:.3f}" y2="160" stroke-dasharray="2 2"/>')
            labels.append(f'<circle class="scatter-anchor" cx="{x:.3f}" cy="{y:.3f}" r="1.8" fill="#16283b">'
                          f'<title>{code}: V(G) {vg}, own lines {lines}</title></circle>'
                          f'<rect x="{bx-badge_width/2+2:.3f}" y="160" width="{badge_width-4}" '
                          'height="20" rx="3" fill="#fff" stroke="#6e7e8a"/>'
                          + svg_text(bx, 174, captions[vg, lines], anchor='middle', css='strong'))
        yield svg_graphic('Magnified scatter of shared coordinates, with unit counts', 222,
                          '\n'.join(axes + leaders + labels))

    return '<h3>Shared coordinates (magnified)</h3>' + '\n'.join(panel(collisions))


def scatter_mark_key(groups, crowded, codes):
    rows = []
    for (vg, lines) in sorted(crowded, key=lambda key: (key[1], key[0])):
        code = codes.get((vg, lines), 'Nearby')
        for row, fan, radius in groups[vg, lines]:
            symbol = ('<svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true" '
                      f'style="vertical-align:middle">{scatter_circle(13, 13, radius)}</svg>')
            rows.append(f'<tr><td>{code}</td><td>{lines:,}</td><td>{vg:,}</td>'
                        f'<td>{text(unit_key(row))}</td><td>{symbol} {fan:,}</td></tr>')
    return ('<div class="table-wrap"><table class="scatter-key">'
            '<caption>Fan-in symbols separated from crowded coordinates</caption>'
            '<thead><tr><th scope="col">Plot key</th><th scope="col">Own lines</th><th scope="col">V(G)</th>'
            '<th scope="col" style="width:41%">Unit</th><th scope="col">Symbol / fan-in</th></tr></thead><tbody>\n'
            + '\n'.join(rows) + '\n</tbody></table></div>')


def scatter(units):
    records = [(row, integer(row, 'vg', 1), integer(row, 'active_lines'), integer(row, 'fan_in'),
                integer(row, 'evg', 1)) for row in sorted(units, key=unit_order)]
    eligible = [p for p in records if None not in (p[4], p[1], p[2])]
    hotspots = sorted(eligible, key=lambda p: (-p[4], -p[1], -p[2], p[0]['unit_id']))[:10]
    rank = {p[0]['unit_id']: i for i, p in enumerate(hotspots, 1)}
    points, omitted = [], []
    for point in records:
        row, vg, lines, fan, _ = point
        unknown = [field for field, value in zip(('V(G)', 'Own lines', 'Fan-in'), (vg, lines, fan))
                   if value is None]
        if unknown:
            place = rank.get(row['unit_id'])
            reason = f'{", ".join(unknown)} unknown or invalid'
            omitted.append((unit_key(row), missing(row, f'Hotspot #{place}: {reason}' if place else reason)))
        else:
            points.append(point)
    max_vg = max(25, max((p[1] for p in points), default=0))
    max_lines = max(1, max((p[2] for p in points), default=0))
    max_fan = max(1, max((p[3] for p in points), default=0))

    def position(vg, lines):
        return 60 + 694 * lines / max_lines, 385 - 350 * vg / max_vg

    groups = defaultdict(list)
    for row, vg, lines, fan, _ in points:
        groups[vg, lines].append((row, fan, 3.2 + 8 * math.sqrt(fan / max_fan)))
    centres = {key: position(*key) for key in groups}
    crowded = scatter_crowded(centres, groups)
    collisions = sorted((key for key in groups if len(groups[key]) > 1), key=lambda key: (key[1], key[0]))
    codes = {key: f'C{i}' for i, key in enumerate(collisions, 1)}
    axes = ['<path class="axis" fill="none" d="M60 25V385H767"/>', svg_text(60, 18, 'V(G)')]
    leaders, marks, labels = [], [], []
    axes.append(svg_text(400, 430, 'Own lines', anchor='middle'))
    last_label_y = 401
    for line in (10, 20):
        _, y = position(line, 0)
        label_y = min(last_label_y - 13, y + 3)
        axes.append(f'<line class="guide" x1="60" x2="767" y1="{y:.3f}" y2="{y:.3f}"/>')
        axes.append(f'<path class="axis" fill="none" d="M53 {label_y-3:.3f}L60 {y:.3f}"/>')
        axes.append(svg_text(50, label_y, line, size=11, anchor='end'))
        last_label_y = label_y
    for val, x, y, anchor in [(0, 55, 400, 'end'), (max_lines, 754, 405, 'middle'), (max_vg, 52, 39, 'end')]:
        labels.append(svg_text(x, y, f'{val:,}', anchor=anchor))
    for key, members in groups.items():
        vg, lines = key
        x, y = centres[key]
        if key in crowded:
            label = f'{codes[key]}: {len(members)} units' if key in codes else unit_key(members[0][0])
            marks.append(f'<circle class="scatter-anchor" cx="{x:.3f}" cy="{y:.3f}" r="1.8" fill="#16283b">'
                         f'<title>{text(label)} · V(G) {vg}, own lines {lines}</title></circle>')
        else:
            row, fan, radius = members[0]
            marks.append(scatter_circle(x, y, radius, f'{unit_key(row)}: V(G) {vg}, own lines {lines}, fan-in {fan}'))
    for place, (row, vg, lines, fan, evg) in enumerate(hotspots, 1):
        if fan is None:
            continue
        x, y = centres[vg, lines]
        rail_y = 38 + 33 * place
        leaders.append(f'<path class="axis" fill="none" d="M{x:.3f} {y:.3f} Q770 {y:.3f} 792 {rail_y-3}"/>')
        labels.append(svg_text(802, rail_y, f'{place}. {compact(row["name"], 17)} · ev(G) {evg}', css='strong'))
    short = 10 - len(hotspots)
    chart = ('<p class="explanation">Marker size reflects fan-in. Dashed lines mark V(G) 10 and 20. '
             'Hotspots rank by essential complexity, then V(G), own lines and unit ID.'
             + (f' {short} of ten hotspot slots have no rankable row.' if short else '') + '</p>')
    unplotted = [(place, unit_key(row), missing(row, 'Fan-in unknown or invalid'))
                 for place, (row, _, _, fan, _) in enumerate(hotspots, 1) if fan is None]
    if unplotted:
        chart += table('Ranked hotspots not plotted', ('Rank', 'Unit', 'Reason'), unplotted)
    if crowded:
        chart += ('<p class="explanation">Small solid dots mark crowded coordinates. '
                  'The key below separates their fan-in symbols at the same scale as the plot.'
                  + (' The magnified inset plots only shared coordinates. Dotted leaders connect C-number badges '
                     'to their anchors; × gives the number of units.' if codes else '') + '</p>')
    if points:
        chart += svg_graphic('V(G) versus own lines, with ranked hotspots', 442,
                             '\n'.join(axes + leaders + marks + labels))
    else:
        chart += '<p>No drawable points.</p>'
    if collisions:
        chart += scatter_overlap_insets(groups, collisions, codes)
    if crowded:
        chart += scatter_mark_key(groups, crowded, codes)
    detail = table('Scatter points and unplotted hotspots from units.csv',
                   ('Unit', 'Own lines', 'V(G)', 'Fan-in', 'ev(G)', 'Hotspot rank', 'Method', 'Evidence'),
                   [(unit_key(row), lines, vg, fan if fan is not None else '', evg if evg is not None else '',
                     rank.get(row['unit_id'], 'ev(G) unknown' if evg is None else 'Not in top ten'),
                     provenance(row), evidence(row)) for row, vg, lines, fan, evg in records
                    if None not in (vg, lines, fan) or row['unit_id'] in rank])
    return chart, len(points), omitted, detail


HEAT_FIELDS = (('V(G)', 'vg', 1), ('ev(G)', 'evg', 1), ('Cognitive', 'cognitive', 0),
               ('Max nesting', 'max_nesting', 0), ('Friction sum', 'friction_sum', 0),
               ('Fan-in', 'fan_in', 0), ('Fan-out', 'fan_out', 0))


def _heatmap_ranking(by_vg, limit):
    top, rest, boundary_size = [], [], 0
    last = 0
    for vg in sorted(by_vg, reverse=True):
        group = by_vg[vg]
        first, last = last + 1, last + len(group)
        if first > limit:
            rest.extend((entry, 'Rest · outside cutoff') for entry in group)
            continue
        if len(group) > 1:
            if any(lines is None for _, _, lines, _ in group):
                if last > limit:
                    boundary_size = len(group)
                    rest.extend((entry, 'Rest · cutoff tie unresolved') for entry in group)
                else:
                    top.extend((entry, f'{first}–{last}') for entry in group)
                continue
            group = sorted(group, key=lambda entry: (-entry[2], entry[1]['unit_id']))
        for position, entry in enumerate(group, first):
            if position <= limit:
                top.append((entry, position))
            else:
                rest.append((entry, 'Rest · outside cutoff'))
    return top, rest, boundary_size


def _heatmap_cell(value, cap):
    if value is None:
        return '<td class="unknown">Unknown</td>'
    scale = min(4, value * 5 // cap) if cap else 0
    return f'<td class="heat-{scale}">{value:,}</td>'


def heatmap(units):
    by_vg, unranked, omitted = defaultdict(list), [], []
    for number, row in sorted(enumerate(units, 2), key=lambda item: unit_order(item[1])):
        source = f'units.csv row {number} · {unit_key(row)}'
        measures = tuple(integer(row, key, low) for _, key, low in HEAT_FIELDS)
        vg = measures[0]
        entry = (source, row, integer(row, 'active_lines'), measures)
        if all(value is None for value in measures):
            omitted.append((source, missing(row, 'All seven heatmap metrics unknown; no contribution to Rest')))
        elif vg is None:
            unranked.append((entry, 'Rest · V(G) unknown'))
        else:
            by_vg[vg].append(entry)
    limit = 40
    top, rest, boundary_size = _heatmap_ranking(by_vg, limit)
    rest += unranked
    rest_size = len(rest)
    headers = tuple(field for field, _, _ in HEAT_FIELDS)
    caps, aggregates = [], []
    for col in range(len(headers)):
        present = [measures[col] for (_, _, _, measures), _ in rest if measures[col] is not None]
        count = len(present)
        total = sum(present) if count else None
        complete = [measures[col] for (_, _, _, measures), _ in top if measures[col] is not None]
        if total is not None and count == rest_size:
            complete.append(total)
        caps.append(max(complete, default=None))
        aggregates.append((total, count))

    head = '<th scope="col">Unit</th>' + ''.join(f'<th scope="col">{text(field)}</th>' for field in headers)
    body = []
    for (_, row, _, measures), position in top:
        cells = ''.join(_heatmap_cell(value, cap) for value, cap in zip(measures, caps))
        body.append(f'<tr><th scope="row">{position}. {text(unit_key(row))}</th>{cells}</tr>')
    if rest_size:
        cells = []
        for (total, count), cap in zip(aggregates, caps):
            if 0 < count < rest_size:
                cells.append(f'<td class="unknown">Partial: {total:,} ({count}/{rest_size})</td>')
            else:
                cells.append(_heatmap_cell(total, cap))
        body.append(f'<tr><th scope="row">Rest ({rest_size} units)</th>{"".join(cells)}</tr>')
    else:
        body.append(f'<tr><th scope="row">Rest (0 units)</th><td colspan="{len(headers)}">No remaining rows</td></tr>')
    chart = (f'<p class="explanation">Showing {len(top)} of {limit} individual slots by descending known V(G), '
             'then descending own lines and ascending unit ID. A rank range marks an unresolved own-line tie; '
             'units in the range are listed by ID. If such a tie crosses the cutoff, the entire tie goes to Rest.'
             + (f' Cutoff tie: {boundary_size} units kept in Rest.' if boundary_size else '')
             + ' Rest sums contributing rows not shown individually, including rows with unknown V(G). '
             'Each column shades complete values on its own scale from zero to the largest complete value shown. '
             'Partial sums show the known subtotal and coverage among Rest rows.'
             + (' Rows with no known metric are excluded from Rest and listed under Show data.' if omitted else '')
             + '</p><div class="table-wrap"><table><caption>V(G) ranking and metric heatmap</caption>'
             f'<thead><tr>{head}</tr></thead><tbody>\n' + '\n'.join(body) + '\n</tbody></table></div>')
    details = [(source, position, lines if lines is not None else '',
                '\n'.join(f'{field}: {value if value is not None else "Unknown"}'
                          for field, value in zip(headers, measures)),
                provenance(row), evidence(row)) for (source, row, lines, measures), position in top + rest]
    detail = table('Heatmap and Rest inputs from units.csv',
                   ('CSV row / unit', 'Display row', 'Own lines', 'Metrics', 'Method', 'Evidence'), details)
    return chart, len(details), omitted, detail


def histogram(title, bins, prefix=None):
    top = max((count for _, count, _ in bins), default=0)
    if not top:
        return f'<p>{text(title)}: no drawable values.</p>'
    shapes = [f'<path class="axis" d="M152 18V{18 + 27 * len(bins)}"/>']
    for index, (label, count, pattern) in enumerate(bins):
        y = 21 + index * 27
        width = 292 * count / top
        shapes.append(svg_text(144, y + 13, label, anchor='end'))
        if count:
            style = f'fill="url(#{prefix}-{pattern})" stroke="#486476"' if prefix else 'class="bar"'
            shapes.append(f'<rect x="152" y="{y}" width="{width:.3f}" height="17" {style}/>')
        shapes.append(svg_text(160 + width, y + 13, count))
    return (f'<h3>{text(title)}</h3>'
            + svg_graphic(title, 30 + 27 * len(bins), '\n'.join(shapes), width=495,
                          defs=pattern_defs(prefix) if prefix else ''))


def distributions(units):
    # These range labels are reference marks, not a rule for assigning a unit's tier.
    tier_labels = {'L': 'L · 1–10', 'M': 'M · 11–20', 'H': 'H · 21–50', 'V': 'V · >50',
                   'U': '? · unknown tier'}
    tier_bins, nesting_bins = defaultdict(int), defaultdict(int)
    details, omitted = [], []

    def omission(row, field, label):
        reason = 'invalid' if row.get(field, '').strip() else 'blank'
        return f'{label} {reason}'

    for record, row in sorted(enumerate(units, 1), key=lambda entry: unit_order(entry[1])):
        key = f'Data row {record} · {unit_key(row)}'
        vg, nesting = integer(row, 'vg', 1), integer(row, 'max_nesting')
        vg_reason = omission(row, 'vg', 'V(G)') if vg is None else ''
        nesting_reason = omission(row, 'max_nesting', 'Maximum nesting') if nesting is None else ''
        if vg is None and nesting is None:
            omitted.append((key, f'{vg_reason}; {nesting_reason}\n{provenance(row)}\n{evidence(row)}'.rstrip()))
            continue

        tier = tier_code(row)
        if vg is not None:
            tier_bins[tier] += 1
        if nesting is not None:
            nesting_bins[nesting] += 1
        if tier == 'U':
            tier_detail = 'Tier unrecognized' if row.get('tier', '').strip() else 'Tier not recorded'
            if vg is not None:
                tier_detail += ' · ? bin'
        else:
            tier_detail = f'{row["tier"]} · {tier}'
        details.append((key, vg if vg is not None else f'Not plotted: {vg_reason}', tier_detail,
                        nesting if nesting is not None else f'Not plotted: {nesting_reason}',
                        provenance(row), evidence(row)))

    vg_count, nesting_count = sum(tier_bins.values()), sum(nesting_bins.values())
    chart = ('<p class="explanation">Bars show unit counts on a separate scale for each histogram. '
             'V(G) bars count rows with known V(G) by their recorded tier. '
             'The fixed tier ranges are shown for reference; ? counts known V(G) values without a recognized tier.</p>'
             '<div class="pair"><div>' + histogram('V(G) by recorded tier', [
                 (label, tier_bins[code], code) for code, label in tier_labels.items()
                 if code != 'U' or tier_bins[code]], 'hist-tier')
             + '</div><div>' + histogram('Maximum nesting by level', [
                 (level, count, None) for level, count in sorted(nesting_bins.items())]) + '</div></div>')
    detail = (f'<p class="explanation">V(G): {vg_count:,} plotted, {len(units) - vg_count:,} omitted. '
              f'Maximum nesting: {nesting_count:,} plotted, {len(units) - nesting_count:,} omitted.</p>'
              + table('Histogram bin membership from units.csv',
                      ('CSV record / unit', 'V(G)', 'Recorded tier', 'Nesting level/bin', 'Method', 'Evidence'), details))
    return chart, len(details), omitted, detail


EDGE_KINDS = {'call', 'xctl', 'exec-pgm', 'exec-proc', 'submit-jcl', 'entry', 'return-transid'}
SCOPES = ('TRAN', 'OUTSIDE', 'PLATFORM', 'GAP')


def scope(node):
    if re.fullmatch(r'UNIT-[0-9]{4,}', node):
        return 'UNIT'
    if re.fullmatch(r'GAP-[0-9]{4,}', node):
        return 'GAP'
    prefix, _, name = node.partition(':')
    return prefix if prefix in SCOPES and name else None


def graph_layout(unit_index, endpoints):
    positions = {}
    legend = [svg_text(15, 26, 'INSIDE units', css='strong halo')]
    for i, node in enumerate(sorted(unit_index)):
        positions[node] = (57 + i % 3 * 100, 55 + i // 3 * 32, 46, unit_index[node]['name'])
    y = 26
    for category in SCOPES:
        members = sorted(node for node in endpoints if scope(node) == category)
        if not members:
            continue
        legend.append(svg_text(637, y, category, css='strong halo'))
        for i, node in enumerate(members):
            key = f'{category[0]}{i+1:02d}'
            positions[node] = (658 + i % 7 * 63, y + 22 + i // 7 * 22, 19, key)
        y += 48 + (len(members) - 1) // 7 * 22
    height = max(y, 63 + max(0, len(unit_index) - 1) // 3 * 32 + 20, 110)
    return positions, legend, height


def graph_arc(a, b, offset, css, title):
    x1, y1, w1, _ = a
    x2, y2, w2, _ = b
    if a == b:
        path = f'M{x1 + w1} {y1 - 4} c48 -20 48 25 3 9'
    elif x1 == x2:
        bend = x1 + max(w1, w2) + 28 + offset
        path = f'M{x1 + w1} {y1} C{bend} {y1} {bend} {y2} {x2 + w2 + 2} {y2}'
    else:
        direction = 1 if x1 < x2 else -1
        start, end = x1 + direction * w1, x2 - direction * (w2 + 2)
        mid = (start + end) / 2
        path = f'M{start} {y1} Q{mid + offset} {(y1 + y2) / 2 + offset} {end} {y2}'
    return f'<path class="{css}" d="{path}" marker-end="url(#arrow)"><title>{text(title)}</title></path>'


def arc_style(boundary, possible):
    return 'arc' + (' crossing' if boundary else '') + (' possible' if possible else '')


def graph_key():
    swatches = []
    for boundary, possible, label in ((False, False, 'Established, non-crossing'),
                                      (False, True, 'Possible, non-crossing'),
                                      (True, False, 'Established crossing'),
                                      (True, True, 'Possible crossing')):
        css = arc_style(boundary, possible)
        swatches.append(f'<li><svg class="arc-swatch" aria-hidden="true" viewBox="0 0 72 14">'
                        f'<path class="{css}" d="M2 7H70"/></svg>{label}</li>')
    return f'<ul class="legend" aria-label="Edge line styles">{"".join(swatches)}</ul>'


def crossing_panel(groups):
    panel = ['<h3 id="graph-crossings">Boundary crossings</h3>']
    if not any(groups.values()):
        return panel[0] + '<p>No drawable boundary crossings.</p>'
    panel.append('<p class="explanation">Each route points from its source on the left to its target on the right. '
                 'Full scoped endpoints are shown for every edge.</p>')
    for possible, group in groups.items():
        if not group:
            continue
        status = 'Possible' if possible else 'Established'
        css = arc_style(True, possible)
        unit = 'edge row' if len(group) == 1 else 'edge rows'
        panel.append(f'<table class="crossing-routes"><caption>{status} crossings · {len(group):,} {unit}</caption>'
                     '<thead><tr><th scope="col">From</th><th scope="col">Direction / kind</th>'
                     '<th scope="col">To</th></tr></thead><tbody>')
        for start, end, kind in group:
            panel.append(f'<tr><td>{text(start)}</td><td><svg class="crossing-route" aria-hidden="true" '
                         f'viewBox="0 0 120 16"><path class="{css}" d="M4 8H111"/>'
                         '<polygon fill="#314856" points="108,3 116,8 108,13"/></svg>'
                         f'{text(kind)}</td><td>{text(end)}</td></tr>')
        panel.append('</tbody></table>')
    return '\n'.join(panel)


def call_graph(units, rows):
    unit_index = {row['unit_id']: row for row in sorted(units, key=unit_order) if scope(row['unit_id']) == 'UNIT'}
    edges, omitted = [], [(unit_key(row), missing(row, 'Invalid unit ID'))
                          for row in units if scope(row['unit_id']) != 'UNIT']
    overview_endpoints = set(unit_index)
    endpoints = set()
    edge_rows = defaultdict(list)
    for row in rows:
        edge_rows[row['from_unit'], row['to_unit'], row['kind']].append(row)
    for (start, end, kind), matching in sorted(edge_rows.items()):
        edge_key = f'{start} → {end} · {kind}'
        if len(matching) != 1:
            omitted.extend((edge_key, reason) for reason in sorted(
                missing(row, 'Duplicate directed endpoints and edge kind') for row in matching))
            continue
        row = matching[0]
        sites = aligned(row, ('sites', 'binding', 'resolution'))
        if (not scope(start) or not scope(end)
                or any(scope(node) == 'UNIT' and node not in unit_index for node in (start, end))):
            omitted.append((edge_key, missing(row, 'Unrecognized or unavailable scoped endpoint')))
            continue
        if not sites or any(not site or binding not in {'dynamic', 'static'}
                            or resolution not in {'literal', 'resolved', 'candidate'}
                            for site, binding, resolution in sites):
            omitted.append((edge_key, missing(row, 'Site, binding and resolution lists are incomplete or misaligned')))
            continue
        if kind not in EDGE_KINDS or row.get('crosses_boundary') not in {'yes', 'no'}:
            omitted.append((edge_key, missing(row, 'Edge kind or boundary status unknown')))
            continue
        endpoints.update((start, end))
        if row['crosses_boundary'] == 'no':
            overview_endpoints.update((start, end))
        edges.append((row, sites, all(site[2] == 'candidate' for site in sites)))
    positions, legend, height = graph_layout(unit_index, overview_endpoints)
    defs = (pattern_defs('graph', units=True) + '<defs><marker id="arrow" viewBox="0 0 8 8" '
            'refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto">'
            '<path fill="#314856" d="M0 0L8 4L0 8Z"/></marker></defs>')
    crossings = {False: [], True: []}
    curves, edge_data = [], []
    pair_index = defaultdict(int)
    for row, sites, possible in edges:
        start, end, kind = row['from_unit'], row['to_unit'], row['kind']
        status = 'Possible' if possible else 'Established'
        if row['crosses_boundary'] == 'yes':
            crossings[possible].append((start, end, kind))
        else:
            pair = tuple(sorted((start, end)))
            i = pair_index[pair]
            pair_index[pair] += 1
            offset = 0 if not i else (1 if i % 2 else -1) * ((i + 1) // 2) * 30
            curves.append(graph_arc(positions[start], positions[end], offset, arc_style(False, possible),
                                    f'{start} → {end} · {kind} · {status}'))
        edge_status = f'{status} · crossing: {row["crosses_boundary"]}\nTarget: {known(row.get("target_state"))}'
        edge_data.append((start, end, kind, edge_status,
                          '\n'.join(f'{site} · {binding} · {resolution}' for site, binding, resolution in sites),
                          row.get('peer_readiness', ''), provenance(row), evidence(row)))
    nodes, node_data = [], []
    for node in sorted(positions):
        x, y, half, label = positions[node]
        row = unit_index.get(node)
        if row:
            name, mark = compact(label, 9), mark_unit(row)
            status = unit_classification(row)
            display = f'{name} {mark}'
            title = f'{node} · {known(label)} · {status}'
            fill, outline = f'url(#graph-{node_style(row)})', unit_outline(row)
            # Keep a separate slot for the tier/status key so a long name cannot cover it.
            node_label = ('<g pointer-events="none">'
                          f'<svg x="{x-half+4}" y="{y-8}" width="{2*half-30}" height="16" overflow="hidden">'
                          + svg_text(0, 11.5, name, size=9, css='strong') + '</svg>'
                          + svg_text(x + half - 4, y + 3.5, mark, size=10, anchor='end', css='strong') + '</g>')
        else:
            display, title, status = label, node, 'Not a unit'
            fill, outline = '#f2f6f8', ''
            node_label = svg_text(x, y + 3.5, label, size=9, anchor='middle', css='strong')
        nodes.append(f'<rect x="{x-half}" y="{y-8}" width="{half*2}" height="16" rx="2" '
                     f'fill="{fill}" stroke="#526776"{outline}><title>{text(title)}</title></rect>' + node_label)
        node_data.append((display, node, row['name'] if row else 'Endpoint from a plotted edge', status,
                          provenance(row) if row else 'call-edges.csv', evidence(row) if row else 'See edge rows'))
    crossing_pairs = {(start, end) for group in crossings.values() for start, end, _ in group}
    chart = (f'<p class="explanation">{len(unit_index):,} unit nodes; '
             f'{len(endpoints - unit_index.keys()):,} non-unit scoped endpoints; {len(edges):,} directed edge rows. '
             f'{len(curves):,} non-crossing edge rows in the overview and {len(edges) - len(curves):,} crossing '
             f'edge rows ({len(crossing_pairs):,} distinct directed pairs) in the boundary panel.</p>')
    chart += graph_key()
    if crossing_pairs:
        chart += '<p><a href="#graph-crossings">Jump to boundary crossings</a></p>'
    chart += f'<h3>Non-crossing overview</h3><p class="explanation">{TIER_HELP}.</p>'
    if positions:
        chart += svg_graphic('Non-crossing call graph; arrowheads point to targets', height,
                             '\n'.join(curves + legend + nodes), defs=defs)
    else:
        chart += '<p>No drawable overview nodes.</p>'
    chart += crossing_panel(crossings)
    detail = table('Overview node keys: units.csv or endpoints of the call-edges.csv rows below',
                   ('Map key', 'Scoped endpoint', 'Name or origin', 'Unit status', 'Method', 'Evidence / gaps'), node_data)
    detail += table('Directed edges from call-edges.csv',
                    ('From', 'To', 'Kind', 'Status', 'Aligned statement sites',
                     'Peer readiness', 'Method', 'Evidence'), edge_data)
    return chart, len(unit_index) + len(edge_data), sorted(omitted), detail


BATCH_KINDS = {'documented-batch', 'submitted-batch', 'single-job'}
GATE_FIELDS = ('gate_key', 'gate_type', 'gate_condition')


def workflow_marks(row, destinations):
    gate_columns = [row.get(field, '') for field in GATE_FIELDS]
    if not any(gate_columns):
        gates = 'No IF/COND gate recorded'
    else:
        entries = aligned(row, GATE_FIELDS)
        if entries and all(key and kind for key, kind, _ in entries):
            gates = '\n'.join(f'{kind} @ {key}: {known(condition)}' for key, kind, condition in entries)
        else:
            gates = 'Gate data unknown: incomplete or misaligned lists'
    restart = row.get('restart_point')
    restart = {'yes': 'Yes', 'no': 'No restart point found'}.get(restart, 'Unknown')

    def day_offset(step):
        value = step.get('day_offset', '').strip()
        return value if re.fullmatch(r'[+-]?[0-9]{1,8}', value) else 'Unknown'

    day = day_offset(row)
    wait = known(row.get('external_wait'))
    successors = []
    for target in split_field(row, 'successor') or ['']:
        matches = destinations.get(target, ())
        if not target:
            successors.append('Unknown')
        elif target == 'END':
            successors.append('END (terminal)')
        elif len(matches) != 1:
            successors.append(f'Unknown destination ({target})')
        else:
            target_day = day_offset(matches[0])
            if 'Unknown' in (day, target_day):
                target += ' (day change unknown)'
            elif int(day) != int(target_day):
                target += f' (cross-day: {day} → {target_day})'
            successors.append(target)
    return gates, restart, day, wait, successors


def workflow_chains(rows):
    grouped, destinations, omitted = defaultdict(list), defaultdict(list), []
    for row in rows:
        key = f'{row["wf_id"]}/{row["step_order"]}'
        if row['wf_kind'] == 'online':
            omitted.append((key, 'Online transition; outside the batch selection'))
        elif row['wf_kind'] not in BATCH_KINDS or not re.fullmatch(r'WF-[0-9]{3,}', row['wf_id']):
            omitted.append((key, missing(row, 'Workflow kind or ID unknown')))
        else:
            grouped[row['wf_id']].append(row)
            if integer(row, 'step_order', 1) is not None:
                destinations[f'{row["wf_id"]}/{row["step_order"].strip()}'].append(row)
    selected = sorted(grouped, key=lambda key: (-len(grouped[key]), key))[:5]
    omitted += [(f'{key}/{row["step_order"]}', 'Batch chain outside the five largest')
                for key in sorted(set(grouped) - set(selected))
                for row in sorted(grouped[key], key=lambda r: r['step_order'])]
    intro = ('<p class="explanation">Largest batch chains by registered step count, then workflow ID. '
             'Steps show documented or source-derived order, not observed runs. '
             'A blank successor, wait or day offset remains unknown.</p>')
    chart = [intro]
    details = []
    for key in selected:
        steps = grouped[key]
        chart.append(f'<div class="chunk"><h3>{key} · {len(steps)} registered steps</h3><ol class="card-grid">')
        ordered = []
        for row in steps:
            order = integer(row, 'step_order', 1)
            if order is None:
                omitted.append((f'{key}/{row["step_order"]}', missing(row, 'Batch step order invalid or unknown')))
            else:
                ordered.append((order, row))
        for order, row in sorted(ordered, key=lambda item: (item[0], item[1].get('occurrence', ''),
                                                            item[1].get('evidence', ''))):
            gates, restart, day, wait, successors = workflow_marks(row, destinations)
            gap = row.get('gap_id', '')
            tags = []
            if any(row.get(field) for field in GATE_FIELDS):
                tags.append('Gate')
            if row.get('restart_point') == 'yes':
                tags.append('Restart')
            if day != 'Unknown' and int(day) != 0:
                tags.append(f'Day offset {day}')
            if row.get('external_wait'):
                tags.append('External wait')
            if any('cross' in kind.casefold() and 'day' in kind.casefold() for kind in split_field(row, 'gate_type')):
                tags.append('Cross-day gate')
            tag_text = ' '.join(f'<span class="tag">{text(tag)}</span>' for tag in tags)
            name = known(row.get('step_name'))
            card = (f'<li class="card"><h4>{order:02d} · {text(name)}</h4>{tag_text}'
                    f'<p>{text(known(row.get("unit")))} → {text(known(row.get("invokes")))}</p>'
                    f'<p>Occurrence: {text(known(row.get("occurrence")))}</p>'
                    f'<p class="explanation">Wait: {text(wait)} · Day offset: {text(day)}</p>')
            card += ''.join(f'<p>Successor: {text(successor)}</p>' for successor in successors)
            if gap:
                card += f'<p>Gap: <code>{text(gap)}</code></p>'
            chart.append(card + '</li>')
            ident = values(row, (('Kind', 'wf_kind'), ('Entry', 'entry'), ('Job', 'unit'), ('Invokes', 'invokes'),
                                 ('Step name', 'step_name'), ('Occurrence', 'occurrence')))
            successor_data = '\n'.join(f'Successor: {successor}' for successor in successors)
            details.append((f'{key}/{row["step_order"]}', ident, row.get('proc_path', ''),
                            values(row, (('Inputs', 'inputs'), ('Outputs', 'outputs'))), gates,
                            f'Restart: {restart}\nDay offset: {day}\nWait: {wait}\n{successor_data}',
                            provenance(row), evidence(row)))
        chart.append('</ol></div>')
    return '\n'.join(chart), len(details), sorted(omitted), table('Batch step rows from workflows.csv',
        ('Workflow / step', 'Identity', 'Proc path', 'Data', 'Aligned gates', 'Schedule and restart', 'Method', 'Evidence'), details)


# Distinct black-and-white samples for the ten classes in the dead-code analysis.
DEAD_SHARE_PATTERNS = (
    '#353535',
    'repeating-linear-gradient(0deg,#fafafa 0 4px,#444 4px 6px)',
    'radial-gradient(circle at 2px 2px,#333 0 1.4px,#fafafa 1.6px) 0 0 / 6px 6px',
    'repeating-linear-gradient(90deg,#fafafa 0 4px,#444 4px 6px)',
    'repeating-linear-gradient(45deg,#fafafa 0 4px,#444 4px 6px)',
    'repeating-conic-gradient(#444 0% 25%,#fafafa 25% 50%) 0 0 / 8px 8px',
    'repeating-linear-gradient(135deg,#fafafa 0 4px,#444 4px 6px)',
    'linear-gradient(#444 1px,transparent 1px) 0 0 / 6px 6px,'
    'linear-gradient(90deg,#444 1px,#fafafa 1px) 0 0 / 6px 6px',
    'repeating-linear-gradient(0deg,#333 0 1px,#fafafa 1px 2px,#333 2px 3px,#fafafa 3px 8px)',
    'radial-gradient(circle,#fafafa 0 1px,#333 1.2px 2px,#fafafa 2.2px) 0 0 / 7px 7px',
)


def share_bar(name, basis, counts, codes):
    if basis is None or basis <= 0 or counts is None or sum(counts.values()) > basis:
        denominator = 'Unknown' if basis is None else f'{basis:,}'
        return (f'<div class="chunk"><h4>{text(name)}</h4><p>Basis: {denominator} lines. '
                'Share unavailable: missing, empty or inconsistent line measures.</p></div>')
    total = sum(counts.values())
    segments, legend, locators = [], [], []
    start = 0
    for label, count in sorted(counts.items()):
        if not count:
            continue
        number = codes[label]
        code = f'C{number:02d}'
        pattern = DEAD_SHARE_PATTERNS[number - 1] if number <= len(DEAD_SHARE_PATTERNS) else None
        fill = pattern or '#a5a5a5'
        percent = Decimal(100) * count / basis
        segments.append(f'<span class="dead-share-segment" style="width:calc(100% * {count} / {basis}); '
                        f'background:{fill}" title="{code} · {text(label)}: {count:,} lines"></span>')
        locator_note = ''
        if count * 50 < basis or pattern is None:
            midpoint = 2 * start + count
            # One lane per locator so nearby subpixel segments cannot hide each other's labels.
            side = ' class="label-before"' if midpoint > basis else ''
            locators.append(f'<div class="dead-share-locator"><span{side} '
                            f'style="left:calc(100% * {midpoint} / {2 * basis})">{code}</span></div>')
            if pattern is None:
                locator_note = ' · no distinct pattern; see tick'
        legend.append(f'<li><span class="dead-share-swatch" style="background:{fill}" aria-hidden="true"></span>'
                      f'<span><strong>{code}</strong> · {text(label)}: {count:,} ({percent:.1f}%)'
                      f'{locator_note}</span></li>')
        start += count
    marks = f'<div class="dead-share-locators" aria-hidden="true">{"".join(locators)}</div>' if locators else ''
    percent = Decimal(100) * total / basis
    return (f'<div class="chunk"><h4>{text(name)}</h4><p>{total:,} dead / {basis:,} basis lines '
            f'({percent:.1f}%)</p><div class="dead-share-track" role="img" aria-label="{percent:.1f}% dead lines">'
            f'{"".join(segments)}</div>{marks}<ul class="segment-key">{"".join(legend)}</ul></div>')


def dead_code(rows, units):
    bases, findings, omitted, basis_data, finding_data = defaultdict(list), [], [], [], []
    joined_names = {row['unit_id']: row['name'] for row in units}
    for row in sorted(rows, key=lambda r: (r['row_kind'], r.get('language', ''), r.get('unit_class', ''), r['dead_id'])):
        language, unit_class = row.get('language', ''), row.get('unit_class', '')
        pair = (language, unit_class)
        if row['row_kind'] == 'basis':
            bases[pair].append(row)
        elif row['row_kind'] == 'finding':
            findings.append((pair, row))
        elif row['row_kind'] == 'run':
            omitted.append((f'Run · pass {known(row.get("pass"))}', missing(row, 'Pass count, not a line share')))
        else:
            omitted.append((row['dead_id'] or 'Unkeyed row', missing(row, 'Unrecognized dead-code row kind')))
    net_by_pair, unknown_pairs = defaultdict(lambda: defaultdict(int)), set()
    basis_numbers = {}
    for pair, grouped in sorted(bases.items()):
        basis_numbers[pair] = integer(grouped[0], 'basis_lines') if len(grouped) == 1 and all(pair) else None
        for row in grouped:
            basis_data.append((*pair, row.get('basis_lines', ''), provenance(row), evidence(row)))
            if basis_numbers[pair] is None:
                omitted.append(('Basis: ' + ' / '.join(pair), missing(row, 'Missing, invalid or duplicate basis')))
    for pair, row in findings:
        amount_net = integer(row, 'net_lines')
        label = row.get('class', '')
        unit = row.get('unit_id', '')
        finding_data.append((row['dead_id'], label, row.get('classification', ''), *pair, row.get('net_lines', ''),
                             f'{unit} {joined_names.get(unit, "")}'.strip(), provenance(row), evidence(row)))
        if pair not in bases:
            omitted.append((row['dead_id'], missing(row, 'No matching line basis for this finding')))
            if amount_net != 0:
                basis_numbers[pair] = None
        elif amount_net is None or not label:
            omitted.append((row['dead_id'], missing(row, 'Unknown net lines or finding class')))
            unknown_pairs.add(pair)
        else:
            net_by_pair[pair][label] += amount_net
    classes = sorted({label for counts in net_by_pair.values() for label in counts})
    codes = {label: i for i, label in enumerate(classes, 1)}
    intro = ('<p class="explanation">Bar widths use net lines, with overlapping findings counted only once '
             'as recorded in dead-code.csv. The denominator comes from basis rows, not unit metrics. '
             'Labeled ticks below a bar locate the centers of segments under 2% or without a distinct pattern. '
             'Key swatches and ticks are not to scale.</p>')
    chart = [intro]
    plotted_pairs = set()
    for axis, title in enumerate(('By language', 'By unit class')):
        chart.append(f'<div class="chunk"><h3>{title}</h3><div class="pair">')
        grouped_pairs = defaultdict(list)
        for pair in basis_numbers:
            grouped_pairs[pair[axis]].append(pair)
        for name, pairs in sorted(grouped_pairs.items()):
            numbers = [basis_numbers[pair] for pair in pairs]
            basis = sum(numbers) if all(number is not None for number in numbers) else None
            counts = defaultdict(int)
            for pair in pairs:
                for label, count in net_by_pair[pair].items():
                    counts[label] += count
            if any(pair in unknown_pairs for pair in pairs):
                counts = None
            if basis and counts is not None and sum(counts.values()) <= basis:
                plotted_pairs.update(pairs)
            chart.append(share_bar(known(name), basis, counts, codes))
        chart.append('</div></div>')
    already_omitted = {key for key, _ in omitted}
    count = len(plotted_pairs)
    for pair, row in findings:
        if pair in plotted_pairs and row['dead_id'] not in already_omitted:
            count += 1
        elif row['dead_id'] not in already_omitted:
            omitted.append((row['dead_id'], missing(row, 'The corresponding share is unavailable')))
    for pair, basis in basis_numbers.items():
        if pair in bases and basis is not None and pair not in plotted_pairs:
            row = bases[pair][0]
            omitted.append(('Basis: ' + ' / '.join(pair), missing(row, 'The corresponding share is unavailable')))
    detail = table('Basis rows from dead-code.csv', ('Language', 'Unit class', 'Basis lines', 'Method', 'Evidence'),
                   basis_data)
    detail += table('Finding rows from dead-code.csv (unit names joined from units.csv)',
                    ('Dead ID', 'Class', 'Classification', 'Language', 'Unit class', 'Net lines', 'Unit', 'Method', 'Evidence'),
                    finding_data)
    return '\n'.join(chart), count, sorted(omitted), detail


ENDPOINT_TYPES = {'system', 'queue', 'file-transfer', 'API', 'MQ-manager', 'partner'}
USE_FIELDS = ('owning_unit', 'mechanism', 'direction', 'layout_or_dataset', 'outside_peers',
              'peer_readiness', 'schedule', 'failure_handling', 'evidence')
HANDLING = {'wired': 'L', 'fail-closed': 'H', 'unknown': 'D'}
HANDLING_WIDTH = 96  # Divisible by each supported distinct-state count.


def integration_uses(row):
    """Align metadata to owning units without inferring positions in longer lists."""
    owners = split_field(row, 'owning_unit')
    if not owners or any(owner in {'', '-'} for owner in owners):
        return None
    columns = [owners]
    for field in USE_FIELDS[1:]:
        column = split_field(row, field)
        if len(owners) == 1 and row.get(field) == '' and field not in {'mechanism', 'failure_handling'}:
            column = ['']
        if len(column) != len(owners):
            return None
        columns.append(column)
    return list(zip(*columns))


def handling_segments(states, x, y, width, height):
    segment = width // len(states)
    return ''.join(f'<rect x="{x+i*segment}" y="{y}" width="{segment}" height="{height}" '
                   f'fill="url(#endpoint-{HANDLING[state]})" stroke="#526776"/>'
                   for i, state in enumerate(states))


def handling_key():
    items = []
    for state in HANDLING:
        swatch = handling_segments((state,), 0.5, 0.5, 23, 15)
        items.append(f'<li><svg class="integration-swatch" aria-hidden="true" viewBox="0 0 24 16">'
                     f'{swatch}</svg><span>{state}</span></li>')
    return f'<ul class="segment-key" aria-label="Failure handling key">{"".join(items)}</ul>'


def integration_graph(groups):
    if not groups:
        return '<p>No drawable external endpoints.</p>'
    # Each side has room for three tiles per row, with a corridor for connections to the hub.
    sides = ([], [])
    side_heights = [0, 0]
    group_width, group_gap = 408, 14
    for name, members in groups:
        side = 0 if side_heights[0] <= side_heights[1] else 1
        height = 46 + 44 * ((len(members) + 2) // 3)
        sides[side].append((name, members, height))
        side_heights[side] += height + group_gap
    graph_height = max(160, max(side_heights) - group_gap + 24)
    center_x, center_y = 540, graph_height / 2
    paths, clusters = [], []
    for side, (groups_on_side, x) in enumerate(zip(sides, (12, 660))):
        if not groups_on_side:
            continue
        y = (graph_height - side_heights[side] + group_gap) / 2
        inward = x if side else x + group_width
        rail = 634 if side else 446
        joints = []
        for name, members, height in groups_on_side:
            middle = y + height / 2
            joints.append(middle)
            paths.append(f'<path class="integration-lines" d="M{rail} {middle}H{inward}"/>')
            label = text(name)
            shapes = [f'<rect x="{x}" y="{y}" width="{group_width}" height="{height}" '
                      'rx="7" fill="#f2f6f8" stroke="#6e7e8a"/>',
                      f'<foreignObject x="{x+12}" y="{y+7}" width="{group_width-24}" height="24">'
                      '<div xmlns="http://www.w3.org/1999/xhtml" class="integration-group-label" '
                      f'title="{label}">{label}</div></foreignObject>']
            for i, (key, endpoint, handling) in enumerate(members):
                left, top = x + 24 + 132 * (i % 3), y + 38 + 44 * (i // 3)
                tile = handling_segments(handling, left, top, HANDLING_WIDTH, 28)
                shapes.append(f'<g class="integration-node"><title>{text(endpoint)}: {", ".join(handling)}</title>'
                              + tile + svg_text(left + HANDLING_WIDTH / 2, top + 19, key, anchor='middle', css='strong')
                              + '</g>')
            clusters.append('<g class="integration-group">' + '\n'.join(shapes) + '</g>')
            y += height + group_gap
        paths.append(f'<path class="integration-lines" d="M{center_x} {center_y}H{rail} '
                     f'M{rail} {min(center_y, joints[0])}V{max(center_y, joints[-1])}"/>')
    center = (f'<rect class="integration-hub" x="{center_x-70}" y="{center_y-17}" '
              'width="140" height="34" rx="7" fill="#e4edf3" stroke="#163c52"/>'
              + svg_text(center_x, center_y + 5, 'CardDemo', anchor='middle', css='strong'))
    return svg_graphic('CardDemo and external endpoints grouped by mechanism', graph_height,
                       '\n'.join(paths + [center] + clusters), defs=pattern_defs('endpoint'))


def integration_map(rows):
    groups, omitted, indexed = defaultdict(list), [], defaultdict(list)
    for row in sorted(rows, key=lambda r: (r['endpoint'], r['int_id'])):
        endpoint = row['endpoint']
        if row['type'] not in ENDPOINT_TYPES:
            reason = ('Shared object; not an external endpoint' if row['type'] in {'shared-dataset', 'shared-database-object'}
                      else missing(row, 'Endpoint type unknown or invalid'))
            omitted.append((row['int_id'], reason))
        elif not endpoint.strip():
            omitted.append((row['int_id'], missing(row, 'Endpoint identity unknown')))
        else:
            indexed[endpoint].append(row)
    for _, members in sorted(indexed.items()):
        for row in members:
            uses = integration_uses(row)
            if len(members) != 1:
                omitted.append((row['int_id'], missing(row, 'Duplicate external endpoint identity')))
            elif not uses or any(not use[1] or use[1] == '-' or use[7] not in HANDLING for use in uses):
                omitted.append((row['int_id'], missing(row, 'Use lists misaligned, or mechanism or handling unknown')))
            else:
                groups[tuple(sorted({use[1] for use in uses}))].append((row, uses))
    charts, map_groups, details = [], [], []
    plotted = 0
    for i, (mechanisms, entries) in enumerate(sorted(groups.items()), 1):
        name = f'M{i:02d} · {" / ".join(mechanisms)}'
        charts.append(f'<div class="chunk"><h3>{text(name)}</h3><ul class="card-grid">')
        nodes = []
        for row, uses in entries:
            plotted += 1
            key = f'E{plotted:02d}'
            endpoint = row['endpoint']
            states = {use[7] for use in uses}
            handling = tuple(state for state in HANDLING if state in states)
            nodes.append((key, endpoint, handling))
            tags = ' '.join(f'<span class="tag">{state}</span>' for state in handling)
            pieces = handling_segments(handling, 0.5, 0.5, HANDLING_WIDTH, 15)
            status = row.get('d7_scope', '')
            charts.append(f'<li class="card"><h4>{key} · {text(endpoint)}</h4><p>{text(row["type"])} · '
                          f'{text(known(status))}</p><p>{tags}</p><svg class="integration-handling" '
                          f'aria-hidden="true" viewBox="0 0 {HANDLING_WIDTH+1} 16">{pieces}</svg></li>')
            for i, use in enumerate(uses, 1):
                owner, mech, direction, layout, peer, readiness, schedule, state, citation = use
                details.append((f'{key} · {row["int_id"]} · use {i}', f'{endpoint}\n{row["type"]} · {known(status)}',
                                f'{mech}\n{known(direction)}\n{known(layout)}',
                                f'{owner}\nOUTSIDE peer: {known(peer)}\nPeer readiness: {known(readiness)}',
                                f'{state}\nSchedule: {known(schedule)}', provenance(row),
                                '\n'.join(filter(None, (known(citation), row.get('gap_id'))))))
        charts.append('</ul></div>')
        map_groups.append((name, nodes))
    chart = ('<p class="explanation">Endpoints are grouped by their recorded mechanism or combination of '
             'mechanisms. Equal segments represent distinct handling states, not frequency or traffic. '
             'The table preserves each use in the recorded order.</p>' + integration_graph(map_groups)
             + (handling_key() if map_groups else '') + '\n'.join(charts))
    detail = table('Aligned endpoint use rows from integrations.csv',
                   ('Map key / CSV ID / use', 'Endpoint and scope', 'Mechanism / direction / layout',
                    'Owning unit and peer', 'Handling and schedule', 'Method', 'Evidence'), details)
    return chart, plotted, sorted(omitted), detail


VIEWS = (
    ('Dimension profile', ('dimensions.csv', 'score.csv'), dimension_profile),
    ('Complexity treemap', ('units.csv',), treemap),
    ('Scatter', ('units.csv',), scatter),
    ('Unit heatmap', ('units.csv',), heatmap),
    ('Distributions', ('units.csv',), distributions),
    ('Call graph', ('units.csv', 'call-edges.csv'), call_graph),
    ('Workflow chains', ('workflows.csv',), workflow_chains),
    ('Dead code', ('dead-code.csv', 'units.csv'), dead_code),
    ('Integration map', ('integrations.csv',), integration_map),
)


if __name__ == '__main__':
    raise SystemExit(main())
