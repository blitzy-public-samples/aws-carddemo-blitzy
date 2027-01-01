#!/usr/bin/env python3
"""Build the deterministic, offline CardDemo assessment report using Python 3.

Run ``python3 docs/complexity/tools/build_report.py --read units.csv,score.csv``
with exact comma-separated basenames of completed registers. Use ``--read ''``
for an intentionally empty list; omitting ``--read`` is invalid. Only named
registers are opened; unavailable inputs leave their views visibly incomplete.

For a guarded build, run ``build`` directly as defined in part 12 of
``assessment.md``. The helper locks ``docs`` across the ownership
check, build and recording; do not acquire that lock around the helper, which
would then wait forever. To do more under the same lock, pass
``with_output_lock`` one function that calls ``build_locked``. Do not lock
``$OUT``: the builder locks the report directory itself for publication.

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
from collections import defaultdict
from contextlib import contextmanager
from datetime import date
from decimal import Decimal, InvalidOperation
from html import escape
from io import StringIO
from pathlib import Path

try:
    import fcntl
except ImportError:
    fcntl = None

COMMON_COLUMNS = tuple('method label label_reason evidence gap_id'.split())
FRICTION_COLUMNS = tuple('fr_' + name for name in (
    'goto alter perform_thru redefines packed_binary odo inspect string unstring refmod dynamic_call handler'
).split())
READINESS_FIELDS = tuple(('source_resolution static_constructs required_artifacts_present finding_confidence '
                          'shared_object_visibility decisions_made').split())
SCORE_MEASURES = ('score_low', 'score_high', 'width', 'status', 'evidence_assessed')
READINESS_COLUMNS = tuple(name + suffix for name in READINESS_FIELDS for suffix in ('', '_resolved', '_applicable'))
REGISTERS = {
    'units.csv': tuple(('unit_id name unit_type language path line_start line_end component active root_evidence '
                        'dead_class lines_counted_in active_lines vg vg_floor evg cognitive max_nesting avg_nesting '
                        'density tier flag_nesting flag_cognitive').split()) + FRICTION_COLUMNS + tuple((
                            'friction_sum fan_in fan_out rank_vg rank_cognitive rank_density copy_refs dsn_refs db_refs'
                        ).split()) + COMMON_COLUMNS,
    'paragraphs.csv': tuple(('unit_id paragraph path line_start line_end included_from vg nesting lines '
                             'flag_vg flag_lines').split()) + COMMON_COLUMNS,
    'call-edges.csv': tuple(('from_unit to_unit kind target_state crosses_boundary peer_readiness sites binding '
                             'resolution').split()) + COMMON_COLUMNS,
    'gaps.csv': tuple('gap_id gap_key item limits_dimensions limits_classifications band_effect'.split())
    + COMMON_COLUMNS[:-1],
    'workflows.csv': tuple(('wf_id wf_kind entry step_order unit invokes inputs outputs successor step_name proc_path '
                            'occurrence gate_key gate_type gate_condition external_wait restart_point day_offset '
                            'state_key screen tran_current tran_next state_passed depth').split()) + COMMON_COLUMNS,
    'integrations.csv': tuple(('int_id endpoint type object_kind d7_scope other_side_missing fragile_handoff owner '
                               'owning_unit mechanism direction layout_or_dataset outside_peers peer_readiness '
                               'schedule failure_handling').split()) + COMMON_COLUMNS,
    'dead-code.csv': tuple(('row_kind dead_id class unit_id member language unit_class line_start line_end item_count '
                            'item_ranges lines net_lines basis_lines query query_result reference_state '
                            'contrary_reference pass classification').split()) + COMMON_COLUMNS,
    'backlog.csv': tuple('bl_id item kind signal_type unit_id occurrences resolver affects state'.split()) + COMMON_COLUMNS,
    'dimensions.csv': tuple('number name weight rating_low rating_high raw_metric range_reason'.split()) + COMMON_COLUMNS,
    'score.csv': SCORE_MEASURES + READINESS_COLUMNS + ('headline', 'headline_status', 'band', 'snapshot_id', 'run_date')
    + COMMON_COLUMNS,
}

UNIT_KEY_COLUMNS = ('unit_id', 'name')
UNIT_STATUS_COLUMNS = ('active', 'dead_class')
VIEW_COLUMNS = {
    2: {'units.csv': UNIT_KEY_COLUMNS + UNIT_STATUS_COLUMNS
        + ('tier', 'component', 'active_lines', 'lines_counted_in', 'path', 'unit_type') + COMMON_COLUMNS},
    3: {'units.csv': UNIT_KEY_COLUMNS + ('vg', 'active_lines', 'fan_in', 'evg', 'tier') + COMMON_COLUMNS},
    4: {'units.csv': UNIT_KEY_COLUMNS + UNIT_STATUS_COLUMNS + ('vg', 'active_lines') + COMMON_COLUMNS},
    5: {'units.csv': UNIT_KEY_COLUMNS + COMMON_COLUMNS},
    6: {'units.csv': UNIT_KEY_COLUMNS + UNIT_STATUS_COLUMNS + ('tier',) + COMMON_COLUMNS},
    7: {'workflows.csv': tuple(field for field in REGISTERS['workflows.csv'] if field not in {
        'screen', 'tran_current', 'tran_next', 'state_passed', 'depth'})},
    8: {'units.csv': UNIT_KEY_COLUMNS + ('unit_type',)},
    9: {'integrations.csv': tuple(field for field in REGISTERS['integrations.csv'] if field not in {
        'object_kind', 'other_side_missing', 'fragile_handoff', 'owner'})},
}
VIEW_OPTIONAL_COLUMNS = {
    4: {'units.csv': ('evg', 'cognitive', 'max_nesting', 'friction_sum', 'fan_in', 'fan_out')},
    5: {'units.csv': ('vg', 'max_nesting', 'tier')},
}

GAP_ID = re.compile(r'GAP-[0-9]{4,}')
UNIT_ID = re.compile(r'UNIT-[0-9]{4,}')


class RegisterRows(list):
    """Admitted rows plus field-local faults, separate from printable CSV cells."""

    def __init__(self, name, missing_columns):
        super().__init__()
        self.name = name
        self.missing_columns = missing_columns
        self.diagnostics = []
        self.omissions = []

    def flag(self, row, columns, reason):
        for column in columns:
            if column not in self.missing_columns:
                self.diagnostics.append((f'{self.name} row {row.line}', column, reason))
                row.issues.add(column)

    def reject(self, row):
        self.omissions.append((f'{self.name} row {row.line}', 'Invalid input; see input diagnostics'))


class RegisterRow(dict):
    def __init__(self, values, line):
        super().__init__(values)
        self.line = line
        self.issues = set()
        self.discarded = {}


def missing_header(columns):
    return 'malformed CSV: missing header(s): ' + ', '.join(columns)


class ReportParser(argparse.ArgumentParser):
    def reject(self, reason):
        self.print_usage(sys.stderr)
        self.exit(2, f'{self.prog}: error: {reason}\n')

    def read_list(self, value):
        names = []
        for name in value.split(',') if value else ():
            if name not in REGISTERS:
                if name != name.strip():
                    self.reject('--read: CSV basename has surrounding whitespace')
                self.reject('--read: unknown CSV basename')
            if name in names:
                self.reject(f'--read: duplicate CSV basename {name!r}')
            names.append(name)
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
                    self.reject('unrecognized option; expected --read')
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
            and all(getattr(os, name, None) in dir_fd
                    for name in ('open', 'stat', 'link', 'rename', 'unlink', 'mkdir', 'rmdir'))
            and all(getattr(os, name, None) in nofollow for name in ('stat', 'link'))
            and all(hasattr(os, name) for name in ('fchmod', 'fchown', 'fsync', 'geteuid'))
            and all(hasattr(fcntl, name) for name in ('flock', 'LOCK_EX', 'LOCK_UN')))


def open_report_file(directory, name, flags, mode=0o666):
    return os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, mode, dir_fd=directory)


@contextmanager
def report_directory():
    """Walk the lexical directory chain, without resolving or following links."""
    if '..' in Path(__file__).parts:
        raise ValueError('parent traversal in script path')
    script = Path(os.path.abspath(__file__))
    if script.parts[-4:] != ('docs', 'complexity', 'tools', 'build_report.py'):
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


# Leave headroom above the largest delivered register and its wide provenance fields.
REGISTER_MAX_BYTES = 1 << 20
REGISTER_MAX_FIELD_CHARS = 1 << 17
REGISTER_MAX_COLUMNS = 64
REGISTER_MAX_ROWS = 1024
REGISTER_LIMIT_REASON = 'CSV exceeds register limits'


class RegisterError(ValueError):
    """An unusable CSV with a diagnostic that contains no source data."""


def read_register_text(source):
    # The descriptor is unbuffered. Include at most one byte beyond the budget to detect growth.
    contents = bytearray()
    while len(contents) <= REGISTER_MAX_BYTES:
        chunk = source.read(REGISTER_MAX_BYTES + 1 - len(contents))
        if not chunk:
            return contents.decode('utf-8')
        contents.extend(chunk)
    raise RegisterError(REGISTER_LIMIT_REASON)


def parse_register(source, name):
    previous_limit = csv.field_size_limit(REGISTER_MAX_FIELD_CHARS)
    try:
        reader = csv.reader(source, strict=True)
        fields = next(reader, [])
        if len(fields) > REGISTER_MAX_COLUMNS:
            raise RegisterError(REGISTER_LIMIT_REASON)
        indices = {column: i for i, column in enumerate(fields)}
        missing_columns = tuple(column for column in REGISTERS[name] if column not in indices)
        if len(fields) != len(indices) or '' in indices:
            detail = 'malformed CSV: blank or duplicate header'
            if missing_columns:
                detail += '; ' + missing_header(missing_columns)
            raise RegisterError(detail)
        if not fields or (name in ('gaps.csv', 'units.csv') and REGISTERS[name][0] in missing_columns):
            raise RegisterError(missing_header(missing_columns))
        register = RegisterRows(name, missing_columns)
        selected = tuple((column, indices.get(column)) for column in REGISTERS[name])
        for values in reader:
            if not values:
                continue
            if len(values) > REGISTER_MAX_COLUMNS or len(register) == REGISTER_MAX_ROWS:
                raise RegisterError(REGISTER_LIMIT_REASON)
            if len(values) != len(fields):
                raise RegisterError('malformed CSV: row does not match header')
            register.append(RegisterRow({column: values[i] if i is not None else ''
                                         for column, i in selected}, len(register) + 2))
    except csv.Error as error:
        if str(error).startswith('field larger than field limit'):
            raise RegisterError(REGISTER_LIMIT_REASON) from error
        raise RegisterError('malformed CSV: invalid quoting or syntax') from error
    finally:
        csv.field_size_limit(previous_limit)
    if name == 'score.csv' and len(register) > 1:
        raise RegisterError('malformed CSV: expected at most one score row')
    admit_register(register)
    return register


def read_csv(directory, name):
    """Read one caller-selected register; reject structurally unusable files."""
    if name not in REGISTERS:
        raise RegisterError('not an allowed register')
    entry = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if not stat.S_ISREG(entry.st_mode):
        raise RegisterError('unsafe input: not a regular file')
    if entry.st_nlink != 1:
        raise RegisterError('unsafe input: not a singly linked file')
    fd = open_report_file(directory, name, os.O_RDONLY)
    with os.fdopen(fd, 'rb', buffering=0) as source:
        opened = os.fstat(source.fileno())
        if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1
                or not os.path.samestat(entry, opened)):
            raise RegisterError('unsafe input: file changed during open')
        if opened.st_size > REGISTER_MAX_BYTES:
            raise RegisterError(REGISTER_LIMIT_REASON)
        contents = read_register_text(source)
    with StringIO(contents, newline='') as source:
        return parse_register(source, name)


def check_field(register, row, column, predicate, reason, *, optional=False):
    if column in register.missing_columns:
        return
    value = row[column]
    if (value or not optional) and not predicate(value):
        register.flag(row, (column,), reason)


def check_enum(register, row, column, allowed, *, optional=False):
    check_field(register, row, column, allowed.__contains__, 'invalid value for this field', optional=optional)


def check_integer(register, row, column, low=0, high=2**53 - 1, *, optional=True):
    check_field(register, row, column, lambda value: value == value.strip()
                and integer(row, column, low, high) is not None,
                f'expected an integer from {low} to {high}', optional=optional)


def check_provenance(register, row):
    check_enum(register, row, 'method', {'parser', 'cfg', 'script', 'manual'})
    check_enum(register, row, 'label', {'CONFIRMED', 'INFERRED', 'ASSUMED', 'REQUIRES-SME'})
    first_pass = register.name in {'units.csv', 'call-edges.csv'}
    check_list(register, row, 'gap_id', lambda part: GAP_ID.fullmatch(part)
               or (first_pass and FIRST_PASS_KEY.fullmatch(part)))


def discard_fields(row, columns, state):
    for column in columns:
        # Keep the display state, not the rejected text. A diagnosed blank is still unknown.
        if row[column].strip():
            row.discarded[column] = state
        row[column] = ''


def clear_invalid_fields(row):
    discard_fields(row, row.issues, 'Invalid')


def suppress_fields(row, columns):
    for column in columns:
        if column not in row.issues:
            # A recorded unknown makes no claim that depends on the companion fields.
            state = 'Unknown' if row[column].casefold() == 'unknown' else 'Unavailable'
            discard_fields(row, (column,), state)


def unique_rows(register, rows_by_key, columns, reason):
    if any(column in register.missing_columns for column in columns):
        return
    for matching in rows_by_key.values():
        if len(matching) > 1:
            for row in matching:
                register.flag(row, columns, reason)


def admit_dimensions(register):
    weights = (5, 10, 10, 5, 10, 10, 10, 15, 15, 10)
    by_number = defaultdict(list)
    for row in register:
        check_provenance(register, row)
        check_integer(register, row, 'number', 1, 10, optional=False)
        check_field(register, row, 'name', str.strip, 'expected a nonblank dimension name')
        check_integer(register, row, 'weight', 1, 100)
        check_integer(register, row, 'rating_low', 0, 4)
        check_integer(register, row, 'rating_high', 0, 4)
        low, high = integer(row, 'rating_low', 0, 4), integer(row, 'rating_high', 0, 4)
        if not {'rating_low', 'rating_high'} & row.issues and low is not None and high is not None and low > high:
            register.flag(row, ('rating_low', 'rating_high'), 'rating low exceeds rating high')
        number = integer(row, 'number', 1, 10)
        if number is not None and 'number' not in row.issues:
            by_number[number].append(row)
            if row['weight'] and 'weight' not in row.issues and integer(row, 'weight') != weights[number - 1]:
                register.flag(row, ('weight',), 'weight does not match the model v2.2 dimension')
    unique_rows(register, by_number, ('number',), 'duplicate dimension number')
    for row in register:
        if 'number' in row.issues:
            register.reject(row)
        clear_invalid_fields(row)
    register[:] = [row for row in register if 'number' not in row.issues]


def calendar_date(value):
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def percent_decimal(value):
    return decimal_value(value.removesuffix('%'))


def check_readiness(register, row):
    known_percentages = []
    unknown = False
    for field in READINESS_FIELDS:
        top, bottom = field + '_resolved', field + '_applicable'
        columns = (field, top, bottom)
        check_field(register, row, field, lambda value: value.casefold() in {'n/a', 'unknown'}
                    or percent_decimal(value) is not None, 'expected a percentage, unknown or N/A', optional=True)
        check_integer(register, row, top)
        check_integer(register, row, bottom)
        if any(column in register.missing_columns or column in row.issues for column in columns):
            continue
        value = row[field].casefold()
        resolved, applicable = integer(row, top), integer(row, bottom)
        if value in {'', 'unknown'}:
            unknown = True
            valid = resolved is None and applicable is None
        elif value == 'n/a':
            valid = resolved == applicable == 0
        else:
            valid = resolved is not None and applicable is not None and 0 < applicable and resolved <= applicable
            if valid:
                percent = 100 * resolved / applicable
                valid = percent_decimal(row[field]) == Decimal(f'{percent:.1f}')
                if valid:
                    known_percentages.append(percent)
        if not valid:
            register.flag(row, columns, 'readiness value and counts disagree')
    if any(column in register.missing_columns or column in row.issues for column in READINESS_COLUMNS):
        aggregate = ('headline', 'band', 'headline_status')
        suppress_fields(row, aggregate)
        register.flag(row, (column for column in aggregate if column not in row.issues),
                      'cannot verify aggregate readiness with invalid or missing category fields')
    else:
        lowest = min(known_percentages, default=None)
        expected_band = ('Low' if lowest is not None and lowest < 60 else 'unknown' if unknown or lowest is None
                         else 'Medium' if lowest < 90 else 'High')
        expected_status = 'PROVISIONAL' if unknown else 'FINAL' if lowest is not None else 'unknown'
        headline = percent_decimal(row['headline'])
        if ('headline' not in row.issues and row['headline']
                and (headline != Decimal(f'{lowest:.1f}') if lowest is not None else headline is not None)):
            register.flag(row, ('headline',), 'headline does not match the minimum known readiness')
        for field, expected in (('band', expected_band), ('headline_status', expected_status)):
            if row[field] and field not in row.issues and row[field] != expected:
                register.flag(row, (field,), 'does not agree with the readiness categories')
    # An inconsistent or malformed triple cannot substantiate any of its three values.
    for field in READINESS_FIELDS:
        columns = (field, field + '_resolved', field + '_applicable')
        if row.issues.intersection(columns):
            suppress_fields(row, columns)


def admit_score(register):
    for row in register:
        check_provenance(register, row)
        check_field(register, row, 'snapshot_id', lambda value: re.fullmatch(
            r'(?:[a-f0-9]{40}|[a-f0-9]{64})(?:\+local)?', value), 'expected a full Git hash with optional +local')
        check_field(register, row, 'run_date', calendar_date, 'expected a valid YYYY-MM-DD calendar date')
        for field in ('score_low', 'score_high', 'width'):
            check_field(register, row, field, lambda value: decimal_value(value) is not None,
                        'expected a number from 0 to 100', optional=True)
        check_field(register, row, 'evidence_assessed', lambda value: percent_decimal(value) is not None,
                    'expected a percentage from 0 to 100', optional=True)
        check_enum(register, row, 'status', {'FINAL', 'PROVISIONAL'}, optional=True)
        check_enum(register, row, 'headline_status', {'FINAL', 'PROVISIONAL', 'unknown'}, optional=True)
        check_enum(register, row, 'band', {'Low', 'Medium', 'High', 'unknown'}, optional=True)
        check_field(register, row, 'headline', lambda value: value.casefold() == 'unknown'
                    or percent_decimal(value) is not None, 'expected a percentage or unknown', optional=True)
        low, high, width = (decimal_value(row[field]) for field in ('score_low', 'score_high', 'width'))
        if low is not None and high is not None:
            if low > high:
                register.flag(row, ('score_low', 'score_high'), 'score low exceeds score high')
            elif width is not None and width != high - low:
                register.flag(row, ('width',), 'width does not match the score bounds')
            if row['status'] == 'FINAL' and low != high:
                register.flag(row, ('status',), 'an open score range cannot be final')
        if row.issues.intersection(('score_low', 'score_high')):
            suppress_fields(row, ('score_low', 'score_high', 'width'))
        check_readiness(register, row)
        clear_invalid_fields(row)


DEAD_CLASSIFICATIONS = {'DEAD-CONFIRMED', 'DEAD-LIKELY', 'POSSIBLY-LIVE'}
SITE_ID = re.compile(r'[^;\r\n]+:[1-9][0-9]*(?:-[1-9][0-9]*)?(?:#[1-9][0-9]*)?')
FIRST_PASS_KEY = re.compile(r'KEY:[^:;\s]+:[^;\r\n]+')


def endpoint_id(value):
    return bool(UNIT_ID.fullmatch(value) or GAP_ID.fullmatch(value)
                or re.fullmatch(r'(?:PLATFORM|OUTSIDE):[^;\r\n]+|TRAN:[^;\r\n]+:[^:;\s]+', value))


def peer_readiness_value(value):
    if value in {'-', 'unknown', 'N/A'}:
        return True
    match = re.fullmatch(r'present=(N/A|[0-9]{1,16}/[0-9]{1,16})\|static=(N/A|[0-9]{1,16}/[0-9]{1,16})', value)
    if match is None:
        return False
    for ratio in match.groups():
        if ratio != 'N/A':
            top, bottom = map(int, ratio.split('/'))
            if bottom == 0 or top > bottom:
                return False
    return True


def check_list(register, row, column, predicate, *, optional=True):
    check_field(register, row, column, lambda value: all(predicate(part) for part in value.split(';')),
                'invalid list item', optional=optional)


def unit_reference_value(column, value):
    name, separator, metadata = value.partition('=')
    if not separator or not name or any(c.isspace() for c in name):
        return False
    states = {'resolved', 'present', 'missing', 'platform', 'unknown', 'candidate'}
    if column == 'copy_refs':
        return metadata in states
    status, at, site = metadata.partition('@')
    state, _, binding = status.partition(':')
    return (state in states and binding in {'literal', 'symbolic'} and (not at or SITE_ID.fullmatch(site))
            and (column != 'db_refs' or name != 'SQL-STATEMENT' or bool(at)))


def admit_units(register):
    by_id, by_vg_rank = defaultdict(list), defaultdict(list)
    for row in register:
        check_provenance(register, row)
        check_field(register, row, 'unit_id', UNIT_ID.fullmatch, 'expected a UNIT ID')
        check_field(register, row, 'name', str.strip, 'expected a nonblank unit name')
        check_enum(register, row, 'unit_type', {'program', 'job', 'proc'})
        check_enum(register, row, 'language', {'COBOL', 'JCL'})
        check_enum(register, row, 'active', {'yes', 'no'}, optional=True)
        check_enum(register, row, 'dead_class', DEAD_CLASSIFICATIONS, optional=True)
        check_enum(register, row, 'tier', TIERS, optional=True)
        if row['active'] == 'yes' and row['dead_class'] in DEAD_CLASSIFICATIONS:
            register.flag(row, ('active', 'dead_class'), 'an active unit cannot have a dead-code classification')
        for column in ('flag_nesting', 'flag_cognitive'):
            check_enum(register, row, column, {'yes', 'no'}, optional=True)
        check_list(register, row, 'root_evidence', {'confirmed-transaction', 'confirmed-scheduler',
                   'active-submission', 'documented-daily', 'documented-setup'}.__contains__)
        for column in ('line_start', 'line_end', 'vg', 'vg_floor', 'evg', 'rank_vg', 'rank_cognitive', 'rank_density'):
            check_integer(register, row, column, 1)
        for column in ('active_lines', 'cognitive', 'max_nesting', 'friction_sum', 'fan_in', 'fan_out', *FRICTION_COLUMNS):
            check_integer(register, row, column)
        for column in ('avg_nesting', 'density'):
            check_field(register, row, column, lambda value: decimal_value(value, high=2**53 - 1) is not None,
                        'expected a nonnegative decimal', optional=True)
        check_field(register, row, 'lines_counted_in', UNIT_ID.fullmatch, 'expected a UNIT ID', optional=True)
        for column in ('copy_refs', 'dsn_refs', 'db_refs'):
            check_list(register, row, column, lambda part: unit_reference_value(column, part))
        if row['unit_id'] and 'unit_id' not in row.issues:
            by_id[row['unit_id']].append(row)
        rank = integer(row, 'rank_vg', 1)
        if rank is not None and 'rank_vg' not in row.issues:
            by_vg_rank[rank].append(row)
    unique_rows(register, by_id, ('unit_id',), 'duplicate UNIT ID')
    unique_rows(register, by_vg_rank, ('rank_vg',), 'duplicate published V(G) rank')
    for row in register:
        if 'unit_id' in row.issues:
            register.reject(row)
        clear_invalid_fields(row)
    register[:] = [row for row in register if 'unit_id' not in row.issues]


def admit_edges(register):
    site_columns = ('sites', 'binding', 'resolution')
    for row in register:
        check_provenance(register, row)
        check_field(register, row, 'from_unit', endpoint_id, 'expected a scoped endpoint')
        # Until the second metrics pass, a key stands for a target with no GAP ID.
        check_field(register, row, 'to_unit', lambda value: endpoint_id(value) or FIRST_PASS_KEY.fullmatch(value),
                    'expected a scoped endpoint or first-pass key')
        check_enum(register, row, 'kind', EDGE_KINDS)
        check_enum(register, row, 'target_state', {'present', 'missing', 'platform', 'unknown'}, optional=True)
        check_enum(register, row, 'crosses_boundary', {'yes', 'no'})
        check_field(register, row, 'peer_readiness', peer_readiness_value, 'invalid peer readiness', optional=True)
        check_list(register, row, 'sites', SITE_ID.fullmatch, optional=False)
        check_list(register, row, 'binding', {'static', 'dynamic'}.__contains__, optional=False)
        check_list(register, row, 'resolution', {'literal', 'resolved', 'candidate'}.__contains__, optional=False)
        if not set(site_columns).intersection(register.missing_columns) and not set(site_columns).intersection(row.issues):
            expected = len(split_field(row, 'sites'))
            for column in site_columns[1:]:
                if len(split_field(row, column)) != expected:
                    register.flag(row, (column,), 'list length does not match sites')
        if row.issues:
            register.reject(row)
    register[:] = [row for row in register if not row.issues]


DEAD_LANGUAGES = {
    'program': 'COBOL', 'copybook': 'COBOL', 'job': 'JCL', 'proc': 'JCL', 'map': 'BMS',
    'CICS definition': 'CICS definitions', 'control member': 'Control statements',
}
DEAD_FINDING_CLASSES = {
    'unreferenced program', 'unreferenced job', 'unreferenced proc', 'unreferenced control deck',
    'unreferenced job, proc or control deck', 'unreferenced copybook', 'unreferenced include',
    'unreferenced copybook or include', 'unit reachable only from dead units',
    'copybook reachable only from dead units', 'unit or copybook reachable only from dead units',
    'unreachable paragraph or section', 'branch on a literal constant', 'unreferenced data item',
    'data item never referenced', 'commented-out code block', 'jcl step always skipped',
}
DATASET_FINDING_CLASSES = {'dataset written and never read', 'dataset read and never written',
                           'dataset written and never read, or read and never written'}
DEAD_REFERENCE_STATES = {'dynamic-only', 'missing-definition', 'dead-only', 'none', 'range-end-only', 'one-direction'}
DEAD_ITEM_FIELDS = ('dead_id', 'class', 'unit_id', 'member', 'language', 'unit_class', 'line_start', 'line_end',
                    'item_count', 'item_ranges', 'lines', 'net_lines', 'reference_state', 'contrary_reference',
                    'classification')


def admit_dead_code(register):
    findings, bases, runs = defaultdict(list), defaultdict(list), defaultdict(list)
    for row in register:
        check_provenance(register, row)
        check_enum(register, row, 'row_kind', {'finding', 'basis', 'run'})
        kind = row['row_kind']
        if kind not in {'finding', 'basis', 'run'}:
            continue
        for column in ('query', 'query_result', 'evidence') if kind == 'finding' else ('evidence',):
            check_field(register, row, column, str.strip, 'expected a nonblank provenance field')
        if kind == 'finding':
            check_field(register, row, 'dead_id', lambda value: re.fullmatch(r'DEAD-[0-9]{4,}', value),
                        'expected a DEAD ID')
            check_enum(register, row, 'class', DEAD_FINDING_CLASSES | DATASET_FINDING_CLASSES)
            if (row['unit_class'] and 'class' not in row.issues and row['class']
                    and (row['unit_class'] == 'dataset') != (row['class'] in DATASET_FINDING_CLASSES)):
                register.flag(row, ('class', 'unit_class'), 'dataset class and unit class do not agree')
            check_enum(register, row, 'classification', DEAD_CLASSIFICATIONS)
            # Comments cannot be referenced, so their rows may leave the state blank.
            check_enum(register, row, 'reference_state', DEAD_REFERENCE_STATES,
                       optional=row['class'] == 'commented-out code block')
            check_field(register, row, 'member', str.strip, 'expected a nonblank member')
            check_field(register, row, 'unit_id', UNIT_ID.fullmatch, 'expected a UNIT ID', optional=True)
            check_integer(register, row, 'item_count', 1, optional=False)
            check_list(register, row, 'item_ranges', SITE_ID.fullmatch, optional=False)
            item_count = integer(row, 'item_count', 1)
            if (item_count is not None and row['item_ranges'] and 'item_ranges' not in row.issues
                    and len(split_field(row, 'item_ranges')) != item_count):
                register.flag(row, ('item_ranges',), 'number of ranges does not match item_count')
            for column in ('line_start', 'line_end'):
                check_integer(register, row, column, 1)
            start, end = integer(row, 'line_start', 1), integer(row, 'line_end', 1)
            if start is not None and end is not None and start > end:
                register.flag(row, ('line_start', 'line_end'), 'range start exceeds range end')
            for column in ('lines', 'net_lines'):
                check_integer(register, row, column, optional=False)
            lines, net = integer(row, 'lines'), integer(row, 'net_lines')
            if net is not None and lines is not None and net > lines:
                register.flag(row, ('net_lines',), 'net lines exceed total lines')
            if row['unit_class'] == 'dataset' or row['class'] == 'commented-out code block':
                if net is not None and net != 0:
                    register.flag(row, ('net_lines',), 'datasets and comment blocks cannot contribute net lines')
            if 'dead_id' not in row.issues:
                findings[row['dead_id']].append(row)
            forbidden = ('basis_lines', 'pass')
        elif kind == 'basis':
            check_integer(register, row, 'basis_lines', optional=False)
            bases[row['language'], row['unit_class']].append(row)
            forbidden = tuple(field for field in DEAD_ITEM_FIELDS if field not in {'language', 'unit_class'}) + ('pass',)
        else:
            check_integer(register, row, 'pass', 1, optional=False)
            runs[kind].append(row)
            forbidden = DEAD_ITEM_FIELDS + ('basis_lines',)
        for column in forbidden:
            if row[column]:
                register.flag(row, (column,), 'field does not apply to this row kind')
        if kind in {'finding', 'basis'}:
            allowed = {*DEAD_LANGUAGES, 'dataset'} if kind == 'finding' else DEAD_LANGUAGES.keys()
            check_enum(register, row, 'unit_class', allowed)
            unit_class = row['unit_class']
            if unit_class in allowed:
                expected = DEAD_LANGUAGES.get(unit_class, '')
                check_enum(register, row, 'language', {expected})
            else:
                check_enum(register, row, 'language', set(DEAD_LANGUAGES.values()), optional=True)
    unique_rows(register, findings, ('dead_id',), 'duplicate finding ID')
    unique_rows(register, bases, ('language', 'unit_class'), 'duplicate line basis')
    unique_rows(register, runs, ('row_kind',), 'duplicate run row')
    if not runs and 'row_kind' not in register.missing_columns:
        register.diagnostics.append((register.name, 'row_kind', 'missing run row'))
    register.invalid_dead_rows = [row for row in register if row.issues]
    for row in register.invalid_dead_rows:
        register.reject(row)
    register[:] = [row for row in register if not row.issues]


def check_dead_basis(register, units):
    """Invalidate precisely the axes that can include an unreliable basis or finding."""
    register.unavailable_dead_bases = set()
    register.unavailable_dead_findings = set()
    if not register and not register.invalid_dead_rows:
        return
    if {'row_kind', 'language', 'unit_class', 'basis_lines', 'net_lines'}.intersection(register.missing_columns):
        return
    bases, findings, expected = {}, defaultdict(list), {}
    for row in register:
        pair = row['language'], row['unit_class']
        if row['row_kind'] == 'basis':
            bases[pair] = row
        elif row['row_kind'] == 'finding' and row['unit_class'] != 'dataset':
            findings[pair].append(row)
            expected.setdefault(pair, f'{register.name} row {row.line}')
    for row in units:
        unit_class = row['unit_type']
        if unit_class in DEAD_LANGUAGES:
            expected.setdefault((DEAD_LANGUAGES[unit_class], unit_class), f'{register.name} (units.csv row {row.line})')
    # Supporting source has no unit row, and a group may have no findings.
    for unit_class in ('copybook', 'map', 'CICS definition', 'control member'):
        expected.setdefault((DEAD_LANGUAGES[unit_class], unit_class), register.name)
    recorded_bases = set(bases)
    known_pairs = recorded_bases | set(expected)
    for row in register.invalid_dead_rows:
        kind = row['row_kind']
        if kind == 'run' or (kind == 'finding' and row['unit_class'] == 'dataset'
                             and row['class'] in DATASET_FINDING_CLASSES and not row['language']):
            continue
        unit_class, language = row['unit_class'], row['language']
        if kind == 'basis':
            recorded_bases.add((language, unit_class))
        if DEAD_LANGUAGES.get(unit_class) == language:
            possible = {(language, unit_class)}
        else:
            possible = {(lang, cls) for lang, cls in known_pairs if cls == unit_class or lang == language}
            if not possible:
                possible = known_pairs
        if kind != 'finding':
            register.unavailable_dead_bases.update(possible)
        if kind != 'basis':
            register.unavailable_dead_findings.update(possible)
    for pair, location in sorted(expected.items()):
        if pair not in recorded_bases:
            register.diagnostics.append((location, 'basis_lines', 'missing line basis for ' + ' / '.join(pair)))
            register.unavailable_dead_bases.add(pair)
    for pair, members in findings.items():
        if pair in bases and sum(integer(row, 'net_lines') for row in members) > integer(bases[pair], 'basis_lines'):
            register.flag(bases[pair], ('basis_lines',), 'finding net lines exceed this line basis')
            register.unavailable_dead_findings.add(pair)


WAIT_UNKNOWN = {'', 'unknown', 'candidate'}
WAIT_LABELS = {'yes': 'Yes', 'no': 'No', '-': 'Not applicable'}


def has_row_gap(row):
    return any(GAP_ID.fullmatch(part) for part in split_field(row, 'gap_id'))


def positional_values(row, column, arity):
    if arity == 1 and row.get(column) == '':
        return ['']
    return split_field(row, column)


def check_positional(register, row, columns, *, blank_allowed, dash_allowed=(), anchor_optional=False):
    anchor = columns[0]
    if anchor in register.missing_columns:
        return
    keys = split_field(row, anchor)
    if (not keys and not anchor_optional) or any(not key or key == '-' for key in keys):
        register.flag(row, (anchor,), 'required position key is missing')
    gap_available = has_row_gap(row) or 'gap_id' in register.missing_columns
    for column in columns[1:]:
        if column in register.missing_columns:
            continue
        slots = positional_values(row, column, len(keys))
        if len(slots) != len(keys):
            register.flag(row, (column,), f'list length does not match {anchor}')
            continue
        for position, value in enumerate(slots, 1):
            if not value:
                if column not in blank_allowed:
                    register.flag(row, (column,), f'missing required value at position {position}')
                elif not gap_available:
                    register.flag(row, (column,), f'unknown value at position {position} requires a GAP ID')
            elif value == '-' and column not in dash_allowed:
                register.flag(row, (column,), f'inapplicable value is not allowed at position {position}')


def check_slot_values(register, row, column, predicate):
    for position, value in enumerate(split_field(row, column), 1):
        if value and not predicate(value):
            register.flag(row, (column,), f'invalid value at position {position}')


def admit_workflows(register):
    by_step = defaultdict(list)
    for row in register:
        key = (row['wf_id'], row['step_order'])
        if all(key):
            by_step[key].append(row)
        check_provenance(register, row)
        check_enum(register, row, 'wf_kind', BATCH_KINDS | {'online'})
        check_enum(register, row, 'restart_point', {'yes', 'no'}, optional=True)
        check_field(register, row, 'day_offset', lambda value: re.fullmatch(r'[+-]?[0-9]{1,8}', value),
                    'expected an integer day offset', optional=True)
        check_positional(register, row, GATE_FIELDS, blank_allowed={'gate_condition'},
                         dash_allowed={'gate_condition'}, anchor_optional=True)
        check_slot_values(register, row, 'gate_key', SITE_ID.fullmatch)
        check_slot_values(register, row, 'gate_type', {'IF', 'COND', 'WAIT', 'CROSS-DAY'}.__contains__)
        wait = row['external_wait']
        if wait not in WAIT_LABELS and wait not in WAIT_UNKNOWN:
            register.flag(row, ('external_wait',), 'expected blank, yes, no, -, unknown or candidate')
        elif (row['wf_kind'] in BATCH_KINDS and wait in WAIT_UNKNOWN and 'gap_id' not in register.missing_columns
                and not has_row_gap(row)):
            register.flag(row, ('external_wait',), 'an unknown wait requires a GAP ID')
    unique_rows(register, by_step, ('wf_id', 'step_order'), 'duplicate workflow step key')
    for row in register:
        if row.issues:
            register.reject(row)
    register[:] = [row for row in register if not row.issues]


INTEGRATION_MAX_USES = 2048
INTEGRATION_MAX_RENDER_WORK = 2 * 1024 * 1024


def check_integration_budget(register):
    """Budget aligned slots and estimated markup before splitting or rendering uses."""
    uses = work = 0
    detail_fields = ('int_id', 'endpoint', 'type', 'd7_scope', 'method', 'label', 'label_reason', 'gap_id')
    for row in register:
        # Count the widest list, including misaligned rows that can expand into diagnostics.
        slots = 1 + max(row[field].count(';') for field in USE_FIELDS)
        uses += slots
        # Allow for chart and table structure as well as escaped text, including omissions.
        work += 1024 + 256 * slots
        if row['type'] in ENDPOINT_TYPES:
            repeated = slots * sum(len(row[field]) for field in detail_fields)
            per_use = sum(len(row[field]) for field in USE_FIELDS)
            chart = 2 * len(row['endpoint']) + 3 * len(row['mechanism'])
            work += 6 * (repeated + per_use + chart)
        else:
            work += 6 * sum(len(row[field]) for field in ('int_id', 'label_reason', 'gap_id'))
        if uses > INTEGRATION_MAX_USES or work > INTEGRATION_MAX_RENDER_WORK:
            raise RegisterError(REGISTER_LIMIT_REASON)


def admit_integrations(register):
    check_integration_budget(register)
    shared_types = {'shared-dataset', 'shared-database-object'}
    optional = {'direction', 'layout_or_dataset', 'outside_peers', 'peer_readiness', 'schedule'}
    for row in register:
        check_provenance(register, row)
        check_field(register, row, 'int_id', lambda value: re.fullmatch(r'INT-[0-9]{4,}', value), 'expected an INT ID')
        check_field(register, row, 'endpoint', str.strip, 'expected a nonblank endpoint name')
        check_enum(register, row, 'type', ENDPOINT_TYPES | shared_types)
        shared = row['type'] in shared_types
        if shared or row['type'] in ENDPOINT_TYPES:
            check_enum(register, row, 'd7_scope', {'-'} if shared else {'confirmed', 'candidate'})
        check_positional(register, row, USE_FIELDS, blank_allowed=optional,
                         dash_allowed=optional | ({'failure_handling'} if shared else set()))
        check_slot_values(register, row, 'owning_unit', endpoint_id)
        check_slot_values(register, row, 'outside_peers', lambda value: value == '-' or endpoint_id(value))
        check_slot_values(register, row, 'peer_readiness', peer_readiness_value)
        handling = {*HANDLING, '-'} if shared else HANDLING.keys()
        check_slot_values(register, row, 'failure_handling', handling.__contains__)
        if row.issues:
            register.reject(row)
    register[:] = [row for row in register if not row.issues]


def admit_register(register):
    if register.name == 'workflows.csv':
        admit_workflows(register)
    elif register.name == 'integrations.csv':
        admit_integrations(register)
    elif register.name == 'dead-code.csv':
        admit_dead_code(register)
    elif register.name == 'units.csv':
        admit_units(register)
    elif register.name == 'call-edges.csv':
        admit_edges(register)
    elif register.name == 'dimensions.csv':
        admit_dimensions(register)
    elif register.name == 'score.csv':
        admit_score(register)
    elif register.name == 'gaps.csv':
        admit_gaps(register)


def admit_gaps(register):
    by_id = defaultdict(list)
    for row in register:
        ident = row['gap_id']
        if not GAP_ID.fullmatch(ident):
            register.flag(row, ('gap_id',), 'expected a nonblank GAP ID')
        else:
            by_id[ident].append(row)
    for matching in by_id.values():
        if len(matching) > 1:
            for row in matching:
                register.flag(row, ('gap_id',), 'duplicate GAP ID')
    if register.diagnostics:
        diagnostics = '; '.join(f'{location}, {column}: {reason}'
                                for location, column, reason in register.diagnostics)
        if register.missing_columns:
            diagnostics = missing_header(register.missing_columns) + '; ' + diagnostics
        raise RegisterError(diagnostics)


def load_registers(directory, requested):
    data, unavailable = {}, {}
    for name in sorted(requested):
        try:
            rows = read_csv(directory, name)
            data[name] = rows
            if rows.missing_columns:
                print(f'Unavailable input columns: {name} ({missing_header(rows.missing_columns)}).', file=sys.stderr)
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
    if 'dead-code.csv' in data:
        check_dead_basis(data['dead-code.csv'], data.get('units.csv', ()))
    for rows in data.values():
        for location, column, reason in rows.diagnostics:
            print(f'Invalid input: {location}, {column}: {reason}.', file=sys.stderr)
    return data, unavailable


class ReportRecoveryError(OSError):
    """Private staging could not be safely cleaned or restored."""


def target_state(info, *, moved=False):
    # Reads can change atime; only a deliberate rename excuses a ctime change.
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_uid, info.st_gid,
            info.st_size, info.st_mtime_ns, None if moved else info.st_ctime_ns)


@contextmanager
def report_target(directory):
    """Lock, snapshot and pin the authorized target until publication is finished."""
    fcntl.flock(directory, fcntl.LOCK_EX)
    try:
        try:
            entry = os.stat('report.html', dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            yield None, None
            return
        if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
            raise ValueError('not a regular, singly linked target')
        # A privileged open can succeed even if all write bits are clear.
        if not entry.st_mode & 0o222:
            raise ValueError('target has no write permission bits')
        # Require actual write access without changing the existing file.
        fd = open_report_file(directory, 'report.html', os.O_WRONLY)
        try:
            if target_state(entry) != target_state(os.fstat(fd)):
                raise ValueError('target changed during open')
            yield entry, fd
        finally:
            os.close(fd)
    finally:
        fcntl.flock(directory, fcntl.LOCK_UN)


@contextmanager
def report_stage(directory):
    """Create a private directory and keep all staged operations relative to its descriptor."""
    for sequence in range(32):
        name = f'.report.html.{os.getpid()}.{sequence}.tmp'
        try:
            os.mkdir(name, 0o700, dir_fd=directory)
        except FileExistsError:
            continue
        break
    else:
        raise ValueError('no private report staging directory available')
    entry = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if not stat.S_ISDIR(entry.st_mode) or entry.st_uid != os.geteuid() or entry.st_mode & 0o077:
        raise ReportRecoveryError('staging directory changed during creation')
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    stage = None
    retain = False
    try:
        stage = os.open(name, flags, dir_fd=directory)
        opened = os.fstat(stage)
        if target_state(entry) != target_state(opened):
            raise ReportRecoveryError('staging directory changed during open')
        if stat.S_IMODE(opened.st_mode) != 0o700:
            os.fchmod(stage, 0o700)
            if stat.S_IMODE(os.fstat(stage).st_mode) != 0o700:
                raise ValueError('staging directory permissions could not be secured')
        yield stage
    except ReportRecoveryError:
        retain = True
        raise
    finally:
        try:
            if not retain:
                try:
                    current = os.stat(name, dir_fd=directory, follow_symlinks=False)
                    if not os.path.samestat(entry, current):
                        raise ValueError('staging directory changed during build')
                    os.rmdir(name, dir_fd=directory)
                except (OSError, ValueError) as error:
                    raise ReportRecoveryError('staging directory could not be safely removed') from error
        finally:
            if stage is not None:
                os.close(stage)


def stage_report(fd, page, original):
    """Complete the staging file (including permissions) without closing its descriptor."""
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
        os.fchmod(fd, stat.S_IMODE(original.st_mode))
    os.fsync(fd)
    staged = os.fstat(fd)
    if not stat.S_ISREG(staged.st_mode) or staged.st_nlink != 1:
        raise ValueError('not a regular, singly linked staging file')
    if original is not None and (staged.st_uid, staged.st_gid, stat.S_IMODE(staged.st_mode)) != (
            original.st_uid, original.st_gid, stat.S_IMODE(original.st_mode)):
        raise ValueError('target ownership or permissions could not be preserved')
    return staged


def remove_staged_entry(stage, name, expected):
    try:
        entry = os.stat(name, dir_fd=stage, follow_symlinks=False)
        if not os.path.samestat(expected, entry):
            raise ValueError('staging entry changed during build')
        os.unlink(name, dir_fd=stage)
    except (OSError, ValueError) as error:
        raise ReportRecoveryError('staging entry could not be safely removed') from error


def link_report(directory, stage, fd, staged):
    entry = os.stat('next', dir_fd=stage, follow_symlinks=False)
    if target_state(staged) != target_state(entry) or target_state(staged) != target_state(os.fstat(fd)):
        raise ValueError('staged report changed during build')
    # The source is verified within the private directory; the link cannot replace a destination.
    os.link('next', 'report.html', src_dir_fd=stage, dst_dir_fd=directory, follow_symlinks=False)
    published = os.stat('report.html', dir_fd=directory, follow_symlinks=False)
    if not os.path.samestat(staged, published) or published.st_nlink != 2:
        raise ValueError('published report changed during build')


def restore_report(directory, stage, previous):
    try:
        try:
            entry = os.stat('previous', dir_fd=stage, follow_symlinks=False)
        except FileNotFoundError:
            if previous is None:
                return  # No entry was moved into quarantine.
            raise
        if previous is not None and not os.path.samestat(previous, entry):
            raise ValueError('quarantined entry changed during build')
        os.link('previous', 'report.html', src_dir_fd=stage, dst_dir_fd=directory, follow_symlinks=False)
    except (OSError, ValueError) as error:
        raise ReportRecoveryError('quarantined entry could not be safely restored') from error
    remove_staged_entry(stage, 'previous', entry)


def replace_report(directory, stage, fd, staged, original, target):
    entry = os.stat('report.html', dir_fd=directory, follow_symlinks=False)
    if target_state(original) != target_state(entry) or target_state(original) != target_state(os.fstat(target)):
        raise ValueError('target changed during build')
    # The public name can change even under our advisory lock. Move the candidate
    # into private staging before verifying it, never rename over the public name.
    previous = None
    try:
        os.rename('report.html', 'previous', src_dir_fd=directory, dst_dir_fd=stage)
        previous = os.stat('previous', dir_fd=stage, follow_symlinks=False)
        if (target_state(original, moved=True) != target_state(previous, moved=True)
                or target_state(original, moved=True) != target_state(os.fstat(target), moved=True)):
            raise ValueError('quarantined target changed during build')
        link_report(directory, stage, fd, staged)
    except (OSError, ValueError, KeyboardInterrupt):
        restore_report(directory, stage, previous)
        raise
    remove_staged_entry(stage, 'previous', previous)


def write_report(directory, page, original, target):
    """Publish a complete page without clobbering a newly occupied path."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    mode = 0o666 if original is None else 0o600
    with report_stage(directory) as stage:
        fd = open_report_file(stage, 'next', flags, mode)
        try:
            staged = stage_report(fd, page, original)
            if original is None:
                link_report(directory, stage, fd, staged)
            else:
                if not staged.st_mode & 0o222:
                    raise ValueError('staged report has no write permission bits')
                # The replacement must be writable even if it did not inherit an ACL.
                writable = open_report_file(stage, 'next', os.O_WRONLY)
                try:
                    if target_state(staged) != target_state(os.fstat(writable)):
                        raise ValueError('staged report changed during open')
                finally:
                    os.close(writable)
                replace_report(directory, stage, fd, staged, original, target)
        finally:
            try:
                remove_staged_entry(stage, 'next', os.fstat(fd))
            finally:
                os.close(fd)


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
    return (f'{number:.{places}f}' + ('%' if percent else '') if number is not None
            else unavailable_value(row, field))


def split_field(row, field):
    value = row.get(field, '')
    return [part.strip() for part in value.split(';')] if value else []


def aligned(row, fields, *, singleton_blanks=()):
    if not fields or not (anchor := split_field(row, fields[0])):
        return None
    columns = [anchor, *(positional_values(row, field, len(anchor)) if field in singleton_blanks
                         else split_field(row, field) for field in fields[1:])]
    if any(len(col) != len(anchor) for col in columns):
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
                with report_target(directory) as (original, target):
                    data, unavailable = load_registers(directory, requested)
                    write_report(directory, build_page(data, unavailable), original, target)
            except ReportRecoveryError:
                print('Write refused: report.html publication or cleanup was blocked; '
                      'check private .report.html.*.tmp directories for a saved previous entry.', file=sys.stderr)
                return 1
            except (OSError, ValueError):
                print('Write refused: report.html is not a safe, writable target.', file=sys.stderr)
                return 1
    except (OSError, ValueError):
        print('Report directory refused: use the regular script and its real directory chain.',
              file=sys.stderr)
        return 1
    return 0


# In forced-colors mode, explicitly repaint SVG strokes and fills with system colors.
# Use system ink and paper to keep forced colors from stripping the dead-share gradients.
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
.chart-scroll { max-inline-size:100%; overflow-x:auto; }
.chart-scroll > svg.viz { min-inline-size:var(--chart-width); }
svg text { fill:var(--ink); font-family:system-ui,sans-serif; font-variant-numeric:tabular-nums; }
.axis, .guide { stroke:#394d5b; stroke-width:2; }
.guide { stroke-dasharray:5 4; }
.treemap-separator { stroke:var(--surface); }
.strong { font-weight:700; }
.halo { paint-order:stroke; stroke:var(--surface); stroke-width:5px; stroke-linejoin:round; }
.arc { fill:none; stroke:#566b7b; stroke-width:1.5; }
.arc.possible { stroke-dasharray:1 3; }
.arc.crossing { stroke:#58370d; stroke-width:2; stroke-dasharray:6 3; }
.arc.crossing.possible { stroke-dasharray:6 3 1 3; }
.arc-swatch { width:4.5rem; max-width:100%; height:auto; vertical-align:middle; margin-right:.4rem; }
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
.heatmap-chart th:first-child { width:25%; min-inline-size:9rem; }
.heatmap-status { display:block; font-weight:400; }
.heat-swatch { display:inline-block; border:1px solid currentColor; border-radius:.2em; padding:0 .25em;
  font-weight:700; white-space:nowrap; }
.heat-level { display:block; font-size:.85em; font-weight:700; }
.unknown { color:#4b3540; background:#f1e8ea; }
.integration-lines { stroke:#53697c; fill:none; stroke-width:2; }
.integration-group-label { color:var(--ink); font-size:14px; font-weight:700;
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
details { margin-top:1rem; }
:is(nav a, a[href="#graph-crossings"], .skip-link, summary) { min-block-size:44px; min-inline-size:44px; }
:is(nav a, a[href="#graph-crossings"], .skip-link) { display:inline-flex; align-items:center; padding:.5rem .45rem; }
.skip-link { position:fixed; inset-block-start:.5rem; inset-inline-start:1rem; z-index:1;
  background:var(--surface); clip-path:inset(50%); }
.skip-link:focus-visible { clip-path:none; }
summary { cursor:pointer; font-weight:700; color:var(--accent); width:fit-content; max-inline-size:100%;
  padding:.65rem .45rem; }
:is(a[href^="#"], summary):hover { text-decoration:underline solid .16em; text-underline-offset:.18em; }
:is(a[href^="#"], summary):active { text-decoration:underline dashed .16em; text-underline-offset:.18em; }
:focus-visible { outline:2px solid #205e78; outline-offset:3px; }
:is(a[href^="#"], summary, .profile-field, .chart-scroll):focus-visible { outline-offset:-3px; }
.table-wrap { max-inline-size:100%; overflow-x:auto; margin:.6rem 0; }
table { border-collapse:collapse; table-layout:fixed; width:100%; font-size:.86rem;
  font-variant-numeric:tabular-nums; }
th, td { border:1px solid var(--rule); text-align:left; padding:.35rem; vertical-align:top;
  overflow-wrap:anywhere; white-space:pre-line; }
th { background:var(--wash); }
caption { text-align:left; font-weight:700; padding:0 0 .35rem; }
/* Column labels set a readable minimum; long provenance can wrap inside the table. */
.table-wrap > table { table-layout:auto; }
.table-wrap :is(th,td) { max-inline-size:16rem; }
.table-wrap th[scope="col"] { min-inline-size:6rem; overflow-wrap:normal; }
.heatmap-chart td { overflow-wrap:normal; }
.table-wrap .profile-field { contain:inline-size; }
#view-1 .profile-field { max-block-size:5rem; overflow:auto; background:var(--surface);
  border:1px solid var(--rule); padding:.2rem; overflow-wrap:normal; white-space:pre-wrap; }
#view-1 .profile-field > span { display:block; white-space:pre; }
.profile-mark-key svg { vertical-align:middle; margin-inline-end:.3rem; }
footer { padding:.5rem 0 2rem; font-size:.85rem; }
.pattern-label { paint-order:stroke; stroke:var(--surface); stroke-width:4px; stroke-linejoin:round; }
.forced-share-note { display:none; }
@media (forced-colors: active) {
  :root { color-scheme:light dark; --ink:CanvasText; --muted:CanvasText; --rule:CanvasText;
    --surface:Canvas; --accent:LinkText; --wash:Canvas; }
  body { background:Canvas; }
  :focus-visible { outline-color:Highlight; }
  .forced-share-note { display:inline; }
  svg:not(svg svg) { forced-color-adjust:none; background:Canvas; color:CanvasText;
    --ink:CanvasText; --surface:Canvas; }
  svg :is([stroke]:not([stroke="none"]), .axis, .guide, .arc, .integration-lines) { stroke:CanvasText; }
  svg .arc { opacity:1; }
  svg :where(rect[fill^="#"], .band, .point, .bar):not([fill^="url("], pattern > rect) {
    fill:Canvas; stroke:CanvasText;
  }
  svg pattern > rect { fill:Canvas; }
  svg :is(marker path, polygon, pattern circle, .scatter-anchor, circle.band, .treemap-locator-mark) {
    fill:CanvasText;
  }
  svg .treemap-locator-mark { stroke:none; }
  .dead-share-track { background:Canvas; border-color:CanvasText; }
  .dead-share-locator span { border-color:CanvasText; }
  .dead-share-segment, .dead-share-swatch { forced-color-adjust:none; --dead-share-solid:CanvasText;
    --dead-share-paper:Canvas; --dead-share-ink:CanvasText; }
  .dead-share-swatch { border-color:CanvasText; }
  .dead-share-segment.with-locator { position:relative; }
  .dead-share-segment.with-locator::after { content:""; position:absolute;
    inset-block-end:0; inset-inline-start:max(0px, calc(50% - .5px));
    inline-size:1px; block-size:5px; background:CanvasText; }
}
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
             '?: unknown or invalid tier. No suffix: active · /D: dead (grey, dashed outline) · '
             '/P: possibly live (dash-dot outline) · /U: unclassified (dotted outline) · /?: status unavailable')


PROTECTED_ASSIGNMENT = re.compile(r'''
    (?<![^\W_])
    (?:
       # Recognize common configuration qualifiers, not arbitrary words ending in a credential label.
       (?:(?:db2?|database|admin|root|user|account|login|app(?:lication)?|service|server|system|
            default|initial|master|config|cache|smtp|mail|ldap|s?ftp|ssh|proxy|
            oauth2?|aws|api|auth|client)[ ._-]?){0,2}
       (?:password|passwd|pwd|passphrase|passcode|credentials?|authorization|
          (?:api|access|auth|bearer|session|refresh|client|secret|private)[ _-]?
              (?:key|token|secret|id(?:entifier)?|name)(?:[ _-]?id)?|
          secret[ _-]?access[ _-]?key|secret|token)|
       (?:(?:bank[ _-]?)?(?:account|acct)|(?:(?:credit|debit)[ _-]?)?card|customer|cust|policy|
          gov(?:ernment|t)?|national|passport|taxpayer|driver['’]?s?[ _-]?licen[cs]e|social[ _-]?security)
           (?:[ _-]?(?:num(?:ber)?|no\.?|id(?:entifier|entification(?:[ _-]?number)?)?))?|pan|ssn)
    ["'`]?
    (?:[ \t]*(?::=|==?|!=|<>|:|\#|\b(?:(?:is[ \t]+)?(?:not[ \t]+)?equal[ \t]+to|is|eq)\b)[ \t]*
       (?:\r?\n[ \t]*(?=["'`]))?|[ \t]*\([ \t]*(?=["'`]|[+-]?[0-9])|[ \t]+(?=["'`0-9]))
    (?P<operand>
        <[^<>\s]+>|"(?:[^"\\]|\\[\s\S]|"")*"|'(?:[^'\\]|\\[\s\S]|'')*'|`[^`]*`|
        ["'`][^;\r\n]*|(?:bearer[ \t]+|basic[ \t]+)?
        (?:[0-9]+(?:[ \t]+[0-9]+)+(?=$|[\s;,\)\]])|[^\s;,"'`(){}\[\]<>]+))
''', re.IGNORECASE | re.VERBOSE)
URI_USERINFO = re.compile(r'(?i)(?<![a-z0-9+.-])([a-z][a-z0-9+.-]*://)[^\s/?#@]+@')
FORMATTED_IDENTIFIER = re.compile(
    r'(?<![\w-])(?:[0-9]{3}-[0-9]{2}-[0-9]{4}|'
    r'[0-9]{4}(?P<separator>[ -])(?:[0-9]{4}(?P=separator)[0-9]{4}(?P=separator)[0-9]{4}|'
    r'[0-9]{6}(?P=separator)[0-9]{5}))(?![\w-])')
REDACTED = '<redacted>'

# Relative generations in a dataset reference can resemble a parenthesized protected operand.
DATASET_QUALIFIER = r'[A-Z@$#][A-Z0-9@$#-]{0,7}'
DATASET_REFERENCE = (rf'''(?P<reference>(?P<quote>["']?)(?P<base>{DATASET_QUALIFIER}'''
                     rf'(?:\.{DATASET_QUALIFIER}){{0,21}})(?:\([+-]?[0-9]{{1,3}}\))?(?P=quote))')
# An integration slot can append prose after a pipe. A workflow slot can prefix an operation or a CICS FILE.
LAYOUT_DATASET_POSITION = re.compile(rf'\A[ \t]*{DATASET_REFERENCE}(?=[ \t]*(?:\||\Z))', re.ASCII | re.IGNORECASE)
WORKFLOW_DATASET_POSITION = re.compile(
    rf'(?:\A|;)[ \t]*(?:(?:read|write|update|create|delete|open|close):[ \t]*)?'
    rf'(?P<cics>CICS[ \t]+FILE[ \t]+{DATASET_QUALIFIER}[ \t]+\([ \t]*)?'
    rf'{DATASET_REFERENCE}(?(cics)[ \t]*\))(?=[ \t]*(?:;|\Z))', re.ASCII | re.IGNORECASE)


def publication_text(value, *, dataset_position=None):
    """Redact recognizable operands in display text, not in join keys or query recipes.

    Only the two dataset field grammars can exempt a complete dataset reference.
    Unlabelled numbers are masked only when their punctuation is distinctive.
    The caller checks actual source values, including ambiguous names and IDs.
    """
    if not value:
        return value

    value = URI_USERINFO.sub(r'\g<1><redacted>@', value)
    references = iter(())
    if dataset_position is not None:
        references = (match.span('reference') for match in dataset_position.finditer(value)
                      if len(match['base']) <= 44)
    reference = next(references, None)

    def mask(match):
        nonlocal reference
        while reference and reference[1] <= match.start():
            reference = next(references, None)
        if reference and reference[0] <= match.start() and match.end() <= reference[1]:
            return match[0]
        operand = match['operand']
        quotes = operand[0] if len(operand) > 1 and operand[0] == operand[-1] and operand[0] in "\"'`" else ''
        return match[0][:-len(operand)] + quotes + REDACTED + quotes

    value = PROTECTED_ASSIGNMENT.sub(mask, value)
    return FORMATTED_IDENTIFIER.sub(REDACTED, value)


def text(value):
    """Escape a CSV value for HTML/SVG text or a quoted attribute."""
    return escape(str(value), quote=True).replace('\r', '&#13;').replace('\n', '&#10;')


def known(value, *, applicable=True):
    if value and value.strip():
        return value
    return 'Unknown' if applicable else 'Not applicable'


def unavailable_value(row, field):
    return getattr(row, 'discarded', {}).get(field, 'Unknown')


def field_value(row, field):
    value = row.get(field, '')
    if not value.strip():
        return unavailable_value(row, field)
    # These cells are free text or contain a free-text part after scope validation.
    return publication_text(value) if field in {'name', 'step_name', 'occurrence', 'invokes'} else value


def profile_field(value, heading, key):
    # Keep separators and whitespace so the combined text retains the exact field value.
    if ';' in value:
        parts = value.split(';')
        content = ''.join(f'<span>{text(part)}{";" if i < len(parts) - 1 else ""}</span>'
                          for i, part in enumerate(parts))
    else:
        content = text(value)
    return (f'<div class="profile-field" tabindex="0" role="region" '
            f'aria-label="{text(f"{heading} — {key}")}">{content}</div>')


def table_start(title, *, table_class=''):
    label = text(title)
    css = f' class="{text(table_class)}"' if table_class else ''
    return ('<p class="explanation">Scroll sideways if columns are out of view. '
            'When focused, use the Left and Right arrow keys.</p>'
            f'<div class="table-wrap" role="region" aria-label="{label}" tabindex="0">'
            f'<table{css}><caption>{label}</caption>')


def table(title, headers, rows, *, scroll_columns=()):
    if not rows:
        return f'<p class="explanation">{text(title)}: no rows.</p>'
    head = ''.join(f'<th scope="col">{text(col)}</th>' for col in headers)
    body = []
    for row in rows:
        cells = []
        for i, cell in enumerate(row):
            value = known(str(cell))
            if scroll_columns and i == 0:
                cells.append(f'<th scope="row">{text(value)}</th>')
            elif headers[i] in scroll_columns and value != 'Unknown':
                cells.append(f'<td>{profile_field(value, headers[i], row[0])}</td>')
            else:
                cells.append(f'<td>{text(value)}</td>')
        body.append(f'<tr>{"".join(cells)}</tr>')
    return (table_start(title) + f'<thead><tr>{head}</tr></thead><tbody>\n'
            + '\n'.join(body) + '\n</tbody></table></div>')


def values(row, fields):
    return '\n'.join(f'{label}: {field_value(row, key)}' for label, key in fields)


def provenance(row):
    reason = publication_text(row.get('label_reason'))
    return values(row, (('Method', 'method'), ('Label', 'label'))) + (f'\nReason: {reason}' if reason else '')


def evidence(row):
    # An admitted first-pass key can include a free-text scope or target name.
    gap = publication_text(row.get('gap_id'))
    if not gap and unavailable_value(row, 'gap_id') == 'Invalid':
        gap = 'Gap: Invalid'
    return '\n'.join(filter(None, (publication_text(row.get('evidence')), gap)))


def missing(row, reason):
    return ' · '.join(filter(None, (reason, publication_text(row.get('label_reason')),
                                    publication_text(row.get('gap_id')))))


def svg_graphic(title, height, content, width=1080, defs='', *, scroll=True):
    label = text(title)
    graphic = (f'<svg class="viz" role="img" aria-label="{label}" '
               f'viewBox="0 0 {width} {height}">\n<title>{label}</title>{defs}\n'
               f'{content}\n</svg>')
    if not scroll:
        return graphic
    return ('<p class="explanation">Scroll sideways to see the full chart. '
            'When focused, use the Left and Right arrow keys.</p>'
            f'<div class="chart-scroll" role="region" aria-label="Chart area: {label}" '
            f'tabindex="0" style="--chart-width:{width}px">{graphic}</div>')


def svg_text(x, y, value, *, size=13, anchor='start', css='', fit=None, fit_gap=None):
    measure = '' if fit is None else f' data-fit="{fit}"'
    if fit_gap is not None:
        measure += f' data-fit-gap="{fit_gap}"'
    return (f'<text x="{x:.3f}" y="{y:.3f}" font-size="{size}" text-anchor="{anchor}" '
            f'class="{css}"{measure}>{text(value)}</text>')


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
    activity, classification = row.get('active'), row.get('dead_class', '')
    if (getattr(row, 'issues', set()).intersection(('active', 'dead_class')) or activity not in {'yes', 'no'}
            or (classification and (activity == 'yes' or classification not in DEAD_CLASSIFICATIONS))):
        return '?'
    if classification in {'DEAD-LIKELY', 'DEAD-CONFIRMED'}:
        return 'D'
    if classification == 'POSSIBLY-LIVE':
        return 'P'
    return '' if activity == 'yes' else 'U'


def unit_classification(row):
    status = unit_status(row)
    if status in {'D', 'P'}:
        return row['dead_class']
    return {'U': 'Unclassified', '?': 'Status unavailable', '': 'Active'}[status]


def node_style(row):
    return ('D' if unit_status(row) == 'D' else '') + tier_code(row)


def unit_outline(row, *, width=None):
    dashes = {'D': '2 1', 'P': '5 2 1 2', 'U': '1 2'}.get(unit_status(row))
    width = width if width is not None else ('1.3' if dashes else '.65')
    dash_style = f' stroke-dasharray="{dashes}"' if dashes else ''
    return f'{dash_style} stroke-width="{width}"'


def mark_unit(row):
    tier = tier_code(row).replace('U', '?')
    status = unit_status(row)
    return f'{tier}/{status}' if status else tier


def unused_header_notice(data, unavailable):
    used = defaultdict(set)
    for index, (_, inputs, _) in enumerate(VIEWS, 1):
        for name in inputs:
            used[name].update(VIEW_COLUMNS.get(index, {}).get(name, REGISTERS[name]))
            used[name].update(VIEW_OPTIONAL_COLUMNS.get(index, {}).get(name, ()))
    notes = []
    for name, rows in data.items():
        missing_columns = tuple(column for column in getattr(rows, 'missing_columns', ())
                                if column not in used[name])
        if missing_columns:
            notes.append(f'{name}: {missing_header(missing_columns)}')
    for name, reason in unavailable.items():
        if not used[name] and 'missing header(s):' in reason:
            notes.append(f'{name}: {reason}')
    return f'<p class="notice">Unavailable input: {text("; ".join(notes))}.</p>\n' if notes else ''


def render_section(index, title, inputs, data, unavailable, builder):
    absent, notices, diagnostics, admission_omissions = set(), [], [], []
    for name in inputs:
        if name not in data:
            absent.add(name)
            notices.append(f'{name}: {unavailable.get(name, "not requested")}')
            continue
        required = VIEW_COLUMNS.get(index, {}).get(name, REGISTERS[name])
        used = required + VIEW_OPTIONAL_COLUMNS.get(index, {}).get(name, ())
        rows = data[name]
        missing_columns = tuple(col for col in getattr(rows, 'missing_columns', ()) if col in used)
        if missing_columns:
            notices.append(f'{name}: {missing_header(missing_columns)}')
        if any(col in required for col in missing_columns):
            absent.add(name)
        else:
            diagnostics.extend(issue for issue in getattr(rows, 'diagnostics', ()) if issue[1] in used)
            admission_omissions.extend(getattr(rows, 'omissions', ()))
    notice = f'<p class="notice">Unavailable input: {text("; ".join(notices))}.</p>' if notices else ''
    if absent and (index != 1 or len(absent) == len(inputs)):
        chart, plotted, omitted, details = notice, 0, [], notice
    else:
        joins = {}
        if builder is call_graph or builder is workflow_chains:
            joins['gap_ids'] = reference_ids(data, 'gaps.csv', 'gap_id')
        if builder is workflow_chains:
            joins['unit_ids'] = reference_ids(data, 'units.csv', 'unit_id')
        chart, plotted, omitted, details = builder(*([] if name in absent else data[name] for name in inputs), **joins)
        if diagnostics:
            chart = f'<p class="notice">{len(diagnostics):,} invalid input field(s); see Show data.</p>' + chart
            details += table('Input diagnostics', ('CSV row', 'Field', 'Reason'), diagnostics)
        chart = notice + chart
        if admission_omissions:
            omitted = sorted([*omitted, *admission_omissions])
        if omitted:
            details += table('Omitted from this view', ('CSV row', 'Reason'), omitted)
    sources = ', '.join(inputs)
    row_label = 'row' if plotted == 1 else 'rows'
    caption = f'{sources} · {plotted:,} CSV {row_label} plotted · {len(omitted):,} not plotted'
    if absent:
        caption += ' · source row count unavailable'
    report_notice = unused_header_notice(data, unavailable) if index == 1 else ''
    return (report_notice + f'<section class="view" id="view-{index}">\n<p class="kicker">View {index:02d}</p>'
            f'<h2>{text(title)}</h2>\n<p class="caption">{text(caption)}.</p>\n{chart}\n'
            f'<details><summary>Show data</summary>\n{details}\n</details>\n</section>')


def build_page(data, unavailable):
    score = next(iter(data.get('score.csv', ())), None)
    snapshot = field_value(score, 'snapshot_id') if score is not None else 'Unavailable'
    run_date = field_value(score, 'run_date') if score is not None else 'Unavailable'
    nav = ''.join(f'<a href="#view-{i}">{i}. {text(title)}</a>'
                  for i, (title, _, _) in enumerate(VIEWS, 1))
    sections = '\n'.join(render_section(i, title, inputs, data, unavailable, builder)
                         for i, (title, inputs, builder) in enumerate(VIEWS, 1))
    return ('<!doctype html>\n<html lang="en"><head><meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            'script-src \'unsafe-inline\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">\n'
            f'<title>CardDemo modernization complexity</title><style>{CSS}</style></head>\n'
            '<body><a class="skip-link" href="#main-content">Skip to main content</a>'
            '<header><p class="kicker">Application assessment · Model v2.2</p>'
            '<h1>CardDemo modernization complexity</h1>\n'
            f'<p>Snapshot: <code>{text(snapshot)}</code> · Assessment date: {text(run_date)}</p>\n'
            '<p class="explanation">The base application, as measured from static evidence. '
            'A link, binding or chain is not proof of execution.</p>\n'
            f'<nav aria-label="Report views">{nav}</nav></header>\n'
            f'<main id="main-content" tabindex="-1">\n{sections}\n</main>\n'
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
            '  window.addEventListener("popstate", () => {\n'
            '    const hash = window.location.hash.slice(1);\n'
            '    const destination = hash ? document.getElementById(hash)?.closest("section.view")\n'
            '                             : document.querySelector("body > header");\n'
            '    if (destination && !destination.contains(document.activeElement)) {\n'
            '      destination.tabIndex = -1;\n'
            '      destination.focus({preventScroll: true});\n'
            '    }\n'
            '  });\n'
            '  window.addEventListener("hashchange", updateCurrentView);\n'
            '  updateCurrentView();\n'
            '})();\n'
            '</script>\n'
            f'{FIT_SVG_LABELS}{SCROLL_REGIONS}</body></html>\n')


READINESS = (
    ('Source resolution', 'source_resolution'), ('Static constructs', 'static_constructs'),
    ('Required artifacts present', 'required_artifacts_present'),
    ('Finding confidence', 'finding_confidence'),
    ('Shared-object visibility', 'shared_object_visibility'), ('Decisions made', 'decisions_made'),
)


# Measure in SVG units with the font Chrome actually draws. The CLI emits the same bytes
# regardless of fonts or browser availability, and the full names remain in Show data.
FIT_SVG_LABELS = '''<script>
(() => {
  const segmenter = typeof Intl.Segmenter === "function"
    ? new Intl.Segmenter(undefined, {granularity: "grapheme"}) : null;
  for (const label of document.querySelectorAll("svg text[data-fit]")) {
    const x = label.x.baseVal.getItem(0).value;
    let right = x + Number(label.dataset.fit);
    if (label.hasAttribute("data-fit-gap")) {
      right = Math.min(right, label.nextElementSibling.getBBox().x - Number(label.dataset.fitGap));
    }
    function fits() {
      const box = label.getBBox();
      return Math.max(box.x + box.width, x + label.getComputedTextLength()) <= right;
    }
    if (fits()) continue;
    const full = label.textContent.trimEnd();
    const glyphs = segmenter ? Array.from(segmenter.segment(full), item => item.segment) : Array.from(full);
    const prefix = end => glyphs.slice(0, end).join("").trimEnd() + "…";
    label.textContent = "…";
    if (!fits()) {
      label.textContent = "";
      continue;
    }
    let lo = 0, hi = glyphs.length;
    while (lo + 1 < hi) {
      const mid = Math.floor((lo + hi) / 2);
      label.textContent = prefix(mid);
      if (fits()) lo = mid;
      else hi = mid;
    }
    label.textContent = prefix(lo);
  }
})();
</script>
'''


# Keep the hint and a native tab stop as a fallback when resize observation is unavailable.
SCROLL_REGIONS = '''<script>
(() => {
  if (typeof ResizeObserver !== "function") return;
  const observer = new ResizeObserver(entries => {
    for (const {target: region} of entries) {
      const field = region.classList.contains("profile-field");
      const overflows = region.scrollWidth > region.clientWidth ||
                        (field && region.scrollHeight > region.clientHeight);
      region.tabIndex = overflows ? 0 : -1;
      if (!field) region.previousElementSibling.hidden = !overflows;
    }
  });
  for (const region of document.querySelectorAll(".chart-scroll, .table-wrap, .profile-field")) {
    observer.observe(region);
  }
})();
</script>
'''


def readiness_count(row, field):
    number = integer(row, field)
    return number if number is not None else unavailable_value(row, field)


def profile_score(scores):
    if not scores:
        note = '<p class="notice">No score row available from score.csv.</p>'
        return note, 0, [], note
    score = scores[0]
    score_fields = ('score_low', 'score_high', 'width')
    low, high, width = (amount(score, field, 2) for field in score_fields)
    assessed = amount(score, 'evidence_assessed', 1, True)
    status = field_value(score, 'status')
    if status not in {'FINAL', 'PROVISIONAL'}:
        status += ' status'
    # Count admitted data only; display labels are not evidence.
    score_plotted = any(score.get(field) for field in SCORE_MEASURES)
    show_score = score_plotted or any(field in getattr(score, 'discarded', {}) for field in SCORE_MEASURES)
    if show_score:
        css = 'score' if score_plotted else 'notice'
        header = (f'<p class="{css}"><strong>{low}–{high}</strong> · {text(status)} · Width {width} '
                  f'· Evidence assessed {assessed}<br>')
    else:
        header = '<p class="notice">'
    headline = amount(score, 'headline', 1, True)
    band = field_value(score, 'band')
    readiness_status = field_value(score, 'headline_status')
    header += f'Readiness: {headline} · {text(band)} · {text(readiness_status)}</p>'
    readiness = [(label, amount(score, field, 1, True), readiness_count(score, field + '_resolved'),
                  readiness_count(score, field + '_applicable')) for label, field in READINESS]
    row_plotted = (score_plotted or percent_decimal(score.get('headline', '')) is not None
                   or band in {'Low', 'Medium', 'High'} or readiness_status in {'FINAL', 'PROVISIONAL'}
                   or any(score.get(field, '').casefold() not in {'', 'unknown'} for field in READINESS_COLUMNS))
    detail, omitted = '', []
    if row_plotted:
        score_summary = f'{low}–{high} ({status})\nWidth {width}\nAssessed {assessed}'
        detail = table('The score.csv row', ('Snapshot / date', 'Score and width', 'Readiness headline', 'Evidence'),
                       [(f'{field_value(score, "snapshot_id")}\n{field_value(score, "run_date")}', score_summary,
                         f'{headline}\n{band}\n{readiness_status}', provenance(score) + '\n' + evidence(score))],
                       scroll_columns=('Evidence',))
    else:
        omitted.append(('score.csv', missing(score, 'No usable score or readiness value or status')))
    detail += table('Published readiness inputs from score.csv', ('Category', 'Value', 'Resolved', 'Applicable'),
                    readiness)
    return header, int(row_plotted), omitted, detail


def profile_dimensions(dimensions):
    if not dimensions:
        note = '<p class="notice">No dimension rows available from dimensions.csv.</p>'
        return note, 0, [], note
    chart = [svg_text(475, 23, 'Rating', anchor='end', css='strong'),
             svg_text(850, 23, 'Rating range', css='strong'),
             svg_text(948, 23, 'Weighted points', css='strong')]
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
        name = field_value(row, 'name')
        chart.append(svg_text(44, y + 5, name, fit=444))  # Rating lane begins at x=500.
        reasons = [f'{label} {unavailable_value(row, field).lower()}' for label, field, value in (
            ('Low rating', 'rating_low', lo), ('High rating', 'rating_high', hi), ('Weight', 'weight', weight),
            ('Name', 'name', row.get('name') or None)) if value is None]
        if lo is not None and hi is not None and lo > hi:
            reasons.append('Rating bounds invalid')
        if reasons:
            reason = '; '.join(reasons)
            chart.append(svg_text(500, y + 5, reason))
            omitted.append((f'Dimension {number}: {name}', missing(row, reason)))
            continue
        start, end = 500 + 82 * lo, 500 + 82 * hi
        chart.append(f'<line class="axis" x1="500" x2="828" y1="{y}" y2="{y}"/>')
        if lo == hi:
            chart.append(f'<circle class="band" cx="{start}" cy="{y}" r="6"/>')
        else:
            chart.append(f'<rect class="band" x="{start}" y="{y-5}" width="{end-start}" height="10"/>')
        weighted = f'{weight * lo / 4:.2f}–{weight * hi / 4:.2f}'
        chart.extend((svg_text(850, y + 5, f'[{lo},{hi}]'), svg_text(948, y + 5, weighted)))
        reason = known(publication_text(row.get('range_reason')), applicable=lo != hi)
        details.append((f'Dimension {number}: {name}', weight, f'[{lo},{hi}]', weighted,
                        publication_text(row.get('raw_metric', '')), reason, provenance(row), evidence(row)))
    omitted.extend((f'Dimension {known(row.get("number"))}', missing(row, 'Invalid dimension number'))
                   for row in by_number[None])
    detail = table('Dimension rows from dimensions.csv',
                   ('Key', 'Weight', 'Rating span', 'Points', 'Raw measure', 'Range reason', 'Method', 'Evidence'),
                   details, scroll_columns=('Raw measure', 'Range reason', 'Method', 'Evidence'))
    key = ('<ul class="legend profile-mark-key" aria-label="Rating marks">'
           '<li><svg width="26" height="16" viewBox="0 0 26 16" aria-hidden="true">'
           '<circle class="band" cx="13" cy="8" r="5"/></svg>Dot: exact rating</li>'
           '<li><svg width="26" height="16" viewBox="0 0 26 16" aria-hidden="true">'
           '<rect class="band" x="2" y="4" width="22" height="8"/></svg>Bar: low–high rating range</li></ul>')
    return (key + svg_graphic('Rating spans and weighted contributions', 367, '\n'.join(chart)),
            len(details), omitted, detail)


def dimension_profile(dimensions, scores):
    header, score_count, score_omitted, score_detail = profile_score(scores)
    chart, dimension_count, dimension_omitted, dimension_detail = profile_dimensions(dimensions)
    hint = ('<p class="explanation">Focus a boxed field to scroll its contents with the keyboard.</p>'
            if score_count or dimension_count else '')
    return (header + chart, dimension_count + score_count, dimension_omitted + score_omitted,
            hint + dimension_detail + score_detail)


def unit_key(row):
    return f'{known(row.get("unit_id"))} · {known(publication_text(row.get("name")))}'


def unit_order(row):
    return row.get('unit_id', ''), row.get('name', '')


def proportional_rectangles(items, x, y, width, height):
    """Yield squarified rectangles for positive weights.

    Skip any rectangle with a side shorter than one SVG unit without reallocating its area.
    """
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
    locator = (f'<circle class="treemap-locator-mark" cx="{a + c/2:.3f}" cy="{b + d/2:.3f}" '
               'r="1.5" fill="#222"/>' if min(c, d) < 2 else '')
    return ('<svg aria-hidden="true" width="96" height="60" viewBox="0 0 96 60" style="flex:none">'
            f'<path d="{outlines}" fill="none" stroke="#777" stroke-width=".6"/>'
            f'<rect class="treemap-locator-mark" x="{a:.3f}" y="{b:.3f}" '
            f'width="{c:.3f}" height="{d:.3f}" fill="#222"/>' + locator + '</svg>')


def treemap_line_owner(row, unit_index):
    owner_id = row.get('lines_counted_in', '')
    if 'lines_counted_in' in getattr(row, 'issues', ()) or (owner_id and not UNIT_ID.fullmatch(owner_id)):
        return '; invalid line owner: lines_counted_in must name a UNIT ID'
    if not owner_id:
        return '; line owner unavailable: no lines_counted_in ID recorded' if row.get('unit_type') == 'job' else ''
    if owner_id == row['unit_id']:
        return f'; invalid line owner {owner_id}: a unit cannot own its own shared lines'
    matches = unit_index.get(owner_id, ())
    if not matches:
        return f'; line owner {owner_id} unavailable in units.csv'
    if len(matches) != 1:
        return f'; invalid line owner {owner_id}: duplicate UNIT ID'
    owner = matches[0]
    if (row.get('unit_type') != 'job' or not row.get('path', '').strip() or owner.get('path') != row['path']
            or owner.get('unit_type') != 'program' or owner.get('lines_counted_in')
            or 'lines_counted_in' in getattr(owner, 'issues', ())):
        return f'; invalid line owner {owner_id}: expected the same-path generating program'
    return f'; counted in {unit_key(owner)}'


def treemap(units):
    groups, omitted, unit_index = defaultdict(dict), [], defaultdict(list)
    for row in units:
        unit_index[row['unit_id']].append(row)
    for i, row in enumerate(sorted(units, key=unit_order)):
        lines = integer(row, 'active_lines')
        component = row.get('component')
        has_tier = tier_code(row) != 'U'
        if not lines or not component or not has_tier:
            reasons = [f'{label} {unavailable_value(row, field).lower()}' for label, field, available in (
                ('Own lines', 'active_lines', lines is not None), ('Component', 'component', component),
                ('Tier', 'tier', has_tier)) if not available]
            if lines == 0:
                reasons.insert(0, 'No own lines' + treemap_line_owner(row, unit_index))
            omitted.append((unit_key(row), missing(row, '; '.join(reasons))))
        else:
            groups[component][i] = lines, row
    weights = [(group, sum(lines for lines, _ in members.values())) for group, members in groups.items()]
    plot = (2, 2, 1076, 511)
    shapes, separators, borders, labels, outlines = [], [], [], [], []
    details, legend, callouts, plotted = [], [], [], set()
    group_number = {group: i for i, group in enumerate(sorted(groups), 1)}
    for group, x, y, w, h in proportional_rectangles(weights, *plot):
        mark = f'C{group_number[group]:02d}'
        members = groups[group]
        bounds = (x, y, w, h)
        tiles = {i: (ux, uy, uw, uh) for i, ux, uy, uw, uh in proportional_rectangles(
            [(i, lines) for i, (lines, _) in members.items()], *bounds)}
        if not tiles:
            continue
        display_group = publication_text(group)
        legend.append((mark, display_group, sum(members[i][0] for i in tiles), bounds))
        for i, (ux, uy, uw, uh) in tiles.items():
            lines, row = members[i]
            plotted.add(i)
            label = mark_unit(row)
            geometry = f'x="{ux:.6f}" y="{uy:.6f}" width="{uw:.6f}" height="{uh:.6f}"'
            shape = (f'<rect {geometry} fill="url(#tree-{node_style(row)})">'
                     f'<title>{text(unit_key(row))}: {lines} own lines, {text(label)}, '
                     f'{mark} {text(display_group)}</title></rect>')
            shapes.append(f'<g class="treemap-tile">{shape}</g>')
            # Keep the full area encoding. Paint a light shoulder and dark status stroke over the fills.
            shoulder = min(5, .7 * min(uw, uh))
            outline = unit_outline(row, width=f'{.45 * shoulder:.3f}')
            separators.append(f'<rect class="treemap-separator" {geometry} fill="none" '
                              f'stroke-width="{shoulder:.3f}"/>')
            borders.append(f'<rect class="treemap-status" {geometry} fill="none" stroke="#16283b"{outline}/>')
            if uw >= 8 + 10 * len(label) and uh >= 20:
                name = publication_text(row['name'])
                if name.isascii() and uw >= 8 + 13 * len(label + ' ' + name):
                    label += f' {name}'
                labels.append(svg_text(ux + 4, uy + 15, label, size=13, css='strong pattern-label'))
            else:
                locator = treemap_locator(bounds, tiles.values(), tiles[i])
                callouts.append((mark, i, f'<li>{locator}<span><strong>{text(label)}</strong> · '
                                          f'{mark} · {text(unit_key(row))}</span></li>'))
            details.append((mark, display_group, unit_key(row), lines, mark_unit(row), unit_classification(row),
                            provenance(row), evidence(row)))
        outlines.append(f'<rect x="{x:.6f}" y="{y:.6f}" width="{w:.6f}" height="{h:.6f}" '
                        'fill="none" stroke="#16283b" stroke-width="3"/>')
    omitted.extend((unit_key(row), missing(row, 'Rectangle below rendering resolution'))
                   for members in groups.values() for i, (_, row) in members.items() if i not in plotted)
    chart = (f'<p class="explanation">Area represents own lines. Two-tone separators mark tile edges; '
             f'heavier outlines separate components. {TIER_HELP}.</p>')
    if details:
        overlay = '<g pointer-events="none">' + '\n'.join(separators + borders + outlines + labels) + '</g>'
        chart += svg_graphic('Units grouped by component and sized by own lines', 515,
                             '\n'.join(shapes) + '\n' + overlay, defs=pattern_defs('tree', units=True))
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


TIER_PATTERNS = (('L', 'Low', 'plain'), ('M', 'Medium', 'horizontal'),
                 ('H', 'High', 'diagonal'), ('V', 'Very high', 'grid'),
                 ('U', 'Unknown or invalid tier', 'single diagonal'))


def tier_detail(row):
    code = tier_code(row)
    return f'{row["tier"]} · {code}' if code != 'U' else f'{unavailable_value(row, "tier")} tier · ?'


def tier_swatches(prefix, *, unknown=False):
    return ''.join(f'<li><svg width="26" height="16" viewBox="0 0 26 16" aria-hidden="true">'
                   f'<rect x="1" y="1" width="24" height="14" fill="url(#{prefix}-{code})" '
                   'stroke="#234d65"/></svg>'
                   f'<span>{code if code != "U" else "?"} · {name} ({pattern})</span></li>'
                   for code, name, pattern in TIER_PATTERNS if code != 'U' or unknown)


def scatter_symbol(x, y, radius, row, vg, lines, fan, code=''):
    tier = tier_code(row)
    title = f'{unit_key(row)}: V(G) {vg}, own lines {lines}, fan-in {fan}, {tier_detail(row)}'
    return (f'<g class="scatter-unit"><title>{text(title)}</title>'
            + (f'<rect class="scatter-hit" x="{x-30:.3f}" y="{y-15}" width="60" height="40" '
               'fill="transparent"/>' if code else '')
            + f'<circle class="scatter-point" cx="{x:.3f}" cy="{y:.3f}" r="{radius:.3f}" '
            f'fill="url(#scatter-tier-{tier})" stroke="#163c52"/>'
            + '<g pointer-events="none">'
            + svg_text(x + radius + 6, y + 4, tier if tier != 'U' else '?', size=11,
                       anchor='middle', css='strong halo')
            + (svg_text(x, y + 24, code, size=11, anchor='middle', css='strong') if code else '') + '</g></g>')


def scatter_crowded(centres, groups):
    """Return keys at coincident coordinates or with potentially overlapping symbols or tier labels.

    The check uses conservative plot-unit margins.
    """
    horizontal = {key: max(radius for _, _, radius in members) + 1 for key, members in groups.items()}
    vertical = {key: max(extent, 8) for key, extent in horizontal.items()}
    widest, tallest = max(horizontal.values(), default=0), max(vertical.values(), default=0)
    # Pairs in one cell are already within the smallest overlap margins: one unit of
    # padding per circle plus 12 for the letter and halo, and at least eight per side vertically.
    width, height = 14, 16
    cells = defaultdict(list)
    for key, (x, y) in centres.items():
        cells[math.floor(x / width), math.floor(y / height)].append(key)
    crowded = {key for key, members in groups.items() if len(members) > 1}
    for (col, row), keys in cells.items():
        if len(keys) > 1:
            crowded.update(keys)
            continue
        key = keys[0]
        if key in crowded:
            continue
        x, y = centres[key]
        dx, dy = horizontal[key], vertical[key]
        cols = math.ceil((dx + widest + 12) / width)
        rows = math.ceil((dy + tallest) / height)
        # Only singleton cells search, so each dense cell is visited by a bounded number
        # of neighbors at the plot's fixed symbol sizes, without comparing its internal pairs.
        if any(other != key and abs(x - centres[other][0]) <= dx + horizontal[other] + 12
               and abs(y - centres[other][1]) <= dy + vertical[other]
               for i in range(col - cols, col + cols + 1) for j in range(row - rows, row + rows + 1)
               for other in cells.get((i, j), ())):
            crowded.add(key)
    return crowded


def scatter_overlap_insets(entries):
    """Magnify true anchors on linear axes and link them to separate, keyed hit targets."""
    left, right, top, bottom = 168, 962, 46, 180
    slot = 76

    def panel(members):
        keys = list(dict.fromkeys(key for key, *_ in members))
        low_vg, high_vg = min(key[0] for key in keys), max(key[0] for key in keys)
        low_lines, high_lines = keys[0][1], keys[-1][1]
        centres = {key: (left + (right - left) * ((key[1] - low_lines) / (high_lines - low_lines)
                                                  if high_lines > low_lines else 0.5),
                         bottom - (bottom - top) * ((key[0] - low_vg) / (high_vg - low_vg)
                                                     if high_vg > low_vg else 0.5)) for key in keys}
        # Split if this zoom cannot separate distinct anchors or fit every unit's target.
        if (len(members) > (right - left) // slot
                or any(math.dist(centres[a], centres[b]) < 6 for i, a in enumerate(keys) for b in keys[i+1:])):
            half = len(members) // 2
            yield from panel(members[:half])
            yield from panel(members[half:])
            return
        axes = [f'<path class="axis" fill="none" d="M{left} {bottom}V{top}H{right}"/>',
                svg_text(left - 8, 15, 'V(G)', anchor='end'),
                svg_text((left + right) / 2, 16, 'Own lines', anchor='middle')]
        vg_ticks = {vg: y for (vg, _), (_, y) in centres.items() if vg in (low_vg, high_vg)}
        lines_ticks = {lines: x for (_, lines), (x, _) in centres.items() if lines in (low_lines, high_lines)}
        for value, y in sorted(vg_ticks.items()):
            axes.append(f'<line class="axis" x1="{left-4}" x2="{left}" y1="{y:.3f}" y2="{y:.3f}"/>')
            axes.append(svg_text(left - 8, y + 4, f'{value:,}', anchor='end'))
        for value, x in sorted(lines_ticks.items()):
            axes.append(f'<line class="axis" x1="{x:.3f}" x2="{x:.3f}" y1="{top-4}" y2="{top}"/>')
            axes.append(svg_text(x, 38, f'{value:,}', anchor='middle'))
        leaders, marks = [], []
        bx = left - slot / 2
        for i, (key, code, row, fan, radius) in enumerate(members):
            x, y = centres[key]
            bx = min(max(x, bx + slot), right - (len(members) - i - 0.5) * slot)
            # Stop at the symbol edge, with no hit area over any other target.
            leaders.append(f'<path class="axis scatter-inset-leader" stroke-dasharray="2 2" fill="none" '
                           f'd="M{x:.3f} {y:.3f} L{bx:.3f} {222-radius:.3f}"/>')
            marks.append(scatter_symbol(bx, 222, radius, row, *key, fan, code))
        anchors = [f'<circle class="scatter-anchor" cx="{x:.3f}" cy="{y:.3f}" r="1.8" fill="#16283b"/>'
                   for x, y in centres.values()]
        yield '\n'.join(axes + leaders + anchors + marks)

    return '<h3>Crowded coordinates (magnified)</h3>' + '\n'.join(
        svg_graphic(f'Magnified coordinates, panel {number}, with separate unit targets', 252, content)
        for number, content in enumerate(panel(entries), 1))


def scatter_mark_key(entries):
    rows = [(code, f'{lines:,}', f'{vg:,}', unit_key(row), tier_detail(row), f'{fan:,}')
            for (vg, lines), code, row, fan, _ in entries]
    return table('Crowded unit targets from units.csv', ('Plot key', 'Own lines', 'V(G)', 'Unit', 'Recorded tier',
                                                        'Fan-in'), rows)


def scatter_legend(crowded, unknown):
    styles = [('guide', 'M2 8H42', '', 'Dashed guides: V(G) 10 and 20'),
              ('axis', 'M2 13Q21 13 42 3', '', 'Solid curve: point to numbered hotspot label')]
    if crowded:
        styles.append(('axis', 'M2 13L42 3', '2 2', 'Dotted leader: zoomed anchor to separate unit target'))
    lines = ''.join(f'<li><svg width="44" height="16" viewBox="0 0 44 16" aria-hidden="true">'
                    f'<path class="{css}" d="{path}" fill="none" stroke-dasharray="{dash or "none"}"/></svg>'
                    f'<span>{label}</span></li>' for css, path, dash, label in styles)
    return (f'<ul class="segment-key" aria-label="Scatter key">{tier_swatches("scatter-tier", unknown=unknown)}'
            f'{lines}</ul>')


def scatter(units):
    records = [(row, integer(row, 'vg', 1), integer(row, 'active_lines'), integer(row, 'fan_in'),
                integer(row, 'evg', 1)) for row in sorted(units, key=unit_order)]
    eligible = [p for p in records if None not in (p[4], p[1], p[2])]
    hotspots = sorted(eligible, key=lambda p: (-p[4], -p[1], -p[2], p[0]['unit_id']))[:10]
    rank = {p[0]['unit_id']: i for i, p in enumerate(hotspots, 1)}
    points, omitted = [], []
    for point in records:
        row, vg, lines, fan, _ = point
        unavailable = [f'{label} {unavailable_value(row, field).lower()}' for label, field, value in (
            ('V(G)', 'vg', vg), ('Own lines', 'active_lines', lines), ('Fan-in', 'fan_in', fan)) if value is None]
        if unavailable:
            place = rank.get(row['unit_id'])
            reason = '; '.join(unavailable)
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
    ordered = sorted(crowded, key=lambda key: (key[1], key[0]))
    entries = [(key, f'C{i}' + (f'.{j}' if len(groups[key]) > 1 else ''), row, fan, radius)
               for i, key in enumerate(ordered, 1) for j, (row, fan, radius) in enumerate(groups[key], 1)]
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
            marks.append(f'<circle class="scatter-anchor" cx="{x:.3f}" cy="{y:.3f}" r="1.8" '
                         'fill="#16283b" pointer-events="none"/>')
        else:
            row, fan, radius = members[0]
            marks.append(scatter_symbol(x, y, radius, row, vg, lines, fan))
    for place, (row, vg, lines, fan, evg) in enumerate(hotspots, 1):
        if fan is None:
            continue
        x, y = centres[vg, lines]
        rail_y = 38 + 33 * place
        leaders.append(f'<path class="axis scatter-hotspot-leader" fill="none" pointer-events="none" '
                       f'd="M{x:.3f} {y:.3f} Q770 {y:.3f} 792 {rail_y-3}"/>')
        labels.append(svg_text(802, rail_y, f'{place}. {publication_text(row["name"])}',
                               css='strong scatter-hotspot-name', fit=266, fit_gap=12))
        labels.append(svg_text(1068, rail_y, f'ev(G) {evg}', anchor='end', css='strong scatter-hotspot-metric'))
    short = 10 - len(hotspots)
    chart = ('<p class="explanation">Marker size reflects fan-in. Dashed lines mark V(G) 10 and 20. '
             'Hotspots rank by essential complexity, then V(G), own lines and unit ID.'
             + (f' {short} of ten hotspot slots have no rankable row.' if short else '') + '</p>')
    unplotted = [(place, unit_key(row), missing(row, f'Fan-in {unavailable_value(row, "fan_in").lower()}'))
                 for place, (row, _, _, fan, _) in enumerate(hotspots, 1) if fan is None]
    if unplotted:
        chart += table('Ranked hotspots not plotted', ('Rank', 'Unit', 'Reason'), unplotted)
    if points:
        chart += scatter_legend(crowded, any(tier_code(row) == 'U' for row, *_ in points))
        if crowded:
            chart += ('<p class="explanation">Small solid dots mark true positions where unit symbols would '
                      'overlap. The insets zoom those coordinates and link each anchor to separately hoverable '
                      'unit symbols, with the same fan-in sizing as the main plot. Targets sharing a C-number '
                      'have the same coordinates.</p>')
        chart += svg_graphic('V(G) versus own lines, with ranked hotspots', 442,
                             '\n'.join(axes + leaders + marks + labels), defs=pattern_defs('scatter-tier'))
    else:
        chart += '<p>No drawable points.</p>'
    if entries:
        chart += scatter_overlap_insets(entries) + scatter_mark_key(entries)
    detail = table('Scatter points and unplotted hotspots from units.csv',
                   ('Unit', 'Own lines', 'V(G)', 'Recorded tier', 'Fan-in', 'ev(G)', 'Hotspot rank', 'Method', 'Evidence'),
                   [(unit_key(row), lines if lines is not None else unavailable_value(row, 'active_lines'),
                     vg if vg is not None else unavailable_value(row, 'vg'), tier_detail(row),
                     fan if fan is not None else unavailable_value(row, 'fan_in'),
                     evg if evg is not None else unavailable_value(row, 'evg'),
                     rank.get(row['unit_id'], f'ev(G) {unavailable_value(row, "evg").lower()}'
                              if evg is None else 'Not in top ten'), provenance(row), evidence(row))
                    for row, vg, lines, fan, evg in records if None not in (vg, lines, fan) or row['unit_id'] in rank])
    return chart, len(points), omitted, detail


HEAT_FIELDS = (('V(G)', 'vg', 1), ('ev(G)', 'evg', 1), ('Cognitive', 'cognitive', 0),
               ('Max nesting', 'max_nesting', 0), ('Friction sum', 'friction_sum', 0),
               ('Fan-in', 'fan_in', 0), ('Fan-out', 'fan_out', 0))


def _heatmap_status(row):
    classification = unit_classification(row)
    if classification == 'Active':
        return 'Activity: Active (documented) · Classification: Not applicable'
    activity = {'yes': 'Active (documented)', 'no': 'Inactive (documented)'}.get(
        row.get('active'), unavailable_value(row, 'active'))
    if classification == 'Status unavailable':
        return f'Activity: {activity} · {classification}'
    return f'Activity: {activity} · Classification: {classification}'


def _heatmap_key():
    labels = ('Lowest (0–<20%)', 'Low (20–<40%)', 'Middle (40–<60%)', 'High (60–<80%)', 'Highest (80–100%)')
    items = ''.join(f'<li><span class="heat-swatch heat-{level}">{level + 1}/5</span> {text(label)}</li>'
                    for level, label in enumerate(labels))
    return f'<ul class="legend heat-key" aria-label="Relative intensity within each metric column">{items}</ul>'


def _heatmap_cell(value, cap, *, unavailable='Unknown'):
    if value is None:
        return f'<td class="unknown">{unavailable}</td>'
    scale = min(4, value * 5 // cap) if cap else 0
    return f'<td class="heat-{scale}">{value:,}\n<span class="heat-level">{scale + 1}/5</span></td>'


def heatmap(units):
    missing_columns = getattr(units, 'missing_columns', ())
    fields = tuple(field for field in HEAT_FIELDS if field[1] not in missing_columns)
    missing_fields = ', '.join(label for label, key, _ in HEAT_FIELDS if key in missing_columns)
    ranked, unranked, omitted = [], [], []
    for number, row in sorted(enumerate(units, 2), key=lambda item: unit_order(item[1])):
        source = f'units.csv row {getattr(row, "line", number)} · {unit_key(row)}'
        measures = tuple(integer(row, key, low) for _, key, low in fields)
        entry = (source, row, integer(row, 'active_lines'), measures)
        if all(value is None for value in measures):
            absent = 'invalid or unknown' if any(unavailable_value(row, key) == 'Invalid'
                                                 for _, key, _ in fields) else 'unknown'
            metric_group = 'available' if missing_fields else 'seven'
            omitted.append((source, missing(row, f'All {metric_group} heatmap metrics {absent}; no contribution to Rest')))
        elif measures[0] is None:
            unranked.append((entry, f'Rest · V(G) {unavailable_value(row, "vg").lower()}'))
        else:
            ranked.append(entry)

    def display_order(entry):
        _, row, lines, measures = entry
        return -measures[0], -lines if lines is not None else math.inf, row['unit_id']

    limit = 40
    ranked.sort(key=display_order)
    top = [(entry, position) for position, entry in enumerate(ranked[:limit], 1)]
    rest = [(entry, f'Rest · outside top {limit}') for entry in ranked[limit:]] + unranked
    rest_size = len(rest)
    headers = tuple(label for label, _, _ in fields)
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
        cells = ''.join(_heatmap_cell(value, cap, unavailable=unavailable_value(row, key))
                        for (_, key, _), value, cap in zip(fields, measures, caps))
        body.append(f'<tr><th scope="row">{position}. {text(unit_key(row))}\n'
                    f'<span class="heatmap-status">{text(_heatmap_status(row))}</span></th>{cells}</tr>')
    if rest_size:
        cells = []
        for (total, count), cap in zip(aggregates, caps):
            if 0 < count < rest_size:
                cells.append(f'<td class="unknown">Partial: {total:,} ({count}/{rest_size})</td>')
            else:
                cells.append(_heatmap_cell(total, cap))
        unit_label = 'unit' if rest_size == 1 else 'units'
        body.append(f'<tr><th scope="row">Rest ({rest_size} {unit_label})</th>{"".join(cells)}</tr>')
    chart = (f'<p class="explanation">Showing {len(top)} of {limit} individual slots by V(G) descending, '
             'then active lines descending (unknown last), then UNIT ID ascending. '
             f'Rest sums known metrics for units outside the top {limit} or without a usable V(G). '
             'Shade and level (1/5 to 5/5) show intensity relative to the largest complete value in each column. '
             'An all-zero column uses level 1/5. Partial sums show the known subtotal and coverage among Rest rows.'
             + (f' Unavailable columns (missing headers): {text(missing_fields)}.' if missing_fields else '')
             + (' Rows with no known metric are excluded from Rest and listed under Show data.' if omitted else '')
             + '</p>')
    if body:
        chart += (_heatmap_key() + table_start('V(G) ranking and metric heatmap', table_class='heatmap-chart')
                  + f'<thead><tr>{head}</tr></thead><tbody>\n' + '\n'.join(body) + '\n</tbody></table></div>')
    else:
        chart += '<p>No drawable units.</p>'
    details = [(source, position, lines if lines is not None else unavailable_value(row, 'active_lines'),
                '\n'.join(f'{field}: {value if value is not None else unavailable_value(row, key)}'
                          for (field, key, _), value in zip(fields, measures)),
                _heatmap_status(row), provenance(row), evidence(row))
               for (source, row, lines, measures), position in top + rest]
    detail = table('Heatmap and Rest inputs from units.csv',
                   ('CSV row / unit', 'Display row', 'Own lines', 'Metrics', 'Unit status', 'Method', 'Evidence'), details)
    return chart, len(details), omitted, detail


def histogram(title, category, bins, prefix=None):
    top = max((count for _, count, _ in bins), default=0)
    if not top:
        return f'<p>{text(title)}: no drawable values.</p>'
    # Use readable integral ticks, with each scale covering its own largest count.
    minimum = (top + 6) // 7
    scale = 10 ** (len(str(minimum)) - 1)
    step = next(scale * n for n in (1, 2, 5, 10) if scale * n >= minimum)
    limit = ((top + step - 1) // step) * step
    left, span, baseline = 152, 292, 28 + 27 * len(bins)
    shapes = [svg_text(10, 17, category, size=12, css='strong')]
    for index, (label, count, pattern) in enumerate(bins):
        y = 30 + index * 27
        width = span * count / limit
        shapes.append(svg_text(left - 8, y + 13, label, anchor='end'))
        if count:
            style = f'fill="url(#{prefix}-{pattern})" stroke="#486476"' if prefix else 'class="bar"'
            shapes.append(f'<rect x="{left}" y="{y}" width="{width:.3f}" height="17" {style}/>')
        shapes.append(svg_text(left + 8 + width, y + 13, count))
    shapes.append(f'<path class="axis" fill="none" d="M{left} 24V{baseline}H{left+span}"/>')
    for tick in range(0, limit + 1, step):
        x = left + span * tick / limit
        shapes.append(f'<path class="axis" fill="none" d="M{x:.3f} {baseline}v5"/>')
        shapes.append(svg_text(x, baseline + 20, f'{tick:,}', size=12, anchor='middle'))
    shapes.append(svg_text(left + span / 2, baseline + 40, 'Unit count', anchor='middle', css='strong'))
    return (f'<h3>{text(title)}</h3>'
            + svg_graphic(title, baseline + 48, '\n'.join(shapes), width=495,
                          defs=pattern_defs(prefix) if prefix else '', scroll=False))


VG_HISTOGRAM_BANDS = {'L': (10, '1–10'), 'M': (20, '11–20'), 'H': (50, '21–50'), 'V': (None, '>50')}


def histogram_key(vg_count, nesting_count):
    if not (vg_count or nesting_count):
        return ''
    items = ''.join(
        '<li><svg width="26" height="16" viewBox="0 0 26 16" aria-hidden="true">'
        f'<rect x="1" y="1" width="24" height="14" fill="url(#hist-tier-{code})" stroke="#234d65"/></svg>'
        f'<span>{code} · {name} (V(G) {text(VG_HISTOGRAM_BANDS[code][1])}; {pattern})</span></li>'
        for code, name, pattern in TIER_PATTERNS if vg_count and code in VG_HISTOGRAM_BANDS)
    if nesting_count:
        items += ('<li><svg width="26" height="16" viewBox="0 0 26 16" aria-hidden="true">'
                  '<rect class="bar" x="1" y="1" width="24" height="14"/></svg>'
                  '<span>Solid bar: units at a maximum nesting level</span></li>')
    items += ('<li><svg width="26" height="16" viewBox="0 0 26 16" aria-hidden="true">'
              '<path class="axis" d="M13 1V15"/></svg><span>Vertical baseline: zero units</span></li>')
    return f'<ul class="segment-key" aria-label="Histogram key">{items}</ul>'


def distributions(units):
    vg_bins, nesting_bins = defaultdict(int), defaultdict(int)
    details, omitted = [], []
    missing_columns = getattr(units, 'missing_columns', ())

    def invalid(row, field):
        return field in getattr(row, 'issues', ()) or bool(row.get(field, '').strip())

    def omission(row, field, label):
        if field in missing_columns:
            return f'{label} unavailable (missing header)'
        reason = 'invalid' if invalid(row, field) else 'blank'
        return f'{label} {reason}'

    def series(field, title, category, bins, prefix=None):
        if field in missing_columns:
            return f'<p>{text(title)}: unavailable (missing <code>{text(field)}</code> header).</p>'
        return histogram(title, category, bins, prefix)

    for record, row in sorted(enumerate(units, 1), key=lambda entry: unit_order(entry[1])):
        source_record = getattr(row, 'line', record + 1) - 1
        key = f'Data row {source_record} · {unit_key(row)}'
        vg, nesting = integer(row, 'vg', 1), integer(row, 'max_nesting')
        vg_reason = omission(row, 'vg', 'V(G)') if vg is None else ''
        nesting_reason = omission(row, 'max_nesting', 'Maximum nesting') if nesting is None else ''
        tier = tier_code(row)
        if 'tier' in missing_columns:
            recorded_tier = 'Tier unavailable (missing header)'
        elif tier == 'U':
            recorded_tier = 'Tier unrecognized' if invalid(row, 'tier') else 'Tier not recorded'
        else:
            recorded_tier = f'{row["tier"]} · {tier}'
        if vg is None and nesting is None:
            reason = f'{vg_reason}; {nesting_reason}\nRecorded tier: {recorded_tier}'
            omitted.append((key, f'{reason}\n{provenance(row)}\n{evidence(row)}'.rstrip()))
            continue

        band_label = 'Not plotted'
        if vg is not None:
            band = next(code for code, (upper, _) in VG_HISTOGRAM_BANDS.items() if upper is None or vg <= upper)
            vg_bins[band] += 1
            band_label = f'{band} · {VG_HISTOGRAM_BANDS[band][1]}'
            if tier != 'U' and tier != band:
                recorded_tier += ' — disagrees with V(G) band'
        if nesting is not None:
            nesting_bins[nesting] += 1
        details.append((key, vg if vg is not None else f'Not plotted: {vg_reason}', band_label, recorded_tier,
                        nesting if nesting is not None else f'Not plotted: {nesting_reason}',
                        provenance(row), evidence(row)))

    vg_count, nesting_count = sum(vg_bins.values()), sum(nesting_bins.values())
    chart = ('<p class="explanation">Bars show unit counts on a separate scale for each histogram. '
             'Each known V(G) falls into a fixed numeric tier band, regardless of recorded tier. '
             'Maximum nesting is counted independently. Missing or invalid values are omitted from their histogram.</p>'
             + histogram_key(vg_count, nesting_count)
             + '<div class="pair"><div>' + series('vg', 'V(G) by numeric band', 'V(G) band', [
                 (f'{code} · {label}', vg_bins[code], code)
                 for code, (_, label) in VG_HISTOGRAM_BANDS.items()], 'hist-tier')
             + '</div><div>' + series('max_nesting', 'Maximum nesting by level', 'Maximum nesting level', [
                 (level, count, None) for level, count in sorted(nesting_bins.items())]) + '</div></div>')
    source_count = len(units) + len(getattr(units, 'omissions', ()))
    detail = (f'<p class="explanation">V(G): {vg_count:,} plotted, {source_count - vg_count:,} omitted. '
              f'Maximum nesting: {nesting_count:,} plotted, {source_count - nesting_count:,} omitted.</p>'
              + table('Histogram bin membership from units.csv',
                      ('CSV record / unit', 'V(G)', 'V(G) band', 'Recorded tier', 'Nesting level/bin', 'Method',
                       'Evidence'), details))
    return chart, len(details), omitted, detail


EDGE_KINDS = {'call', 'xctl', 'exec-pgm', 'exec-proc', 'submit-jcl', 'entry', 'return-transid'}
SCOPES = ('TRAN', 'OUTSIDE', 'PLATFORM', 'GAP')


def scope(node):
    if re.fullmatch(r'UNIT-[0-9]{4,}', node):
        return 'UNIT'
    if re.fullmatch(r'GAP-[0-9]{4,}', node):
        return 'GAP'
    if re.fullmatch(r'TRAN:[^;\r\n]+:[^:;\s]+', node):
        return 'TRAN'
    if re.fullmatch(r'(?:OUTSIDE|PLATFORM):[^;\r\n]+', node):
        return node.partition(':')[0]
    return None


def reference_ids(data, register, field):
    """None means an unavailable ledger, not an empty loaded ledger."""
    if register not in data:
        return None
    return {row[field] for row in data[register]}


def reference_fault(field, identifier, allowed, unit_ids, gap_ids):
    if FIRST_PASS_KEY.fullmatch(identifier):
        return f'{field}: first-pass key with no GAP ID'
    kind = scope(identifier)
    if kind not in allowed:
        return f'{field}: invalid scoped reference'
    if kind == 'UNIT' and unit_ids is not None and identifier not in unit_ids:
        return f'{field}: dangling UNIT reference (absent from units.csv)'
    if kind == 'GAP' and gap_ids is not None and identifier not in gap_ids:
        return f'{field}: dangling GAP reference (absent from gaps.csv)'
    return None


def view_row_fault(register, row, number, fault):
    diagnostic = f'{register} row {getattr(row, "line", number)}, {fault}'
    print(diagnostic, file=sys.stderr)
    return diagnostic


GRAPH_UNIT_COLUMNS = (57, 167, 277)
GRAPH_SCOPED_COLUMNS = tuple(658 + i * 63 for i in range(7))
GRAPH_UNIT_HALF, GRAPH_SCOPED_HALF = 46, 19
GRAPH_UNIT_PITCH, GRAPH_SCOPED_PITCH = 36, 28
GRAPH_NODE_HALF_HEIGHT = 8


def graph_layout(unit_index, endpoints):
    positions = {}
    legend = [svg_text(15, 26, 'INSIDE units', css='strong halo')]
    for i, node in enumerate(sorted(unit_index)):
        positions[node] = (GRAPH_UNIT_COLUMNS[i % 3], 55 + i // 3 * GRAPH_UNIT_PITCH,
                           GRAPH_UNIT_HALF, unit_index[node]['name'])
    y = 26
    for category in SCOPES:
        members = sorted(node for node in endpoints if scope(node) == category)
        if not members:
            continue
        legend.append(svg_text(637, y, category, css='strong halo'))
        for i, node in enumerate(members):
            positions[node] = (GRAPH_SCOPED_COLUMNS[i % 7], y + 22 + i // 7 * GRAPH_SCOPED_PITCH,
                               GRAPH_SCOPED_HALF, f'{category[0]}{i+1:02d}')
        y += 58 + (len(members) - 1) // 7 * GRAPH_SCOPED_PITCH
    height = max(y, 75 + max(0, len(unit_index) - 1) // 3 * GRAPH_UNIT_PITCH, 110)
    return positions, legend, height


def graph_rails():
    """Vertical corridors between columns, clear of the heading on each side."""
    units, scoped = GRAPH_UNIT_COLUMNS, GRAPH_SCOPED_COLUMNS
    gaps = [(a + b) // 2 for grid in (units, scoped[1:]) for a, b in zip(grid, grid[1:])]
    # Skip the first scoped inter-column gap, which lies under the group headings.
    return (5, *gaps, units[-1] + GRAPH_UNIT_HALF + 12, scoped[0] - GRAPH_SCOPED_HALF - 14,
            scoped[-1] + GRAPH_SCOPED_HALF + 13)


class GraphRailUsage:
    """Count intersecting gutter spans without rescanning earlier routes."""

    def __init__(self, height):
        # Gutter coordinates are integral and lie below the layout height.
        self.starts = [0] * (height + 1)
        self.ends = [0] * (height + 1)

    @staticmethod
    def _prefix(counts, index):
        total = 0
        while index:
            total += counts[index]
            index &= index - 1
        return total

    def overlaps(self, low, high):
        # Count starts strictly below high, less ends at or below low.
        return self._prefix(self.starts, high) - self._prefix(self.ends, low + 1)

    def add(self, low, high):
        # Fenwick trees store endpoint counts at one-based indices.
        for counts, coordinate in ((self.starts, low), (self.ends, high)):
            index = coordinate + 1
            while index < len(counts):
                counts[index] += 1
                index += index & -index


def graph_arc(a, b, index, rails, rail_usage, css, title):
    """Connect row gutters through a column corridor; stop the arrow at its target box."""
    x1, y1, _, _ = a
    x2, y2, _, _ = b
    offset = ((index + 1) // 2) * (2 if index % 2 else -2)
    x1 += offset
    x2 -= offset
    lane = 12 + index % 3
    # A gutter in one grid need not align with a gutter in the other grid.
    left = GRAPH_UNIT_COLUMNS[-1] + GRAPH_UNIT_HALF
    right = GRAPH_SCOPED_COLUMNS[0] - GRAPH_SCOPED_HALF
    if a[2] == b[2] == GRAPH_UNIT_HALF:
        rails = [rail for rail in rails if rail < right]
    elif a[2] == b[2] == GRAPH_SCOPED_HALF:
        rails = [rail for rail in rails if rail > left]
    else:
        rails = [rail for rail in rails if left < rail < right]
    candidates = []
    for start_side in (-1, 1):
        for end_side in (-1, 1):
            if a == b and start_side == end_side:
                continue
            y_start, y_end = y1 + start_side * lane, y2 + end_side * lane
            start = (x1, y1 + start_side * GRAPH_NODE_HALF_HEIGHT)
            end = (x2, y2 + end_side * (GRAPH_NODE_HALF_HEIGHT + 1))
            if y_start == y_end:
                candidates.append((abs(x1 - x2), ((x1, y_start), (x2, y_end)), start, end, None))
                continue
            low, high = sorted((y_start, y_end))
            for centre in rails:
                for rail in (centre, centre - 2, centre + 2):
                    distance = abs(x1 - rail) + high - low + abs(x2 - rail)
                    congestion = rail_usage[rail].overlaps(low, high)
                    bends = ((x1, y_start), (rail, y_start), (rail, y_end), (x2, y_end))
                    candidates.append((distance + 10 * congestion, bends, start, end, rail))
    _, bends, start, end, rail = min(candidates)
    if rail is not None:
        low, high = sorted((bends[0][1], bends[-1][1]))
        rail_usage[rail].add(low, high)
    points = (start, *bends, end)
    path = 'M' + 'L'.join(f'{x} {y}' for x, y in dict.fromkeys(points))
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
        title = f'{status} crossings · {len(group):,} {unit}'
        panel.append(table_start(title, table_class='crossing-routes')
                     + '<thead><tr><th scope="col">From</th><th scope="col">Direction / kind</th>'
                     '<th scope="col">To</th></tr></thead><tbody>')
        for start, end, kind in group:
            panel.append(f'<tr><td>{text(publication_text(start))}</td><td><svg class="crossing-route" '
                         f'aria-hidden="true" viewBox="0 0 120 16"><path class="{css}" d="M4 8H111"/>'
                         '<polygon fill="#314856" points="108,3 116,8 108,13"/></svg>'
                         f'{text(kind)}</td><td>{text(publication_text(end))}</td></tr>')
        panel.append('</tbody></table></div>')
    return '\n'.join(panel)


def edge_side(endpoint, target_state=''):
    """Recover the metrics endpoint side from the published scoped identifier."""
    kind = scope(endpoint)
    if kind == 'UNIT':
        return 'INSIDE'
    if kind == 'TRAN':
        path = endpoint.removeprefix('TRAN:').rpartition(':')[0]
        return 'INSIDE' if path.startswith('app/') and '!' not in path else 'OUTSIDE'
    if kind == 'OUTSIDE' or (kind == 'GAP' and target_state in {'missing', 'unknown'}):
        return 'OUTSIDE'
    return None


def edge_crossing(start, end, target_state):
    if target_state == 'platform' or any(scope(node) == 'PLATFORM' for node in (start, end)):
        return False
    origin_side, target_side = edge_side(start), edge_side(end, target_state)
    return origin_side != target_side if origin_side and target_side else None


def call_graph(units, rows, *, gap_ids=None):
    unit_index = {row['unit_id']: row for row in sorted(units, key=unit_order) if scope(row['unit_id']) == 'UNIT'}
    edges, omitted = [], [(unit_key(row), missing(row, 'Invalid unit ID'))
                          for row in units if scope(row['unit_id']) != 'UNIT']
    overview_endpoints = set(unit_index)
    endpoints = set()
    edge_rows = defaultdict(list)
    for number, row in enumerate(rows, 2):
        edge_rows[row['from_unit'], row['to_unit'], row['kind']].append((number, row))
    for (start, end, kind), matching in sorted(edge_rows.items()):
        edge_key = f'{publication_text(start)} → {publication_text(end)} · {kind}'
        if len(matching) != 1:
            omitted.extend((edge_key, reason) for reason in sorted(
                missing(row, 'Duplicate directed endpoints and edge kind') for _, row in matching))
            continue
        number, row = matching[0]
        sites = aligned(row, ('sites', 'binding', 'resolution'))
        endpoint_kinds = {'UNIT', *SCOPES}
        faults = [reference_fault(field, identifier, endpoint_kinds, unit_index, gap_ids)
                  for field, identifier in (('from_unit', start), ('to_unit', end))]
        faults += [reference_fault('gap_id', gap, {'GAP'}, unit_index, gap_ids)
                   for gap in split_field(row, 'gap_id') if not FIRST_PASS_KEY.fullmatch(gap)]
        if not sites or any(not site or binding not in {'dynamic', 'static'}
                            or resolution not in {'literal', 'resolved', 'candidate'}
                            for site, binding, resolution in sites):
            faults.append('sites/binding/resolution: incomplete or misaligned lists')
        else:
            required_binding = {'literal': 'static', 'resolved': 'dynamic'}
            for position, (_, binding, resolution) in enumerate(sites, 1):
                if binding != required_binding.get(resolution, binding):
                    faults.append(f'binding/resolution: contradictory pair at site {position}')
        if kind not in EDGE_KINDS or row.get('crosses_boundary') not in {'yes', 'no'}:
            faults.append('kind/crosses_boundary: edge kind or boundary status unknown')
        else:
            crossing = edge_crossing(start, end, row.get('target_state', ''))
            if crossing is not None and crossing != (row['crosses_boundary'] == 'yes'):
                expected = 'yes' if crossing else 'no'
                faults.append(f'crosses_boundary: contradicts scoped endpoints (expected {expected})')
        diagnostics = [view_row_fault('call-edges.csv', row, number, fault) for fault in faults if fault]
        if diagnostics:
            omitted.append((edge_key, missing(row, '; '.join(diagnostics))))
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
    rail_usage = defaultdict(lambda: GraphRailUsage(height))
    rails = graph_rails()
    for row, sites, possible in edges:
        start, end, kind = row['from_unit'], row['to_unit'], row['kind']
        display_start, display_end = publication_text(start), publication_text(end)
        status = 'Possible' if possible else 'Established'
        if row['crosses_boundary'] == 'yes':
            crossings[possible].append((start, end, kind))
        else:
            pair = tuple(sorted((start, end)))
            i = pair_index[pair]
            pair_index[pair] += 1
            curves.append(graph_arc(positions[start], positions[end], i, rails, rail_usage, arc_style(False, possible),
                                    f'{display_start} → {display_end} · {kind} · {status}'))
        edge_status = f'{status} · crossing: {row["crosses_boundary"]}\nTarget: {known(row.get("target_state"))}'
        # Noncrossings name a peer only through an explicit OUTSIDE endpoint.
        readiness_applies = row['crosses_boundary'] == 'yes' or any(scope(node) == 'OUTSIDE' for node in (start, end))
        edge_data.append((display_start, display_end, kind, edge_status,
                          '\n'.join(f'{publication_text(site)} · {binding} · {resolution}'
                                    for site, binding, resolution in sites),
                          known(row.get('peer_readiness'), applicable=readiness_applies), provenance(row), evidence(row)))
    nodes, node_data = [], []
    for node in sorted(positions):
        x, y, half, label = positions[node]
        label, display_node = publication_text(label), publication_text(node)
        row = unit_index.get(node)
        if row:
            mark = mark_unit(row)
            status = unit_classification(row)
            display = f'{label} {mark}'
            title = f'{display_node} · {known(label)} · {status}'
            fill, outline = f'url(#graph-{node_style(row)})', unit_outline(row)
            # Keep a separate slot for the tier/status key so a long name cannot cover it.
            node_label = ('<g pointer-events="none">'
                          + svg_text(x - half + 4, y + 3.5, label, size=9, css='strong pattern-label',
                                     fit=2*half-30, fit_gap=5)
                          + svg_text(x + half - 4, y + 3.5, mark, size=10, anchor='end',
                                     css='strong pattern-label') + '</g>')
        else:
            display, title, status = label, display_node, 'Not a unit'
            fill, outline = '#f2f6f8', ''
            node_label = svg_text(x, y + 3.5, label, size=9, anchor='middle', css='strong')
        nodes.append(f'<rect x="{x-half}" y="{y-8}" width="{half*2}" height="16" rx="2" '
                     f'fill="{fill}" stroke="#526776"{outline}><title>{text(title)}</title></rect>' + node_label)
        node_data.append((display, display_node, label if row else 'Endpoint from a plotted edge', status,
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
WORKFLOW_ID = r'WF-[0-9]{3,}'
BATCH_STEP_ID = r'[1-9][0-9]*'
ONLINE_STATE_ID = r'S-[0-9]{2,}'
ONLINE_STEP_ID = rf'(?:{BATCH_STEP_ID}|[A-Z]-[0-9]{{2,}})'


def workflow_marks(row, destinations):
    gate_columns = [row.get(field, '') for field in GATE_FIELDS]
    if not any(gate_columns):
        gates = 'No IF/COND gate recorded'
    else:
        entries = aligned(row, GATE_FIELDS, singleton_blanks=('gate_condition',))
        if entries and all(key and kind for key, kind, _ in entries):
            gates = '\n'.join(f'{kind} @ {publication_text(key)}: '
                              f'{"Not applicable" if condition == "-" else known(publication_text(condition))}'
                              for key, kind, condition in entries)
        else:
            gates = 'Gate data unknown: incomplete or misaligned lists'
    restart = row.get('restart_point')
    restart = {'yes': 'Yes', 'no': 'No restart point found'}.get(restart, 'Unknown')

    def day_offset(step):
        value = step.get('day_offset', '').strip()
        return value if re.fullmatch(r'[+-]?[0-9]{1,8}', value) else 'Unknown'

    day = day_offset(row)
    wait = WAIT_LABELS.get(row.get('external_wait', ''), 'Unknown')
    successors = []
    for target in split_field(row, 'successor') or ['']:
        matches = destinations.get(target, ())
        if not target:
            successors.append('Unknown')
        elif not re.fullmatch(rf'{WORKFLOW_ID}/{BATCH_STEP_ID}', target):
            successors.append('Unknown destination (invalid key)')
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


def workflow_reference_faults(row, unit_ids, gap_ids):
    online = row['wf_kind'] == 'online'
    allowed = {'UNIT', *SCOPES}
    if row.get('entry'):
        yield reference_fault('entry', row['entry'], {'TRAN', 'GAP'} if online else {'UNIT', 'GAP'},
                              unit_ids, gap_ids)
    if row.get('unit'):
        yield reference_fault('unit', row['unit'], {'UNIT', 'GAP'}, unit_ids, gap_ids)
    for invoked in split_field(row, 'invokes'):
        yield reference_fault('invokes', invoked, allowed, unit_ids, gap_ids)
    for gap in split_field(row, 'gap_id'):
        yield reference_fault('gap_id', gap, {'GAP'}, unit_ids, gap_ids)
    if online:
        for successor in split_field(row, 'successor'):
            if successor.startswith('GAP-'):
                yield reference_fault('successor', successor, {'GAP'}, unit_ids, gap_ids)


NO_INPUT_OPERATIONS = {
    'PLATFORM:IDCAMS': {'create', 'delete'},
    'PLATFORM:IEFBR14': {'create', 'delete'},
    'PLATFORM:SDSF': {'open', 'close'},
}


def workflow_data_details(row):
    invoked = split_field(row, 'invokes')
    # Batch rows record the path of expanded procs; a bound execution without a path is direct.
    direct = (scope(row.get('unit', '')) == 'UNIT' and bool(invoked)
              and all(scope(node) in {'UNIT', 'PLATFORM'} for node in invoked))
    proc = known(publication_text(row.get('proc_path')), applicable=not direct)
    operations = NO_INPUT_OPERATIONS.get(invoked[0], ()) if len(invoked) == 1 else ()
    outputs = [item.split(':', 1) for item in split_field(row, 'outputs')]
    # Only named create/delete operations and CICS OPEN/CLOSE commands establish no data input.
    no_input = bool(outputs) and all(
        len(parts) == 2 and parts[0] in operations and (target := parts[1].strip()).casefold() not in {'', '-', 'unknown'}
        and not target.startswith(('&', 'GAP-')) for parts in outputs)
    inputs = known(publication_text(row.get('inputs'), dataset_position=WORKFLOW_DATASET_POSITION),
                   applicable=not no_input)
    outputs = known(publication_text(row.get('outputs'), dataset_position=WORKFLOW_DATASET_POSITION))
    return proc, f'Inputs: {inputs}\nOutputs: {outputs}'


def workflow_chains(rows, *, unit_ids=None, gap_ids=None):
    grouped, destinations, omitted = defaultdict(list), defaultdict(list), []
    admitted, online_states = [], set()
    for number, row in enumerate(rows, 2):
        workflow, step = row['wf_id'], row['step_order']
        key = f'{workflow}/{step}'
        online = row['wf_kind'] == 'online'
        order = None if online else integer(row, 'step_order', 1)
        valid_workflow = re.fullmatch(WORKFLOW_ID, workflow)
        valid_step = (re.fullmatch(ONLINE_STEP_ID, step) if online
                      else order is not None and re.fullmatch(BATCH_STEP_ID, step))
        faults = list(workflow_reference_faults(row, unit_ids, gap_ids))
        if not valid_workflow:
            faults.append('wf_id: invalid workflow ID')
        if online:
            if not valid_step:
                faults.append('step_order: invalid online transition key')
            if not re.fullmatch(ONLINE_STATE_ID, row.get('state_key', '')):
                faults.append('state_key: invalid online state key')
        elif row['wf_kind'] not in BATCH_KINDS:
            faults.append('wf_kind: unknown workflow kind')
        elif not valid_step:
            faults.append('step_order: expected a positive integer batch step key')
        diagnostics = [view_row_fault('workflows.csv', row, number, fault) for fault in faults if fault]
        if diagnostics:
            location = key if valid_workflow and valid_step else f'workflows.csv row {getattr(row, "line", number)}'
            omitted.append((location, missing(row, '; '.join(diagnostics))))
            continue
        admitted.append((number, key, row))
        if online:
            online_states.add(f'{workflow}/{row["state_key"]}')
        else:
            grouped[workflow].append((order, row))
            destinations[key].append(row)
    for number, key, row in admitted:
        online = row['wf_kind'] == 'online'
        diagnostics = []
        for position, target in enumerate(split_field(row, 'successor'), 1):
            if online and (target == 'END' or scope(target) == 'GAP'):
                continue
            pattern = ONLINE_STATE_ID if online else BATCH_STEP_ID
            if not re.fullmatch(rf'{WORKFLOW_ID}/{pattern}', target):
                reason = 'invalid destination key'
            elif (target in online_states if online else len(destinations.get(target, ())) == 1):
                continue
            else:
                reason = 'destination is absent or ambiguous in workflows.csv'
            fault = f'successor: {reason} at position {position}'
            diagnostics.append(view_row_fault('workflows.csv', row, number, fault))
        if online:
            reason = '; '.join(diagnostics) or 'Online transition; outside the batch selection'
            omitted.append((key, reason))
    selected = sorted(grouped, key=lambda key: (-len(grouped[key]), key))[:5]
    omitted += [(f'{key}/{row["step_order"]}', 'Batch chain outside the five largest')
                for key in sorted(set(grouped) - set(selected))
                for _, row in grouped[key]]
    intro = ('<p class="explanation">Largest batch chains by registered step count, then workflow ID. '
             'Steps show documented or source-derived order, not observed runs. '
             'A blank successor, wait or day offset remains unknown.</p>')
    legend = ('<ul class="legend" aria-label="Workflow key">'
              '<li><strong>→ Invocation:</strong> the job on the left invokes the program or service on the right.</li>'
              '<li><strong>Successor:</strong> the recorded next workflow step outside this chain, not an invocation.</li>'
              '<li><span class="tag">Gate</span> A recorded condition, wait, or cross-day restriction; '
              'see Show data for its details.</li>'
              '<li><code>GAP-…</code> An unresolved item identified in gaps.csv.</li></ul>')
    chart = [intro, legend]
    details = []
    for key in selected:
        steps = grouped[key]
        chart.append(f'<div class="chunk"><h3>{text(key)} · {len(steps)} registered steps</h3><ol class="card-grid">')
        for order, row in sorted(steps, key=lambda item: (item[0], item[1].get('occurrence', ''),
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
            if row.get('external_wait') == 'yes':
                tags.append('External wait')
            if any('cross' in kind.casefold() and 'day' in kind.casefold() for kind in split_field(row, 'gate_type')):
                tags.append('Cross-day gate')
            tag_text = ' '.join(f'<span class="tag">{text(tag)}</span>' for tag in tags)
            name = field_value(row, 'step_name')
            card = (f'<li class="card"><h4>{order:02d} · {text(name)}</h4>{tag_text}'
                    f'<p>{text(known(row.get("unit")))} → {text(field_value(row, "invokes"))}</p>'
                    f'<p>Occurrence: {text(field_value(row, "occurrence"))}</p>'
                    f'<p class="explanation">Wait: {text(wait)} · Day offset: {text(day)}</p>')
            card += ''.join(f'<p>Successor: {text(successor)}</p>' for successor in successors)
            if gap:
                card += f'<p>Gap: <code>{text(gap)}</code></p>'
            chart.append(card + '</li>')
            ident = values(row, (('Kind', 'wf_kind'), ('Entry', 'entry'), ('Job', 'unit'), ('Invokes', 'invokes'),
                                 ('Step name', 'step_name'), ('Occurrence', 'occurrence')))
            successor_data = '\n'.join(f'Successor: {successor}' for successor in successors)
            proc, workflow_data = workflow_data_details(row)
            details.append((f'{key}/{row["step_order"]}', ident, proc, workflow_data, gates,
                            f'Restart: {restart}\nDay offset: {day}\nWait: {wait}\n{successor_data}',
                            provenance(row), evidence(row)))
        chart.append('</ol></div>')
    return '\n'.join(chart), len(details), sorted(omitted), table('Batch step rows from workflows.csv',
        ('Workflow / step', 'Identity', 'Proc path', 'Data', 'Aligned gates', 'Schedule and restart', 'Method', 'Evidence'), details)


# Distinct monochrome samples using system ink and paper in forced colors.
SHARE_PAPER = 'var(--dead-share-paper,#fafafa)'
SHARE_INK = 'var(--dead-share-ink,#444)'
SHARE_DOT_INK = 'var(--dead-share-ink,#333)'
DEAD_SHARE_PATTERNS = (
    'var(--dead-share-solid,#353535)',
    f'repeating-linear-gradient(0deg,{SHARE_PAPER} 0 4px,{SHARE_INK} 4px 6px)',
    f'radial-gradient(circle at 2px 2px,{SHARE_DOT_INK} 0 1.4px,{SHARE_PAPER} 1.6px) 0 0 / 6px 6px',
    f'repeating-linear-gradient(90deg,{SHARE_PAPER} 0 4px,{SHARE_INK} 4px 6px)',
    f'repeating-linear-gradient(45deg,{SHARE_PAPER} 0 4px,{SHARE_INK} 4px 6px)',
    f'repeating-conic-gradient({SHARE_INK} 0% 25%,{SHARE_PAPER} 25% 50%) 0 0 / 8px 8px',
    f'repeating-linear-gradient(135deg,{SHARE_PAPER} 0 4px,{SHARE_INK} 4px 6px)',
    f'linear-gradient({SHARE_INK} 1px,transparent 1px) 0 0 / 6px 6px,'
    f'linear-gradient(90deg,{SHARE_INK} 1px,{SHARE_PAPER} 1px) 0 0 / 6px 6px',
    f'repeating-linear-gradient(0deg,{SHARE_DOT_INK} 0 1px,{SHARE_PAPER} 1px 2px,'
    f'{SHARE_DOT_INK} 2px 3px,{SHARE_PAPER} 3px 8px)',
    f'radial-gradient(circle,{SHARE_PAPER} 0 1px,{SHARE_DOT_INK} 1.2px 2px,{SHARE_PAPER} 2.2px) 0 0 / 7px 7px',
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
        has_locator = count * 50 < basis or pattern is None
        segment_class = 'dead-share-segment with-locator' if has_locator else 'dead-share-segment'
        segments.append(f'<span class="{segment_class}" style="width:calc(100% * {count} / {basis}); '
                        f'background:{fill}" title="{code} · {text(label)}: {count:,} lines"></span>')
        locator_note = ''
        if has_locator:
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
    if not rows and not getattr(rows, 'invalid_dead_rows', ()):
        note = '<p class="notice">No dead-code rows available from dead-code.csv.</p>'
        return note, 0, [], note
    bases, findings, omitted, basis_data, finding_data = defaultdict(list), [], [], [], []
    joined_names = {row['unit_id']: publication_text(row['name']) for row in units}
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
    net_by_pair = defaultdict(lambda: defaultdict(int))
    unknown_pairs = set(getattr(rows, 'unavailable_dead_findings', ()))
    unavailable_bases = set(getattr(rows, 'unavailable_dead_bases', ()))
    basis_numbers = dict.fromkeys(unavailable_bases)
    for pair, grouped in sorted(bases.items()):
        basis_numbers[pair] = (integer(grouped[0], 'basis_lines')
                               if pair not in unavailable_bases and len(grouped) == 1 and all(pair) else None)
        for row in grouped:
            basis_data.append((*pair, row.get('basis_lines', ''), provenance(row), evidence(row)))
            if basis_numbers[pair] is None:
                omitted.append(('Basis: ' + ' / '.join(pair), missing(row, 'Missing, invalid or duplicate basis')))
    for pair, row in findings:
        amount_net = integer(row, 'net_lines')
        label = row.get('class', '')
        unit = row.get('unit_id', '')
        language, unit_class = pair
        language_display = known(language, applicable=unit_class != 'dataset')
        unit_display = known(f'{unit} {joined_names.get(unit, "")}'.strip(),
                             applicable=unit_class not in {'dataset', 'copybook'})
        finding_data.append((row['dead_id'], label, row.get('classification', ''), language_display, unit_class,
                             row.get('net_lines', ''), unit_display, provenance(row), evidence(row)))
        if pair == ('', 'dataset'):
            omitted.append((row['dead_id'], missing(row, 'Dataset finding; not an INSIDE line-share item')))
        elif pair not in bases:
            omitted.append((row['dead_id'], missing(row, 'No matching line basis for this finding')))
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
             '<span class="forced-share-note">In forced colors, these segments also have a thin tick in the bar. </span>'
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
    """Return aligned, uniquely keyed endpoint uses and any repeated-key fault."""
    owners = split_field(row, 'owning_unit')
    if not owners or any(owner in {'', '-'} for owner in owners):
        return None, None
    columns = [owners]
    for field in USE_FIELDS[1:]:
        column = split_field(row, field)
        if len(owners) == 1 and row.get(field) == '' and field not in {'mechanism', 'failure_handling'}:
            column = ['']
        if len(column) != len(owners):
            return None, None
        columns.append(column)
    uses = list(zip(*columns))
    first_position = {}
    for position, use in enumerate(uses, 1):
        owner, mechanism, _, _, peer = use[:5]
        first = first_position.setdefault((owner, mechanism, peer), position)
        if first != position:
            return None, (f'owning_unit/mechanism/outside_peers: repeated use key '
                          f'at positions {first} and {position}')
    return uses, None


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
                              + tile + svg_text(left + HANDLING_WIDTH / 2, top + 19, key, anchor='middle',
                                                css='strong pattern-label') + '</g>')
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
    for number, row in sorted(enumerate(rows, 2), key=lambda item: (item[1]['endpoint'], item[1]['int_id'])):
        endpoint = row['endpoint']
        if row['type'] not in ENDPOINT_TYPES:
            reason = ('Shared object; not an external endpoint' if row['type'] in {'shared-dataset', 'shared-database-object'}
                      else missing(row, 'Endpoint type unknown or invalid'))
            omitted.append((row['int_id'], reason))
        elif not endpoint.strip():
            omitted.append((row['int_id'], missing(row, 'Endpoint identity unknown')))
        else:
            indexed[endpoint].append((number, row))
    for _, members in sorted(indexed.items()):
        for number, row in members:
            uses, fault = integration_uses(row)
            if fault:
                diagnostic = view_row_fault('integrations.csv', row, number, fault)
                omitted.append((row['int_id'], missing(row, diagnostic)))
            elif len(members) != 1:
                omitted.append((row['int_id'], missing(row, 'Duplicate external endpoint identity')))
            elif not uses or any(not use[1] or use[1] == '-' or use[7] not in HANDLING for use in uses):
                omitted.append((row['int_id'], missing(row, 'Use lists misaligned, or mechanism or handling unknown')))
            else:
                groups[tuple(sorted({use[1] for use in uses}))].append((row, uses))
    charts, map_groups, details = [], [], []
    plotted = 0
    for i, (mechanisms, entries) in enumerate(sorted(groups.items()), 1):
        name = f'M{i:02d} · {" / ".join(map(publication_text, mechanisms))}'
        charts.append(f'<div class="chunk"><h3>{text(name)}</h3><ul class="card-grid">')
        nodes = []
        for row, uses in entries:
            plotted += 1
            key = f'E{plotted:02d}'
            endpoint = publication_text(row['endpoint'])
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
                                f'{publication_text(mech)}\n{known(publication_text(direction))}\n'
                                f'{known(publication_text(layout, dataset_position=LAYOUT_DATASET_POSITION))}',
                                f'{publication_text(owner)}\nOUTSIDE peer: {known(publication_text(peer))}\n'
                                f'Peer readiness: {known(readiness)}',
                                f'{state}\nSchedule: {known(publication_text(schedule))}', provenance(row),
                                '\n'.join(filter(None, (known(publication_text(citation)), row.get('gap_id'))))))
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
