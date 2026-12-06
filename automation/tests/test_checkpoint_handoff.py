"""Exercise the weekly final commands with synthetic local reviewers; no deployment or live QA."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from types import SimpleNamespace
import unittest

import test_review_checkpoint as checkpoint


TOPICS = {
    'security-privacy': ['secrets', 'identifiers', 'diagnostics', 'data-boundaries'],
    'failure-recovery': ['pending-and-failed', 'safe-retry', 'recovery-boundaries', 'escalation'],
    'usability-accessibility': ['guide-discovery', 'task-navigation', 'accessible-structure', 'alternatives-and-reflow'],
    'visual-design': ['hierarchy', 'legibility', 'layout', 'consistency'],
    'diagram-review': ['nodes-and-edges', 'caption-and-alternative', 'teaching-usefulness'],
}
ROLES = ['newcomer', 'editorial', *TOPICS]


def specialist(fx, role):
    """Create a synthetic join directly at its assigned path (never relocate a report)."""
    start = fx.begin(role)
    path = Path(start['reportPath'])
    task = 'synthetic ' + role + ' $(literal)'  # Opaque authenticated fixture identity, not shell code.
    raw = dict(perspective=role, execution='reading-only', reviewerTaskId=task, checkedTopics=TOPICS[role],
               inputManifestSha256=fx.captures['reader']['sha256'], checkedRoutes=fx.routes, passed=True,
               summary='Synthetic reviewer fixture for the final command handoff.', findings=[],
               limits='Synthetic protocol only; no real evidence assessment.')
    if role in ('visual-design', 'diagram-review'):
        raw['visualManifestSha256'] = fx.captures['visual']['sha256']
    if role == 'visual-design':
        images = json.loads(Path(fx.captures['visual']['path']).read_bytes())['screenshots']
        raw['checkedScreenshots'] = [shot['file'] for shot in images]
    if role == 'diagram-review':
        index = json.loads(Path(fx.captures['diagram']['path']).read_bytes())
        raw.update(perspective='diagram-accuracy-usefulness', diagramManifestSha256=fx.captures['diagram']['sha256'],
                   checks=[{'occurrence': d['occurrence'], 'semantics': 'Synthetic illustrated relationship.',
                            'usefulness': 'Synthetic figure explains this fixture only.',
                            'publicSources': [f"https://github.com/pubky/paykit-rs/blob/{index['sourceCommit']}/README.md#L1"]}
                           for d in index['diagrams']])
    checkpoint.save(path, raw)
    joined = checkpoint.save(path.with_name('join.json'), {'synthetic': True, 'role': role, 'taskId': task})
    dispatch = checkpoint.save(path.with_name('dispatch.json'), {**start, 'outcome': 'pass', 'taskId': task,
                               'reportSha256': checkpoint.bind(path)['sha256'], 'evidence': checkpoint.bind(joined)})
    row = checkpoint.save(path.with_name('row.json'), dict(track=checkpoint.TRACK, role=role, candidate=fx.candidate,
                          status='pass', reviewerTaskId=task, receipt=checkpoint.bind(path), findings=[]))
    fx.cli('record', '--track', checkpoint.TRACK, '--role', role, '--dispatch', dispatch, '--row', row)
    return path, task


class CheckpointHandoffTests(unittest.TestCase):
    def weekly(self, fx, *, version=checkpoint.TRACK):
        """Run the actual documented handoff and seven literal CLI commands. Do not mock a validator."""
        doc = (checkpoint.AUTO / 'WEEKLY.md').read_text()
        setup = re.search(r'```bash\n(# Final reader handoff\n.*?)\n```', doc, re.S)
        commands = [s.strip() for s in doc.splitlines() if s.strip().startswith('python -B automation/newcomer_review.py validate')]
        self.assertEqual([s.split()[3] for s in commands], ['validate'] + ['validate-' + r for r in ROLES[1:]])
        self.assertIsNotNone(setup, 'Missing the documented checkpoint binding step')
        script = '\n'.join([setup.group(1), *commands])
        before = set(fx.w.glob('final-readers.*'))
        proc = subprocess.run(['bash', '-c', script], cwd=checkpoint.AUTO.parent, capture_output=True, text=True,
                              env={**os.environ, 'S': str(fx.s), 'W': str(fx.w), 'C': fx.candidate, 'VERSION': version}, timeout=90)
        fresh, = set(fx.w.glob('final-readers.*')) - before
        return proc, fresh

    def test_final_chain_after_one_interrupted_reviewer(self):
        fx = checkpoint.CheckpointTests()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        fx.admitted()
        accepted = {'newcomer': fx.synthetic_worker('newcomer')}
        interrupted, old_task = fx.synthetic_worker('editorial', interrupt=True)
        self.assertFalse(interrupted.exists())
        blocked, partial = self.weekly(fx)
        self.assertNotEqual(blocked.returncode, 0)
        self.assertEqual(json.loads((partial / 'status.json').read_bytes())['decision']['action'], 'collect_feedback')
        self.assertEqual(list(partial.iterdir()), [partial / 'status.json'], 'Never run a final validator on partial feedback')
        # Only the disposable checkout is lost. Keep the original run, journal, captures and reports.
        shutil.rmtree(fx.s)
        subprocess.run(['git', 'clone', '-q', '--no-checkout', fx.base, fx.s], check=True, timeout=10)
        fx.git('checkout', '-q', '--detach', fx.head)
        fx.git('apply', '--check', str(fx.cp / 'candidate.patch'))
        fx.git('apply', str(fx.cp / 'candidate.patch'))
        self.assertEqual(fx.repair('--fingerprint')['candidate'], fx.candidate)
        accepted['editorial'] = fx.synthetic_worker('editorial')
        self.assertNotEqual(accepted['editorial'][1], old_task)
        for role in TOPICS:
            accepted[role] = specialist(fx, role)

        proc, final = self.weekly(fx)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr + str([
            p.read_text() for p in final.glob('*.json') if p.name != 'status.json' and 'refused' in p.read_text()]))
        status = json.loads((final / 'status.json').read_bytes())
        self.assertEqual(status['decision']['action'], 'continue')
        self.assertEqual({s['role']: s['attempt'] for s in status['stages']},
                         {r: 2 if r == 'editorial' else 1 for r in ['factual', *ROLES]})
        self.assertFalse(interrupted.exists())
        receipts = {r: json.loads((final / (r + '.json')).read_bytes()) for r in ROLES}
        for role, (path, task) in accepted.items():
            with self.subTest(role=role):
                receipt = receipts[role]
                self.assertEqual((receipt['action'], receipt['reviewerTaskId'], receipt['inputManifestSha256']),
                                 ('pass', task, fx.captures['reader']['sha256']))
                key = role.split('-')[0] + ''.join(part.title() for part in role.split('-')[1:])
                self.assertEqual(receipts['diagram-review'][key + 'ReportSha256'], checkpoint.bind(path)['sha256'])
        terminal = receipts['diagram-review']
        self.assertEqual((terminal['authorTaskId'], terminal['factualReviewerTaskId']), ('synthetic-author', 'synthetic-factual-1'))
        self.assertEqual((terminal['visualManifestSha256'], terminal['diagramManifestSha256']),
                         (fx.captures['visual']['sha256'], fx.captures['diagram']['sha256']))

        wrong, _ = self.weekly(fx, version='released')
        self.assertNotEqual(wrong.returncode, 0, 'unselected track must not use passing rows')
        # A previous round's original reports still exist, but its decision cannot approve new bytes.
        original_doc = fx.doc.read_bytes()
        fx.doc.write_bytes(original_doc + b'\n')
        changed, different_round = self.weekly(fx)
        self.assertNotEqual(changed.returncode, 0)
        self.assertIn('candidate fingerprint changed', json.loads((different_round / 'status.json').read_bytes())['reason'])
        fx.doc.write_bytes(original_doc)
        # A saved positive status must not authorize stale reports on a subsequent invocation.
        accepted['editorial'][0].unlink()
        refused, stale = self.weekly(fx)
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(json.loads((stale / 'status.json').read_bytes())['action'], 'refused')
        self.assertEqual(list(fx.w.glob('final-readers.*/newcomer.json')), [final / 'newcomer.json'])

    def format_refusal(self):
        fx = checkpoint.CheckpointTests()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        fx.admitted()
        original, task = fx.synthetic_worker('newcomer', journey=['/docs',fx.routes[1]+'#one'])
        fx.synthetic_worker('editorial')
        for role in TOPICS:
            specialist(fx, role)
        blocked, first = self.weekly(fx)
        refusal = first/'newcomer.json'
        self.assertNotEqual(blocked.returncode, 0)
        self.assertEqual(json.loads(refusal.read_bytes()),
                         {'action':'refused', 'detail':'Journey paths must name actual reader URLs'})
        self.assertFalse((first/'editorial.json').exists())
        self.assertIn('cannot overwrite', fx.cli('record', '--track', checkpoint.TRACK, '--role', 'newcomer',
                      '--dispatch', original.with_name('dispatch.json'), '--row', original.with_name('row.json'), ok=False)['reason'])
        corrected = original.with_name('report-corrected.json')
        raw = json.loads(original.read_bytes())
        raw['journeys'][0]['path'] = [checkpoint.ORIGIN+'/docs', checkpoint.ORIGIN+fx.routes[1]+'#one']
        checkpoint.save(corrected, raw)
        joined = checkpoint.save(original.with_name('continuation.json'), {'synthetic':True, 'continued':task})
        receipt = checkpoint.save(original.with_name('corrected-dispatch.json'), {
            'candidate':fx.candidate, 'track':checkpoint.TRACK, 'role':'newcomer', 'taskId':task,
            'continuationId':'synthetic-continuation', 'outcome':'pass', 'reportPath':str(corrected),
            'reportSha256':checkpoint.bind(corrected)['sha256'], 'evidence':checkpoint.bind(joined)})
        args = ('correct','--track',checkpoint.TRACK,'--role','newcomer','--dispatch',receipt,'--refusal',refusal)
        return fx, SimpleNamespace(original=original, task=task, corrected=corrected, joined=joined,
                                   receipt=receipt, refusal=refusal, args=args)

    def test_changed_observation_refuses_and_cannot_get_another_continuation(self):
        fx, c = self.format_refusal()
        raw = json.loads(c.corrected.read_bytes())
        raw['journeys'][0]['observations'] = ['Different evidence.']
        c.corrected.write_text(json.dumps(raw))
        c.receipt.write_text(json.dumps({**json.loads(c.receipt.read_bytes()), 'reportSha256':checkpoint.bind(c.corrected)['sha256']}))
        self.assertIn('changes review content', fx.cli(*c.args, ok=False)['reason'])
        self.assertIn('already', fx.cli(*c.args, ok=False)['reason'])
        proc, final = self.weekly(fx)
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse((final/'diagram-review.json').exists())

    def test_unrelated_validator_refusal_is_not_a_format_correction(self):
        fx, c = self.format_refusal()
        wrong = checkpoint.save(fx.w/'different-refusal.json', {'action':'refused','detail':'Another validator failed'})
        self.assertIn('refusal differs', fx.cli(*c.args[:-1], wrong, ok=False)['reason'])

    def test_different_reviewer_cannot_supply_a_format_correction(self):
        fx, c = self.format_refusal()
        c.receipt.write_text(json.dumps({**json.loads(c.receipt.read_bytes()), 'taskId':'another-reader'}))
        self.assertIn('same reviewer', fx.cli(*c.args, ok=False)['reason'])

    def test_same_reviewer_format_correction_after_full_validator_refusal(self):
        fx, c = self.format_refusal()
        immutable = {p:p.read_bytes() for p in (c.original, c.original.with_name('raw-dispatch.json'),
                     c.original.with_name('dispatch.json'), c.original.with_name('result.json'), c.refusal, fx.journal)}
        fx.cli(*c.args)
        self.assertIn('already', fx.cli(*c.args, ok=False)['reason'])
        passed, final = self.weekly(fx)
        self.assertEqual(passed.returncode, 0, passed.stdout+passed.stderr)
        terminal = json.loads((final/'diagram-review.json').read_bytes())
        self.assertEqual((terminal['newcomerTaskId'], terminal['newcomerReportSha256']),
                         (c.task, checkpoint.bind(c.corrected)['sha256']))
        packet = json.loads((final/'status.json').read_bytes())['packet']
        self.assertEqual(next(r['receipt'] for r in packet['reports'] if r['role']=='newcomer'), checkpoint.bind(c.corrected))
        self.assertEqual({p:p.read_bytes() for p in immutable}, immutable)
        for path in (c.corrected, c.receipt, c.joined, c.refusal, c.original):
            with self.subTest(path=path):
                before = path.read_bytes(); path.write_bytes(before+b' ')
                fx.cli('status','--phase','readers',ok=False)
                path.write_bytes(before)
