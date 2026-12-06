"""Small synthetic Git histories for the read-only weekly gate."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import hashlib
import sys

SCRIPT = Path(__file__).parents[1] / 'weekly_check.py'
COMMIT = 'a' * 40


class WeeklyCheckTests(unittest.TestCase):
    def fixture(self):
        self.assertTrue(SCRIPT.exists(), 'The weekly source/process check is missing')
        sys.path.insert(0, str(SCRIPT.parent))
        spec = importlib.util.spec_from_file_location('weekly_check', SCRIPT)
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        from test_release_source import allow_concrete_fixture
        allow_concrete_fixture(module)
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / 'content/docs').mkdir(parents=True); (root / 'automation').mkdir()
        (root / 'docs-generation.json').write_text(json.dumps({'source': {'repository': 'pubky/paykit-rs', 'kind': 'tag', 'ref': 'v-test'}, 'defaultVersion': 'coming-soon'}))
        (root / 'content/docs/coming-soon.json').write_text(json.dumps({'version': {'commit': COMMIT}, 'lastUpdated': '2026-11-20', 'pages': []}))
        (root / 'automation/COORDINATOR.md').write_text('Public author and independent review.\n')
        (root / 'app').mkdir()
        for name in ['layout.tsx', 'globals.css']:
            (root / 'app' / name).write_text('Shared application input\n')
        self.git(root, 'init', '--initial-branch=docs-automation')
        self.git(root, 'config', 'user.name', 'Fixture')
        self.git(root, 'config', 'user.email', 'fixture@example.invalid')
        self.git(root, 'add', '.')
        self.git(root, 'commit', '-m', 'fixture published documentation')
        manifest = {'sources': {'coming-soon': {'commit': COMMIT}}, 'contentHashes': {'coming-soon': hashlib.sha256((root / 'content/docs/coming-soon.json').read_bytes()).hexdigest()}}
        return root, module, manifest

    def git(self, root, *args):
        return subprocess.check_output(['git', '-C', str(root), *args], text=True, stderr=subprocess.DEVNULL).strip()

    def test_unchanged_deployed_source_and_process_skip_without_writes(self):
        root, module, manifest = self.fixture()
        before = (root / 'content/docs/coming-soon.json').read_bytes()
        result = module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)
        self.assertEqual(result['action'], 'skip')
        self.assertEqual(result['reasons'], [])
        self.assertEqual(result['processFilesChanged'], [])
        self.assertEqual((root / 'content/docs/coming-soon.json').read_bytes(), before)
        self.assertEqual(self.git(root, 'status', '--porcelain'), '')
    def test_unpublished_or_unknown_baseline_refuses_before_upstream_lookup(self):
        root, module, manifest = self.fixture()
        for group, field in [('sources', 'commit'), ('contentHashes', None)]:
            wrong = json.loads(json.dumps(manifest))
            if field:
                wrong[group]['coming-soon'][field] = 'b' * 40
            else:
                wrong[group]['coming-soon'] = '0' * 64
            with self.subTest(group=group), self.assertRaisesRegex(ValueError, 'deployed'):
                module.check_weekly(root, wrong, resolver=lambda *args: self.fail('Unpublished inputs must not reach upstream'))

    def test_extra_published_or_checked_out_corpus_fails_before_network(self):
        root, module, manifest = self.fixture()
        for field in ('sources', 'contentHashes', 'local'):
            with self.subTest(field=field):
                live = json.loads(json.dumps(manifest))
                if field == 'local':
                    (root/'content/docs/released.json').write_text('{}')
                    self.git(root, 'add', '.'); self.git(root, 'commit', '-m', 'unexpected documentation')
                else:
                    live[field]['released'] = live[field]['coming-soon']
                with self.assertRaisesRegex(ValueError, 'corpus'):
                    module.check_weekly(root, live, resolver=lambda *args: self.fail('unexpected lookup'))

    def test_a_new_selected_commit_requires_refresh(self):
        root, module, manifest = self.fixture()
        result = module.check_weekly(root, manifest, resolver=lambda *args: 'b' * 40)
        self.assertEqual(result['action'], 'refresh_needed')
        self.assertEqual(result['reasons'], ['source_changed'])
        self.assertEqual(result['sourceCommit'], 'b' * 40)
        self.assertEqual(result['documentationCommit'], COMMIT)

    def test_committed_generation_inputs_trigger_but_unrelated_commits_do_not(self):
        root, module, manifest = self.fixture()
        (root / 'notes.txt').write_text('unrelated note')
        self.git(root, 'add', '.'); self.git(root, 'commit', '-m', 'unrelated')
        self.assertEqual(module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)['action'], 'skip')
        names = ['automation/COORDINATOR.md', 'automation/WEEKLY.md', 'components/docs/DocsPage.tsx', 'automation/blueprints/coming-soon.json', 'docs-generation.json', 'automation/weekly_check.py', 'playwright.config.ts', 'public/docs-examples/wallet/Cargo.lock', 'scripts/check-docs-corpus.mjs']
        for name in names:
            file = root / name; file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text((file.read_text() if file.exists() else '') + '\n')
        self.git(root, 'add', '.'); self.git(root, 'commit', '-m', 'generation inputs changed')
        result = module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)
        self.assertEqual(result['action'], 'refresh_needed')
        self.assertEqual(result['reasons'], ['generation_process_changed'])
        self.assertEqual(result['processFilesChanged'], sorted(names))
        self.assertEqual(result['documentationRevision'], self.git(root, 'log', '-1', '--format=%H', '--', 'content/docs/coming-soon.json'))

    def test_checkpoint_workflow_inputs_are_watched_individually(self):
        for name in ('automation/review_checkpoint.py', 'automation/tests/test_review_checkpoint.py',
                     'automation/REVIEW-CHECKPOINTS.md', 'automation/tests/test_checkpoint_handoff.py',
                     'automation/browser_readback.py'):
            with self.subTest(path=name):
                root, module, manifest = self.fixture()
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('review retry process change\n')
                self.git(root, 'add', name); self.git(root, 'commit', '-m', 'change review retry input')
                result = module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)
                self.assertEqual(result['action'], 'refresh_needed')
                self.assertEqual(result['processFilesChanged'], [name])

    def test_fresh_author_gets_current_writing_policy_before_generation(self):
        runbook = (Path(__file__).resolve().parents[1] / 'WEEKLY.md').read_text()
        handoff = runbook.split('Delegate a fresh PUBLIC AUTHOR', 1)[1].split('\n\n', 1)[0]
        self.assertIn('attach `automation/skills/writing.md`', handoff)
        self.assertIn('from this checkout', handoff)

    def test_weekly_renderer_uses_sealed_pre_generation_handoff(self):
        runbook = (Path(__file__).resolve().parents[1] / 'WEEKLY.md').read_text()
        first = runbook.index('python -B automation/prepare_development.py')
        render = runbook.index('python -B automation/refresh_development.py', first)
        self.assertIn('automation/review_checkpoint.py seal-sources', runbook[first:render])
        self.assertIn('SOURCE_ROOT=', runbook[first:render])
        self.assertIn('--sources "$SOURCE_ROOT/$VERSION"', runbook[render:].splitlines()[0])

    def test_committed_shared_app_inputs_require_refresh_without_source_changes(self):
        for name in ['app/layout.tsx', 'app/globals.css']:
            with self.subTest(path=name):
                root, module, manifest = self.fixture()
                document = root / 'content/docs/coming-soon.json'
                before = document.read_bytes()
                revision = self.git(root, 'rev-parse', 'HEAD')
                self.assertEqual(module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)['action'], 'skip')
                target = root / name
                target.write_text(target.read_text() + '\n')
                self.git(root, 'add', name)
                self.git(root, 'commit', '-m', 'shared docs rendering input changed')
                result = module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)
                self.assertEqual(result['action'], 'refresh_needed')
                self.assertEqual(result['reasons'], ['generation_process_changed'])
                self.assertEqual(result['processFilesChanged'], [name])
                self.assertEqual(result['documentationRevision'], revision)
                self.assertEqual(result['sourceCommit'], COMMIT)
                self.assertEqual(result['documentationCommit'], COMMIT)
                self.assertEqual(document.read_bytes(), before)
                self.assertEqual(self.git(root, 'status', '--porcelain'), '')

    def test_fumadocs_display_and_search_inputs_are_watched(self):
        root, module, manifest = self.fixture()
        changed = [
            'app/docs/search/route.ts', 'components/docs/DocsSearch.tsx', 'components/docs/source.ts',
            'components/docs/search-contract.ts', 'components/docs/search-index.ts',
            'components/docs/DocsPage.tsx', 'components/docs/docs.module.css', 'components/docs/markdown.ts',
            'tests/browser/docs-search.spec.ts', 'tests/docs-search.test.mjs', 'package.json', 'package-lock.json',
            'postcss.config.mjs', 'app/docs/theme.css', 'app/docs/scope-theme.cjs',
            'components/docs/DocumentArticle.tsx', 'components/docs/DocumentationExport.tsx', 'components/docs/document.ts',
        ]
        document = root / 'content/docs/coming-soon.json'
        before = document.read_bytes()
        for name in [*changed, 'notes/unrelated.txt']:
            file = root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text('synthetic process change\n')
        self.git(root, 'add', '.')
        self.git(root, 'commit', '-m', 'Fumadocs dependencies plus one unrelated file')
        result = module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)
        self.assertEqual(result['reasons'], ['generation_process_changed'])
        self.assertEqual(result['refreshVersions'], ['coming-soon'])
        self.assertEqual(result['processFilesChanged'], sorted(changed))
        self.assertEqual(document.read_bytes(), before)
        self.assertEqual(self.git(root, 'status', '--porcelain'), '')

    def test_dirty_checkout_refuses_before_upstream_lookup(self):
        root, module, manifest = self.fixture()
        file = root / 'automation/COORDINATOR.md'; file.write_text('Uncommitted instructions')
        with self.assertRaisesRegex(ValueError, 'clean'):
            module.check_weekly(root, manifest, resolver=lambda *args: self.fail('Dirty inputs reached upstream'))

    def test_force_requests_fresh_work_without_writing_any_state(self):
        root, module, manifest = self.fixture()
        before = (root / 'content/docs/coming-soon.json').read_bytes()
        result = module.check_weekly(root, manifest, resolver=lambda *args: COMMIT, force=True)
        self.assertEqual(result['action'], 'refresh_needed')
        self.assertEqual(result['reasons'], ['forced'])
        self.assertEqual((root / 'content/docs/coming-soon.json').read_bytes(), before)
        self.assertEqual(self.git(root, 'status', '--porcelain'), '')

    def test_eight_hour_budget_uses_original_start_and_expires_at_the_boundary(self):
        root, module, manifest = self.fixture()
        from unittest.mock import patch
        with patch.object(module.time, 'time', return_value=100000):
            result = module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)
            self.assertEqual(result['startedEpoch'], 100000)
            self.assertEqual(result['budgetSeconds'], 28800)
            self.assertEqual(result['deadlineEpoch'] - result['startedEpoch'], 28800)
            older = module.check_weekly(root, manifest, resolver=lambda *args: COMMIT, started_at=71201)
            self.assertEqual(older['deadlineEpoch'], 100001)
            with self.assertRaisesRegex(TimeoutError, 'budget'):
                module.check_weekly(root, manifest, resolver=lambda *args: self.fail('Expired check reached upstream'), started_at=71200)

    def test_cli_reports_real_decision_and_rejects_unknown_site(self):
        root, module, manifest = self.fixture()
        import contextlib
        import io
        import urllib.request
        from unittest.mock import patch
        self.assertTrue(callable(getattr(module, 'main', None)), 'Weekly CLI entry point is missing')
        stream = io.StringIO()
        response = io.BytesIO(json.dumps(manifest).encode())
        response.status, response.headers = 200, {}
        with patch.object(urllib.request.OpenerDirector, 'open', return_value=response) as fetch, patch.object(module, 'resolve_source', return_value=COMMIT), contextlib.redirect_stdout(stream):
            module.main(['--root', str(root)])
        result = json.loads(stream.getvalue())
        self.assertEqual(result['action'], 'skip')
        self.assertEqual(fetch.call_args.kwargs['timeout'], 30)
        self.assertEqual(fetch.call_args.args[0].full_url, module.SITE_URLS[0] + '/docs-manifest.json')
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream), self.assertRaises(SystemExit) as exit_result:
            module.main(['--root', str(root), '--site-url', 'https://not-approved.example'])
        self.assertEqual(exit_result.exception.code, 1)
        self.assertEqual(json.loads(stream.getvalue())['action'], 'error')
        self.assertEqual(self.git(root, 'status', '--porcelain'), '')

    def test_invalid_start_times_cannot_bypass_the_run_budget(self):
        root, module, manifest = self.fixture()
        from unittest.mock import patch
        with patch.object(module.time, 'time', return_value=100000):
            for start in [float('nan'), float('inf'), 100001]:
                with self.subTest(start=start), self.assertRaisesRegex(ValueError, 'start'):
                    module.check_weekly(root, manifest, resolver=lambda *args: COMMIT, started_at=start)

    def test_weekly_policy_returns_one_frozen_concrete_selection(self):
        from unittest.mock import patch
        from test_release_source import POLICY, release, stable, identity
        import release_source
        root, module, manifest = self.fixture()
        (root / 'docs-generation.json').write_text(json.dumps({'source': POLICY, 'defaultVersion': 'coming-soon'}))
        self.git(root, 'add', '.'); self.git(root, 'commit', '-m', 'select newest published release')
        with patch.object(release_source, 'fetch_release_page', return_value=([stable(), release()], '')) as fetched:
            try:
                result = module.check_weekly(root, manifest, resolver=lambda *args: identity(*args, commit='b' * 40))
            except KeyError as error:
                self.fail('Weekly gate must resolve policy to a concrete release: ' + str(error))
        self.assertEqual(result['sourceSelection'], {'repository': 'pubky/paykit-rs', 'kind': 'tag', 'ref': release()['tag_name']})
        self.assertEqual(result['sourcePolicy'], POLICY)
        self.assertEqual(result['sourceCommit'], 'b' * 40)
        self.assertEqual(result['release']['id'], release()['id'])
        self.assertEqual(fetched.call_count, 1)
        self.assertEqual(self.git(root, 'status', '--porcelain'), '')

    def selected_fixture(self):
        from test_release_source import POLICY, release
        root, module, manifest = self.fixture()
        (root / 'docs-generation.json').write_text(json.dumps({'source': POLICY}))
        rc = release(tag='v0.1.1-rc.1', prerelease=False)
        stable = release(19, 'v0.1.0', '2030-01-01T00:00:00Z', prerelease=False)
        for version, row, commit in [('coming-soon', rc, COMMIT)]:
            body = root / f'content/docs/{version}.json'
            tag = row['tag_name']
            body.write_text(json.dumps({'version': {'commit': commit, 'tag': tag, 'label': tag, 'kind': 'tag', 'ref': tag, 'qualifiedRef': 'refs/tags/' + tag,
                                                    'object': 'b' * 40, 'release': {k: v for k,v in row.items() if k != 'draft'},
                                                    'sourceUrl': f'https://github.com/pubky/paykit-rs/tree/{commit}'},
                                        'lastUpdated': '2026-11-20'}))
            manifest['sources'][version] = {'commit': commit, 'tag': row['tag_name']}
            manifest['contentHashes'][version] = hashlib.sha256(body.read_bytes()).hexdigest()
        self.git(root, 'add', '.'); self.git(root, 'commit', '-m', 'live versions')
        return root, module, manifest, rc, stable

    def test_stable_only_refresh_when_newest_publication_is_unchanged(self):
        from test_release_source import release
        root, module, manifest, rc, stable = self.selected_fixture()
        new = release(20, 'v1.1.0', '2030-01-02T00:00:00Z', prerelease=False)
        calls = []
        def fetch(url):
            calls.append(url)
            return [rc, stable, new], ''
        def resolve(repo, kind, ref):
            return {'sourceCommit': COMMIT if ref == rc['tag_name'] else 'e' * 40,
                    'sourceObject': 'b' * 40, 'qualifiedRef': 'refs/tags/' + ref}
        result = module.check_weekly(root, manifest, resolver=resolve, fetcher=fetch)
        self.assertEqual(result['refreshVersions'], ['coming-soon'])
        self.assertEqual(result['reasons'], ['source_changed'])
        self.assertEqual(result['selections']['coming-soon']['release']['tag_name'], new['tag_name'])
        self.assertEqual(result['selections']['coming-soon']['documentationCommit'], COMMIT)
        self.assertEqual(result['sourceCommit'], result['selections']['coming-soon']['sourceCommit'])
        self.assertEqual(result['documentationCommit'], COMMIT)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.git(root, 'status', '--porcelain'), '')

    def test_unchanged_tracks_skip_and_process_only_keeps_selected_source_scope(self):
        root, module, manifest, rc, stable = self.selected_fixture()
        def resolve(repo, kind, ref):
            return {'sourceCommit': COMMIT if ref == rc['tag_name'] else 'd' * 40,
                    'sourceObject': 'b' * 40, 'qualifiedRef': 'refs/tags/' + ref}
        def gate():
            return module.check_weekly(root, manifest, resolver=resolve, fetcher=lambda _: ([rc, stable], ''))
        self.assertEqual(gate()['refreshVersions'], [])
        self.assertEqual(gate()['action'], 'skip')
        (root / 'app/layout.tsx').write_text('New shared layout')
        self.git(root, 'add', '.'); self.git(root, 'commit', '-m', 'process change')
        result = gate()
        self.assertEqual(result['reasons'], ['generation_process_changed'])
        self.assertEqual(result['refreshVersions'], ['coming-soon'])

    def test_weekly_cli_refreshes_only_tracks_with_invalid_published_metadata(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from unittest.mock import patch
        root, module, manifest, rc, stable = self.selected_fixture()

        def resolve(repo, kind, ref):
            return {'sourceCommit': COMMIT if ref == rc['tag_name'] else 'd' * 40,
                    'sourceObject': 'b' * 40, 'qualifiedRef': 'refs/tags/' + ref}

        def state():
            return {p.name: (p.read_bytes(), p.stat().st_mtime_ns)
                    for p in (root / 'content/docs').glob('*.json')}

        for version, field, invalid in [('coming-soon', 'label', None), ('coming-soon', 'sourceUrl', None),
                                        ('coming-soon', 'label', ''), ('coming-soon', 'sourceUrl', 'https://github.com/')]:
            with self.subTest(version=version, field=field, invalid=invalid):
                path = root / f'content/docs/{version}.json'
                original = path.read_bytes()
                doc = json.loads(original)
                if invalid is None:
                    del doc['version'][field]
                else:
                    doc['version'][field] = invalid
                path.write_text(json.dumps(doc))
                manifest['contentHashes'][version] = hashlib.sha256(path.read_bytes()).hexdigest()
                self.git(root, 'add', '.'); self.git(root, 'commit', '-m', 'invalid published metadata fixture')
                before = state()
                for force in ([], ['--force']):
                    output = StringIO()
                    with patch.object(module, 'read_public', return_value=(200, json.dumps(manifest), {})), \
                            patch.object(module, 'resolve_source', side_effect=resolve), \
                            patch('release_source.fetch_release_page', return_value=([rc, stable], '')), \
                            redirect_stdout(output):
                        module.main(['--root', str(root), *force])
                    result = json.loads(output.getvalue())
                    self.assertEqual(result['action'], 'refresh_needed')
                    self.assertEqual(result['reasons'], ['source_metadata_invalid'] + (['forced'] if force else []))
                    expected = {version} | ({'coming-soon'} if force else set())
                    self.assertEqual(result['refreshVersions'], [v for v in ('coming-soon',) if v in expected])
                    self.assertEqual(result['sourceMetadataIssues'], {version: [field]})
                    self.assertEqual(state(), before)
                    self.assertEqual(self.git(root, 'status', '--porcelain'), '')
                path.write_bytes(original)
                manifest['contentHashes'][version] = hashlib.sha256(original).hexdigest()
                self.git(root, 'add', '.'); self.git(root, 'commit', '-m', 'restore valid display metadata')

    def test_matching_deployed_manifest_cannot_hide_a_different_rendered_tag(self):
        root, module, manifest, rc, stable = self.selected_fixture()
        track = 'coming-soon'
        path = root / f'content/docs/{track}.json'
        doc = json.loads(path.read_bytes())
        ref = rc['tag_name']
        identity = {'kind': 'tag', 'ref': ref, 'qualifiedRef': 'refs/tags/' + ref, 'object': 'b' * 40,
                    'release': {key: rc[key] for key in ('id', 'tag_name', 'published_at', 'prerelease', 'html_url')}}
        doc['version'].update(identity)
        manifest['sources'][track].update(kind='tag', ref=ref)

        def gate(tag):
            doc['version']['tag'] = manifest['sources'][track]['tag'] = tag
            path.write_text(json.dumps(doc))
            manifest['contentHashes'][track] = hashlib.sha256(path.read_bytes()).hexdigest()
            self.git(root, 'add', '.'); self.git(root, 'commit', '--allow-empty', '-m', 'matching deployed identity fixture')
            return module.check_weekly(root, manifest, fetcher=lambda _: ([rc, stable], ''),
                                       resolver=lambda repo, kind, name: {
                                           'sourceCommit': COMMIT if name == ref else 'd' * 40,
                                           'sourceObject': 'b' * 40, 'qualifiedRef': 'refs/tags/' + name})

        self.assertEqual(gate(ref)['action'], 'skip')
        result = gate('v2.0.0-rc.2')
        self.assertEqual(result['action'], 'refresh_needed')
        self.assertEqual(result['refreshVersions'], [track])
        self.assertEqual(result['reasons'], ['source_metadata_invalid'])
        self.assertEqual(result['sourceMetadataIssues'], {track: ['tag']})
        self.assertEqual(self.git(root, 'status', '--porcelain'), '')

    def test_weekly_preview_commands_pin_explicit_loopback_and_reuse_only_verified_origin(self):
        import re
        import shlex
        root = SCRIPT.parent.parent
        config = (root / 'playwright.config.ts').read_text()
        fallback = re.search(r'command:\s*"([^"]+)"', config)[1]
        self.assertEqual(shlex.split(fallback), ['node', 'node_modules/next/dist/bin/next', 'start',
                                                '--hostname', '127.0.0.1', '--port', '3000'])
        self.assertRegex(config, r'webServer:\s*process\.env\.PLAYWRIGHT_BASE_URL\s*\?\s*undefined')
        self.assertRegex(config, r'reuseExistingServer:\s*false')
        self.assertIn('baseURL: process.env.PLAYWRIGHT_BASE_URL || "http://127.0.0.1:3000"', config)
        weekly = (root / 'automation/WEEKLY.md').read_text()
        launch = 'node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port "$PORT"'
        scoped = 'PLAYWRIGHT_BASE_URL="$ORIGIN" node node_modules/@playwright/test/cli.js test'
        self.assertIn(launch, weekly)
        self.assertIn('ORIGIN="http://127.0.0.1:$PORT"', weekly)
        self.assertEqual(weekly.count(scoped), 2, 'Both browser inventory and execution must use the verified origin')
        self.assertIn('--base-url "$ORIGIN"', weekly)

    def test_released_baseline_commit_and_hash_are_required_before_catalog_reads(self):
        root, module, manifest, _, _ = self.selected_fixture()
        for group in ('sources', 'contentHashes'):
            with self.subTest(group=group):
                wrong = json.loads(json.dumps(manifest))
                wrong[group]['coming-soon'] = {'commit': 'f' * 40} if group == 'sources' else '0' * 64
                with self.assertRaisesRegex(ValueError, 'coming-soon.*deployed'):
                    module.check_weekly(root, wrong, fetcher=lambda _: self.fail('Bad baseline reached HTTP'))

    def test_contradictory_deployed_tag_or_ref_refuses_before_catalog_reads(self):
        root, module, manifest, rc, stable = self.selected_fixture()
        manifest['sources']['coming-soon']['tag'] = rc['tag_name']
        def resolve(repo, kind, ref):
            return {'sourceCommit': COMMIT if ref == rc['tag_name'] else 'd' * 40,
                    'sourceObject': 'b' * 40, 'qualifiedRef': 'refs/tags/' + ref}
        self.assertEqual(module.check_weekly(root, manifest, resolver=resolve,
                         fetcher=lambda _: ([rc, stable], ''))['action'], 'skip')
        for version, field in (('coming-soon', 'tag'), ('coming-soon', 'ref')):
            wrong = json.loads(json.dumps(manifest))
            wrong['sources'][version][field] = 'v1.0.1'
            with self.subTest(version=version, field=field), self.assertRaisesRegex(ValueError, 'deployed'):
                module.check_weekly(root, wrong, fetcher=lambda _: self.fail('Bad baseline reached HTTP'))

    def test_release_and_glossary_process_dependencies_each_trigger_refresh(self):
        for name in ('automation/release_source.py', 'automation/refresh_glossary.py',
                     'automation/demo_locks.py', 'automation/tests/test_demo_locks.py',
                     'automation/verify_stable_package.py',
                     'automation/tests/test_release_source.py', 'automation/tests/test_refresh_glossary.py'):
            with self.subTest(path=name):
                root, module, manifest = self.fixture()
                self.assertEqual(module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)['action'], 'skip')
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('Synthetic generation dependency\n')
                self.git(root, 'add', name); self.git(root, 'commit', '-m', 'new docs generation dependency')
                result = module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)
                self.assertEqual(result['action'], 'refresh_needed')
                self.assertEqual(result['processFilesChanged'], [name])
                self.assertEqual(result['reasons'], ['generation_process_changed'])

    def test_resources_dependencies_each_trigger_refresh_but_unrelated_commit_skips(self):
        for name in ('automation/refresh_resources.py', 'automation/tests/test_refresh_resources.py', 'tests/resources-policy.test.mjs'):
            with self.subTest(path=name):
                root, module, manifest = self.fixture()
                (root / 'unrelated.txt').write_text('Synthetic unrelated commit\n')
                self.git(root, 'add', '.'); self.git(root, 'commit', '-m', 'unrelated')
                self.assertEqual(module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)['action'], 'skip')
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('Synthetic Resources generation dependency\n')
                self.git(root, 'add', name); self.git(root, 'commit', '-m', 'Resources dependency changed')
                before = (root / 'content/docs/coming-soon.json').read_bytes()
                result = module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)
                self.assertEqual(result['action'], 'refresh_needed')
                self.assertEqual(result['reasons'], ['generation_process_changed'])
                self.assertEqual(result['processFilesChanged'], [name])
                self.assertEqual((root / 'content/docs/coming-soon.json').read_bytes(), before)
                self.assertEqual(self.git(root, 'status', '--porcelain'), '')


    def test_actual_homepage_export_producers_and_parity_checks_trigger_but_unrelated_does_not(self):
        # Discover real local import edges from the export entry, not a guessed
        # duplicate of PROCESS_INPUTS. External packages stay package-lock-bound.
        import re
        source_root = SCRIPT.parents[1]
        pending = [source_root / "app/markdown/route.ts"]
        self.assertTrue(pending[0].is_file(), "Approved homepage export entry is missing")
        producers = set()
        while pending:
            file = pending.pop()
            if file in producers:
                continue
            producers.add(file)
            if file.suffix not in (".ts", ".tsx", ".mjs"):
                continue
            for name in re.findall(r"(?:from\s*|import\s*)[\"']([^\"']+)[\"']", file.read_text()):
                if not (name.startswith(".") or name.startswith("@/")):
                    continue
                target = source_root / name[2:] if name.startswith("@/") else file.parent / name
                candidates = [target, *[Path(str(target) + suffix) for suffix in (".ts", ".tsx", ".mjs")]]
                resolved = next((candidate.resolve() for candidate in candidates if candidate.is_file()), None)
                self.assertIsNotNone(resolved, name)
                pending.append(resolved)
        checks = [source_root / name for name in (
            "tests/homepage-markdown.test.mjs", "tests/homepage-markdown-observe.py", "tests/transpile-fixture.mjs")]
        for file in checks:
            self.assertTrue(file.is_file(), str(file))
        for file in sorted(producers | set(checks)):
            name = str(file.relative_to(source_root))
            with self.subTest(actual_producer=name):
                root, module, manifest = self.fixture()
                (root / "unrelated-homepage-note.txt").write_text("Synthetic unrelated control\n")
                self.git(root, "add", "."); self.git(root, "commit", "-m", "unrelated control")
                self.assertEqual(module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)["action"], "skip")
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text((target.read_text() if target.exists() else "") + "\n")
                self.git(root, "add", name); self.git(root, "commit", "-m", "actual homepage producer changed")
                before = (root / "content/docs/coming-soon.json").read_bytes()
                result = module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)
                self.assertEqual(result["action"], "refresh_needed", name)
                self.assertEqual(result["reasons"], ["generation_process_changed"])
                self.assertEqual(result["processFilesChanged"], [name])
                self.assertEqual((root / "content/docs/coming-soon.json").read_bytes(), before)
                self.assertEqual(self.git(root, "status", "--porcelain"), "")


    def test_actual_llm_guide_and_alias_producers_trigger_but_unrelated_commit_skips(self):
        # Discover the real module graph, independently of PROCESS_INPUTS.
        import re
        source_root = SCRIPT.parents[1]
        pending = [source_root / name for name in (
            'app/index.md/route.ts', 'app/llms.txt/route.ts', 'app/docs/index.md/route.ts',
            'app/docs/[slug]/index.md/route.ts', 'next.config.ts')]
        producers = set()
        while pending:
            file = pending.pop()
            self.assertTrue(file.is_file(), str(file))
            if file in producers:
                continue
            producers.add(file)
            if file.suffix not in ('.ts', '.tsx', '.mjs'):
                continue
            for name in re.findall(r'(?:from\s*|import\s*)[\"\']([^\"\']+)[\"\']', file.read_text()):
                if not (name.startswith('.') or name.startswith('@/')):
                    continue
                target = source_root / name[2:] if name.startswith('@/') else file.parent / name
                candidates = [target, *[Path(str(target) + suffix) for suffix in ('.ts', '.tsx', '.mjs')]]
                resolved = next((candidate.resolve() for candidate in candidates if candidate.is_file()), None)
                self.assertIsNotNone(resolved, name)
                pending.append(resolved)
        producers.add(source_root / 'tests/docs-llms.test.mjs')
        self.assertIn(source_root / 'components/docs/llms.ts', producers)
        for file in sorted(producers):
            name = str(file.relative_to(source_root))
            with self.subTest(actual_producer=name):
                root, module, manifest = self.fixture()
                (root / 'unrelated-llm-note.txt').write_text('Synthetic unrelated control\n')
                self.git(root, 'add', '.'); self.git(root, 'commit', '-m', 'unrelated control')
                self.assertEqual(module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)['action'], 'skip')
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text((target.read_text() if target.exists() else '') + '\n')
                self.git(root, 'add', name); self.git(root, 'commit', '-m', 'actual LLM producer changed')
                before = (root / 'content/docs/coming-soon.json').read_bytes()
                if name == 'content/docs/coming-soon.json':
                    # This import is the deployed output itself. Unpublished body changes must hold,
                    # not start a regeneration against a baseline newer than the live manifest.
                    with self.assertRaisesRegex(ValueError, 'deployed'):
                        module.check_weekly(root, manifest, resolver=lambda *args: self.fail('unexpected lookup'))
                    continue
                result = module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)
                self.assertEqual(result['action'], 'refresh_needed', name)
                self.assertEqual(result['reasons'], ['generation_process_changed'])
                self.assertEqual(result['processFilesChanged'], [name])
                self.assertEqual((root / 'content/docs/coming-soon.json').read_bytes(), before)
                self.assertEqual(self.git(root, 'status', '--porcelain'), '')


    def test_newcomer_helper_role_and_check_each_trigger_real_history_refresh(self):
        # Synthetic committed histories drive the real cheap decision, not mocked fingerprints.
        for name in ('automation/newcomer_review.py', 'automation/skills/newcomer-review.md',
                     'automation/tests/test_newcomer_review.py'):
            with self.subTest(path=name):
                root, module, manifest = self.fixture()
                before = (root / 'content/docs/coming-soon.json').read_bytes()
                (root / 'synthetic-unrelated.txt').write_text('Synthetic unrelated control\n')
                self.git(root, 'add', '.'); self.git(root, 'commit', '-m', 'unrelated control')
                from unittest.mock import patch
                with patch.object(module.subprocess, 'check_output', wraps=subprocess.check_output) as commands:
                    skipped = module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)
                self.assertEqual(skipped['action'], 'skip')
                self.assertEqual(skipped['processFilesChanged'], [])
                self.assertTrue(commands.call_args_list)
                # No normal-skip author, factual reviewer, newcomer or helper subprocess.
                self.assertTrue(all(call.args[0][0] == 'git' for call in commands.call_args_list))
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('Synthetic newcomer process input\n')
                self.git(root, 'add', name); self.git(root, 'commit', '-m', 'newcomer input changed')
                result = module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)
                self.assertEqual(result['action'], 'refresh_needed')
                self.assertEqual(result['reasons'], ['generation_process_changed'])
                self.assertEqual(result['processFilesChanged'], [name])
                self.assertEqual((root / 'content/docs/coming-soon.json').read_bytes(), before)
                self.assertEqual(self.git(root, 'status', '--porcelain'), '')

    def test_active_newcomer_workflow_names_real_gate_and_keeps_skip_publication_boundaries(self):
        source_root = SCRIPT.parents[1]
        for name in ('automation/COORDINATOR.md', 'automation/WEEKLY.md'):
            body = (source_root / name).read_text()
            self.assertIn('newcomer_review.py capture', body)
            self.assertIn('newcomer_review.py validate', body)
            self.assertIn('--author-task-id', body)
            self.assertIn('--factual-reviewer-task-id', body)
            self.assertIn('skills/newcomer-review.md', body)
        weekly = (source_root / 'automation/WEEKLY.md').read_text()
        self.assertIn('Public AUTHOR and factual REVIEWER get separate fresh contexts: only frozen', weekly)
        self.assertIn('The distinct PUBLIC NEWCOMER receives only rendered public reader inputs', weekly)
        self.assertIn('weekly_check, newcomer_review, prepare_development', weekly)
        role = (source_root / 'automation/skills/newcomer-review.md').read_text()
        for token in ('reading-only', 'reviewerTaskId', 'inputManifestSha256', 'checkedRoutes',
                      'readerQuestion', 'blocking', 'observations', 'Talos'):
            self.assertIn(token, role)
        registry = json.loads((source_root / 'automation/corrections.json').read_bytes())
        self.assertIn('docs-newcomer-reading-review', [row['id'] for row in registry['requirements']])
        writing = (source_root / 'automation/skills/writing.md').read_text()
        for token in ('identity versus App ID at first relevant use',
                      'verified existing public escalation handoff', 'non-sensitive diagnostics',
                      'No repeated warning/provenance box or new support service'):
            self.assertIn(token, writing)

    def test_editorial_role_changes_refresh_only_coming_soon(self):
        root, module, manifest = self.fixture()
        self.assertEqual(module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)['action'], 'skip')
        role = 'automation/skills/editorial-review.md'
        (root / role).parent.mkdir(parents=True, exist_ok=True)
        (root / role).write_text('Synthetic editorial role\n')
        self.git(root, 'add', role); self.git(root, 'commit', '-m', 'editorial policy changed')
        result = module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)
        self.assertEqual(result['action'], 'refresh_needed')
        self.assertEqual(result['processFilesChanged'], [role])
        self.assertEqual(result['refreshVersions'], ['coming-soon'])
        self.assertEqual(self.git(root, 'status', '--porcelain'), '')

    def test_weekly_editorial_requires_the_current_bundle_and_report_before_committing(self):
        source_root = SCRIPT.parents[1]
        weekly = (source_root / 'automation/WEEKLY.md').read_text()
        skip = weekly.split('- `action=skip`:', 1)[1].split('\n', 1)[0]
        self.assertIn('every public author or reviewer', skip)
        section = weekly.split('### Dedicated editorial clarity gate', 1)[1]
        command = next(row for row in section.splitlines() if 'validate-editorial' in row)
        for token in ('--inputs', '--report', '--newcomer-report', '--document', '--author-task-id',
                      '--factual-reviewer-task-id', '--newcomer-task-id', '--editorial-task-id'):
            self.assertIn(token, command.split())
        self.assertIn('require the editorial validation above to pass immediately before committing', section)

    def test_security_privacy_role_changes_refresh_only_coming_soon(self):
        root, module, manifest = self.fixture()
        self.assertEqual(module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)['action'], 'skip')
        role = 'automation/skills/security-privacy-review.md'
        (root / role).parent.mkdir(parents=True, exist_ok=True)
        (root / role).write_text((SCRIPT.parents[1] / role).read_text())
        self.git(root, 'add', role)
        self.git(root, 'commit', '-m', 'security privacy reading policy changed')
        result = module.check_weekly(root, manifest, resolver=lambda *args: COMMIT)
        self.assertEqual(result['action'], 'refresh_needed')
        self.assertEqual(result['processFilesChanged'], [role])
        self.assertEqual(result['refreshVersions'], ['coming-soon'])
        self.assertEqual(self.git(root, 'status', '--porcelain'), '')

    def test_weekly_security_privacy_keeps_skip_and_requires_both_prior_reports(self):
        weekly = (SCRIPT.parents[1] / 'automation/WEEKLY.md').read_text()
        skip = weekly.split('- `action=skip`:', 1)[1].split('\n', 1)[0]
        self.assertIn('including editorial and security/privacy', skip)
        section = weekly.split('### Dedicated security and privacy reading gate', 1)[1]
        command = next(row for row in section.splitlines() if 'validate-security-privacy' in row)
        for token in ('--inputs', '--report', '--newcomer-report', '--editorial-report', '--document',
                      '--author-task-id', '--factual-reviewer-task-id', '--newcomer-task-id',
                      '--editorial-task-id', '--security-privacy-task-id'):
            self.assertIn(token, command.split())
        self.assertIn('require the security/privacy validation on the same final bytes', section)


    def test_failure_recovery_role_changes_refresh_only_coming_soon(self):
        root, module, manifest = self.fixture()
        resolver = lambda *args: COMMIT
        self.assertEqual(module.check_weekly(root, manifest, resolver=resolver)['action'], 'skip')
        role = 'automation/skills/failure-recovery-review.md'
        (root / role).parent.mkdir(parents=True, exist_ok=True)
        (root / role).write_text((SCRIPT.parents[1] / role).read_text())
        self.git(root, 'add', role)
        self.git(root, 'commit', '-m', 'failure recovery reading policy changed')
        result = module.check_weekly(root, manifest, resolver=resolver)
        self.assertEqual(result['action'], 'refresh_needed')
        self.assertEqual(result['processFilesChanged'], [role])
        self.assertEqual(result['refreshVersions'], ['coming-soon'])
        self.assertEqual(self.git(root, 'status', '--porcelain'), '')

    def test_weekly_failure_recovery_requires_exact_chain_and_skips_unchanged_input(self):
        weekly = (SCRIPT.parents[1] / 'automation/WEEKLY.md').read_text()
        skip = weekly.split('- `action=skip`:', 1)[1].split('\n', 1)[0]
        self.assertIn('skip every public author or reviewer', skip)
        self.assertIn('failure/recovery', skip)
        section = weekly.split('### Dedicated failure and recovery reading gate', 1)[1].split('## 4.', 1)[0]
        self.assertIn('in the early-admitted reader feedback batch', section)
        command = next(row for row in section.splitlines() if 'validate-failure-recovery' in row)
        for key in ('--inputs', '--report', '--newcomer-report', '--editorial-report', '--security-privacy-report',
                    '--document', '--author-task-id', '--factual-reviewer-task-id', '--newcomer-task-id',
                    '--editorial-task-id', '--security-privacy-task-id', '--failure-recovery-task-id'):
            self.assertIn(key, command.split())
        self.assertIn('Require the failure/recovery validation on the exact final bytes immediately before committing', section)


    def test_usability_role_and_browser_checks_trigger_process_refresh(self):
        root, module, manifest = self.fixture()
        resolver = lambda *args: COMMIT
        self.assertEqual(module.check_weekly(root, manifest, resolver=resolver)['action'], 'skip')
        paths = ('automation/skills/usability-accessibility-review.md', 'tests/browser/docs.spec.ts')
        for name in paths:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text((SCRIPT.parents[1] / name).read_text())
        self.git(root, 'add', *paths)
        self.git(root, 'commit', '-m', 'docs usability and browser QA inputs')
        result = module.check_weekly(root, manifest, resolver=resolver)
        self.assertEqual(result['action'], 'refresh_needed')
        self.assertEqual(result['refreshVersions'], ['coming-soon'])
        self.assertEqual(result['processFilesChanged'], list(paths))
        self.assertEqual(self.git(root, 'status', '--porcelain'), '')

    def test_weekly_usability_separates_reading_evidence_from_browser_qa(self):
        weekly = (SCRIPT.parents[1] / 'automation/WEEKLY.md').read_text()
        self.assertIn('usability/accessibility', weekly.split('- `action=skip`:', 1)[1].split('\n', 1)[0])
        section = weekly.split('### Dedicated usability and accessibility reading gate', 1)[1].split('## 4.', 1)[0]
        command = next(row for row in section.splitlines() if 'validate-usability-accessibility' in row)
        for token in ('--newcomer-report', '--editorial-report', '--security-privacy-report', '--failure-recovery-report',
                      '--failure-recovery-task-id', '--usability-accessibility-task-id'):
            self.assertIn(token, command.split())
        self.assertIn('separately requires the **actual browser** QA', section)
        self.assertIn('from `/docs` for the selected release', section)
        self.assertIn('exact final candidate immediately before committing', section)


    def test_visual_capture_and_role_are_watched_process_inputs(self):
        root, module, manifest = self.fixture()
        resolver = lambda *args: COMMIT
        self.assertEqual(module.check_weekly(root, manifest, resolver=resolver)['action'], 'skip')
        paths = ('automation/capture-visual-review.mjs', 'automation/skills/visual-design-review.md')
        for name in paths:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text((SCRIPT.parents[1] / name).read_text())
        self.git(root, 'add', *paths)
        self.git(root, 'commit', '-m', 'visual design capture and role')
        result = module.check_weekly(root, manifest, resolver=resolver)
        self.assertEqual(result['refreshVersions'], ['coming-soon'])
        self.assertEqual(result['processFilesChanged'], list(paths))
        self.assertEqual(self.git(root, 'status', '--porcelain'), '')

    def test_weekly_visual_gate_requires_owned_capture_and_original_reports(self):
        weekly = (SCRIPT.parents[1] / 'automation/WEEKLY.md').read_text()
        self.assertIn('visual design', weekly.split('- `action=skip`:', 1)[1].split('\n', 1)[0])
        section = weekly.split('### Dedicated visual design gate', 1)[1].split('## 4.', 1)[0]
        self.assertIn('node automation/capture-visual-review.mjs', section)
        self.assertIn('owned current-build listener', section)
        command = next(row for row in section.splitlines() if 'validate-visual-design' in row)
        for token in ('--visual-inputs', '--newcomer-report', '--editorial-report', '--security-privacy-report',
                      '--failure-recovery-report', '--usability-accessibility-report', '--visual-design-task-id'):
            self.assertIn(token, command.split())
        self.assertIn('on the exact final bytes before committing', section)


    def test_diagram_reading_role_triggers_refresh_without_generation_on_skip(self):
        root, module, manifest = self.fixture()
        resolver = lambda *args: COMMIT
        self.assertEqual(module.check_weekly(root, manifest, resolver=resolver)['action'], 'skip')
        role = 'automation/skills/diagram-accuracy-usefulness-review.md'
        (root / role).parent.mkdir(parents=True, exist_ok=True)
        (root / role).write_text((SCRIPT.parents[1] / role).read_text())
        self.git(root, 'add', role)
        self.git(root, 'commit', '-m', 'diagram review role')
        result = module.check_weekly(root, manifest, resolver=resolver)
        self.assertEqual(result['refreshVersions'], ['coming-soon'])
        self.assertEqual(result['processFilesChanged'], [role])
        self.assertEqual(self.git(root, 'status', '--porcelain'), '')

    def test_diagram_runbook_keeps_capture_distinct_from_regeneration(self):
        doc = (SCRIPT.parents[1] / 'automation/WEEKLY.md').read_text()
        self.assertIn('diagram accuracy/usefulness', doc.split('- `action=skip`:', 1)[1].split('\n', 1)[0])
        section = doc.split('### Dedicated diagram accuracy and usefulness gate', 1)[1].split('## 4.', 1)[0]
        self.assertIn('capture-diagram-review', section)
        self.assertIn('--with-diagram-observations', doc)
        self.assertIn('script- and network-disabled Chromium context', section)
        self.assertIn('This stage does not regenerate diagrams.', section)
        command = next(line for line in section.splitlines() if 'validate-diagram-review' in line)
        for token in ('--site-root', '--diagram-inputs', '--visual-design-report', '--diagram-review-task-id'):
            self.assertIn(token, command.split())
        self.assertIn('require a pass immediately before committing', section)


    def test_shared_repair_helper_is_watched_and_never_replaces_final_gates(self):
        root, module, manifest = self.fixture()
        resolver = lambda *args: COMMIT
        self.assertEqual(module.check_weekly(root, manifest, resolver=resolver)['action'], 'skip')
        helper = 'automation/review_repair.py'
        (root / helper).parent.mkdir(parents=True, exist_ok=True)
        (root / helper).write_text((SCRIPT.parents[1] / helper).read_text())
        self.git(root, 'add', helper)
        self.git(root, 'commit', '-m', 'shared repair gate')
        result = module.check_weekly(root, manifest, resolver=resolver)
        self.assertEqual(result['refreshVersions'], ['coming-soon'])
        self.assertEqual(result['processFilesChanged'], [helper])
        self.assertEqual(self.git(root, 'status', '--porcelain'), '')
        doc = (SCRIPT.parents[1] / 'automation/WEEKLY.md').read_text()
        loop = doc.split('### Shared feedback and repair loop', 1)[1].split('### Dedicated newcomer', 1)[0]
        self.assertIn('`reserved=true`', loop)
        self.assertIn('15 shared repair rounds', loop)
        self.assertIn('at most 13 early', loop)
        self.assertIn('at least two for reader feedback', loop)
        self.assertIn('two unsuccessful attempts at the same material issue', loop)
        self.assertIn('repair the current blueprint/mapping and the reusable input', loop)
        self.assertIn('collecting useful feedback', loop)
        self.assertIn('Do not treat a failing review as a passing predecessor', loop)
        final = doc.split('## 4. Allowed publication and live readback', 1)[1]
        self.assertIn('require all original factual', final)
        self.assertIn('not itself a publication approval', loop)


if __name__ == '__main__':
    unittest.main()
