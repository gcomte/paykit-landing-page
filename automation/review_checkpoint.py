#!/usr/bin/env python3
"""Private weekly reviewer checkpoints. Never dispatches, reserves a repair or approves publication."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib
from types import SimpleNamespace
from urllib.parse import quote

import newcomer_review as reader
import prepare_development as preparer
import release_source as releases
import review_repair as repair
from review_repair import check, parse, sha256


POLICY = {'factual': 'evaluation', 'process': 'evaluation', **{
    r: repair.READER_PERSPECTIVES[r] + '-review' for r in repair.READERS}}


def regular(path):
    check(path.is_absolute() and path.resolve() == path and path.is_file(), f'expected regular file: {path}')
    return path.read_bytes()


def binding(path, work):
    check(work in path.parents, 'expected file under original private run directory')
    return {'path': str(path), 'sha256': sha256(regular(path))}


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n').encode()


def create(path, data):
    with path.open('xb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def saved(path, value):
    data = encode(value)
    create(path, encode({'sha256': sha256(data), 'value': value}))


def load(path):
    sealed = parse(regular(path))
    check(sha256(encode(sealed['value'])) == sealed['sha256'], f'corrupt checkpoint: {path}')
    return sealed['value']


def anchors(cp):
    return cp.with_suffix('.receipts')


def seal(cp, path, value):
    saved(path, value)
    create(anchors(cp)/str(path.relative_to(cp)).replace('/', '.'), sha256(regular(path)).encode())


def verify_seals(cp):
    directory = anchors(cp)
    check(directory.resolve() == directory and directory.is_dir(), 'missing original checkpoint receipts')
    files = [cp/'inputs.json', *cp.glob('*/start.json'), *cp.glob('*/result.json'), *cp.glob('correction.json')]
    expected = {str(p.relative_to(cp)).replace('/', '.'): sha256(regular(p)).encode() for p in files}
    check(expected == {p.name: regular(p) for p in directory.iterdir()}, 'missing or replaced stage checkpoint')


def inventory(directory):
    check(directory.resolve() == directory and directory.is_dir(), 'missing or aliased frozen source directory')
    files = {}
    for path in directory.rglob('*'):
        check(not path.is_symlink(), 'symlink in frozen source snapshot')
        if not path.is_dir():
            files[str(path.relative_to(directory))] = sha256(regular(path))
    return files


def prepared_sources(folder, track, policy, selected):
    """Check original producer receipts offline, including those outside index.files."""
    files = inventory(folder)
    def body(name):
        check(name in files, f'missing prepared file: {name}')
        return regular(folder/name)
    def record(name):
        return parse(body(name))

    index = record('index.json')
    commit, previous = selected['sourceCommit'], selected['documentationCommit']
    releases.validate_frozen(policy, selected, commit, require_object=True)
    ref = selected['sourceSelection']
    identity = releases.read_ref(**ref, record=lambda url, name: record(name), expected_object=selected['sourceObject'])
    check(all(selected[k] == v for k, v in identity.items()) and all(index[k] == v for k, v in ref.items())
          and index['publicOnly'] is True and index['commit'] == index['version']['commit'] == commit
          and index['object'] == selected['sourceObject'] and index['previousCommit'] == previous
          and index.get('sourcePolicy') == selected.get('sourcePolicy')
          and not releases.source_metadata_issues(index['version'], selected), 'source snapshot identity mismatch')
    if 'release' in selected:
        release = record('release.json')
        check(release['draft'] is False and releases.release_identity(release) == selected['release'], 'stale release receipt')
    compare = record('compare.json')
    check(compare['base_commit']['sha'] == previous and len(compare['files']) < 300, 'stale compare receipt')
    indexed = {r['path'] for r in index['files']}
    check(indexed and len(indexed) == len(index['files']), 'empty or duplicate source index')
    check({'README.md','CHANGELOG.md','skills/paykit/SKILL.md', *(pkg+'/Cargo.toml' for pkg in preparer.PACKAGES)} <= indexed,
          'missing prepared source or package manifest in index')
    for row in index['files']:
        name = row['path']
        check(name in files and files[name] == row['sha256'] and type(row['bytes']) is int
              and (folder/name).stat().st_size == row['bytes']
              and row['url'] == f'{preparer.RAW}/{commit}/' + quote(name, safe='/'), f'stale indexed source: {name}')
    old = 'previous/paykit-lib/Cargo.toml'
    check(old in files and index['previousLibraryManifest'] == dict(commit=previous, path=old,
          url=f'{preparer.RAW}/{previous}/paykit-lib/Cargo.toml', sha256=files[old]), 'stale previous library manifest')

    observations = record('registry-observations.json')
    packages = index['version']['packages']
    check(set(packages) == set(preparer.PACKAGES) and len(observations) == len(packages), 'missing registry observations')
    for pkg, obs in zip(preparer.PACKAGES, observations):
        info = packages[pkg]
        cargo = tomllib.loads(body(pkg+'/Cargo.toml').decode())
        check(cargo['package']['name'] == pkg and cargo['package']['version'] == info['version'] and
              cargo['package']['rust-version'] == info['rustVersion'] and cargo.get('dependencies', {}) == info['dependencies'],
              f'registry metadata differs from package manifest: {pkg}')
        version = quote(info['version'], safe='')
        path = f'registry/{pkg}.body'
        check(obs['bodyPath'] == path and obs['url'] == f'https://crates.io/api/v1/crates/{pkg}/{version}'
              and type(obs['status']) is int and obs['status'] in (200, 404), f'wrong registry observation: {pkg}')
        raw = body(path)  # A 404 body need not be JSON or contain a checksum.
        published = obs['status'] == 200
        if published:
            registry = parse(raw)['version']
            check(registry['crate'] == pkg and registry['num'] == info['version'] and type(registry['yanked']) is bool
                  and registry['yanked'] is info['yanked'] and registry['checksum'] == info['checksum']
                  and repair.is_sha(info['checksum']), f'stale registry body: {pkg}')
            published = track != 'released' or not registry['yanked']
        else:
            check(not {'checksum','yanked'}.intersection(info), f'unavailable package has registry metadata: {pkg}')
        check(info['published'] is published and (track != 'released' or pkg != 'paykit-lib' or published),
              f'registry availability mismatch: {pkg}')
        reference = f'https://docs.rs/{pkg}/{version}/{pkg.replace("-", "_")}/' if published else None
        check(info.get('referenceUrl') == reference, f'registry reference mismatch: {pkg}')
        if track == 'released' and published:
            archive = f'registry/{pkg}.crate'
            check(obs['archivePath'] == archive and obs['archiveUrl'] == info['downloadUrl'] ==
                  f'https://static.crates.io/crates/{pkg}/{pkg}-{version}.crate', f'wrong registry archive: {pkg}')
            def source_at(name):
                check(name in indexed, f'packaged file not indexed: {name}')
                return body(name)
            verified = preparer.verify_published_package(pkg, info, commit, body(archive), source_at)
            check(encode(verified) == encode(info['verifiedSource']), f'stale package verification: {pkg}')
        else:
            check(not {'archivePath','archiveUrl'}.intersection(obs) and not {'downloadUrl','verifiedSource'}.intersection(info),
                  f'unexpected archive verification: {pkg}')
    return files


def source_handoff(a, gate, *, write=None):
    """Always verify the original plus any explicit, reservation-bound additions."""
    tracks = gate['refreshVersions']
    check(isinstance(tracks, list) and tracks and len(set(tracks)) == len(tracks) and set(tracks) <= set(repair.VERSIONS),
          'invalid source handoff tracks')
    policies = releases.configured_sources(parse(regular(a.root/'docs-generation.json')))
    latest = None
    for n in range(repair.MAX_REPAIRS + 1):
        suffix = f'-repair-{n}' if n else ''
        folder = a.work/f'sources{suffix}'
        path = a.work/f'source-handoff{suffix}.json'
        witness = path.with_suffix('.sha256')
        if n and n != write and not any(map(os.path.lexists, (folder, path, witness))):
            continue
        context = dict(work=str(a.work), root=str(a.root), sourceRoot=str(folder), gate=binding(a.work/'gate.json', a.work))
        if n:
            slot = a.work/f'review-repair-reservation-{n}.json'
            context['reservation'] = binding(slot, a.work)
        check(folder.resolve() == folder and {p.name for p in folder.iterdir()} == set(tracks), 'unexpected source inventory scope')
        if write == n:
            head, candidate, _ = repair.snapshot(a.root)
            check(gate['action'] == 'refresh_needed' and gate['head'] == head and not os.path.lexists(path)
                  and not os.path.lexists(witness), 'not a new pre-generation source handoff')
            if n:
                # Ask the existing validator to authenticate the actual ledger and slots;
                # before changing the rejected checkout, this exact candidate must be spent.
                decision = evaluate(a, dict(phase='early', processReviewRequired=False, reports=[], candidate=candidate), reserved=True)
                check(decision['repairsUsed'] == n and decision['reason'] == 'unchanged_or_previously_repaired_candidate'
                      and parse(regular(slot))['candidate'] == candidate, 'expected latest reserved candidate before regeneration')
            else:
                check(not any(a.work.glob('checkpoint-*')) and not any(a.work.glob('review-repair-reservation-*.json')),
                      'cannot create retrospective source handoff')
            sources = {}
            for track in tracks:
                selected = gate['selections'][track]
                if not n:
                    doc = regular(a.root/f'content/docs/{track}.json')
                    check(sha256(doc) == selected['documentationContentHash'] and parse(doc)['version']['commit'] ==
                          selected['documentationCommit'], 'source handoff must precede generation on the original gate document')
                sources[track] = prepared_sources(folder/track, track, policies[track], selected)
                if n:
                    old_root, _, prior = latest
                    old_index = parse(regular(old_root/track/'index.json'))
                    index = parse(regular(folder/track/'index.json'))
                    old_rows, rows = old_index.pop('files'), index.pop('files')
                    check(index == old_index and all(row in rows for row in old_rows) and all(
                          sources[track].get(k) == v for k,v in prior[track].items() if k != 'index.json') and
                          set(sources[track])-set(prior[track]) <= {r['path'] for r in rows},
                          'new repair evidence may add indexed files, not replace existing sources')
            saved(path, {**context, 'sources': sources})
            create(witness, sha256(regular(path)).encode())
        check(path.is_file() and witness.is_file() and regular(witness) == sha256(regular(path)).encode(),
              'missing or changed original source handoff')
        current = {track:inventory(folder/track) for track in tracks}
        check(load(path) == {**context, 'sources': current}, 'source inventory differs from pre-generation handoff')
        latest = folder, binding(path, a.work), current
    return latest


def validate_snapshot(a, gate, packet):
    captures = repair.bound_captures(gate, packet, a.work, 'readers')
    policies = releases.configured_sources(parse(regular(a.root/'docs-generation.json')))
    for track in gate['refreshVersions']:
        selected = gate['selections'][track]
        releases.validate_frozen(policies[track], selected, selected['sourceCommit'], require_object=True)
        paths = {k:Path(v['path']) for k,v in packet['captures'][track].items()}
        args = SimpleNamespace(candidate_root=a.root, site_root=a.root, document=a.root/f'content/docs/{track}.json',
                               inputs=paths['reader'], visual_inputs=paths['visual'], diagram_inputs=paths['diagram'])
        bundle = reader.verified_bundle(args, require_document_hash=True, expected_candidate=a.candidate)
        check(not releases.source_metadata_issues(parse(regular(args.document))['version'], selected),
              'candidate source identity mismatch')
        visual, _ = reader.verified_visual_bundle(args, bundle)
        diagram, _, _ = reader.verified_diagram_bundle(args, bundle, visual)
        check(captures[track] == dict(reader=bundle[0], visual=visual, diagram=diagram), 'capture changed')



def checkout_patch(root):
    # Use a temporary index to include nonignored new files without staging anything in S.
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, 'GIT_INDEX_FILE': str(Path(tmp)/'index')}
        def git(*args):
            return subprocess.check_output(['git', '-C', root, *args], env=env, timeout=60)
        git('read-tree', 'HEAD')
        git('add', '-A', '--', '.')
        return git('diff', '--cached', '--binary', '--full-index', '--no-renames', '--no-ext-diff', '--no-textconv', 'HEAD', '--')


def evaluate(a, packet, *, reserved=False):
    # Reuse the operative repair/journal checks. Never pass --initialize/--reserve/--admit-early.
    with tempfile.NamedTemporaryFile(dir=a.work) as f:
        f.write(encode(packet)); f.flush()
        p = subprocess.run([sys.executable, '-B', Path(repair.__file__).resolve(), '--root', a.root,
                            '--gate', a.work/'gate.json', '--journal', a.work/'review-repairs.jsonl', '--feedback', f.name],
                           capture_output=True, timeout=90)
    out = parse(p.stdout)
    check(p.returncode == 0, out.get('reason', 'repair validator failed'))
    check(out['reason'] != 'run_deadline_reached' and (reserved or out['reason'] != 'unchanged_or_previously_repaired_candidate'), out['reason'])
    return out


def inputs(a, packet_path):
    w = a.work
    head, candidate, _ = repair.snapshot(a.root)
    check(candidate == a.candidate, 'exact candidate fingerprint changed')
    gate = parse(regular(w/'gate.json'))
    check(gate.get('action') == 'refresh_needed' and head == gate.get('head'), 'not the original refresh baseline')
    check(isinstance(gate['refreshVersions'], list) and all(t in repair.VERSIONS for t in gate['refreshVersions']), 'invalid tracks')
    source_root, handoff, sources = source_handoff(a, gate)
    packet_binding = binding(packet_path, w)
    packet = parse(repair.read_evidence(packet_binding, w, 'QA packet'))
    check(packet['candidate'] == candidate and packet['phase'] == 'early'
          and set(packet['authorTaskIds']) == set(gate['refreshVersions'])
          and all(isinstance(s, str) and s.strip() and s == s.strip() for s in packet['authorTaskIds'].values())
          and sorted((r['track'], r['role'], r['status']) for r in packet['reports']) ==
              sorted((t, 'qa', 'pass') for t in gate['refreshVersions']), 'expected original QA-only packet and actual author IDs')
    # verify_qa checks the full typed QA result, browser stdout and its exact capture chain.
    capture_hashes = repair.bound_captures(gate, packet, w, 'readers')
    for row in packet['reports']:
        repair.verify_report(row, (row['track'],'qa'), row['findings'], capture_hashes, w, gate, a.root)
    validate_snapshot(a, gate, packet)
    frozen = {'work': str(w), 'root': str(a.root), 'head': head, 'candidate': candidate, 'qaPacket': packet_binding,
              'gate': binding(w/'gate.json', w), 'selections': gate['selections'], 'deadlineEpoch': gate['deadlineEpoch'],
              'repairFiles': [binding(p,w) for p in (w/'review-repairs.jsonl', w/'review-repairs-anchor.jsonl',
                                                      *sorted(w.glob('review-repair-reservation-*.json')))],
              'policy': {r: sha256(regular(a.root/f'automation/skills/{p}.md')) for r,p in POLICY.items()},
              'sourceRoot': str(source_root), 'sourceHandoff': handoff, 'sources': sources, 'captures': packet['captures']}
    return frozen, packet


def result_evidence(a, attempt, dispatch_binding, row_binding):
    """The coordinator authenticates a real join; never derive outcome from an absent report."""
    work = a.work
    dispatch = parse(repair.read_evidence(dispatch_binding, work, 'original dispatch record'))
    for key in ('candidate', 'track', 'role', 'reportPath'):
        check(dispatch.get(key) == attempt[key], 'dispatch is not for this exact attempt')
    identity = dispatch.get('taskId')
    check(isinstance(identity, str) and identity and identity.strip() == identity, 'missing actual dispatch identity')
    check(repair.read_evidence(dispatch.get('evidence'), work, 'original dispatch output'), 'empty dispatch evidence')
    path = Path(attempt['reportPath'])
    outcome = dispatch['outcome']
    check(outcome in ('pass', 'feedback', 'interrupted'), 'unknown dispatch outcome')
    row = None
    if outcome == 'interrupted':
        check(row_binding is None and dispatch['reportSha256'] is None and not os.path.lexists(path),
              'interruption must have no final report; never retry a rejection or an ambiguous output')
    else:
        report = binding(path, work)
        check(dispatch['reportSha256'] == report['sha256'], 'report differs from joined reviewer output')
        row = parse(repair.read_evidence(row_binding, work, 'feedback row'))
        check(all(row.get(k) == attempt[k] for k in ('candidate','track','role')) and row.get('status') == outcome
              and row.get('reviewerTaskId') == identity, 'wrong feedback row for this dispatch')
        source = row['receipt'] if row['role'] in repair.READERS else parse(
            repair.read_evidence(row['receipt'], work, 'early evidence wrapper'))['evidence']
        check(source == report, 'feedback must use the exact original report')
    return {'status': outcome, 'validation': 'interruption evidence' if row is None else 'feedback binding only',
            'taskId': identity, 'dispatch': dispatch_binding, 'dispatchEvidence': dispatch['evidence'],
            'reportSha256': dispatch['reportSha256'], 'rowBinding': row_binding, 'row': row}


def assignment(a, track, brief, manifest, frozen, *, first_dispatch=False):
    text = repair.read_evidence(brief, a.work, 'public review brief').decode()
    check(text.strip(), 'empty public review brief')
    rows = [] if manifest is None else parse(repair.read_evidence(manifest, a.work, 'attachment manifest'))
    check(isinstance(rows, list), 'expected list of public attachment bindings')
    for row in rows:
        check(isinstance(row, dict) and set(row) == {'path','sha256','bytes'} and type(row['bytes']) is int,
              'expected attachment path, SHA-256 and byte count')
        raw = repair.read_evidence(row, a.work, 'public review attachment')
        check(len(raw) == row['bytes'], 'stale attachment byte count')
    paths = {r['path'] for r in rows}
    check(len(paths) == len(rows), 'duplicate attachment path')
    assigned = {'brief': brief, 'attachmentManifest': manifest, 'attachments': rows}
    if not first_dispatch:
        # Re-authenticate sealed bytes above, not words against today's W filenames.
        return assigned

    # The manifest, not free-text instructions, supplies extra files to dispatch.
    # Permit literal references to already-bound local inputs; don't follow URLs,
    # resolve relative attachment names against cwd, or recursively open links.
    words = (s.strip('`\"\'()[]<>,;').removesuffix('.') for s in text.split())
    local_names = {p.name for p in a.work.iterdir() if p.is_file()}
    tokens = [s for s in words if s in local_names or re.search(r'[/\\]|\w\.[a-zA-Z]|\b(?:file|data|https?|ftp):', s, re.I)]
    if tokens:
        sources = Path(frozen['sourceRoot'])/track
        paths.update(str(sources/name) for name in frozen['sources'][track])
        paths.add(str(sources))
        for key, index in frozen['captures'][track].items():
            path = Path(index['path']); paths.add(str(path))
            data = parse(regular(path))
            if key == 'reader':
                names = [r[ext]['path'] for r in data['documents'] for ext in ('html','md')]
            elif key == 'visual':
                names = [r['file'] for r in data['screenshots']]
            else:
                names = [asset['file'] for r in data['diagrams'] for asset in r['assets'].values()]
            paths.update(str(path.parent/name) for name in names)
        checkout = {os.fsdecode(p) for p in repair.git(a.root, 'ls-files', '--cached', '--others', '--exclude-standard', '-z').split(b'\0') if p}
        for token in tokens:
            path = a.root/token
            check(token in paths or (path.is_relative_to(a.root) and str(path.relative_to(a.root)) in checkout
                  and path.resolve() == path and path.is_file()), 'unbound review input locator; use a local attachment manifest')
    return assigned


def check_report_format(original, corrected, urls):
    """Compare only. Never write these values out as a reviewer's report."""
    report = parse(original)
    def captured(value):
        route, separator, fragment = value.partition('#')
        return urls.get(route, route) + separator + fragment

    for finding in report['findings']:
        if isinstance(finding.get('url'), str):
            finding['url'] = captured(finding['url'])
    if report['perspective'] == 'newcomer':
        for journey in report['journeys']:
            for field in ('path', 'observations'):
                if isinstance(journey.get(field), str):
                    journey[field] = [journey[field]]  # one existing item, no new observation
            check(isinstance(journey['path'], list), 'expected original journey URL or list')
            journey['path'] = [captured(url) for url in journey['path']]
    check(encode(report) == encode(parse(corrected)), 'correction changes review content or is not a supported format change')


def format_correction(a, proposal, packet, state, ids, evidence):
    track, role = proposal['track'], proposal['role']
    roles = {s['role']:s for s in state if s['track'] == track}
    stage = roles[role]
    check(role in repair.READERS and stage['status'] == 'pass', 'expected a completed reader pass, not material feedback')
    original = Path(stage['reportPath'])
    corrected = original.with_name('report-corrected.json')
    report = binding(corrected, a.work)
    dispatch, refusal = proposal['dispatch'], proposal['refusal']
    join = parse(repair.read_evidence(dispatch, a.work, 'continuation dispatch'))
    failure = parse(repair.read_evidence(refusal, a.work, 'original validator refusal'))
    check(all(join.get(k) == stage[k] for k in ('candidate','track','role','taskId')) and join['outcome'] == 'pass'
          and (join['reportPath'], join['reportSha256']) == (report['path'], report['sha256']),
          'continuation must bind the same reviewer and its exact corrected output')
    handle = join.get('continuationId')
    check(isinstance(handle, str) and handle and handle.strip() == handle and handle not in ids,
          'expected a distinct actual same-reviewer continuation handle')
    raw_join = repair.read_evidence(join['evidence'], a.work, 'continuation join')
    other_records = (stage['dispatch'], stage['row']['receipt'], dispatch, refusal, report)
    check(raw_join and join['evidence']['sha256'] not in evidence | {b['sha256'] for b in other_records},
          'expected independent continuation evidence')

    indexes = packet['captures'][track]
    args = SimpleNamespace(inputs=Path(indexes['reader']['path']), visual_inputs=Path(indexes['visual']['path']),
                           diagram_inputs=Path(indexes['diagram']['path']), site_root=a.root,
                           document=a.root/f'content/docs/{track}.json', author_task_id=packet['authorTaskIds'][track],
                           factual_reviewer_task_id=roles['factual']['taskId'], report=original)
    for r in repair.READERS:
        prefix = r.replace('-', '_')
        setattr(args, prefix+'_report', Path(roles[r]['reportPath']))
        setattr(args, prefix+'_task_id', roles[r]['taskId'])
    validate = reader.validate if role == 'newcomer' else getattr(reader, 'validate_'+role.replace('-', '_'))
    try:
        validate(args)
    except ValueError as error:
        check(failure == {'action':'refused','detail':str(error)}, 'original validator refusal differs')
    else:
        raise ValueError('original report did not fail its validator')
    urls = {r['route']:r['url'] for r in parse(regular(args.inputs))['documents']}
    check_report_format(regular(original), regular(corrected), urls)
    args.report = corrected
    passed = validate(args)  # Identical validator, predecessors and IDs; only the report path differs.
    check(passed['action'] == 'pass' and passed['reviewerTaskId'] == stage['taskId'], 'corrected report did not validate')
    stage['correction'] = {**proposal, 'report':report, 'evidence':join['evidence'], 'continuationId':handle}
    return stage['correction']


def stages(a, cp, packet, frozen):
    # Each invocation reconstructs the state from the original private artifacts. Starts
    # and joins have distinct fixed create-only paths; no lease, automatic retry or worker.
    gate = parse(regular(a.work/'gate.json'))
    policy_edit = repair.snapshot(a.root)[2]
    pairs = [p for p in repair.expected_pairs(gate, 'readers', packet['processReviewRequired'] or policy_edit) if p[1] != 'qa']
    focus = (a.track, a.role)
    if a.action != 'status':
        check(focus in pairs, 'role is not required on this candidate')
    phase = a.phase if a.action == 'status' else 'readers' if a.role in repair.READERS else 'early'
    state, joins, pending_end = [], [], None
    ids = set(packet['authorTaskIds'].values())
    evidence = set()
    known_dirs = set()
    for track, role in pairs:
        row = dict(track=track, role=role, status='not_started', attempt=0)
        for n in (1, 2):
            directory = cp/f'{track}-{role}-{n}'
            if not os.path.lexists(directory):
                continue
            known_dirs.add(directory)
            check(directory.resolve() == directory and directory.is_dir() and
                  (n == 1 or row['status'] == 'interrupted'), 'unexpected/replaced reviewer attempt')
            attempt = load(directory/'start.json')
            assigned = assignment(a, track, attempt['brief'], attempt['attachmentManifest'], frozen)
            check(attempt == dict(candidate=a.candidate, track=track, role=role, attempt=n,
                                  reportPath=str(directory/'report.json'), **assigned), 'missing or wrong original attempt')
            row = {**attempt, 'status': 'pending'}
            final = directory/'result.json'
            if os.path.lexists(final):
                end = load(final)
                validated = result_evidence(a, attempt, end['dispatch'], end['rowBinding'])
                check(end == validated, 'original reviewer checkpoint changed')
            elif a.action == 'record' and (track,role) == focus:
                validated = result_evidence(a, attempt, binding(a.dispatch, a.work), binding(a.row, a.work) if a.row else None)
                pending_end = (final, validated)
            else:
                continue
            check(validated['taskId'] not in ids and validated['dispatchEvidence']['sha256'] not in evidence,
                  'reused reviewer identity or dispatch output')
            ids.add(validated['taskId']); evidence.add(validated['dispatchEvidence']['sha256'])
            row.update(validated)
            if validated['row'] is not None:
                joins.append(validated['row'])
        state.append(row)
    overlay = cp/'correction.json'
    has_overlay = os.path.lexists(overlay)
    check(set(cp.iterdir()) == {cp/'inputs.json', cp/'candidate.patch'} | known_dirs | ({overlay} if has_overlay else set()),
          'unexpected checkpoint entries')
    packet = {**packet, 'phase':phase, 'reports':packet['reports'] + [r for r in joins if phase == 'readers' or r['role'] not in repair.READERS]}
    if a.action == 'correct':
        check(not has_overlay, 'format correction already recorded')
        check(a.role in repair.READERS and evaluate(a, packet)['action'] == 'continue', 'expected complete passing readers feedback')
        # Seal the submission, not a pass. A refused continuation cannot be replaced.
        seal(cp, overlay, dict(track=a.track, role=a.role, dispatch=binding(a.dispatch, a.work), refusal=binding(a.refusal, a.work)))
    if has_overlay or a.action == 'correct':
        correction = format_correction(a, load(overlay), packet, state, ids, evidence)
        packet['reports'] = [{**r, 'receipt':correction['report']} if (r['track'], r['role']) ==
                             (correction['track'], correction['role']) else r for r in packet['reports']]
    decision = evaluate(a, packet)
    if a.action == 'correct':
        check(decision['action'] == 'continue', 'corrected feedback does not pass')
        return {'action':'corrected', **correction}
    if a.action == 'record':
        check(pending_end is not None, 'expected pending role; cannot overwrite a result')
        seal(cp, *pending_end)
        return {'action': 'recorded', 'status':pending_end[1]['status'], 'validation':'feedback binding only; final gates still required'}
    if a.action == 'begin':
        row = next(r for r in state if (r['track'],r['role']) == focus)
        check(decision['action'] == 'collect_feedback' and {'track':a.track, 'role':a.role} in decision['missing'],
              'stage is not missing or candidate not admitted')
        check(row['status'] in ('not_started','interrupted') and row['attempt'] < 2, 'not a new or explicitly interrupted role')
        check(sum(s['status'] == 'pending' for s in state) < 2, 'two workers already pending')
        n = row['attempt'] + 1
        manifest = binding(a.attachments, a.work) if a.attachments else None
        assigned = assignment(a, a.track, binding(a.brief, a.work), manifest, frozen, first_dispatch=n == 1)
        check(n == 1 or all(row[k] == v for k,v in assigned.items()), 'retry must use original brief and attachments')
        directory = cp/f'{a.track}-{a.role}-{n}'
        directory.mkdir(mode=0o700)
        attempt = dict(candidate=a.candidate, track=a.track, role=a.role, attempt=n, reportPath=str(directory/'report.json'), **assigned)
        seal(cp, directory/'start.json', attempt)
        return {'action':'begun', **attempt, 'deadlineEpoch':gate['deadlineEpoch']}
    return {'action':'status', 'stages':state, 'packet':packet, 'decision':decision,
            'validation':'feedback binding only; run all original final validators'}


def run(a):
    w = a.work
    check(a.root.is_absolute() and a.root.resolve() == a.root and w.is_absolute() and w.resolve() == w
          and w.is_dir() and w != a.root and w not in a.root.parents and a.root not in w.parents
          and not w.stat().st_mode & 0o077, 'expected distinct absolute checkout and private run directory')
    if a.action == 'seal-sources':
        folder, handoff, _ = source_handoff(a, parse(regular(w/'gate.json')), write=a.repair or 0)
        return {'action': 'sources_sealed', 'sourceRoot': str(folder), 'sourceHandoff': handoff}
    check(repair.is_sha(a.candidate), 'expected original candidate fingerprint')
    cp = w / ('checkpoint-'+a.candidate)
    check(cp.resolve() == cp, 'aliased checkpoint directory')
    if a.action == 'freeze':
        check(not os.path.lexists(cp) and not os.path.lexists(anchors(cp)), 'existing or partial checkpoint; never reinitialize')
        frozen, packet = inputs(a, a.packet)
        decision = evaluate(a, packet)
        check(decision['action'] == 'collect_feedback', 'QA not ready for checkpoint')
        patch = checkout_patch(a.root)
        check(repair.snapshot(a.root)[1] == a.candidate, 'candidate changed during freeze')
        cp.mkdir(mode=0o700)  # Partial/previous freezes are never overwritten.
        anchors(cp).mkdir(mode=0o700)
        create(cp/'candidate.patch', patch)
        seal(cp, cp/'inputs.json', {**frozen, 'patchSha256': sha256(patch)})
        return {'action': 'frozen', 'checkpoint': str(cp), 'candidate': a.candidate, 'head': frozen['head']}
    verify_seals(cp)
    original = load(cp/'inputs.json')
    current, packet = inputs(a, Path(original['qaPacket']['path']))
    check(original == {**current, 'patchSha256': sha256(regular(cp/'candidate.patch'))}, 'frozen checkpoint inputs changed')
    return stages(a, cp, packet, original)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('seal-sources', 'freeze', 'begin', 'record', 'correct', 'status'))
    for arg in ('root','work'):
        p.add_argument('--'+arg, type=Path, required=True)
    p.add_argument('--candidate')
    p.add_argument('--repair', type=int, choices=range(1, repair.MAX_REPAIRS + 1), help='Seal new public evidence for this reserved material repair')
    p.add_argument('--packet', type=Path)
    p.add_argument('--phase', choices=('early', 'readers'), default='early')
    p.add_argument('--track', choices=repair.VERSIONS)
    p.add_argument('--role', choices=POLICY)
    p.add_argument('--brief', type=Path, help='Exact public assignment text in W; required for begin and its retry')
    p.add_argument('--attachments', type=Path, help='Optional original JSON manifest of additional public input files in W')
    p.add_argument('--dispatch', type=Path)
    p.add_argument('--row', type=Path)
    p.add_argument('--refusal', type=Path, help='Original failing full reader validator output; only for correct')
    a = p.parse_args()
    try:
        check((a.action != 'seal-sources') == bool(a.candidate), 'use original candidate except for pre-generation source handoff')
        check(not a.repair or a.action == 'seal-sources', 'only seal-sources accepts a repair slot')
        check((a.action == 'freeze') == bool(a.packet), 'only freeze requires --packet')
        check((a.action in ('begin','record','correct')) == bool(a.track) == bool(a.role), 'expected track and role')
        check((a.action in ('record','correct')) == bool(a.dispatch) and (not a.row or a.action == 'record'), 'expected dispatch')
        check((a.action == 'correct') == bool(a.refusal), 'correct requires the original validator refusal')
        check((a.action == 'begin') == bool(a.brief), 'begin requires the original public role brief')
        check(not a.attachments or a.action == 'begin', 'only begin accepts an attachment manifest')
        # One coordinator serializes checkpoint writes, even when two workers finish together.
        fd = os.open(a.work, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            result = run(a)
        finally:
            os.close(fd)
        print(json.dumps(result))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError) as error:
        print(json.dumps({'action': 'refused', 'reason': str(error)}))
        raise SystemExit(1)


if __name__ == '__main__':
    main()
