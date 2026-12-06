"""Focused tests for the read-only overview source check."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).parents[1]))

SCRIPT = Path(__file__).parents[1] / 'check_source.py'
OLD = 'a' * 40
NEW = 'b' * 40


class CheckSourceTests(unittest.TestCase):
    def fixture(self):
        self.assertTrue(SCRIPT.is_file(), 'The read-only source-check command is missing')
        spec = importlib.util.spec_from_file_location('check_source', SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        from test_release_source import allow_concrete_fixture
        allow_concrete_fixture(module)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        (root / 'content/docs').mkdir(parents=True)
        config = {'source': {'repository': 'pubky/paykit-rs', 'kind': 'tag', 'ref': 'v1'}}
        (root / 'docs-generation.json').write_text(json.dumps(config))
        doc = {'version': {'commit': OLD, 'tag': 'v1'}, 'pages': [{'slug': 'overview'}]}
        for version in ('coming-soon',):
            (root / f'content/docs/{version}.json').write_text(json.dumps(doc))
        return root, module

    def test_unchanged_source_skips_without_writes(self):
        root, module = self.fixture()
        before = {str(p.relative_to(root)): (p.read_bytes(), p.stat().st_mtime_ns)
                  for p in root.rglob('*') if p.is_file()}
        calls = []
        def resolve(repository, kind, ref):
            calls.append((repository, kind, ref))
            return OLD
        result = module.check_source(root, 'coming-soon', 'overview', resolver=resolve)
        self.assertEqual(result['action'], 'skip')
        self.assertEqual(result['reason'], 'source_unchanged')
        self.assertEqual(calls, [('pubky/paykit-rs', 'tag', 'v1')])
        self.assertEqual(before, {str(p.relative_to(root)): (p.read_bytes(), p.stat().st_mtime_ns)
                                  for p in root.rglob('*') if p.is_file()})


    def test_force_requests_a_refresh_even_when_unchanged(self):
        root, module = self.fixture()
        result = module.check_source(root, 'coming-soon', 'overview', force=True,
                                     resolver=lambda *args: OLD)
        self.assertEqual(result['action'], 'refresh_needed')
        self.assertEqual(result['reason'], 'forced')

    def test_explicit_modern_page_source_requires_complete_metadata_without_writing(self):
        root, module = self.fixture()
        path = root / 'content/docs/coming-soon.json'
        original = json.loads(path.read_bytes())
        published = {**original['version'], 'kind': 'tag', 'ref': 'v1', 'label': 'v1',
                     'sourceUrl': f'https://github.com/pubky/paykit-rs/tree/{OLD}'}
        for absent in (None, 'label', 'sourceUrl'):
            with self.subTest(absent=absent):
                snapshot = dict(published)
                if absent:
                    del snapshot[absent]
                path.write_text(json.dumps({**original, 'version': snapshot, 'lastUpdated': '2026-11-18'}))
                before = path.read_bytes(), path.stat().st_mtime_ns
                gate = module.check_source(root, 'coming-soon', 'overview', resolver=lambda *args: OLD)
                self.assertEqual(gate['action'], 'refresh_needed' if absent else 'skip')
                self.assertEqual(gate['reason'], 'source_metadata_invalid' if absent else 'source_unchanged')
                self.assertEqual(gate.get('sourceMetadataIssues'), [absent] if absent else None)
                self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)

    def test_modern_catalog_snapshot_requires_consistent_ref_object_and_release(self):
        from test_release_source import POLICY, release, stable, identity
        root, module = self.fixture()
        (root / 'docs-generation.json').write_text(json.dumps({'source': POLICY}))
        row = release()
        release_record = {key: row[key] for key in ('id', 'tag_name', 'published_at', 'prerelease', 'html_url')}
        ref = release_record['tag_name']
        identity = {'qualifiedRef': 'refs/tags/' + ref, 'sourceCommit': OLD, 'sourceObject': 'd' * 40}
        path = root / 'content/docs/coming-soon.json'
        original = json.loads(path.read_bytes())
        modern = {'commit': OLD, 'ref': ref, 'tag': ref, 'kind': 'tag', 'label': ref,
                  'sourceUrl': f'https://github.com/pubky/paykit-rs/tree/{OLD}',
                  'qualifiedRef': identity['qualifiedRef'], 'object': identity['sourceObject'],
                  'release': release_record}
        for field, invalid in ((None, None), ('tag', 'v-other'), ('tag', None), ('ref', None),
                               ('kind', None), ('branch', ref), ('qualifiedRef', 'refs/heads/' + ref),
                               ('qualifiedRef', None), ('object', None), ('object', 'e' * 40),
                               ('release', None), ('release', {**release_record, 'id': release_record['id'] + 1}),
                               ('release', {**release_record, 'prerelease': int(release_record['prerelease'])}),
                               ('releaseUrl', 'https://github.com/pubky/paykit-rs/releases/tag/v-other')):
            with self.subTest(field=field, invalid=invalid):
                snapshot = dict(modern)
                if field and invalid is None:
                    del snapshot[field]
                elif field:
                    snapshot[field] = invalid
                path.write_text(json.dumps({**original, 'version': snapshot}))
                before = path.read_bytes(), path.stat().st_mtime_ns
                result = module.check_source(root, 'coming-soon', 'overview', resolver=lambda *args: identity,
                                             fetcher=lambda _: ([stable(), row], ''))
                self.assertEqual(result['action'], 'refresh_needed' if field else 'skip')
                if field and (field != 'object' or invalid is None):
                    self.assertEqual(result.get('sourceMetadataIssues'), [field])
                self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)

    def test_selected_branch_change_requests_a_refresh(self):
        root, module = self.fixture()
        config = json.loads((root / 'docs-generation.json').read_text())
        config['source'].update(kind='branch', ref='feature/docs')
        (root / 'docs-generation.json').write_text(json.dumps(config))
        calls = []
        def resolve(*args):
            calls.append(args)
            return NEW
        result = module.check_source(root, 'coming-soon', 'overview', resolver=resolve)
        self.assertEqual(result['action'], 'refresh_needed')
        self.assertEqual(result['reason'], 'source_changed')
        self.assertEqual(result['documentationCommit'], OLD)
        self.assertEqual(result['sourceCommit'], NEW)
        self.assertEqual(calls, [('pubky/paykit-rs', 'branch', 'feature/docs')])
        self.assertEqual(json.loads((root / 'content/docs/coming-soon.json').read_text())['version']['commit'], OLD)

    def test_lookup_failure_is_not_a_skip(self):
        root, module = self.fixture()
        def unavailable(*args):
            raise OSError('public source unavailable')
        with self.assertRaisesRegex(OSError, 'unavailable'):
            module.check_source(root, 'coming-soon', 'overview', resolver=unavailable)

    def test_resolver_keeps_tag_namespace_and_never_falls_back(self):
        from unittest.mock import patch
        _, module = self.fixture()
        ref_url = 'https://api.github.com/repos/pubky/paykit-rs/git/ref/tags/v1'
        tag_url = 'https://api.github.com/repos/pubky/paykit-rs/git/tags/' + NEW
        replies = {ref_url: {'ref': 'refs/tags/v1', 'object': {'type': 'tag', 'sha': NEW}},
                   tag_url: {'sha': NEW, 'object': {'type': 'commit', 'sha': OLD}}}
        with patch.object(module, 'read_public', side_effect=lambda url: (200, json.dumps(replies[url]), {})) as opened:
            self.assertEqual(module.resolve_source('pubky/paykit-rs', 'tag', 'v1'), OLD)
            self.assertEqual([call.args[0] for call in opened.call_args_list], [ref_url, tag_url])
        with patch.object(module, 'read_public') as opened:
            with self.assertRaisesRegex(ValueError, 'Invalid source ref'):
                module.resolve_source('pubky/paykit-rs', 'tag', 'invalid ref')
            opened.assert_not_called()

    def test_cli_lookup_failure_returns_error_and_nonzero_exit(self):
        import contextlib
        import io
        import socket
        import sys
        from test_release_source import POLICY
        from unittest.mock import patch
        root, module = self.fixture()
        (root / 'docs-generation.json').write_text(json.dumps({'source': POLICY}))
        output = io.StringIO()
        with patch.object(sys, 'argv', ['check_source.py', '--version', 'coming-soon', '--page', 'overview']), \
                patch.object(module, '__file__', str(root / 'automation/check_source.py')), \
                patch.object(socket, 'getaddrinfo', side_effect=AssertionError('Offline CLI test reached DNS')), \
                patch('release_source.read_public', side_effect=OSError('offline')) as catalog, \
                patch.object(module, 'read_public', side_effect=AssertionError('Unexpected exact ref lookup')) as refs, \
                contextlib.redirect_stdout(output):
            with self.assertRaises(SystemExit) as stopped:
                module.main()
        catalog.assert_called_once_with('https://api.github.com/repos/pubky/paykit-rs/releases?per_page=100&page=1')
        refs.assert_not_called()
        self.assertEqual(stopped.exception.code, 1)
        self.assertEqual(json.loads(output.getvalue()),
                         {'action': 'error', 'reason': 'source_check_failed', 'detail': 'offline'})

    def test_development_policy_discovers_a_concrete_tag_and_returns_frozen_selection(self):
        from unittest.mock import patch
        from test_release_source import POLICY, release, stable, identity
        import release_source
        root, module = self.fixture()
        (root / 'docs-generation.json').write_text(json.dumps({'source': POLICY}))
        before = {p.relative_to(root): p.read_bytes() for p in root.rglob('*') if p.is_file()}
        calls = []
        def resolve(*args):
            calls.append(args)
            return identity(*args, commit=NEW)
        with patch.object(release_source, 'fetch_release_page', return_value=([stable(), release()], '')):
            try:
                result = module.check_source(root, 'coming-soon', 'overview', resolver=resolve)
            except KeyError as error:
                self.fail('Development checks must understand the newest-release policy: ' + str(error))
        self.assertEqual(result['action'], 'refresh_needed')
        self.assertEqual(result['sourceSelection'], {'repository': 'pubky/paykit-rs', 'kind': 'tag', 'ref': release()['tag_name']})
        self.assertEqual(result['sourcePolicy'], POLICY)
        self.assertEqual(result['release']['id'], release()['id'])
        self.assertEqual(calls, [('pubky/paykit-rs', 'tag', release()['tag_name'])])
        self.assertEqual(before, {p.relative_to(root): p.read_bytes() for p in root.rglob('*') if p.is_file()})

    def test_released_checks_highest_stable_not_its_current_document_tag(self):
        from test_release_source import POLICY, release, stable, identity
        root, module = self.fixture()
        (root / 'docs-generation.json').write_text(json.dumps({'source': POLICY}))
        rc = release(tag='v5.0.0-rc.1', prerelease=False)
        stable = release(18, 'v1.9.0', '2030-01-02T00:00:00Z', prerelease=False)
        def resolve(repo, kind, ref):
            self.assertEqual((repo, kind, ref), ('pubky/paykit-rs', 'tag', stable['tag_name']))
            return {'sourceObject': 'c' * 40, 'sourceCommit': OLD, 'qualifiedRef': 'refs/tags/' + ref}
        result = module.check_source(root, 'coming-soon', 'overview', resolver=resolve,
                                     fetcher=lambda _: ([rc, stable], ''))
        self.assertEqual(result['action'], 'refresh_needed')
        self.assertEqual(result['sourcePolicy'], POLICY)
        self.assertEqual(result['sourceObject'], 'c' * 40)

if __name__ == '__main__':
    unittest.main()
