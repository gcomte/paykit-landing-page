"""Exercise the shared repair admission loop with isolated Git/feedback fixtures."""
from hashlib import sha256
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / 'review_repair.py'
READERS = ('newcomer', 'editorial', 'security-privacy', 'failure-recovery', 'usability-accessibility', 'visual-design', 'diagram-review')
EARLY = ('factual', 'qa', 'process')


class ReviewRepairTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.w = Path(temp.name)
        self.site = self.w / 'site'
        self.site.mkdir()
        self.doc = self.site / 'draft.md'
        self.doc.write_text('Initial draft.\n')
        self.git('init', '-q')
        self.git('add', 'draft.md')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture baseline')
        self.start = (time.time() - 21600 + 600 if self._testMethodName == 'test_deadline_reserve_and_no_change_scope'
                      else time.time() - 1)
        changed = [] if self._testMethodName == 'test_real_process_edit_requires_process_review' else ['automation/WEEKLY.md']
        self.gate = self.w / 'gate.json'
        self.gate_data = {'action': 'refresh_needed', 'head': self.git('rev-parse', 'HEAD').strip(),
                          'startedEpoch': self.start, 'deadlineEpoch': self.start + 21600,
                          'refreshVersions': ['coming-soon'], 'processFilesChanged': changed,
                          'selections': {'coming-soon': {'sourceCommit': 'b' * 40}}}
        self.gate.write_text(json.dumps(self.gate_data))
        self.feedback = self.w / 'feedback.json'
        self.journal = self.w / 'review-repairs.jsonl'
        self.serial = 0
        self.early_packets = {}
        self.assertEqual(self.cli('--gate', self.gate, '--journal', self.journal, '--initialize')['action'], 'initialized')

    def binding(self, leaf, value):
        path = self.w / leaf
        data = value if isinstance(value, bytes) else json.dumps(value).encode()
        with path.open('xb') as out:
            out.write(data)
        return {'path': str(path), 'sha256': sha256(data).hexdigest()}

    def reserved(self):
        return len(self.journal.read_text().splitlines()) - 1

    def git(self, *args):
        return subprocess.check_output(['git', '-C', self.site, *args], text=True, timeout=10)

    def cli(self, *args, ok=True):
        proc = subprocess.run([sys.executable, '-B', SCRIPT, '--root', self.site, *args], capture_output=True, text=True, timeout=14)
        self.assertEqual(proc.returncode, 0 if ok else 1, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def fingerprint(self):
        return self.cli('--fingerprint')['candidate']

    def qa_result(self, candidate, version, verdict, captures):
        # Protocol fixture only: no browser, listener or production QA is run here.
        result = {'kind': 'paykit-weekly-qa-v1', 'candidate': candidate, 'track': [version],
                  'status': 'pass' if verdict == 'pass' else 'fail', 'issue': None}
        if verdict != 'pass':
            return {**result, 'rows': [{'check': 'npm-test', 'argv': ['npm', 'test'], 'exit': 1}]}
        base = 'http://127.0.0.1:34567'
        commands = {
            'python': ['python', '-B', '-m', 'unittest', '-v', 'test_release_source', 'test_check_source',
                       'test_weekly_check', 'test_newcomer_review', 'test_prepare_development', 'test_refresh_page',
                       'test_refresh_development', 'test_refresh_glossary', 'test_refresh_resources',
                       'test_footer_generation_date', 'test_review_checkpoint', 'test_checkpoint_handoff',
                       'test_review_repair', 'test_demo_locks'],
            'npm-test': ['npm', 'test'], 'typecheck': ['npm', 'run', 'typecheck'], 'build': ['npm', 'run', 'build'],
            'fingerprint-after-build': ['python', '-B', 'automation/review_repair.py', '--root', str(self.site), '--fingerprint'],
            'capture-' + version: ['python', '-B', 'automation/newcomer_review.py', 'capture', '--version', version,
                                   '--base-url', base],
            'verify-capture-' + version: ['python', '-B', 'automation/newcomer_review.py', 'verify-capture',
                                          '--inputs', captures['reader']['path']],
            'visual-' + version: ['node', 'automation/capture-visual-review.mjs', captures['reader']['path'],
                                   str(self.w / 'visual'), '--with-diagram-observations'],
            'diagram-' + version: ['python', '-B', 'automation/newcomer_review.py', 'capture-diagram-review',
                                   '--inputs', captures['reader']['path'], '--visual-inputs', captures['visual']['path']],
        }
        docs = 'tests/browser/docs.spec.ts'
        search = 'tests/browser/docs-search.spec.ts'
        specs = [docs] + [f'tests/browser/{name}.spec.ts' for name in (
            'docs-footer', 'docs-glossary', 'docs-homepage-markdown', 'docs-llms', 'docs-resources', 'docs-search', 'landing-docs')]
        browser_argv = ['node', 'node_modules/@playwright/test/cli.js', 'test', '--output', str(self.w / 'browser'), *specs]
        commands['browser-list'] = [*browser_argv, '--list']
        commands['browser'] = [*browser_argv, '--reporter=list,json']
        commands['final-fingerprint'] = commands['fingerprint-after-build']
        rows = [{'check': check, 'argv': argv, 'exit': 0} for check, argv in commands.items()]
        by_name = {row['check']: row for row in rows}
        for check in ('fingerprint-after-build', 'final-fingerprint'):
            by_name[check]['candidate'] = candidate
        cases = [f'{spec}:7:5 › Other passing fixture case' for spec in specs]
        cases += [f'tests/browser/docs-footer.spec.ts:14:3 › native {device} sidebar footer shows coverage and Pubky credit once'
                  for device in ('desktop', 'phone')]
        cases += [f'{search}:5:5 › {track} {device} search covers both tracks by default'
                  for track in ('released', 'coming-soon') for device in ('desktop', 'phone')]
        cases += [f'{search}:70:5 › search endpoint rejects bad input and has no GET query interface',
                  f'{search}:87:5 › handled search failure is generic and recoverable']
        cases += [f'{docs}:305:7 › {track}: reach the Point of Sale example with only the keyboard at phone width'
                  for track in ('released', 'coming-soon')]
        cases += [f'{docs}:334:5 › Coming soon Point of Sale puts the prerequisites link before the checklist in both formats',
                  f'{docs}:372:5 › Coming soon Point of Sale visually indents soft wraps without touching shell command bytes']
        browser = {'candidate': candidate, 'planned': len(cases), 'passed': len(cases), 'identities': cases}
        files = {}
        for case in cases:
            location, title = case.split(' › ', 1)
            file, line, col = location.removeprefix('tests/browser/').split(':')
            spec = dict(file=file, line=int(line), column=int(col), title=title, ok=True,
                        tests=[dict(status='expected', expectedStatus='passed', results=[{'status':'passed'}])])
            files.setdefault(file, []).append(spec)
        list_out = ('Listing tests:\n' + '\n'.join('  ' + c.removeprefix('tests/browser/') for c in cases)
                    + f'\nTotal: {len(cases)} tests in {len(files)} files\n').encode()
        run_out = json.dumps({'suites':[{'title':f, 'specs':s} for f,s in files.items()], 'errors':[],
                              'stats':dict(expected=len(cases), skipped=0, unexpected=0, flaky=0)}, indent=2).encode()
        for check, key, body in (('browser-list', 'rawList', list_out), ('browser', 'rawRun', run_out)):
            browser[key] = self.binding(f'{check}-{self.serial}.out', body)
            by_name[check].update(baseUrl=base, stdout=browser[key]['path'])
        server = {'group': 123, 'port': 34567, 'buildID': 'fixture-build', 'finalBuildID': 'fixture-build',
                  'launcherStartTicks': '500', 'listener': {'host': '127.0.0.1', 'pid': 123, 'startTicks': '500',
                                                            'socketInode': '12345', 'cwd': str(self.site)},
                  'manifestSha256': 'c' * 64, 'servedManifestSha256': 'c' * 64,
                  'css': '/_next/static/chunks/fixture.css', 'cssSha256': 'd' * 64, 'servedCssSha256': 'd' * 64}
        return {**result, 'rows': rows, 'checks': {'server': server}, 'browser': browser,
                'preview': {version: captures}, 'cleanup': {'group': 123, 'port': 34567,
                                                            'groupReaped': True, 'portClosed': True}}

    def reports(self, phase, overrides=None, *, drop=(), version='coming-soon', auto_admit=True):
        candidate = self.fingerprint()
        self.serial += 1
        capture = self.binding(f'capture-{self.serial}.json', {'kind': 'rendered-public-reader-input', 'version': version,
                               'versionMetadata': {'commit': 'b' * 40}, 'candidateSha256': candidate,
                                'entryUrl': 'http://127.0.0.1:34567/docs'})
        visual = self.binding(f'visual-{self.serial}.json', {'kind': 'rendered-public-visual-input',
                              'inputManifestSha256': capture['sha256']})
        diagram = self.binding(f'diagram-{self.serial}.json', {'kind': 'rendered-public-diagram-input',
                               'inputManifestSha256': capture['sha256'], 'visualManifestSha256': visual['sha256'],
                               'sourceCommit': 'b' * 40})
        rows = []
        for role in EARLY if phase == 'early' else EARLY + READERS:
            if role in drop:
                continue
            notes = (overrides or {}).get(role, [])
            material = any(note['blocking'] for note in notes)
            verdict = 'feedback' if material else 'pass'
            original = {'inputManifestSha256': capture['sha256'], 'passed': not material,
                        'findings': notes, 'reviewerTaskId': 'synthetic-' + role,
                        'perspective': 'diagram-accuracy-usefulness' if role == 'diagram-review' else role,
                        'execution': 'reading-only',
                        'visualManifestSha256': visual['sha256'], 'diagramManifestSha256': diagram['sha256']}
            if role in EARLY:
                data = (self.qa_result(candidate, version, verdict, {'reader': capture, 'visual': visual, 'diagram': diagram})
                        if role == 'qa' else {'synthetic': verdict})
                raw = self.binding(f'raw-{role}-{self.serial}.json', data)
                original = {'kind': 'paykit-early-evidence-v1', 'candidate': candidate, 'track': version,
                            'role': role, 'status': verdict, 'evidence': raw, 'findings': notes}
            receipt = self.binding(f'{role}-{self.serial}.json', original)
            rows.append({'candidate': candidate, 'track': version, 'role': role, 'status': verdict,
                         'findings': notes, 'receipt': receipt})
            if role in READERS:
                rows[-1]['reviewerTaskId'] = original['reviewerTaskId']
        if phase == 'readers' and auto_admit and not any(role in (overrides or {}) for role in EARLY):
            if candidate not in self.early_packets:
                early = {'phase': 'early', 'candidate': candidate, 'processReviewRequired': True,
                         'reports': [row for row in rows if row['role'] in EARLY]}
                self.assertTrue(self.run_plan(early, admit=True)['admitted'])
                self.early_packets[candidate] = early['reports']
            rows = self.early_packets[candidate] + [row for row in rows if row['role'] in READERS]
        return {'phase': phase, 'candidate': candidate, 'processReviewRequired': True, 'reports': rows,
                'captures': {version: {'reader': capture, 'visual': visual, 'diagram': diagram}}}

    def run_plan(self, packet, reserve=False, ok=True, admit=False):
        self.feedback.write_text(json.dumps(packet))
        flags = ('--reserve',) if reserve else ('--admit-early',) if admit else ()
        return self.cli('--gate', self.gate, '--feedback', self.feedback, '--journal', self.journal, *flags, ok=ok)

    def note(self, key, blocking=True):
        return {'key': key, 'blocking': blocking, 'location': '/docs/coming-soon/boundaries#test',
                'recommendation': 'Synthetic grounded change for the test.'}

    def test_early_repair_leaves_room_for_an_independent_reader_batch(self):
        one = self.run_plan(self.reports('early', {'factual': [self.note('fact')]}), reserve=True)
        self.assertEqual((one['action'], one['repairsUsed'], one['reserved']), ('repair', 1, True))
        old = self.run_plan(self.reports('early'), reserve=True)
        self.assertEqual(old['reason'], 'unchanged_or_previously_repaired_candidate')
        self.doc.write_text('Draft with verified factual repair.\n')
        self.assertEqual(self.run_plan(self.reports('early'))['reason'], 'ready_for_reader_feedback')
        findings = {'editorial': [self.note('storage-scope'), self.note('minor-style', False)],
                    'failure-recovery': [self.note('request-id')], 'diagram-review': [self.note('storage-scope', False)]}
        withheld = self.run_plan(self.reports('readers', findings, drop=('visual-design',)), reserve=True)
        self.assertEqual(withheld['action'], 'collect_feedback')
        self.assertEqual(withheld['missing'], [{'track': 'coming-soon', 'role': 'visual-design'}])
        self.assertEqual(self.reserved(), 1)
        two = self.run_plan(self.reports('readers', findings), reserve=True)
        self.assertEqual((two['action'], two['repairsUsed'], two['reserved']), ('repair', 2, True))
        self.assertEqual([x['key'] for x in two['material']], ['coming-soon:request-id', 'coming-soon:storage-scope'])
        self.assertEqual(len(two['material'][1]['sources']), 1)
        self.assertEqual([x['key'] for x in two['backlog']], ['coming-soon:minor-style', 'coming-soon:storage-scope'])
        self.doc.write_text('Final draft with verified reader repairs.\n')
        fixed = self.run_plan(self.reports('readers', {'editorial': [self.note('minor-style', False)]}), reserve=True)
        self.assertEqual((fixed['action'], fixed['reason']), ('continue', 'run_all_final_publication_gates'))
        self.assertNotIn('reserved', fixed)
        self.assertEqual(self.reserved(), 2)

    def test_improving_factual_draft_can_get_one_more_repair_and_keep_reader_slot(self):
        wallet = self.note('wallet-uses-shared-storage-requires-key')
        pos = self.note('pos-needs-payment-requests')
        one = self.run_plan(self.reports('early', {'factual': [wallet, pos, self.note('publish-order')]}), reserve=True)
        self.assertEqual((one['action'], one['repairsUsed'], one['reserved']), ('repair', 1, True))
        self.doc.write_text('First draft corrects publication order.\n')
        two = self.run_plan(self.reports('early', {'factual': [wallet, pos]}), reserve=True)
        self.assertEqual((two['action'], two['repairsUsed'], two['reserved']), ('repair', 2, True))
        self.doc.write_text('Second draft corrects both SDK prerequisites.\n')
        stop = self.run_plan(self.reports('early', {'factual': [self.note('still-missing-fact')]}), reserve=True)
        self.assertEqual(stop['reason'], 'last_repair_reserved_for_reader_feedback')
        self.assertEqual(self.reserved(), 2)
        self.assertEqual(self.run_plan(self.reports('early'))['reason'], 'ready_for_reader_feedback')
        third = self.run_plan(self.reports('readers', {'editorial': [self.note('reader-clarity')]}), reserve=True)
        self.assertEqual((third['action'], third['repairsUsed'], third['reserved']), ('repair', 3, True))
        self.doc.write_text('Final draft corrects the reader finding.\n')
        self.assertEqual(self.run_plan(self.reports('readers', {'editorial': [self.note('new-issue')]}), reserve=True)['reason'],
                         'repair_limit_reached')
        self.assertEqual(self.run_plan(self.reports('readers'))['reason'], 'run_all_final_publication_gates')
        self.assertEqual(self.reserved(), 3)

    def test_unchanged_factual_blocker_cannot_use_an_extra_early_round(self):
        finding = {'factual': [self.note('wallet-needs-key')]}
        self.assertTrue(self.run_plan(self.reports('early', finding), reserve=True)['reserved'])
        self.doc.write_text('Different draft with the same missing prerequisite.\n')
        result = self.run_plan(self.reports('early', finding), reserve=True)
        self.assertEqual(result['reason'], 'no_previously_addressed_material_issue_cleared')
        self.assertEqual(self.reserved(), 1)

    def test_reader_feedback_cannot_unlock_extra_early_round(self):
        self.assertTrue(self.run_plan(self.reports('readers', {'editorial': [self.note('scope')]}), reserve=True)['reserved'])
        self.doc.write_text('Reader correction reveals an early issue.\n')
        result = self.run_plan(self.reports('early', {'factual': [self.note('new-fact')]}), reserve=True)
        self.assertEqual(result['reason'], 'early_repair_after_reader_feedback_not_allowed')
        self.assertEqual(self.reserved(), 1)

    def test_every_reader_can_contribute_material_feedback(self):
        changes = {role: [self.note('material-' + role)] for role in READERS}
        data = self.run_plan(self.reports('readers', changes))
        self.assertEqual(data['action'], 'repair')
        self.assertEqual({x['sources'][0]['role'] for x in data['material']}, set(READERS))
        self.assertEqual(self.reserved(), 0)
        all_minor = {role: [self.note('minor-' + role, False)] for role in READERS}
        data = self.run_plan(self.reports('readers', all_minor))
        self.assertEqual(data['action'], 'continue')
        self.assertEqual(len(data['backlog']), len(READERS))
        self.assertEqual(self.reserved(), 0)

    def test_same_material_issue_with_unrelated_edit_is_not_progress(self):
        finding = {'editorial': [self.note('scope')]}
        self.assertTrue(self.run_plan(self.reports('readers', finding), reserve=True)['reserved'])
        self.doc.write_text('Unrelated minor wording change.\n')
        held = self.run_plan(self.reports('readers', finding), reserve=True)
        self.assertEqual(held['reason'], 'no_previously_addressed_material_issue_cleared')
        self.assertEqual(self.reserved(), 1)

    def test_no_retry_after_shared_round_limit(self):
        self.run_plan(self.reports('readers', {'editorial': [self.note('one')]}), reserve=True)
        self.doc.write_text('Fix one applied.\n')
        self.run_plan(self.reports('readers', {'editorial': [self.note('two')]}), reserve=True)
        self.doc.write_text('Fix two applied.\n')
        self.assertEqual(self.run_plan(self.reports('readers', {'editorial': [self.note('three')]}), reserve=True)['reason'],
                         'repair_limit_reached')

    def test_unavailable_evidence_and_early_blockers_do_not_promote(self):
        p = self.reports('readers')
        p['reports'][-1]['status'] = 'unavailable'
        self.assertEqual(self.run_plan(p)['reason'], 'required_evidence_unavailable')
        p = self.reports('readers', {'factual': [self.note('unsafe-content')]})
        self.assertEqual(self.run_plan(p)['reason'], 'earlier_candidate_not_reviewable')
        self.assertEqual(self.reserved(), 0)

    def test_stale_downgraded_duplicate_or_cross_run_evidence_refused(self):
        p = self.reports('readers')
        p['reports'][-1]['candidate'] = 'b' * 64
        self.assertEqual(self.run_plan(p, ok=False)['action'], 'error')
        p = self.reports('readers', {'editorial': [self.note('wrong')]})
        next(q for q in p['reports'] if q['role'] == 'editorial')['status'] = 'pass'
        self.assertEqual(self.run_plan(p, ok=False)['action'], 'error')
        p = self.reports('readers')
        p['reports'].append(dict(p['reports'][0]))
        self.assertEqual(self.run_plan(p, ok=False)['action'], 'error')
        self.run_plan(self.reports('readers', {'editorial': [self.note('one')]}), reserve=True)
        self.gate.write_text(json.dumps(self.gate_data, indent=2))
        self.doc.write_text('Different bytes.\n')
        self.assertEqual(self.run_plan(self.reports('readers', auto_admit=False), ok=False)['action'], 'error')

    def test_deadline_reserve_and_no_change_scope(self):
        held = self.run_plan(self.reports('readers', {'editorial': [self.note('one')]}), reserve=True)
        self.assertEqual(held['reason'], 'insufficient_repair_time_before_final_checks')
        self.assertEqual(self.reserved(), 0)
        self.gate_data['action'] = 'skip'
        self.gate.write_text(json.dumps(self.gate_data))
        self.assertEqual(self.run_plan(self.reports('early'), ok=False)['action'], 'error')

    def test_fingerprint_uses_bytes_not_mtime_or_capture_receipt(self):
        prior = self.fingerprint()
        self.doc.touch()
        (self.w / 'capture-from-new-port.json').write_text('{"port":42}\n')
        self.assertEqual(self.fingerprint(), prior)
        self.doc.write_text('Materially different draft.\n')
        self.assertNotEqual(self.fingerprint(), prior)


    def test_no_progress_across_early_and_reader_phases(self):
        self.run_plan(self.reports('early', {'factual': [self.note('scope')]}), reserve=True)
        self.doc.write_text('Changed bytes, original scope problem still present.\n')
        self.assertEqual(self.run_plan(self.reports('early'))['action'], 'continue')
        result = self.run_plan(self.reports('readers', {'editorial': [self.note('scope')]}), reserve=True)
        self.assertEqual(result['reason'], 'no_previously_addressed_material_issue_cleared')
        self.assertEqual(self.reserved(), 1)

    def test_journal_cannot_be_replaced_truncated_or_reinitialized(self):
        header = self.journal.read_text()
        self.run_plan(self.reports('early', {'qa': [self.note('one')]}), reserve=True)
        self.doc.write_text('New revision.\n')
        packet = self.reports('early')
        self.feedback.write_text(json.dumps(packet))
        alternate = self.w / 'another-journal.jsonl'
        self.assertEqual(self.cli('--gate', self.gate, '--feedback', self.feedback, '--journal', alternate, ok=False)['action'], 'error')
        self.journal.write_text(header)
        self.assertIn('rollback disagrees', self.run_plan(packet, ok=False)['reason'])
        self.journal.unlink()
        self.assertEqual(self.run_plan(packet, reserve=True, ok=False)['action'], 'error')
        self.assertEqual(self.cli('--gate', self.gate, '--journal', self.journal, '--initialize', ok=False)['action'], 'error')

    def test_mixed_captures_and_changed_or_downgraded_report_bytes_refused(self):
        packet = self.reports('readers', {'editorial': [self.note('scope')]})
        original = next(x for x in packet['reports'] if x['role'] == 'editorial')
        data = json.loads(Path(original['receipt']['path']).read_bytes())
        other = self.binding('other-editor.json', {**data, 'inputManifestSha256': 'f' * 64})
        before = original['receipt']
        original['receipt'] = other
        self.assertIn('not bound to this capture', self.run_plan(packet, ok=False)['reason'])
        original['receipt'] = before
        original['findings'][0]['recommendation'] = 'Changed recommendation in projection only.'
        self.assertIn('differs from original', self.run_plan(packet, ok=False)['reason'])
        Path(before['path']).write_text('{}')
        self.assertIn('stale original review', self.run_plan(packet, ok=False)['reason'])

    def test_real_process_edit_requires_process_review(self):
        packet = self.reports('early', drop=('process',))
        packet['processReviewRequired'] = False
        self.assertEqual(self.run_plan(packet)['action'], 'continue')
        (self.site / 'automation').mkdir()
        (self.site / 'automation' / 'helper.py').write_text('# New fixture process input.\n')
        packet = self.reports('early', drop=('process',))
        packet['processReviewRequired'] = False
        self.assertEqual(self.run_plan(packet)['missing'], [{'track': 'coming-soon', 'role': 'process'}])


    def test_early_admission_has_exact_candidate_and_verdict_bindings(self):
        reader = self.reports('readers', auto_admit=False)
        self.assertIn('missing or mismatched early admission', self.run_plan(reader, ok=False)['reason'])
        early = self.reports('early')
        row = early['reports'][0]
        real = json.loads(Path(row['receipt']['path']).read_bytes())
        row['receipt'] = self.binding('stale-early-report.json', {**real, 'candidate': 'd' * 64})
        self.assertIn('early evidence verdict is not bound', self.run_plan(early, admit=True, ok=False)['reason'])
        early = self.reports('early')
        row = early['reports'][1]
        real = json.loads(Path(row['receipt']['path']).read_bytes())
        row['receipt'] = self.binding('failed-qa-report.json', {**real, 'status': 'feedback'})
        self.assertIn('early evidence verdict is not bound', self.run_plan(early, admit=True, ok=False)['reason'])
        self.assertEqual(self.reserved(), 0)

    def test_browser_readback_accepts_list_summary_after_json_and_rejects_bad_evidence(self):
        sys.path.insert(0, str(SCRIPT.parent))
        try:
            from browser_readback import reconcile
        finally:
            sys.path.pop(0)
        loc = 'docs.spec.ts:1:2 › prose stays visible'
        listing = ('Listing tests:\n  ' + loc + '\nTotal: 1 test in 1 file\n').encode()
        case = {'file': 'docs.spec.ts', 'line': 1, 'column': 2, 'title': 'prose stays visible', 'ok': True,
                'tests': [{'status': 'expected', 'expectedStatus': 'passed', 'results': [{'status': 'passed'}]}]}
        report = {'suites': [{'title': 'docs.spec.ts', 'specs': [case]}], 'errors': [],
                  'stats': {'expected': 1, 'flaky': 0, 'unexpected': 0, 'skipped': 0}}
        def log(trailer='  1 passed (1.2s)'):
            return ('Running 1 test using 1 worker\n\n' + json.dumps(report, indent=2) + '\n' + trailer + '\n').encode()
        for suffix in ('  1 passed (1.2s)', ''):
            self.assertEqual(reconcile(listing, log(suffix)), ['tests/browser/' + loc])
        for wrong in ('  2 passed (1.2s)', 'second report', '{}'):
            with self.assertRaises(ValueError):
                reconcile(listing, log(wrong))
        with self.assertRaises(ValueError):
            reconcile(listing.replace(b'1 test in', b'2 tests in'), log())
        with self.assertRaises(ValueError):
            reconcile(listing.replace(b'prose stays visible', b'other'), log())
        case['tests'][0]['results'][0]['status'] = 'skipped'
        with self.assertRaises(ValueError):
            reconcile(listing, log())

    def test_early_admission_accepts_a_complete_passing_typed_qa_receipt(self):
        packet = self.reports('early')
        row = next(r for r in packet['reports'] if r['role'] == 'qa')
        wrapper = json.loads(Path(row['receipt']['path']).read_bytes())
        raw = json.loads(Path(wrapper['evidence']['path']).read_bytes())
        argv = next(r['argv'] for r in raw['rows'] if r['check'] == 'python')
        self.assertIn('`PYTHONPATH=automation/tests ' + ' '.join(argv) + '`', (SCRIPT.parent / 'WEEKLY.md').read_text())
        result = self.run_plan(packet, admit=True)
        self.assertEqual((result['action'], result['admitted']), ('continue', True))
        self.assertEqual(result['candidate'], packet['candidate'])
        self.assertEqual(self.reserved(), 0)

    def test_early_admission_refuses_bad_raw_qa_even_under_correct_hashes(self):
        for fault, reason in (
            ('untyped', 'QA receipt'), ('stale', 'QA receipt'), ('wrong-track', 'QA receipt'),
            ('incomplete', 'QA exit records'), ('nonzero', 'QA exit records'), ('boolean-exit', 'QA exit records'),
            ('missing-retry-suite', 'canonical checks'),
            ('missing-handoff-suite', 'canonical checks'),
            ('missing-repair-suite', 'canonical checks'), ('missing-demo-locks-suite', 'canonical checks'),
            ('stale-build-fingerprint', 'QA candidate fingerprint'), ('wrong-listener', 'QA listener/build'),
            ('different-build', 'QA listener/build'), ('css-mismatch', 'QA listener/build'),
            ('wrong-browser-origin', 'QA browser command'), ('missing-spec', 'QA browser command'),
            ('misreported-case', 'raw browser output'), ('wrong-browser-count', 'QA browser inventory'), ('missing-phone-case', 'QA browser case'),
            ('missing-search-case', 'QA browser search case'),
            ('missing-footer-drawer-case', 'QA browser sidebar footer case'),
            ('wrong-cleanup', 'QA cleanup'), ('missing-visual-capture', 'capture chain'),
        ):
            with self.subTest(fault=fault):
                self.doc.write_text(f'Independent QA fixture: {fault}\n')
                packet = self.reports('early')
                row = next(row for row in packet['reports'] if row['role'] == 'qa')
                wrapper = json.loads(Path(row['receipt']['path']).read_bytes())
                raw = json.loads(Path(wrapper['evidence']['path']).read_bytes())
                checks = {row['check']: row for row in raw['rows']}
                server = raw['checks']['server']
                if fault == 'untyped':
                    del raw['kind']
                elif fault == 'stale':
                    raw['candidate'] = 'e' * 64
                elif fault == 'wrong-track':
                    raw['track'] = ['released']
                elif fault == 'incomplete':
                    raw['rows'].remove(checks['build'])
                elif fault == 'missing-retry-suite':
                    checks['python']['argv'].remove('test_review_checkpoint')
                elif fault == 'missing-handoff-suite':
                    checks['python']['argv'].remove('test_checkpoint_handoff')
                elif fault == 'missing-repair-suite':
                    checks['python']['argv'].remove('test_review_repair')
                elif fault == 'missing-demo-locks-suite':
                    checks['python']['argv'].remove('test_demo_locks')
                elif fault in ('nonzero', 'boolean-exit'):
                    checks['build']['exit'] = 1 if fault == 'nonzero' else False
                elif fault == 'stale-build-fingerprint':
                    checks['fingerprint-after-build']['candidate'] = 'e' * 64
                elif fault == 'wrong-listener':
                    server['listener']['host'] = '0.0.0.0'
                elif fault == 'different-build':
                    server['finalBuildID'] = 'other-build'
                elif fault == 'css-mismatch':
                    server['servedCssSha256'] = 'e' * 64
                elif fault == 'wrong-browser-origin':
                    checks['browser']['baseUrl'] = 'http://127.0.0.1:34568'
                elif fault == 'missing-spec':
                    checks['browser']['argv'].remove('tests/browser/docs-footer.spec.ts')
                elif fault == 'misreported-case':
                    raw['browser']['identities'][0] += ' not in raw stdout'
                elif fault == 'wrong-browser-count':
                    raw['browser']['passed'] -= 1
                elif fault == 'missing-phone-case':
                    raw['browser']['identities'][-1] = 'tests/browser/docs.spec.ts:372:5 › Other phone case'
                elif fault == 'missing-search-case':
                    raw['browser']['identities'] = [s.replace('released phone search covers both tracks by default',
                                                             'Other search case') for s in raw['browser']['identities']]
                elif fault == 'missing-footer-drawer-case':
                    raw['browser']['identities'] = [s.replace('native phone sidebar footer shows coverage and Pubky credit once',
                                                             'Other footer case') for s in raw['browser']['identities']]
                elif fault == 'wrong-cleanup':
                    raw['cleanup']['portClosed'] = False
                elif fault == 'missing-visual-capture':
                    del raw['preview']['coming-soon']['visual']
                wrapper['evidence'] = self.binding(f'fault-{fault}-raw.json', raw)
                row['receipt'] = self.binding(f'fault-{fault}-wrapper.json', wrapper)
                result = self.run_plan(packet, admit=True, ok=False)
                self.assertEqual(result['action'], 'error')
                self.assertIn(reason, result['reason'])
                self.assertFalse((self.w / f"early-admission-{packet['candidate']}.json").exists())
                self.assertEqual(self.reserved(), 0)

    def test_old_capture_cannot_be_relabeled_after_edit(self):
        prior = self.reports('readers')
        self.doc.write_text('Changed but same documented source.\n')
        current = self.reports('readers')
        current['captures'] = prior['captures']
        self.assertIn('not for the exact candidate', self.run_plan(current, ok=False)['reason'])
        current = self.reports('readers')
        current['captures']['coming-soon']['visual'] = prior['captures']['coming-soon']['visual']
        self.assertIn('visual capture is not bound', self.run_plan(current, ok=False)['reason'])

    def test_journal_inode_and_anchor_prevent_coordinated_partial_rollback(self):
        pristine = self.journal.read_bytes()
        self.run_plan(self.reports('early', {'qa': [self.note('one')]}), reserve=True)
        original = self.w / 'original-journal'
        self.journal.rename(original)
        self.journal.write_bytes(original.read_bytes())
        self.doc.write_text('Different draft.\n')
        after = self.reports('early')
        self.assertIn('replacement or rollback', self.run_plan(after, ok=False)['reason'])
        original.replace(self.journal)
        self.journal.write_bytes(pristine)
        (self.w / 'review-repair-reservation-1.json').unlink()
        self.assertIn('replacement or rollback', self.run_plan(after, ok=False)['reason'])


    def test_unterminated_parseable_journal_or_anchor_never_reserves(self):
        packet = self.reports('early', {'qa': [self.note('one')]})
        anchor = self.w / 'review-repairs-anchor.jsonl'
        for path, name in ((self.journal, 'repair journal'), (anchor, 'repair anchor')):
            with self.subTest(name=name):
                raw = path.read_bytes()
                self.assertTrue(raw.endswith(b'\n'))
                path.write_bytes(raw[:-1])
                result = self.run_plan(packet, reserve=True, ok=False)
                self.assertIn(f'incomplete {name} record delimiter', result['reason'])
                self.assertNotIn('reserved', result)
                self.assertEqual(path.read_bytes(), raw[:-1])
                self.assertFalse((self.w / 'review-repair-reservation-1.json').exists())
                path.write_bytes(raw)
        self.assertTrue(self.run_plan(packet, reserve=True)['reserved'])

    def test_one_receipt_or_dispatch_id_cannot_supply_two_reader_roles(self):
        packet = self.reports('readers', {'editorial': [self.note('actual-finding')]})
        first = next(row for row in packet['reports'] if row['role'] == 'newcomer')
        second = next(row for row in packet['reports'] if row['role'] == 'security-privacy')
        original_second = json.loads(Path(second['receipt']['path']).read_bytes())
        second['receipt'] = first['receipt']
        second['reviewerTaskId'] = first['reviewerTaskId']
        reused = self.run_plan(packet, reserve=True, ok=False)
        self.assertIn('not bound to the projected role', reused['reason'])
        self.assertNotIn('reserved', reused)
        second['receipt'] = self.binding('different-report-same-dispatch.json',
                                         {**original_second, 'reviewerTaskId': first['reviewerTaskId']})
        duplicate = self.run_plan(packet, reserve=True, ok=False)
        self.assertIn('distinct original reports and dispatch IDs', duplicate['reason'])
        self.assertNotIn('reserved', duplicate)
        self.assertEqual(self.reserved(), 0)


if __name__ == '__main__':
    unittest.main()
