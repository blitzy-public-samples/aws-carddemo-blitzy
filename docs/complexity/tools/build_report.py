#!/usr/bin/env python3
"""Build the deterministic, offline CardDemo assessment report using Python 3.

Run ``python3 docs/complexity/tools/build_report.py --read units.csv,score.csv``
(or pass an empty list). Only named registers are opened; unavailable inputs
leave their views visibly incomplete. The caller must check the assessment's
``have`` and ``can_write`` guards before this invocation, and ``made`` after it.
This builder writes only report.html beside the registers, never through links.
It uses no source, clock, network resources, or third-party libraries. The nine
views describe static evidence; their native details disclose CSV lineage.
"""

import argparse
import csv
import math
import os
import re
import stat
import sys
from collections import defaultdict
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from html import escape
from pathlib import Path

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
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE_FLAGS = os.O_NOFOLLOW | os.O_NONBLOCK


def read_list(value):
    """Accept only exact, distinct register basenames, not paths."""
    names = value.split(',') if value else []
    if any(name not in REGISTERS for name in names) or len(set(names)) != len(names):
        raise argparse.ArgumentTypeError('expected distinct allowed CSV basenames')
    return names


class QuietParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse can embed raw arguments in its default error output.
        self.exit(2, 'Invalid arguments: use --read with allowed CSV basenames; see --help.\n')


@contextmanager
def report_directory():
    """Walk the lexical directory chain, without resolving or following links."""
    if '..' in Path(__file__).parts:
        raise ValueError('parent traversal in script path')
    script = Path(os.path.abspath(__file__))
    if script.parent.name != 'tools' or script.parent.parent.name != 'complexity':
        raise ValueError('invalid script placement')
    out = script.parent.parent
    directory = os.open(out.anchor, DIR_FLAGS)
    try:
        for part in out.parts[1:]:
            child = os.open(part, DIR_FLAGS, dir_fd=directory)
            os.close(directory)
            directory = child
        tools = os.open('tools', DIR_FLAGS, dir_fd=directory)
        try:
            if not stat.S_ISREG(os.stat(script.name, dir_fd=tools, follow_symlinks=False).st_mode):
                raise ValueError('invalid script file')
        finally:
            os.close(tools)
        yield directory
    finally:
        os.close(directory)


def read_csv(directory, name):
    """Read one caller-selected register; reject structurally unusable files."""
    if name not in REGISTERS:
        raise ValueError('invalid register')
    entry = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if not stat.S_ISREG(entry.st_mode):
        raise ValueError('not a regular CSV')
    fd = os.open(name, os.O_RDONLY | FILE_FLAGS, dir_fd=directory)
    with os.fdopen(fd, encoding='utf-8', newline='') as source:
        opened = os.fstat(source.fileno())
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(entry, opened):
            raise ValueError('CSV changed during open')
        reader = csv.DictReader(source, strict=True)
        fields = reader.fieldnames or []
        if (len(fields) != len(set(fields)) or '' in fields
                or not set(REGISTERS[name]) <= set(fields)):
            raise ValueError('missing or duplicate CSV headers')
        rows = list(reader)
        if any(None in row or None in row.values() for row in rows):
            raise ValueError('CSV row does not match header')
        if name == 'score.csv' and len(rows) != 1:
            raise ValueError('expected one score row')
        return rows


def write_report(directory, page):
    """Write the caller-authorized target without truncating before validation."""
    flags = os.O_WRONLY | FILE_FLAGS
    try:
        entry = os.stat('report.html', dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        entry = None
        flags |= os.O_CREAT | os.O_EXCL
    if entry is not None and (not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1):
        raise ValueError('not a regular, singly linked target')
    fd = os.open('report.html', flags, 0o666, dir_fd=directory)
    with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as target:
        info = os.fstat(target.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or (entry is not None and not os.path.samestat(entry, info))):
            raise ValueError('target changed during open')
        target.write(page)
        target.flush()
        target.truncate()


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
    parser = QuietParser(description=__doc__.splitlines()[0])
    parser.add_argument('--read', required=True, type=read_list, metavar='BASENAMES',
                        help='comma-separated CSV basenames (or an empty string)')
    requested = parser.parse_args(argv).read
    try:
        with report_directory() as directory:
            data = {}
            unavailable = {}
            for name in sorted(requested):
                try:
                    data[name] = read_csv(directory, name)
                except (OSError, ValueError, csv.Error):
                    unavailable[name] = 'not safely readable or not a usable CSV'
                    print(f'Unavailable input: {name} ({unavailable[name]}).', file=sys.stderr)
            page = build_page(data, unavailable)
            try:
                write_report(directory, page)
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
.track { width:100%; height:1rem; display:flex; border:1px solid #527080; background:#edf1f4; }
.track span { display:block; min-width:0; border-right:1px solid #527080; }
.p0 { background:#b6d8e6; }
.p1 { background:repeating-linear-gradient(45deg,#e2edf3 0 4px,#647985 4px 5px); }
.p2 { background:repeating-linear-gradient(90deg,#d7e4ec 0 5px,#728593 5px 7px); }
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
details { margin-top:1rem; }
summary { cursor:pointer; font-weight:700; color:var(--accent); width:fit-content; }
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
             'D: dead classification (grey and dashed outline) · ?: unknown tier')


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


def is_dead(row):
    return row.get('dead_class') in {'DEAD-LIKELY', 'DEAD-CONFIRMED'}


def node_style(row):
    return ('D' if is_dead(row) else '') + tier_code(row)


def dead_outline(row):
    return ' stroke-dasharray="2 1" stroke-width="1.3"' if is_dead(row) else ' stroke-width=".65"'


def mark_unit(row):
    tier = tier_code(row).replace('U', '?')
    return f'{tier}/D' if is_dead(row) else tier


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
    # Inline script is allowed so that an offline page probe can run; no resource can be loaded.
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
    status = score.get('status')
    status = status if status in {'FINAL', 'PROVISIONAL'} else 'Unknown status'
    header = (f'<p class="score"><strong>{low}–{high}</strong> · {status} · Width {width} '
              f'· Evidence assessed {amount(score, "evidence_assessed", 1, True)}<br>'
              f'Readiness: {amount(score, "headline", 1, True)} · '
              f'{text(known(score.get("band")))} · {text(known(score.get("headline_status")))}</p>')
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
        chart.append(svg_text(44, y + 5, compact(name, 55)))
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
    detail = table('Dimension rows from dimensions.csv',
                   ('Key', 'Weight', 'Rating span', 'Points', 'Raw measure', 'Range reason', 'Method', 'Evidence'),
                   details)
    headline = (f'{amount(score, "headline", 1, True)}\n{known(score.get("band"))}\n'
                f'{known(score.get("headline_status"))}')
    detail += table('The score.csv row', ('Snapshot / date', 'Score and width', 'Readiness headline', 'Evidence'),
                    [(f'{known(score.get("snapshot_id"))}\n{known(score.get("run_date"))}',
                      f'{low}–{high} ({status})\nWidth {width}\nAssessed {amount(score, "evidence_assessed", 1, True)}',
                      headline, provenance(score) + '\n' + evidence(score))])
    detail += table('Published readiness inputs from score.csv', ('Category', 'Value', 'Resolved', 'Applicable'),
                    readiness)
    return header + svg_graphic('Rating spans and weighted contributions', 367, '\n'.join(chart)), \
        len(details) + 1, omitted, detail


def unit_key(row):
    return f'{known(row.get("unit_id"))} · {known(row.get("name"))}'


def unit_order(row):
    return row.get('unit_id', ''), row.get('name', '')


def proportional_rectangles(items, x, y, width, height):
    """Squarify positive weights in a stable order; each area is weight-proportional."""
    total = sum(weight for _, weight in items)
    pending = [(key, width * height * weight / total)
               for key, weight in sorted(items, key=lambda item: (-item[1], item[0]))]

    def worst(areas, short):
        area = sum(areas)
        return max(short**2 * max(areas) / area**2, area**2 / (short**2 * min(areas)))

    while pending:
        short = min(width, height)
        areas = [pending[0][1]]
        while len(areas) < len(pending):
            candidate = areas + [pending[len(areas)][1]]
            if worst(candidate, short) > worst(areas, short):
                break
            areas = candidate
        strip = sum(areas) / short
        offset = 0
        for (key, _), area in zip(pending, areas):
            length = area / strip
            if width >= height:
                yield key, x, y + offset, strip, length
            else:
                yield key, x + offset, y, length, strip
            offset += length
        if width >= height:
            x, width = x + strip, width - strip
        else:
            y, height = y + strip, height - strip
        pending = pending[len(areas):]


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
    shapes, labels, details, legend = [], [], [], []
    group_number = {group: i for i, group in enumerate(sorted(groups), 1)}
    for group, x, y, w, h in proportional_rectangles(weights, 2, 2, 1076, 511):
        mark = f'C{group_number[group]:02d}'
        members = groups[group]
        legend.append((mark, group, sum(lines for lines, _ in members.values())))
        for i, ux, uy, uw, uh in proportional_rectangles([(i, data[0]) for i, data in members.items()], x, y, w, h):
            lines, row = members[i]
            shapes.append(f'<rect x="{ux:.6f}" y="{uy:.6f}" width="{uw:.6f}" height="{uh:.6f}" '
                          f'fill="url(#tree-{node_style(row)})" stroke="#4c555d"{dead_outline(row)}>'
                          f'<title>{text(unit_key(row))}: {lines} own lines, {text(mark_unit(row))}, '
                          f'{mark} {text(group)}</title></rect>')
            if uw >= 24 and uh >= 14:
                label = mark_unit(row)
                name = row['name']
                if len(name) * 7 + 40 < uw:
                    label += f' {name}'
                shapes.append(svg_text(ux + 4, uy + 11, label, size=10, css='strong'))
            details.append((mark, group, unit_key(row), lines, mark_unit(row), row.get('dead_class', ''),
                            provenance(row), evidence(row)))
        labels.append(f'<rect x="{x:.6f}" y="{y:.6f}" width="{w:.6f}" height="{h:.6f}" '
                      f'fill="none" stroke="#16283b" stroke-width="2" pointer-events="none"/>')
        if w >= 32 and h >= 38:
            bx, by = x + w - 30, y + h - 18
            labels.append(f'<g pointer-events="none"><rect x="{bx:.3f}" y="{by:.3f}" '
                          'width="27" height="15" rx="2" fill="#fff" stroke="#16283b"/>'
                          + svg_text(bx + 13.5, by + 10.5, mark, size=9, anchor='middle', css='strong')
                          + '</g>')
    group_text = ''.join(f'<li><strong>{mark}</strong> {text(group)} · {lines:,} lines</li>'
                         for mark, group, lines in sorted(legend))
    chart = f'<p class="explanation">Area represents own lines. Heavy outlines separate components. {TIER_HELP}.</p>'
    chart += (svg_graphic('Units grouped by component and sized by own lines', 515,
                          '\n'.join(shapes + labels), defs=pattern_defs('tree', units=True))
              if details else '<p>No drawable units.</p>')
    chart += f'<ul class="legend">{group_text}</ul>'
    detail = table('Treemap rectangles from units.csv',
                   ('Group', 'Component', 'Unit', 'Own lines', 'Tier key', 'Dead classification', 'Method', 'Evidence'),
                   sorted(details))
    return chart, len(details), omitted, detail


def scatter(units):
    points, omitted = [], []
    for row in sorted(units, key=unit_order):
        vg, lines, fan = (integer(row, field, low) for field, low in (('vg', 1), ('active_lines', 0), ('fan_in', 0)))
        if vg is None or lines is None or fan is None:
            omitted.append((unit_key(row), missing(row, 'V(G), own lines or fan-in unknown')))
        else:
            points.append((row, vg, lines, fan, integer(row, 'evg', 1)))
    eligible = [point for point in points if point[4] is not None]
    hotspots = sorted(eligible, key=lambda p: (-p[4], -p[1], -p[2], p[0]['unit_id']))[:10]
    rank = {p[0]['unit_id']: i for i, p in enumerate(hotspots, 1)}
    max_vg = max(25, max((p[1] for p in points), default=0))
    max_lines = max(1, max((p[2] for p in points), default=0))
    max_fan = max(1, max((p[3] for p in points), default=0))

    def position(vg, lines):
        return 60 + 694 * lines / max_lines, 385 - 350 * vg / max_vg

    shapes = ['<path class="axis" fill="none" d="M60 25V385H767"/>',
              svg_text(60, 18, 'V(G)'), svg_text(400, 430, 'Own lines', anchor='middle')]
    last_label_y = 401
    for line in (10, 20):
        _, y = position(line, 0)
        label_y = min(last_label_y - 13, y + 3)
        shapes.append(f'<line class="guide" x1="60" x2="767" y1="{y:.3f}" y2="{y:.3f}"/>')
        shapes.append(f'<path class="axis" fill="none" d="M53 {label_y-3:.3f}L60 {y:.3f}"/>')
        shapes.append(svg_text(50, label_y, line, size=11, anchor='end'))
        last_label_y = label_y
    for val, x, y, anchor in [(0, 55, 400, 'end'), (max_lines, 754, 405, 'middle'), (max_vg, 52, 39, 'end')]:
        shapes.append(svg_text(x, y, f'{val:,}', anchor=anchor))
    for row, vg, lines, fan, _ in points:
        x, y = position(vg, lines)
        radius = 3.2 + 8 * math.sqrt(fan / max_fan)
        shapes.append(f'<circle class="point" cx="{x:.3f}" cy="{y:.3f}" r="{radius:.3f}">'
                      f'<title>{text(unit_key(row))}: V(G) {vg}, own lines {lines}, fan-in {fan}</title></circle>')
    for row, vg, lines, _, evg in hotspots:
        place = rank[row['unit_id']]
        x, y = position(vg, lines)
        rail_y = 38 + 33 * place
        shapes.append(f'<path class="axis" fill="none" d="M{x:.3f} {y:.3f} Q770 {y:.3f} 792 {rail_y-3}"/>')
        shapes.append(svg_text(802, rail_y, f'{place}. {compact(row["name"], 17)} · ev(G) {evg}', css='strong'))
    short = 10 - len(hotspots)
    chart = ('<p class="explanation">Marker size reflects fan-in. Dashed lines mark V(G) 10 and 20. '
             'Hotspots rank by essential complexity, then V(G), own lines and unit ID.'
             + (f' {short} of ten hotspot slots have no eligible point.' if short else '') + '</p>')
    chart += svg_graphic('V(G) versus own lines, with ranked hotspots', 442, '\n'.join(shapes)) if points else '<p>No drawable points.</p>'
    detail = table('Scatter points from units.csv',
                   ('Unit', 'Own lines', 'V(G)', 'Fan-in', 'ev(G)', 'Hotspot rank', 'Method', 'Evidence'),
                   [(unit_key(row), lines, vg, fan, evg if evg is not None else '',
                     rank.get(row['unit_id'], 'ev(G) unknown' if evg is None else 'Not in top ten'),
                     provenance(row), evidence(row)) for row, vg, lines, fan, evg in points])
    return chart, len(points), omitted, detail


HEAT_FIELDS = (('V(G)', 'vg', 1), ('ev(G)', 'evg', 1), ('Cognitive', 'cognitive', 0),
               ('Max nesting', 'max_nesting', 0), ('Friction sum', 'friction_sum', 0),
               ('Fan-in', 'fan_in', 0), ('Fan-out', 'fan_out', 0))


def heatmap(units):
    values_by_row, unranked, ranked = [], [], []
    for row in sorted(units, key=unit_order):
        measures = tuple(integer(row, key, low) for _, key, low in HEAT_FIELDS)
        lines = integer(row, 'active_lines')
        entry = (row, lines, measures)
        values_by_row.append(entry)
        (unranked if measures[0] is None or lines is None else ranked).append(entry)
    ranked.sort(key=lambda item: (-item[2][0], -item[1], item[0]['unit_id']))
    top, rest = ranked[:40], ranked[40:] + unranked
    caps = [max((item[2][j] or 0 for item in top), default=0) for j in range(len(HEAT_FIELDS))]
    headers = tuple(field for field, _, _ in HEAT_FIELDS)
    head = '<th scope="col">Unit</th>' + ''.join(f'<th scope="col">{text(field)}</th>' for field in headers)
    body = []
    for position, (row, _, measures) in enumerate(top, 1):
        cells = []
        for value, cap in zip(measures, caps):
            if value is None:
                cells.append('<td class="unknown">Unknown</td>')
            else:
                scale = min(4, value * 5 // cap) if cap else 0
                cells.append(f'<td class="heat-{scale}">{value:,}</td>')
        body.append(f'<tr><th scope="row">{position}. {text(unit_key(row))}</th>{"".join(cells)}</tr>')
    if rest:
        cells = []
        for col in range(len(headers)):
            present = [measures[col] for _, _, measures in rest if measures[col] is not None]
            if len(present) == len(rest):
                cells.append(f'<td>{sum(present):,}</td>')
            elif present:
                cells.append(f'<td class="unknown">Partial: {sum(present):,} ({len(present)}/{len(rest)})</td>')
            else:
                cells.append('<td class="unknown">Unknown</td>')
        body.append(f'<tr><th scope="row">Rest ({len(rest)} units)</th>{"".join(cells)}</tr>')
    else:
        body.append(f'<tr><th scope="row">Rest (0 units)</th><td colspan="{len(headers)}">No remaining rows</td></tr>')
    chart = ('<p class="explanation">Up to 40 rankable units. Each top-unit column has its own '
             'zero-to-maximum scale; Rest is an unshaded aggregate.'
             + (f' Rest includes {len(unranked)} unrankable rows; their true rank is not known.' if unranked else '')
             + '</p><div class="table-wrap"><table><caption>V(G) ranking and metric heatmap</caption>'
             f'<thead><tr>{head}</tr></thead><tbody>\n' + '\n'.join(body) + '\n</tbody></table></div>')
    positions = {row['unit_id']: i for i, (row, _, _) in enumerate(top, 1)}
    details = [(unit_key(row), positions.get(row['unit_id'], 'Rest · unrankable' if lines is None or measures[0] is None else 'Rest'),
                lines if lines is not None else '',
                '\n'.join(f'{field}: {value if value is not None else "Unknown"}' for field, value in zip(headers, measures)),
                provenance(row), evidence(row)) for row, lines, measures in values_by_row]
    return chart, len(details), [], table('Heatmap and Rest inputs from units.csv',
                                           ('Unit', 'Display row', 'Own lines', 'Metrics', 'Method', 'Evidence'), details)


def distributable_vg(value):
    if value <= 10:
        return 'L · 1–10'
    if value <= 20:
        return 'M · 11–20'
    if value <= 50:
        return 'H · 21–50'
    return 'V · >50'


def histogram(title, bins, prefix=None):
    top = max((count for _, count in bins), default=0)
    if not top:
        return f'<p>{text(title)}: no drawable values.</p>'
    shapes = ['<path class="axis" d="M128 18V' + str(18 + 27 * len(bins)) + '"/>']
    for index, (label, count) in enumerate(bins):
        y = 21 + index * 27
        width = 326 * count / top
        shapes.append(svg_text(120, y + 13, label, anchor='end'))
        if count:
            style = f'fill="url(#{prefix}-{label[0]})" stroke="#486476"' if prefix else 'class="bar"'
            shapes.append(f'<rect x="128" y="{y}" width="{width:.3f}" height="17" {style}/>')
        shapes.append(svg_text(136 + width, y + 13, count))
    return (f'<h3>{text(title)}</h3>'
            + svg_graphic(title, 30 + 27 * len(bins), '\n'.join(shapes), width=495,
                          defs=pattern_defs(prefix) if prefix else ''))


def distributions(units):
    tier_bins = {key: 0 for key in ('L · 1–10', 'M · 11–20', 'H · 21–50', 'V · >50')}
    nesting_bins = defaultdict(int)
    details, omitted = [], []
    for row in sorted(units, key=unit_order):
        vg, nesting = integer(row, 'vg', 1), integer(row, 'max_nesting')
        band = distributable_vg(vg) if vg is not None else ''
        if band:
            tier_bins[band] += 1
        if nesting is not None:
            nesting_bins[nesting] += 1
        if band or nesting is not None:
            details.append((unit_key(row), vg if vg is not None else '', band,
                            nesting if nesting is not None else '', provenance(row), evidence(row)))
        if vg is None or nesting is None:
            names = 'V(G) and nesting' if vg is None and nesting is None else ('V(G)' if vg is None else 'nesting')
            omitted.append((unit_key(row), missing(row, f'{names} unknown; not plotted in that series')))
    vg_count, nesting_count = sum(tier_bins.values()), sum(nesting_bins.values())
    chart = (f'<p class="explanation">V(G): {vg_count} drawable, {len(units) - vg_count} omitted. '
             f'Maximum nesting: {nesting_count} drawable, {len(units) - nesting_count} omitted. '
             'A row can contribute to one distribution even when it is omitted from the other.</p>'
             '<div class="pair"><div>' + histogram('V(G) by fixed tier', tier_bins.items(), 'hist-tier')
             + '</div><div>' + histogram('Maximum nesting by level', sorted(nesting_bins.items())) + '</div></div>')
    return chart, len(details), omitted, table('Histogram bin membership from units.csv',
                                              ('Unit', 'V(G)', 'V(G) bin', 'Nesting level/bin', 'Method', 'Evidence'), details)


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
    legend = [svg_text(15, 26, 'INSIDE units', css='strong')]
    for i, node in enumerate(sorted(unit_index)):
        positions[node] = (57 + i % 3 * 100, 55 + i // 3 * 32, 46, unit_index[node]['name'])
    y = 26
    for category in SCOPES:
        members = sorted(node for node in endpoints if scope(node) == category)
        if not members:
            continue
        legend.append(svg_text(637, y, category, css='strong'))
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
        display = f'{compact(label, 9)} {mark_unit(row)}' if row else label
        fill = f'url(#graph-{node_style(row)})' if row else '#f2f6f8'
        outline = dead_outline(row) if row else ''
        nodes.append(f'<rect x="{x-half}" y="{y-8}" width="{half*2}" height="16" rx="2" '
                     f'fill="{fill}" stroke="#526776"{outline}><title>{text(node)}</title></rect>'
                     + svg_text(x, y + 3.5, display, size=9, anchor='middle', css='strong'))
        node_data.append((display, node, row['name'] if row else 'Endpoint from a plotted edge',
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
                             '\n'.join(legend + curves + nodes), defs=defs)
    else:
        chart += '<p>No drawable overview nodes.</p>'
    chart += crossing_panel(crossings)
    detail = table('Overview node keys: units.csv or endpoints of the call-edges.csv rows below',
                   ('Map key', 'Scoped endpoint', 'Name or origin', 'Method', 'Evidence'), node_data)
    detail += table('Directed edges from call-edges.csv',
                    ('From', 'To', 'Kind', 'Status', 'Aligned statement sites',
                     'Peer readiness', 'Method', 'Evidence'), edge_data)
    return chart, len(unit_index) + len(edge_data), sorted(omitted), detail


BATCH_KINDS = {'documented-batch', 'submitted-batch', 'single-job'}
GATE_FIELDS = ('gate_key', 'gate_type', 'gate_condition')


def workflow_marks(row):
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
    day = row.get('day_offset', '')
    day = day if re.fullmatch(r'[+-]?[0-9]{1,8}', day) else 'Unknown'
    wait = known(row.get('external_wait'))
    successors = split_field(row, 'successor')
    successor = '; '.join(successors) if successors else 'Not recorded'
    return gates, restart, day, wait, successor


def workflow_chains(rows):
    grouped, omitted = defaultdict(list), []
    for row in rows:
        key = f'{row["wf_id"]}/{row["step_order"]}'
        if row['wf_kind'] == 'online':
            omitted.append((key, 'Online transition; outside the batch selection'))
        elif row['wf_kind'] not in BATCH_KINDS or not re.fullmatch(r'WF-[0-9]{3,}', row['wf_id']):
            omitted.append((key, missing(row, 'Workflow kind or ID unknown')))
        else:
            grouped[row['wf_id']].append(row)
    selected = sorted(grouped, key=lambda key: (-len(grouped[key]), key))[:5]
    omitted += [(f'{key}/{row["step_order"]}', 'Batch chain outside the five largest')
                for key in sorted(set(grouped) - set(selected))
                for row in sorted(grouped[key], key=lambda r: r['step_order'])]
    intro = ('<p class="explanation">Largest batch chains by registered step count, then workflow ID. '
             'Steps show documented or source-derived order, not observed runs. '
             'A blank wait or day offset remains unknown.</p>')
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
            gates, restart, day, wait, successor = workflow_marks(row)
            gap = row.get('gap_id', '')
            tags = []
            if any(row.get(field) for field in GATE_FIELDS):
                tags.append('Gate')
            if row.get('restart_point') == 'yes':
                tags.append('Restart')
            if day != 'Unknown' and int(day) != 0:
                tags.append(f'Day offset {day}')
            if row.get('successor'):
                tags.append('Successor')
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
            if row.get('successor'):
                card += f'<p>Successor: {text(successor)}</p>'
            if gap:
                card += f'<p><code>{text(gap)}</code></p>'
            chart.append(card + '</li>')
            ident = values(row, (('Kind', 'wf_kind'), ('Entry', 'entry'), ('Job', 'unit'), ('Invokes', 'invokes'),
                                 ('Step name', 'step_name'), ('Occurrence', 'occurrence')))
            details.append((f'{key}/{row["step_order"]}', ident, row.get('proc_path', ''),
                            values(row, (('Inputs', 'inputs'), ('Outputs', 'outputs'))), gates,
                            f'Restart: {restart}\nDay offset: {day}\nWait: {wait}\nSuccessor: {successor}',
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


def integration_graph(endpoints):
    if not endpoints:
        return '<p>No drawable external endpoints.</p>'
    center_x = 540
    rings = math.ceil(len(endpoints) / 12)
    center_y = 135 + 68 * (rings - 1)
    lines, nodes = [], []
    for ring in range(rings):
        members = endpoints[ring * 12:(ring + 1) * 12]
        for i, (key, label, handling) in enumerate(members):
            angle = math.tau * i / len(members) + (math.pi if ring % 2 else 0)
            rx, ry = 188 + 262 * (ring + 1) / rings, 96 + 68 * ring
            x = center_x + rx * math.cos(angle)
            y = center_y + ry * math.sin(angle)
            lines.append(f'<path class="integration-lines" d="M{center_x} {center_y} L{x:.3f} {y:.3f}"/>')
            segments = []
            for j, item in enumerate(handling):
                width = 100 / len(handling)
                left = x - 50 + j * width
                segments.append(f'<rect x="{left:.3f}" y="{y-14:.3f}" width="{width:.3f}" height="28" '
                                f'fill="url(#endpoint-{HANDLING[item]})" stroke="#526776">'
                                f'<title>{text(label)}: {item}</title></rect>')
            nodes.append(''.join(segments) + svg_text(x, y + 5, key, anchor='middle', css='strong'))
    center = (f'<rect x="{center_x-70}" y="{center_y-17}" width="140" height="34" rx="7" '
              'fill="#e4edf3" stroke="#163c52"/>' + svg_text(center_x, center_y + 5, 'CardDemo', anchor='middle', css='strong'))
    return svg_graphic('CardDemo and external endpoints, keyed to the mechanism groups below',
                       center_y * 2, '\n'.join(lines + [center] + nodes), defs=pattern_defs('endpoint'))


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
    for endpoint, members in sorted(indexed.items()):
        for row in members:
            uses = aligned(row, USE_FIELDS)
            if len(members) != 1:
                omitted.append((row['int_id'], missing(row, 'Duplicate external endpoint identity')))
            elif not uses or any(not use[1] or use[1] == '-' or use[7] not in HANDLING for use in uses):
                omitted.append((row['int_id'], missing(row, 'Use lists misaligned, or mechanism or handling unknown')))
            else:
                groups[tuple(sorted({use[1] for use in uses}))].append((row, uses))
    charts, nodes, details = [], [], []
    for mechanisms, entries in sorted(groups.items()):
        charts.append(f'<div class="chunk"><h3>{text(" / ".join(mechanisms))}</h3><ul class="card-grid">')
        for row, uses in entries:
            key = f'E{len(nodes) + 1:02d}'
            endpoint = row['endpoint']
            handling = tuple(state for state in HANDLING if any(use[7] == state for use in uses))
            nodes.append((key, endpoint, handling))
            tags = ' '.join(f'<span class="tag">{state}</span>' for state in handling)
            pieces = ''.join(f'<span class="p{list(HANDLING).index(state)}" '
                             f'style="width:{100 / len(handling):.10f}%" title="{state}"></span>'
                             for state in handling)
            status = row.get('d7_scope', '')
            charts.append(f'<li class="card"><h4>{key} · {text(endpoint)}</h4><p>{text(row["type"])} · '
                          f'{text(known(status))}</p><p>{tags}</p><div class="track" role="img" '
                          f'aria-label="Handling: {", ".join(handling)}">{pieces}</div></li>')
            for i, use in enumerate(uses, 1):
                owner, mech, direction, layout, peer, readiness, schedule, state, citation = use
                details.append((f'{key} · {row["int_id"]} · use {i}', f'{endpoint}\n{row["type"]} · {known(status)}',
                                f'{mech}\n{direction}\n{layout}', f'{owner}\nOUTSIDE peer: {peer}\nPeer readiness: {readiness}',
                                f'{state}\nSchedule: {schedule}', provenance(row),
                                '\n'.join(filter(None, (citation, row.get('gap_id'))))))
        charts.append('</ul></div>')
    chart = ('<p class="explanation">Endpoints are grouped by their recorded mechanism or combination of '
             'mechanisms. Equal segments represent distinct handling states, not frequency or traffic. '
             'The table preserves each use in the recorded order.</p>' + integration_graph(nodes) + '\n'.join(charts))
    detail = table('Aligned endpoint use rows from integrations.csv',
                   ('Map key / CSV ID / use', 'Endpoint and scope', 'Mechanism / direction / layout',
                    'Owning unit and peer', 'Handling and schedule', 'Method', 'Evidence'), details)
    return chart, len(nodes), sorted(omitted), detail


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
