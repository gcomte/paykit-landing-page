#!/usr/bin/env python3
"""Bound one shared weekly repair loop; never approves publication on its own."""
import argparse
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import time
from contextlib import contextmanager
from browser_readback import reconcile

VERSIONS = ('released', 'coming-soon')
READERS = ('newcomer', 'editorial', 'security-privacy', 'failure-recovery',
           'usability-accessibility', 'visual-design', 'diagram-review')
READER_PERSPECTIVES = {**{role: role for role in READERS},
                       'diagram-review': 'diagram-accuracy-usefulness'}
RUN_SECONDS = 28800
MAX_REPAIRS = 15
MAX_EARLY_REPAIRS = MAX_REPAIRS - 2  # A reader-only run can use the whole shared allowance.
FINAL_RESERVE_SECONDS = 1800
SHA = re.compile(r'[0-9a-f]{64}')
KEY = re.compile(r'[a-z0-9][a-z0-9.-]{0,95}')
QA_KIND = 'paykit-weekly-qa-v1'
QA_BASE_CHECKS = ('python', 'npm-test', 'typecheck', 'build', 'fingerprint-after-build',
                  'browser-list', 'browser', 'final-fingerprint')
QA_PYTHON = {'test_release_source', 'test_check_source', 'test_weekly_check', 'test_newcomer_review',
             'test_prepare_development', 'test_refresh_page', 'test_refresh_development',
             'test_refresh_glossary', 'test_refresh_resources', 'test_footer_generation_date', 'test_review_checkpoint',
             'test_checkpoint_handoff', 'test_review_repair', 'test_demo_locks'}
QA_BROWSER_SPECS = {f'tests/browser/{name}.spec.ts' for name in (
    'docs', 'docs-footer', 'docs-glossary', 'docs-homepage-markdown', 'docs-llms', 'docs-resources', 'docs-search', 'landing-docs')}
QA_BROWSER_ID = re.compile(r'([^:]+):[1-9][0-9]*:[1-9][0-9]* › (\S.*)')
QA_KEYBOARD_CASES = tuple(f'{track}: reach the Point of Sale example with only the keyboard at phone width' for track in VERSIONS)
QA_PHONE_CASES = ('Coming soon Point of Sale puts the prerequisites link before the checklist in both formats',
                  'Coming soon Point of Sale visually indents soft wraps without touching shell command bytes')
QA_SEARCH_CASES = tuple(f'{track} {device} search covers both tracks by default'
                        for track in VERSIONS for device in ('desktop', 'phone')) + (
    'search endpoint rejects bad input and has no GET query interface', 'handled search failure is generic and recoverable')
QA_FOOTER_CASES = tuple(f'native {device} sidebar footer shows coverage and Pubky credit once' for device in ('desktop', 'phone'))


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def no_duplicates(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs), 'duplicate JSON field')
    return obj


def parse(raw):
    return json.loads(raw, object_pairs_hook=no_duplicates)


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def is_sha(value):
    return isinstance(value, str) and SHA.fullmatch(value) is not None


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], timeout=25,
                                   env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'})


def snapshot(root):
    """Content identity from the actual candidate checkout, not a timestamped capture."""
    root = root.resolve()
    check(os.fsdecode(git(root, 'rev-parse', '--show-toplevel').strip()) == str(root), 'expected exact checkout root')
    head = git(root, 'rev-parse', 'HEAD').decode().strip()
    changed = git(root, 'diff', '--no-ext-diff', '--name-only', '-z', head, '--')
    extra = git(root, 'ls-files', '--others', '--exclude-standard', '-z')
    items = []
    for name in sorted(set((changed + extra).split(b'\0')) - {b''}):
        relative = os.fsdecode(name)
        path = root / relative
        check(path.resolve() == path, 'candidate path is not a regular checkout path')
        if not path.exists():
            items.append([relative, None, None])
            continue
        check(path.is_file(), 'candidate path is not a regular file')
        with path.open('rb') as source:
            digest = hashlib.file_digest(source, 'sha256').hexdigest()
        items.append([relative, bool(path.stat().st_mode & stat.S_IXUSR), digest])
    policy_edit = any((name.startswith('automation/') and not name.startswith(('automation/blueprints/', 'automation/evidence/')))
                      or name.startswith(('app/', 'components/', 'lib/', 'tests/'))
                      or name in ('docs-generation.json', 'package.json', 'package-lock.json', 'next.config.ts', 'playwright.config.ts')
                      for name, _, _ in items)
    return head, sha256(json.dumps([head, items], separators=(',', ':')).encode()), policy_edit


def expected_pairs(gate, phase, process_review):
    early = ('factual', 'qa', 'process') if process_review or gate['processFilesChanged'] else ('factual', 'qa')
    roles = early if phase == 'early' else early + READERS
    return [(track, role) for track in gate['refreshVersions'] for role in roles]


def read_evidence(binding, work, label):
    check(isinstance(binding, dict) and isinstance(binding.get('path'), str)
          and is_sha(binding.get('sha256')), f'missing {label} binding')
    path = Path(binding['path'])
    check(path.is_absolute() and path.resolve() == path and work in path.parents and path.is_file(),
          f'{label} must be a regular file under the run workspace')
    raw = path.read_bytes()
    check(sha256(raw) == binding['sha256'], f'stale {label} bytes')
    return raw


def bound_captures(gate, packet, work, phase, *, origin=None):
    if phase == 'early':
        return {}
    captures = packet.get('captures')
    if not isinstance(captures, dict) or set(captures) != set(gate['refreshVersions']):
        raise ValueError('missing or mixed reader capture scope')
    result = {}
    for track, binding in captures.items():
        check(isinstance(binding, dict) and set(binding) == {'reader', 'visual', 'diagram'}, 'missing rendered capture chain')
        reader = parse(read_evidence(binding['reader'], work, 'reader capture'))
        check(isinstance(reader, dict) and reader.get('kind') == 'rendered-public-reader-input'
              and reader.get('candidateSha256') == packet['candidate']
              and reader.get('version') == track and isinstance(reader.get('versionMetadata'), dict)
              and reader['versionMetadata'].get('commit') == gate['selections'][track]['sourceCommit'],
              'capture is not for the exact candidate, selected track and source')
        if origin is not None:
            check(reader.get('entryUrl') == origin + '/docs', 'QA capture is not from the verified loopback origin')
        visual = parse(read_evidence(binding['visual'], work, 'visual capture'))
        diagram = parse(read_evidence(binding['diagram'], work, 'diagram capture'))
        check(isinstance(visual, dict) and visual.get('kind') == 'rendered-public-visual-input'
              and visual.get('inputManifestSha256') == binding['reader']['sha256'], 'visual capture is not bound to the reader index')
        check(isinstance(diagram, dict) and diagram.get('kind') == 'rendered-public-diagram-input'
              and diagram.get('inputManifestSha256') == binding['reader']['sha256']
              and diagram.get('visualManifestSha256') == binding['visual']['sha256']
              and diagram.get('sourceCommit') == gate['selections'][track]['sourceCommit'], 'diagram capture is not bound to the reader and visual indexes')
        result[track] = {k: v['sha256'] for k, v in binding.items()}
    return result


def verify_qa(raw, report, gate, captures, work, root):
    """Validate the coordinator's actual QA readback before allowing reader admission."""
    candidate, tracks = report['candidate'], gate['refreshVersions']
    passing = report['status'] == 'pass'
    check(isinstance(raw, dict) and raw.get('kind') == QA_KIND and raw.get('candidate') == candidate
          and raw.get('track') == tracks and raw.get('status') == ('pass' if passing else 'fail'),
          'QA receipt is not bound to the exact candidate, refresh tracks and verdict')
    rows = raw.get('rows')
    check(isinstance(rows, list) and all(isinstance(row, dict) and isinstance(row.get('check'), str)
          and KEY.fullmatch(row['check']) and isinstance(row.get('argv'), list) and row['argv']
          and all(isinstance(arg, str) and arg.strip() for arg in row['argv']) and type(row.get('exit')) is int
          for row in rows), 'QA exit records must have named commands and integer exits')
    by_name = {row['check']: row for row in rows}
    check(len(by_name) == len(rows), 'duplicate QA exit records')
    if not passing:
        issue = raw.get('issue')
        check(any(row['exit'] != 0 for row in rows) or (isinstance(issue, str) and issue.strip()),
              'failed QA receipt needs an observed nonzero exit or verification issue')
        return

    required = set(QA_BASE_CHECKS) | {f'{name}-{track}' for track in tracks
                                     for name in ('capture', 'verify-capture', 'visual', 'diagram')}
    check(required <= by_name.keys() and all(row['exit'] == 0 for row in rows) and raw.get('issue') is None,
          'missing or nonzero mandatory QA exit records')
    commands = {name: row['argv'] for name, row in by_name.items()}
    python = commands['python']
    check(python[:5] == ['python', '-B', '-m', 'unittest', '-v'] and QA_PYTHON <= set(python[5:])
          and all(re.fullmatch(r'test_[a-z_]+', module) for module in python[5:])
          and commands['npm-test'] == ['npm', 'test'] and commands['typecheck'] == ['npm', 'run', 'typecheck']
          and commands['build'] == ['npm', 'run', 'build'], 'QA exit records do not run the canonical checks')
    for name in ('fingerprint-after-build', 'final-fingerprint'):
        check(commands[name] == ['python', '-B', 'automation/review_repair.py', '--root', str(root), '--fingerprint']
              and by_name[name].get('candidate') == candidate, 'QA candidate fingerprint readback does not match')

    checks = raw.get('checks')
    server = checks.get('server') if isinstance(checks, dict) else None
    check(isinstance(server, dict) and isinstance(server.get('listener'), dict), 'missing QA listener/build evidence')
    listener, port, group, build = server['listener'], server.get('port'), server.get('group'), server.get('buildID')
    positive = lambda value: type(value) is int and value > 0
    ticks = (server.get('launcherStartTicks'), listener.get('startTicks'), listener.get('socketInode'))
    css = server.get('css')
    check(positive(port) and port <= 65535 and positive(group) and positive(listener.get('pid'))
          and all(isinstance(x, str) and re.fullmatch(r'[1-9][0-9]*', x) for x in ticks)
          and listener.get('host') == '127.0.0.1' and listener.get('cwd') == str(root)
          and isinstance(build, str) and re.fullmatch(r'[A-Za-z0-9_-]+', build) and server.get('finalBuildID') == build
          and isinstance(css, str) and re.fullmatch(r'/_next/static/[A-Za-z0-9_/-]+\.css', css)
          and all(is_sha(server.get(local)) and server.get(served) == server[local] for local, served in (
              ('manifestSha256', 'servedManifestSha256'), ('cssSha256', 'servedCssSha256'))),
          'QA listener/build readbacks do not establish one owned loopback build')
    base = f'http://127.0.0.1:{port}'
    cleanup = raw.get('cleanup')
    check(isinstance(cleanup, dict) and positive(cleanup.get('group')) and cleanup['group'] == group
          and positive(cleanup.get('port')) and cleanup['port'] == port
          and cleanup.get('groupReaped') is True and cleanup.get('portClosed') is True,
          'QA cleanup lacks owned group reaping or port closure')

    preview = raw.get('preview')
    proved = bound_captures(gate, {'candidate': candidate, 'captures': preview}, work, 'readers', origin=base)
    check(not captures or captures == proved, 'reader reports must use the QA-proven capture chain')
    for track in tracks:
        reader, visual = (preview[track][key]['path'] for key in ('reader', 'visual'))
        capture_cmd = commands[f'capture-{track}']
        command = lambda action: ['python', '-B', 'automation/newcomer_review.py', action]
        check(capture_cmd[:4] == command('capture') and option(capture_cmd, '--version') == track
              and option(capture_cmd, '--base-url') == base
              and commands[f'verify-capture-{track}'][:4] == command('verify-capture')
              and option(commands[f'verify-capture-{track}'], '--inputs') == reader
              and commands[f'visual-{track}'][:3] == ['node', 'automation/capture-visual-review.mjs', reader]
              and '--with-diagram-observations' in commands[f'visual-{track}']
              and commands[f'diagram-{track}'][:4] == command('capture-diagram-review')
              and option(commands[f'diagram-{track}'], '--inputs') == reader
              and option(commands[f'diagram-{track}'], '--visual-inputs') == visual,
              f'QA exit records do not match the {track} capture commands')

    browser = raw.get('browser')
    check(isinstance(browser, dict) and browser.get('candidate') == candidate, 'QA browser inventory is stale or missing')
    ids = browser.get('identities')
    check(isinstance(ids, list) and ids and all(isinstance(item, str) and QA_BROWSER_ID.fullmatch(item) for item in ids)
          and type(browser.get('planned')) is int and type(browser.get('passed')) is int
          and browser['planned'] == browser['passed'] == len(ids) == len(set(ids)), 'QA browser inventory was not fully passed')
    cases = [QA_BROWSER_ID.fullmatch(item).groups() for item in ids]
    check({spec for spec, _ in cases} == QA_BROWSER_SPECS, 'QA browser inventory is missing canonical spec cases')
    needed = QA_KEYBOARD_CASES + (QA_PHONE_CASES if 'coming-soon' in tracks else ())
    check(all(cases.count(('tests/browser/docs.spec.ts', title)) == 1 for title in needed),
          'QA browser case evidence is missing or ambiguous')
    check(all(cases.count(('tests/browser/docs-search.spec.ts', title)) == 1 for title in QA_SEARCH_CASES),
          'QA browser search case evidence is missing or ambiguous')
    check(all(cases.count(('tests/browser/docs-footer.spec.ts', title)) == 1 for title in QA_FOOTER_CASES),
          'QA browser sidebar footer case evidence is missing or ambiguous')
    outputs = {}
    for name, binding, ending in (('browser-list', 'rawList', '--list'), ('browser', 'rawRun', '--reporter=list,json')):
        argv = commands[name]
        check(argv[:4] == ['node', 'node_modules/@playwright/test/cli.js', 'test', '--output']
              and argv[-1] == ending and len(argv[5:-1]) == len(QA_BROWSER_SPECS) and set(argv[5:-1]) == QA_BROWSER_SPECS
              and argv[4] == commands['browser-list'][4] and by_name[name].get('baseUrl') == base,
              'QA browser command did not run the full suite on the verified origin')
        log = browser.get(binding)
        outputs[name] = read_evidence(log, work, f'QA {name} stdout')
        check(by_name[name].get('stdout') == log['path'], f'QA {name} stdout binding disagrees with the exit record')
    check(set(ids) == set(reconcile(outputs['browser-list'], outputs['browser'])),
          'QA browser case identities disagree with raw browser output')


def option(argv, key):
    if argv.count(key) == 1:
        i = argv.index(key) + 1
        if i < len(argv):
            return argv[i]
    return None


def verify_report(report, pair, items, captures, work, gate, root):
    state = report['status']
    if state == 'unavailable':
        check(not items, 'unavailable evidence cannot supply findings')
        return
    raw = read_evidence(report.get('receipt'), work, 'original review or QA receipt')
    track, role = pair
    original = parse(raw)
    check(isinstance(original, dict), 'original report must be a JSON object')
    identity = None
    if role in READERS:
        captures_here = captures[track]
        reviewer = report.get('reviewerTaskId')
        check(isinstance(reviewer, str) and bool(reviewer.strip()) and reviewer == reviewer.strip()
              and original.get('reviewerTaskId') == reviewer and original.get('perspective') == READER_PERSPECTIVES[role]
              and original.get('execution') == 'reading-only', 'reader receipt is not bound to the projected role and actual dispatch ID')
        identity = (reviewer, report['receipt']['sha256'])
        check(original.get('inputManifestSha256') == captures_here['reader']
              and type(original.get('passed')) is bool and original['passed'] == (state == 'pass'),
              'reader verdict is not bound to this capture and status')
        if role in ('visual-design', 'diagram-review'):
            check(original.get('visualManifestSha256') == captures_here['visual'], 'reader used a different visual capture')
        if role == 'diagram-review':
            check(original.get('diagramManifestSha256') == captures_here['diagram'], 'reader used a different diagram capture')
    else:
        check(original.get('kind') == 'paykit-early-evidence-v1' and original.get('candidate') == report['candidate']
              and original.get('track') == track and original.get('role') == role and original.get('status') == state,
              'early evidence verdict is not bound to this candidate and role')
        evidence = read_evidence(original.get('evidence'), work, 'underlying early evidence')
        if role == 'qa':
            verify_qa(parse(evidence), report, gate, captures, work, root)
    found = original.get('findings')
    if not isinstance(found, list) or not all(isinstance(x, dict) and type(x.get('blocking')) is bool
            and isinstance(x.get('location'), str) and isinstance(x.get('recommendation'), str) for x in found):
        raise ValueError('malformed original findings')
    projection = lambda values: sorted((r['location'], r['recommendation'], r['blocking']) for r in values)
    check(projection(found) == projection(items), 'feedback differs from original findings')
    return identity


def early_receipt(packet, gate_hash):
    rows = sorted((r for r in packet['reports'] if r['role'] not in READERS), key=lambda r: (r['track'], r['role']))
    return {'kind': 'paykit-early-admission-v1', 'gate': gate_hash, 'candidate': packet['candidate'],
            'evidenceSha256': sha256(json.dumps(rows, sort_keys=True, separators=(',', ':')).encode())}


def decide(gate, packet, history, head, candidate, gate_hash, now, work, policy_edit, root):
    check(isinstance(gate, dict) and isinstance(packet, dict), 'expected gate and feedback objects')
    check(gate.get('head') == head and gate.get('action') == 'refresh_needed', 'gate does not authorize this refresh')
    tracks = gate.get('refreshVersions')
    check(isinstance(tracks, list) and tracks and all(v in VERSIONS for v in tracks)
          and len(tracks) == len(set(tracks)), 'invalid refresh scope')
    check(isinstance(gate.get('processFilesChanged'), list), 'missing process change inventory')
    start, deadline = gate.get('startedEpoch'), gate.get('deadlineEpoch')
    if not isinstance(start, (int, float)) or isinstance(start, bool) or not isinstance(deadline, (int, float)):
        raise ValueError('invalid original run deadline')
    check(math.isfinite(start) and 0 <= start <= now and deadline == start + RUN_SECONDS, 'invalid original run deadline')
    phase = packet.get('phase')
    process_review = packet.get('processReviewRequired')
    check(phase in ('early', 'readers') and type(process_review) is bool, 'invalid feedback phase or process-review flag')
    check(packet.get('candidate') == candidate, 'feedback packet is for different candidate bytes')
    check(isinstance(history, list) and len(history) <= MAX_REPAIRS, 'invalid repair journal')
    prior = set()
    early_used = 0
    attempts = {}  # Stable track/issue key -> reservations since last verified clearance.
    reader_issues = set()
    for row in history:
        check(isinstance(row, dict) and row.get('gate') == gate_hash and is_sha(row.get('candidate'))
              and row.get('phase') in ('early', 'readers') and row['candidate'] not in prior,
              'invalid or cross-run repair journal entry')
        keys = row.get('issues')
        check(isinstance(keys, list) and keys and all(isinstance(x, str) for x in keys)
              and len(keys) == len(set(keys)), 'invalid journal issue keys')
        if row['phase'] == 'early':
            check(early_used < MAX_EARLY_REPAIRS, 'early repair journal exceeds its phase limit')
            early_used += 1
        else:
            # This complete batch includes the early gates AND every reader. An
            # intervening early-only batch cannot clear an unobserved reader issue.
            reader_issues = set(keys)
        for cleared in attempts.keys() - set(keys) - reader_issues:
            del attempts[cleared]
        for key in keys:
            attempts[key] = attempts.get(key, 0) + 1
            check(attempts[key] <= 2, 'journal reserved a third attempt at a still-material issue')
        prior.add(row['candidate'])

    decisions = {'candidate': candidate, 'phase': phase, 'repairsUsed': len(history),
                 'remainingSeconds': max(0, int(deadline - now))}

    def result(action, reason):
        return {**decisions, 'action': action, 'reason': reason}

    if now >= deadline:
        return result('stop', 'run_deadline_reached')
    if candidate in prior:
        return result('stop', 'unchanged_or_previously_repaired_candidate')

    captures = bound_captures(gate, packet, work, phase)
    expected = expected_pairs(gate, phase, process_review or policy_edit)
    reports = packet.get('reports')
    if not isinstance(reports, list):
        raise ValueError('missing feedback reports')
    feedback = {}
    outstanding = []
    issues = {}
    reader_ids = set()
    reader_receipts = set()
    for report in reports:
        check(isinstance(report, dict) and report.get('candidate') == candidate, 'stale candidate report')
        pair = (report.get('track'), report.get('role'))
        check(all(isinstance(x, str) for x in pair) and pair in expected and pair not in feedback,
              'unexpected or duplicate review report')
        state, items = report.get('status'), report.get('findings')
        if state not in ('pass', 'feedback', 'unavailable') or not isinstance(items, list):
            raise ValueError('invalid report outcome')
        observed = set()
        has_blocker = False
        for item in items:
            check(isinstance(item, dict) and isinstance(item.get('key'), str) and KEY.fullmatch(item['key'])
                  and isinstance(item.get('location'), str) and item['location'].strip()
                  and isinstance(item.get('recommendation'), str) and item['recommendation'].strip()
                  and type(item.get('blocking')) is bool, 'invalid anchored finding')
            key = f'{pair[0]}:{item["key"]}'
            check(key not in observed, 'duplicate finding within a report')
            observed.add(key)
            has_blocker |= item['blocking']
            if key not in issues:
                issues[key] = {'material': [], 'minor': []}
            issues[key]['material' if item['blocking'] else 'minor'].append(
                {'role': pair[1], 'location': item['location'], 'recommendation': item['recommendation']})
        check((state == 'feedback') == has_blocker, 'material feedback must agree with report outcome')
        identity = verify_report(report, pair, items, captures, work, gate, root)
        if identity is not None:
            reviewer, receipt_sha = identity
            check(reviewer not in reader_ids and receipt_sha not in reader_receipts,
                  'reader roles require distinct original reports and dispatch IDs')
            reader_ids.add(reviewer)
            reader_receipts.add(receipt_sha)
        if state == 'unavailable':
            outstanding.append({'track': pair[0], 'role': pair[1]})
        feedback[pair] = has_blocker

    missing = [{'track': track, 'role': role} for track, role in expected if (track, role) not in feedback]
    important = [{'key': k, 'sources': issues[k]['material']} for k in sorted(issues) if issues[k]['material']]
    minor = [{'key': k, 'sources': issues[k]['minor']} for k in sorted(issues) if issues[k]['minor']]
    decisions.update(material=important, backlog=minor, missing=missing, unavailable=outstanding)
    if phase == 'readers' and any(feedback.get((v, r)) or {'track': v, 'role': r} in outstanding
                                 for v, r in expected if r not in READERS):
        return result('stop', 'earlier_candidate_not_reviewable')
    if phase == 'readers':
        marker = work / f'early-admission-{candidate}.json'
        check(marker.is_file() and not marker.is_symlink() and parse(marker.read_bytes()) == early_receipt(packet, gate_hash),
              'missing or mismatched early admission receipt for this candidate')
    if missing:
        return result('collect_feedback', 'review_batch_incomplete')
    if outstanding:
        return result('stop', 'required_evidence_unavailable')
    if not important:
        return result('continue', 'ready_for_reader_feedback' if phase == 'early' else 'run_all_final_publication_gates')
    if len(history) >= MAX_REPAIRS:
        return result('stop', 'repair_limit_reached')
    if phase == 'early' and early_used >= MAX_EARLY_REPAIRS:
        return result('stop', 'remaining_repairs_reserved_for_reader_feedback')
    if deadline - now <= FINAL_RESERVE_SECONDS:
        return result('stop', 'insufficient_repair_time_before_final_checks')
    stalled = [row['key'] for row in important if attempts.get(row['key'], 0) >= 2]
    if stalled:
        decisions['unresolvedAfterTwoRepairs'] = stalled
        return result('stop', 'same_material_issue_after_two_repairs')
    return result('repair', 'batch_material_findings_only')


@contextmanager
def locked_journal(path, reserve):
    flags = (os.O_RDWR | os.O_APPEND) if reserve else os.O_RDONLY
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, 'a+' if reserve else 'r', encoding='utf-8', newline='') as file:
        check(stat.S_ISREG(os.fstat(file.fileno()).st_mode), 'repair journal is not a regular file')
        fcntl.flock(file, fcntl.LOCK_EX if reserve else fcntl.LOCK_SH)
        file.seek(0)
        yield file


def reservation_files(work):
    """Return the complete, canonical receipt sequence in numeric round order."""
    found = set(work.glob('review-repair-reservation-*.json'))
    reason = 'repair journal and immutable reservation receipts disagree'
    check(len(found) <= MAX_REPAIRS, reason)
    slots = [work / f'review-repair-reservation-{n}.json' for n in range(1, len(found) + 1)]
    check(set(slots) == found and all(not p.is_symlink() and p.is_file() for p in slots), reason)
    return slots


def journal_records(text, label):
    # An otherwise parseable final record without LF would concatenate with the append.
    check(text.endswith('\n'), f'incomplete {label} record delimiter')
    return [parse(line) for line in text[:-1].split('\n')]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--fingerprint', action='store_true')
    p.add_argument('--initialize', action='store_true', help='Create the one fixed-path journal once per run')
    p.add_argument('--admit-early', action='store_true', help='Record verified early continue before dispatching readers')
    p.add_argument('--gate', type=Path)
    p.add_argument('--feedback', type=Path)
    p.add_argument('--journal', type=Path)
    p.add_argument('--reserve', action='store_true', help='Record an authorized repair batch before dispatch')
    a = p.parse_args()
    try:
        head, candidate, policy_edit = snapshot(a.root)
        if a.fingerprint:
            check(not (a.gate or a.feedback or a.journal or a.reserve or a.initialize or a.admit_early), 'fingerprint does not read or reserve a repair')
            out = {'action': 'fingerprinted', 'head': head, 'candidate': candidate}
        else:
            if a.gate is None or a.journal is None:
                raise ValueError('gate and journal are required')
            work = a.gate.parent.resolve()
            check(a.gate.resolve() == work / 'gate.json' and work != a.root.resolve()
                  and a.root.resolve() not in work.parents and a.journal.resolve() == work / 'review-repairs.jsonl'
                  and not a.gate.is_symlink() and not a.journal.is_symlink(), 'expected fixed gate and journal paths under W outside S')
            raw = a.gate.read_bytes()
            gate_hash = sha256(raw)
            gate = parse(raw)
            header = {'kind': 'paykit-review-repair-v1', 'gate': gate_hash}
            anchor = work / 'review-repairs-anchor.jsonl'
            if a.initialize:
                check(not a.reserve and not a.admit_early and a.feedback is None and not anchor.exists() and not anchor.is_symlink()
                      and gate.get('action') == 'refresh_needed' and gate.get('head') == head,
                      'initialization requires the original refresh gate only')
                with a.journal.open('x') as file:
                    st = os.fstat(file.fileno())
                    file.write(json.dumps(header) + '\n')
                    file.flush()
                    os.fsync(file.fileno())
                with anchor.open('x') as marker:
                    marker.write(json.dumps({**header, 'journalDevice': st.st_dev, 'journalInode': st.st_ino}) + '\n')
                    marker.flush()
                    os.fsync(marker.fileno())
                out = {'action': 'initialized', 'gate': gate_hash}
            else:
                if a.feedback is None:
                    raise ValueError('feedback is required')
                check(anchor.is_file() and not anchor.is_symlink(),
                      'missing or stale run initialization receipt')
                check(not a.feedback.is_symlink() and work in a.feedback.resolve().parents, 'feedback must be in W')
                packet = parse(a.feedback.read_bytes())
                check(not (a.reserve and a.admit_early), 'admission does not reserve a repair')
                with locked_journal(a.journal, a.reserve or a.admit_early) as file:
                    lines = journal_records(file.read(), 'repair journal')
                    check(lines and lines[0] == header, 'missing or stale original repair journal header')
                    history = lines[1:]
                    st = os.fstat(file.fileno())
                    with anchor.open(encoding='utf-8', newline='') as marker:
                        anchors = journal_records(marker.read(), 'repair anchor')
                    check(anchors and anchors[0] == {**header, 'journalDevice': st.st_dev, 'journalInode': st.st_ino}
                          and anchors[1:] == history, 'repair journal replacement or rollback disagrees with its anchor')
                    slots = reservation_files(work)
                    check(len(slots) == len(history) and all(parse(slot.read_bytes()) == entry for slot, entry in zip(slots, history)),
                          'repair journal and immutable reservation receipts disagree')
                    out = decide(gate, packet, history, head, candidate, gate_hash, time.time(), work, policy_edit, a.root.resolve())
                    if a.reserve and out['action'] == 'repair':
                        check(snapshot(a.root) == (head, candidate, policy_edit), 'candidate changed before reserving its repair')
                        out = decide(gate, packet, history, head, candidate, gate_hash, time.time(), work, policy_edit, a.root.resolve())
                        if out['action'] == 'repair':
                            entry = {'gate': gate_hash, 'phase': out['phase'], 'candidate': candidate,
                                     'issues': [issue['key'] for issue in out['material']]}
                            with (work / f'review-repair-reservation-{len(history)+1}.json').open('x') as slot:
                                slot.write(json.dumps(entry) + '\n')
                                slot.flush()
                                os.fsync(slot.fileno())
                            file.write(json.dumps(entry) + '\n')
                            file.flush()
                            os.fsync(file.fileno())
                            with os.fdopen(os.open(anchor, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW), 'a') as marker:
                                marker.write(json.dumps(entry) + '\n')
                                marker.flush()
                                os.fsync(marker.fileno())
                            out = {**out, 'reserved': True, 'repairsUsed': len(history) + 1}
                    if a.admit_early and out['action'] == 'continue' and out['phase'] == 'early':
                        check(snapshot(a.root) == (head, candidate, policy_edit), 'candidate changed before early admission')
                        out = decide(gate, packet, history, head, candidate, gate_hash, time.time(), work, policy_edit, a.root.resolve())
                        if out['action'] == 'continue':
                            marker = work / f'early-admission-{candidate}.json'
                            receipt = early_receipt(packet, gate_hash)
                            if marker.exists():
                                check(not marker.is_symlink() and parse(marker.read_bytes()) == receipt, 'early admission receipt changed')
                            else:
                                with marker.open('x') as handle:
                                    handle.write(json.dumps(receipt) + '\n')
                            out = {**out, 'admitted': True}
    except (OSError, TypeError, KeyError, ValueError, subprocess.SubprocessError) as error:
        print(json.dumps({'action': 'error', 'reason': str(error)}))
        raise SystemExit(1)
    print(json.dumps(out))


if __name__ == '__main__':
    main()
