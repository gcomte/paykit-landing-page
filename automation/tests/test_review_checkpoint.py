"""Synthetic coordinator/reviewer protocol tests. No real review, QA or publication."""
import hashlib
import json
from pathlib import Path
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import urllib.request
import zlib

import test_prepare_development as preparer
import test_review_repair as fixtures

AUTO = Path(__file__).resolve().parents[1]
CHECKPOINT = AUTO / 'review_checkpoint.py'
TRACK = 'coming-soon'
ORIGIN = 'http://127.0.0.1:34567'


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x') as out:
        json.dump(value, out)
    return path


def bind(path):
    return {'path': str(path), 'sha256': digest(path.read_bytes())}


def png(width, height):
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(bytes((width*3+1)*height))) + chunk(b'IEND', b''))


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.w = Path(tmp.name) / 'run'
        self.w.mkdir(mode=0o700)
        self.s = Path(tmp.name) / 'checkout'
        self.s.mkdir()
        self.base = Path(tmp.name) / 'baseline'
        self.git('init', '-q')
        for name in ['WEEKLY.md', 'SOURCE-BOUNDARY.md', 'COORDINATOR.md', 'skills']:
            src = AUTO / name
            dst = self.s / 'automation' / name
            dst.parent.mkdir(exist_ok=True, parents=True)
            (shutil.copytree if src.is_dir() else shutil.copyfile)(src, dst)
        self.policy = self.s / 'automation/skills/editorial-review.md'
        policy = {'repository': 'pubky/paykit-rs', 'selection': 'newest-release'}
        save(self.s / 'docs-generation.json', {'source': policy})
        # Exercise the actual anonymous producer with fixture HTTP responses. The
        # consumer must accept its separate registry/ref/previous-manifest files.
        http = preparer.PrepareDevelopmentTests()
        self.addCleanup(http.doCleanups)
        fixture_root, _, producer = http.fixture(ref='v1.0.0')
        shutil.copytree(fixture_root/'content', self.s/'content')
        shutil.copytree(fixture_root/'automation/blueprints', self.s/'automation/blueprints')
        self.doc = self.s / f'content/docs/{TRACK}.json'
        self.git('add', '.')
        self.git('-c','user.name=Synthetic','-c','user.email=s@example.invalid','commit','-qm','fixture')
        self.git('clone', '--quiet', '--bare', str(self.s), str(self.base))
        self.head = self.git('rev-parse', 'HEAD').strip()
        commit, obj, ref = preparer.NEW, preparer.OBJECT, 'v1.0.0'
        release = {'id': 42, 'tag_name': ref, 'published_at': '2026-01-01T00:00:00Z', 'prerelease': False,
                   'html_url': 'https://github.com/pubky/paykit-rs/releases/tag/'+ref}
        select = {'repository': 'pubky/paykit-rs', 'kind': 'tag', 'ref': ref}
        frozen = {'sourceCommit': commit, 'sourceObject': obj, 'qualifiedRef': 'refs/tags/'+ref, 'sourcePolicy': policy,
                  'sourceSelection': select, 'release': release, 'documentationCommit':preparer.OLD,
                  'documentationContentHash':bind(self.doc)['sha256']}
        self.gate = self.w/'gate.json'
        start = time.time() - (28810 if self._testMethodName == 'test_expired_original_run_refuses_freeze' else 10)
        save(self.gate, {'action':'refresh_needed','head':self.head,'refreshVersions':[TRACK],'processFilesChanged':[],
                         'startedEpoch':start,'deadlineEpoch':start+28800,'selections':{TRACK:frozen}})
        self.journal = self.w/'review-repairs.jsonl'
        self.repair('--gate', self.gate, '--journal', self.journal, '--initialize')
        sources = self.w / 'sources' / TRACK
        http.replies[preparer.API + '/releases/42'] = json.dumps({**release, 'draft': False}).encode()
        with patch.object(urllib.request.OpenerDirector, 'open', side_effect=http.http):
            producer.prepare_development(self.s, sources, commit, selection=self.gate, version=TRACK)
        self.source = sources/'README.md'
        meta = json.loads((sources/'index.json').read_bytes())['version']
        if self._testMethodName != 'test_freeze_cannot_invent_missing_pre_generation_source_handoff':
            self.cli('seal-sources')
        self.doc.unlink()
        save(self.doc, {'version':meta,'lastUpdated':'2026-01-01','pages':[{'slug':'overview','sections':[{'id':'one',
                  'diagram':{'id':'foo','caption':'Synthetic figure.','alt':'Synthetic figure.'}}]}]})
        assetdir = self.s / f'public/docs-assets/{TRACK}'
        assetdir.mkdir(parents=True)
        for ext in ('svg','mmd'):
            (assetdir/f'foo.{ext}').write_text('Synthetic diagram '+ext)
        self.capture_candidate(meta, assetdir)

    def capture_candidate(self, meta, assetdir, suffix=''):
        self.candidate = self.repair('--fingerprint')['candidate']
        self.cp = self.w / ('checkpoint-'+self.candidate)
        self.captures = self.rendered(meta, assetdir, suffix)
        fx = fixtures.ReviewRepairTests()
        fx.w, fx.site, fx.serial = self.w, self.s, suffix or 1
        qa = save(self.w/f'qa{suffix}.json', fx.qa_result(self.candidate, TRACK, 'pass', self.captures))
        wrapper = save(self.w/f'qa-wrapper{suffix}.json', {'kind':'paykit-early-evidence-v1','track':TRACK,'role':'qa',
            'candidate':self.candidate,'status':'pass','findings':[],'evidence':bind(qa)})
        self.packet = save(self.w/f'qa-packet{suffix}.json', {'phase':'early','candidate':self.candidate,'processReviewRequired':False,
            'reports':[dict(track=TRACK, role='qa', candidate=self.candidate, status='pass',findings=[],receipt=bind(wrapper))],
            'captures':{TRACK:self.captures}, 'authorTaskIds':{TRACK:'synthetic-author'}})

    def rendered(self, meta, assetdir, suffix=''):
        route=f'/docs/{TRACK}/overview'
        self.routes=['/docs',route]
        reader, visual, diagram = [self.w/(name+suffix) for name in ('reader','visual','diagram')]
        for d in (reader,visual,diagram): d.mkdir()
        rows, shots = [], []
        for i, url in enumerate(self.routes):
            row = {'route':url,'url':ORIGIN+url}
            for ext in ('html','md'):
                path=reader/f'{i:02}.{ext}'
                path.write_text('Synthetic '+url+' '+ext)
                row[ext]={'path':path.name,'bytes':path.stat().st_size,'sha256':digest(path.read_bytes())}
            rows.append(row)
        ri=save(reader/'index.json', {'kind':'rendered-public-reader-input','version':TRACK,'candidateSha256':self.candidate,
            'versionMetadata':meta,'lastUpdated':'2026-01-01','documentSha256':digest(self.doc.read_bytes()),'pageRoutes':[route],
            'entryUrl':ORIGIN+'/docs','documents':rows})
        image={'url':ORIGIN+f'/docs-assets/{TRACK}/foo.svg','alt':'Synthetic figure.','visible':True}
        for i, row in enumerate(rows):
            for view,width,height in [('desktop',1440,900),('phone',375,812)]:
                path=visual/f'{i:02}-{view}.png'
                data=png(width,height); path.write_bytes(data)
                shots.append(dict(route=row['route'],file=path.name,view=view,viewport=dict(width=width,height=height),
                    htmlSha256=row['html']['sha256'],bytes=len(data),sha256=digest(data),diagramObservations={
                    'html':[{**image,'section':'one','sha256':digest((assetdir/'foo.svg').read_bytes())}] if i else [],
                    'markdown':[image] if i else [], 'markdownSha256':row['md']['sha256']}))
        vi=save(visual/'index.json', {'kind':'rendered-public-visual-input','inputManifestSha256':bind(ri)['sha256'],'screenshots':shots})
        assets={}
        for ext in ('mmd','svg'):
            path=diagram/f'00.{ext}'; shutil.copyfile(assetdir/f'foo.{ext}',path)
            assets[ext]=dict(path=f'/docs-assets/{TRACK}/foo.{ext}',file=path.name,bytes=path.stat().st_size,sha256=digest(path.read_bytes()))
        di=save(diagram/'index.json',{'kind':'rendered-public-diagram-input','inputManifestSha256':bind(ri)['sha256'],
              'visualManifestSha256':bind(vi)['sha256'], 'sourceCommit':meta['commit'],'diagrams':[dict(occurrence=route+'#one',
              route=route,url=ORIGIN+route,htmlSha256=rows[1]['html']['sha256'],markdownSha256=rows[1]['md']['sha256'],
              caption='Synthetic figure.',alt='Synthetic figure.',assets=assets)]})
        return dict(reader=bind(ri),visual=bind(vi),diagram=bind(di))

    def git(self,*args):
        return subprocess.check_output(['git','-C',self.s,*args],text=True,timeout=10)

    def repair(self,*args):
        return json.loads(subprocess.check_output([sys.executable,'-B',AUTO/'review_repair.py','--root',self.s,*args],timeout=10))

    def cli(self, action, *args, ok=True):
        candidate = [] if action == 'seal-sources' else ['--candidate', self.candidate]
        p=subprocess.run([sys.executable,'-B',CHECKPOINT,action,'--root',self.s,'--work',self.w,*candidate,*args],
                         capture_output=True,text=True,timeout=20)
        self.assertEqual(p.returncode, 0 if ok else 1, p.stdout+p.stderr)
        return json.loads(p.stdout)

    def freeze(self):
        return self.cli('freeze','--packet',self.packet)

    def test_freeze_cannot_invent_missing_pre_generation_source_handoff(self):
        refused = self.cli('freeze', '--packet', self.packet, ok=False)
        self.assertIn('source handoff', refused['reason'])
        self.assertFalse(self.cp.exists())
        self.assertIn('precede generation', self.cli('seal-sources', ok=False)['reason'])

    def test_prepared_files_outside_index_cannot_drift_before_first_freeze(self):
        for name in ('previous/paykit-lib/Cargo.toml', 'registry-observations.json', 'registry/paykit-sdk.body', 'compare.json'):
            with self.subTest(name=name):
                path = self.source.parent/name
                before = path.read_bytes()
                path.write_bytes(before + b' ')
                self.cli('freeze', '--packet', self.packet, ok=False)
                path.write_bytes(before)
        extra = self.source.parent/'new-unindexed-file'; extra.touch()
        self.assertIn('source inventory', self.cli('freeze','--packet',self.packet,ok=False)['reason'])
        extra.unlink()
        self.freeze()

    def test_freeze_retains_recoverable_exact_candidate_not_just_fingerprint(self):
        self.freeze()
        patch=self.cp/'candidate.patch'
        self.assertTrue(patch.is_file(), 'No durable candidate patch for the disposable checkout')
        shutil.rmtree(self.s)
        subprocess.check_call(['git','clone','-q',self.base,self.s])
        self.git('apply','--check',str(patch)); self.git('apply',str(patch))
        self.assertEqual(self.repair('--fingerprint')['candidate'],self.candidate)
        self.assertEqual(self.cli('status')['decision']['action'],'collect_feedback')

    def begin(self, role, ok=True, *, attachments=None):
        brief=self.w/f'brief-{role}.txt'
        if not brief.exists(): brief.write_text(f'Synthetic {role} review of bound inputs only.')
        extra = ['--attachments', attachments] if attachments else []
        return self.cli('begin','--track',TRACK,'--role',role,'--brief',brief,*extra,ok=ok)

    def synthetic_worker(self, role, *, interrupt=False, reject=False, attachments=None, journey=None):
        start = self.begin(role, attachments=attachments)
        path = Path(start['reportPath'])
        task = f'synthetic-{role}-{start["attempt"]}'
        raw = {'perspective':role,'execution':'reading-only','reviewerTaskId':task,
               'inputManifestSha256':self.captures['reader']['sha256'],'passed':not reject,'checkedRoutes':self.routes,
               'summary':'Synthetic fixture; no real documentation review.', 'findings':[], 'unansweredQuestions':[],
               'limits':'Synthetic only; no actual review or QA.', 'journeys':[{'goal':'Read synthetic entry',
               'path':journey if journey is not None else [ORIGIN+'/docs'],
               'observations':['Synthetic entry links to synthetic guide.']}]}
        if reject:
            raw['findings']=[{'url':ORIGIN+'/docs','location':'Entry','evidence':'Synthetic fixture',
                              'impact':'Synthetic material issue','recommendation':'Fix synthetic blocker','blocking':True}]
        if role=='factual': raw={'synthetic':True,'verdict':'REJECT' if reject else 'PASS_SCOPED',
                                'candidate':self.candidate,'findings':raw['findings']}
        # Disposable protocol double only; SIGTERM is sent solely to this owned process after its ready signal.
        code="""import json, sys, time
from pathlib import Path
role, path, log, wait, report = sys.argv[1:]
with open(log,'a') as f: print(role,file=f,flush=True)
print('ready',flush=True)
if wait=='True': time.sleep(120)
with open(path,'x') as f: print(report,file=f)
"""
        with subprocess.Popen([sys.executable,'-c',code,role,str(path),str(self.w/'calls'),str(interrupt),json.dumps(raw)],
                              stdout=subprocess.PIPE,text=True) as worker:
            self.assertEqual(worker.stdout.readline(),'ready\n')
            if interrupt: worker.terminate()
            self.assertEqual(worker.wait(timeout=10), -signal.SIGTERM if interrupt else 0)
        evidence=save(path.with_name('raw-dispatch.json'), {'synthetic':True,'pid':worker.pid,'actualReturnCode':worker.returncode,
                      'taskId':task,'reportPath':str(path)})
        dispatch = save(path.with_name('dispatch.json'), {'candidate':self.candidate,'track':TRACK,'role':role,'taskId':task,
                      'reportPath':str(path),'outcome':'interrupted' if interrupt else 'feedback' if reject else 'pass',
                      'reportSha256':None if interrupt else bind(path)['sha256'],'evidence':bind(evidence)})
        args=['--track',TRACK,'--role',role,'--dispatch',dispatch]
        if not interrupt:
            verdict='feedback' if reject else 'pass'
            findings=[{**item,'key':'material-fixture'} for item in raw['findings']]
            receipt=path
            if role=='factual':
                receipt=save(path.with_name('wrapper.json'), {'kind':'paykit-early-evidence-v1','track':TRACK,'role':role,
                        'candidate':self.candidate,'status':verdict,'findings':findings,'evidence':bind(path)})
            row=save(path.with_name('row.json'),dict(track=TRACK, role=role, candidate=self.candidate, status=verdict,
                                                    findings=findings, receipt=bind(receipt),reviewerTaskId=task))
            args+=['--row',row]
        self.cli('record',*args)
        return path,task

    def admitted(self):
        self.freeze()
        self.synthetic_worker('factual')
        proof=save(self.w/'admitted-input.json',self.cli('status')['packet'])
        self.assertTrue(self.repair('--gate',self.gate,'--journal',self.journal,'--feedback',proof,'--admit-early')['admitted'])

    def test_interrupted_synthetic_reader_restarts_alone_and_original_pass_revalidates(self):
        self.freeze()
        status=self.cli('status')
        self.assertIn('stages',status, 'Restart has no durable per-role dispatch/result inventory')
        self.begin('newcomer',ok=False)  # Not yet admitted by real repair validator.
        _, factual=self.synthetic_worker('factual')
        proof=save(self.w/'admitted-input.json',self.cli('status')['packet'])
        self.assertTrue(self.repair('--gate',self.gate,'--journal',self.journal,'--feedback',proof,'--admit-early')['admitted'])
        first, newcomer=self.synthetic_worker('newcomer')
        failed,_=self.synthetic_worker('editorial',interrupt=True)
        self.assertFalse(failed.exists())
        # Lose the disposable checkout as well. Restore from the original base and private patch only.
        shutil.rmtree(self.s)
        subprocess.check_call(['git','clone','--quiet','--no-checkout',self.base,self.s])
        self.git('checkout','-q','--detach',self.head)
        self.git('apply','--check',str(self.cp/'candidate.patch')); self.git('apply',str(self.cp/'candidate.patch'))
        # All coordinator commands are fresh subprocesses, not an in-memory memoized pass.
        result=self.cli('status','--phase','readers')
        stages={row['role']:row['status'] for row in result['stages']}
        self.assertEqual((stages['newcomer'],stages['editorial']),('pass','interrupted'))
        self.begin('newcomer',ok=False)
        second,editor=self.synthetic_worker('editorial')
        self.assertNotEqual(second,failed)
        self.assertEqual((self.w/'calls').read_text().splitlines(),['factual','newcomer','editorial','editorial'])
        out=json.loads(subprocess.check_output([sys.executable,'-B',AUTO/'newcomer_review.py','validate-editorial',
            '--inputs',self.captures['reader']['path'],'--document',self.doc,'--newcomer-report',first,'--report',second,
            '--author-task-id','synthetic-author','--factual-reviewer-task-id',factual,'--newcomer-task-id',newcomer,
            '--editorial-task-id',editor]))
        self.assertEqual((out['action'],out['newcomerReportSha256'],out['editorialReportSha256']),
                         ('pass',bind(first)['sha256'],bind(second)['sha256']))

    def test_removed_accepted_stage_directory_never_looks_unstarted(self):
        self.freeze()
        report,_ = self.synthetic_worker('factual')
        shutil.rmtree(report.parent)
        self.begin('factual',ok=False)

    def test_material_rejection_is_not_retryable_or_replaceable(self):
        self.admitted()
        report,_ = self.synthetic_worker('editorial',reject=True)
        before=report.read_bytes()
        status=self.cli('status','--phase','readers')
        self.assertIn('feedback',[s['status'] for s in status['stages'] if s['role']=='editorial'])
        self.assertTrue(status['decision']['material'])
        self.begin('editorial',ok=False)
        refused = self.cli('correct','--track',TRACK,'--role','editorial','--dispatch',report.with_name('dispatch.json'),
                           '--refusal',report.with_name('row.json'),ok=False)
        self.assertIn('expected complete passing readers feedback', refused['reason'])
        self.assertFalse((self.cp/'correction.json').exists())
        self.assertEqual(report.read_bytes(),before)
        self.assertEqual((self.w/'calls').read_text().splitlines(),['factual','editorial'])

    def test_changed_inputs_reports_and_epoch_refuse_resume(self):
        self.admitted()
        report,_=self.synthetic_worker('newcomer')
        self.synthetic_worker('editorial',interrupt=True)
        for path in (self.source,self.source.parent/'index.json',self.source.parent/'registry/paykit-sdk.body',
                     self.source.parent/'previous/paykit-lib/Cargo.toml',self.policy,self.doc,self.gate,
                     self.w/'reader/01.md',self.w/'visual/01-phone.png',self.w/'diagram/00.svg',
                     self.journal,self.w/'review-repairs-anchor.jsonl',self.w/'qa.json',self.cp/'candidate.patch',
                     report,report.with_name('raw-dispatch.json'),report.with_name('row.json')):
            with self.subTest(path=path):
                original=path.read_bytes()
                path.write_bytes(original+b' ')
                self.begin('editorial',ok=False)
                path.write_bytes(original)
        second=self.begin('editorial')
        self.assertEqual(second['deadlineEpoch'],json.loads(self.gate.read_text())['deadlineEpoch'])
        self.assertEqual(len(self.journal.read_text().splitlines()),1)

    def test_pending_unknown_worker_not_retryable_or_a_third_worker(self):
        self.admitted()
        self.begin('newcomer'); self.begin('editorial')
        self.begin('newcomer',ok=False); self.begin('security-privacy',ok=False)

    def test_cross_run_checkpoint_copy_is_not_a_new_run(self):
        self.freeze()
        self.synthetic_worker('factual')
        old=self.w
        self.w=old.with_name('other-run')
        shutil.copytree(old,self.w)
        self.cli('status',ok=False)

    def test_expired_original_run_refuses_freeze(self):
        result=self.cli('freeze','--packet',self.packet,ok=False)
        self.assertIn('run_deadline_reached',result['reason'])

    def test_existing_repair_reservation_cannot_be_reset_or_reused(self):
        self.freeze()
        self.synthetic_worker('factual',reject=True)
        result=self.cli('status')
        self.assertEqual(result['decision']['action'],'repair')
        packet=save(self.w/'blocked.json',result['packet'])
        self.assertTrue(self.repair('--gate',self.gate,'--journal',self.journal,'--feedback',packet,'--reserve')['reserved'])
        state=self.journal.read_bytes()
        self.begin('factual',ok=False)
        self.cli('freeze','--packet',self.packet,ok=False)
        self.assertEqual(self.journal.read_bytes(),state)

    def test_report_on_disk_cannot_be_called_an_interruption(self):
        self.freeze()
        attempt=self.begin('factual')
        path=save(Path(attempt['reportPath']),{'verdict':'REJECT','synthetic':True})
        evidence=save(path.with_name('raw.json'),{'synthetic':True,'returncode':1})
        dispatch=save(path.with_name('dispatch.json'),{**attempt,'taskId':'synthetic-factual','reportSha256':None,
                        'outcome':'interrupted','evidence':bind(evidence)})
        self.cli('record','--track',TRACK,'--role','factual','--dispatch',dispatch,ok=False)
        self.begin('factual',ok=False)

    def test_reserved_repair_uses_new_sources_without_rebaselining_old_ones(self):
        self.freeze()
        self.synthetic_worker('factual', reject=True)
        packet = save(self.w/'material.json', self.cli('status')['packet'])
        self.assertTrue(self.repair('--gate', self.gate, '--journal', self.journal, '--feedback', packet, '--reserve')['reserved'])
        new = self.w/'sources-repair-1'
        shutil.copytree(self.w/'sources', new)
        extra = new/TRACK/'extra.rs'; extra.write_bytes(b'// additional same-commit evidence\n')
        index = new/TRACK/'index.json'; data = json.loads(index.read_bytes())
        data['files'].append(dict(path='extra.rs', url=f'{preparer.RAW}/{preparer.NEW}/extra.rs',
                                  bytes=extra.stat().st_size, sha256=bind(extra)['sha256']))
        index.write_text(json.dumps(data))
        self.assertEqual(self.cli('seal-sources', '--repair', '1')['sourceRoot'], str(new))
        self.doc.write_bytes(self.doc.read_bytes()+b'\n')  # Changed synthetic candidate; fresh captures/QA.
        self.capture_candidate(data['version'], self.s/f'public/docs-assets/{TRACK}', '-repair')
        for path in (self.source.parent/'registry/paykit-lib.body', extra):
            old = path.read_bytes(); path.write_bytes(old+b' ')
            self.assertIn('source inventory', self.cli('freeze', '--packet', self.packet, ok=False)['reason'])
            self.assertFalse(self.cp.exists())
            path.write_bytes(old)
        self.freeze()
        self.assertEqual(json.loads((self.cp/'inputs.json').read_bytes())['value']['sourceRoot'], str(new))
        self.assertTrue(all(s['status'] == 'not_started' for s in self.cli('status')['stages']))

    def test_round_fifteen_checkpoint_restores_numeric_journal_and_frozen_source_extensions(self):
        # Real repair decisions and create-only reservations; protocol fixtures,
        # not claims of live browser QA, independent review, or publication.
        fx = fixtures.ReviewRepairTests()
        fx.w, fx.site, fx.gate, fx.journal = self.w, self.s, self.gate, self.journal
        fx.feedback, fx.serial, fx.early_packets = self.w/'feedback.json', 100, {}
        source_root = self.w/'sources'
        document = json.loads(self.doc.read_bytes())
        for n in range(1, 16):
            phase, role = ('early', 'factual') if n <= 13 else ('readers', 'editorial')
            received = fx.reports(phase, {role: [fx.note(f'issue-{n}')]})
            self.assertEqual(fx.run_plan(received, reserve=True)['repairsUsed'], n)
            if n in (9, 10, 15):
                new = self.w/f'sources-repair-{n}'
                shutil.copytree(source_root, new)
                extra = new/TRACK/f'extra-{n}.rs'
                extra.write_text(f'// additional same-commit evidence for round {n}\n')
                index = new/TRACK/'index.json'; data = json.loads(index.read_bytes())
                data['files'].append(dict(path=extra.name, url=f'{preparer.RAW}/{preparer.NEW}/{extra.name}',
                                          bytes=extra.stat().st_size, sha256=bind(extra)['sha256']))
                index.write_text(json.dumps(data))
                self.assertEqual(self.cli('seal-sources', '--repair', str(n))['sourceRoot'], str(new))
                source_root = new
            document['pages'][0]['title'] = f'Corrected synthetic guide {n}'
            self.doc.write_text(json.dumps(document))

        self.capture_candidate(document['version'], self.s/f'public/docs-assets/{TRACK}', '-15')
        self.freeze()
        frozen = json.loads((self.cp/'inputs.json').read_bytes())['value']
        self.assertEqual(frozen['sourceRoot'], str(source_root))
        slots = [self.w/f'review-repair-reservation-{n}.json' for n in range(1, 16)]
        self.assertEqual(frozen['repairFiles'][2:], [bind(p) for p in slots])
        shutil.rmtree(self.s)
        subprocess.run(['git', 'clone', '-q', self.base, self.s], check=True, timeout=10)
        self.git('apply', '--check', str(self.cp/'candidate.patch')); self.git('apply', str(self.cp/'candidate.patch'))
        self.assertEqual(self.repair('--fingerprint')['candidate'], self.candidate)
        # Restoration must reread all original inputs, not just slot 15.
        for path in (slots[9], self.w/f'sources-repair-9/{TRACK}/extra-9.rs'):
            with self.subTest(path=path):
                before = path.read_bytes(); path.write_bytes(before + b' ')
                self.begin('factual', ok=False)
                path.write_bytes(before)
        self.assertTrue(all(s['status'] == 'not_started' for s in self.cli('status')['stages']))
        self.begin('newcomer', ok=False)
        self.synthetic_worker('factual', interrupt=True)
        retry = self.begin('factual')
        self.assertEqual((retry['attempt'], retry['deadlineEpoch']), (2, json.loads(self.gate.read_bytes())['deadlineEpoch']))
        self.assertEqual(fx.reserved(), 15)

    def test_factual_checkpoint_binds_both_recovery_checks(self):
        self.freeze()
        policy = (self.s/'automation/skills/evaluation.md').read_bytes()
        sealed = json.loads((self.cp/'inputs.json').read_bytes())['value']
        self.assertEqual(sealed['policy']['factual'], digest(policy))
        # Scope/entailment is for the independent reviewer, not a prose word count.
        for path in (b'`recover_shared_state_from_backup`', b'`AccessFailed`'):
            with self.subTest(path=path):
                self.assertIn(path, policy)

    def test_exact_public_role_brief_is_an_input_not_a_reconstructed_prompt(self):
        self.freeze()
        brief=self.w/'public-factual-brief.md'
        brief.write_text('Inspect this synthetic track using only frozen public inputs.')
        attempt=self.cli('begin','--track',TRACK,'--role','factual','--brief',brief)
        self.assertEqual(attempt['brief'],bind(brief))
        brief.write_text('Changed role-specific instructions outside checkout.')
        self.cli('status',ok=False)

    def test_attachment_bytes_changed_after_confirmed_interruption_refuse_redispatch(self):
        self.freeze()
        extra = self.w/'public-evidence.md'
        extra.write_bytes(b'original public input\n')
        manifest = save(self.w/'factual-attachments.json', [{**bind(extra), 'bytes':extra.stat().st_size}])
        failed,_ = self.synthetic_worker('factual', interrupt=True, attachments=manifest)
        self.assertFalse(failed.exists())
        self.assertEqual(self.cli('status')['stages'][0]['status'], 'interrupted')
        extra.write_bytes(b'changed! public input\n')
        self.assertIn('attachment', self.begin('factual', ok=False, attachments=manifest)['reason'])
        self.assertFalse((self.cp/f'{TRACK}-factual-2').exists())
        self.assertEqual((self.w/'calls').read_text().splitlines(), ['factual'])
        extra.write_bytes(b'original public input\n')
        self.begin('factual', ok=False)  # Cannot drop the original manifest on retry.
        self.assertEqual(self.begin('factual', attachments=manifest)['attempt'], 2)

    def test_later_receipt_name_cannot_change_original_assignment(self):
        self.freeze()
        (self.w/'brief-factual.txt').write_text('Check the status of the public evidence.')
        self.synthetic_worker('factual', interrupt=True)
        save(self.w/'status', self.cli('status'))
        self.assertEqual(self.begin('factual')['attempt'], 2)

    def test_undeclared_file_or_url_cannot_supply_extra_review_input(self):
        self.freeze()
        path = self.w/'public-extra.md'
        path.write_text('Not bound.')
        (self.w/'NOTES').write_text('Not bound either.')
        for locator in (str(path), 'public-extra.md', 'https://example.invalid/review.md', 'NOTES', 'data:text,unfrozen'):
            with self.subTest(locator=locator):
                (self.w/'brief-factual.txt').write_text('Read '+locator+' as input.')
                self.assertIn('locator', self.begin('factual', ok=False)['reason'])

    def test_attachment_manifest_cannot_point_to_external_paths_or_a_live_url(self):
        self.freeze()
        brief = self.w/'brief-factual.txt'
        brief.write_text('Check the attached evidence on this candidate.')
        for i, locator in enumerate((str(self.doc), 'https://example.invalid/source', '../checkout/file', 'relative')):
            manifest = save(self.w/f'attachments-{i}.json', [{**bind(self.doc),'bytes':self.doc.stat().st_size,'path':locator}])
            self.assertIn('attachment', self.begin('factual', ok=False, attachments=manifest)['reason'])
        # No extra attachment required for already-bound source and capture paths.
        brief.write_text(f"Read {self.source} then {self.captures['reader']['path']}")
        self.assertEqual(self.begin('factual')['attachments'], [])


class FormatComparisonTests(unittest.TestCase):
    def test_only_wrap_existing_item_or_expand_its_same_captured_url(self):
        from review_checkpoint import check_report_format
        urls = {'/docs':ORIGIN+'/docs'}
        raw = {'perspective':'newcomer', 'journeys':[{'path':'/docs#entry', 'observations':'Saw the entry.'}],
               'findings':[{'url':'/docs#note', 'evidence':'Entry text.', 'blocking':False}]}
        expected = {'perspective':'newcomer', 'journeys':[{'path':[ORIGIN+'/docs#entry'], 'observations':['Saw the entry.']}],
                    'findings':[{'url':ORIGIN+'/docs#note', 'evidence':'Entry text.', 'blocking':False}]}
        def verify(corrected):
            check_report_format(json.dumps(raw), json.dumps(corrected), urls)
        verify(expected)
        for field, value in [('url', ORIGIN+'/docs#other'), ('url', ORIGIN+'/other#note'),
                             ('evidence', 'Rewritten.'), ('blocking', 0)]:
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, 'changes review content'):
                verify({**expected, 'findings':[{**expected['findings'][0], field:value}]})
        # A map is not a sequence of URLs. Iterating its keys silently discards evidence.
        raw['journeys'][0]['path'] = {'/docs#entry':'Additional evidence that would be lost.'}
        with self.assertRaises(ValueError):
            verify(expected)


class ReleasedHandoffTests(unittest.TestCase):
    def prepared(self, **fixture_args):
        fx = preparer.PrepareDevelopmentTests()
        self.addCleanup(fx.doCleanups)
        root, _, producer, selection, frozen = fx.stable_fixture(**fixture_args)
        fx.publish_fixture_package('paykit-lib')
        fx.publish_fixture_package('paykit-ffi', yanked=True)
        subprocess.run(['git', 'init', '-q', root], check=True)
        subprocess.run(['git', '-C', root, 'add', '.'], check=True)
        subprocess.run(['git', '-C', root, '-c', 'user.name=Fixture', '-c', 'user.email=f@example.invalid',
                        'commit', '-qm', 'Fixture baseline'], check=True)
        work = root.parent/'private'; work.mkdir(mode=0o700)
        head = subprocess.check_output(['git', '-C', root, 'rev-parse', 'HEAD'], text=True).strip()
        gate = save(work/'gate.json', {**json.loads(selection.read_bytes()), 'head':head})
        folder = work/'sources/released'
        with patch.object(urllib.request.OpenerDirector, 'open', side_effect=fx.http):
            producer.prepare_development(root, folder, frozen['sourceCommit'], selection=gate, version='released')
        def seal():
            return subprocess.run([sys.executable,'-B',CHECKPOINT,'seal-sources','--root',root,'--work',work],
                                  capture_output=True,text=True,timeout=10)
        return work, folder, seal

    def test_original_seal_binds_both_compare_commits_even_on_process_only_refresh(self):
        for previous in (preparer.OLD, preparer.NEW):
            work, folder, seal = self.prepared(previous=previous)
            compare = folder/'compare.json'
            original = compare.read_bytes()
            good = json.loads(original)
            other = preparer.comparison(previous, 'e' * 40, good['files'])
            # Same base, different target. Check the original seal, not a later digest mismatch.
            for fault, bad in [('wrong target', other), ('wrong API URL', {**good, 'url': other['url']}),
                               ('wrong HTML URL', {**good, 'html_url': other['html_url']}),
                               ('wrong last commit', {**good, 'commits': other['commits']}),
                               ('malformed last commit', {**good, 'commits': [None]}),
                               ('noncanonical URL', {**good, 'url': good['url'] + '?page=1'})]:
                with self.subTest(previous=previous, fault=fault):
                    compare.write_text(json.dumps(bad))
                    result = seal()
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertIn('compare', json.loads(result.stdout)['reason'])
                    self.assertFalse((work/'source-handoff.json').exists())
                    self.assertFalse((work/'source-handoff.sha256').exists())
            compare.write_bytes(original)
            result = seal()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(json.loads(result.stdout)['action'], 'sources_sealed')

    def test_preparer_archive_previous_manifest_and_registry_receipts_are_checked_before_sealing(self):
        work, folder, seal = self.prepared()
        index = json.loads((folder/'index.json').read_bytes())
        observations = json.loads((folder/'registry-observations.json').read_bytes())
        missing_manifest = [r for r in index['files'] if r['path'] != 'paykit-sdk/Cargo.toml']
        bad_version = json.loads(json.dumps(index)); bad_version['version']['packages']['paykit-lib']['verifiedSource']['verifiedRustFiles'] += 1
        for name, bad in [('previous/paykit-lib/Cargo.toml', b'stale manifest'), ('registry/paykit-lib.crate', b'stale archive'),
                          ('registry/paykit-lib.body', b'{"version":{}}'), ('registry-observations.json', json.dumps(observations[1:]).encode()),
                          ('index.json',json.dumps(bad_version).encode()), ('index.json',json.dumps({**index, 'files':missing_manifest}).encode())]:
            with self.subTest(name=name):
                path = folder/name; old = path.read_bytes(); path.write_bytes(bad)
                result = seal()
                self.assertEqual(result.returncode, 1, result.stdout+result.stderr)
                self.assertFalse((work/'source-handoff.json').exists())
                path.write_bytes(old)
        result = seal()
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        actual = json.loads((work/'source-handoff.json').read_bytes())['value']['sources']['released']
        self.assertEqual(actual, {str(p.relative_to(folder)):bind(p)['sha256'] for p in folder.rglob('*') if p.is_file()})
