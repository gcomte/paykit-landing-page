"""Synthetic public HTTP fixtures only; no SDK execution or live-source claims."""
import hashlib
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
import urllib.response
from email.message import Message

sys.path.insert(0, str(Path(__file__).parents[1]))

SCRIPT = Path(__file__).parents[1] / 'prepare_development.py'
OLD, NEW, OBJECT = 'a' * 40, 'b' * 40, 'c' * 40
API = 'https://api.github.com/repos/pubky/paykit-rs'
RAW = 'https://raw.githubusercontent.com/pubky/paykit-rs'
PACKAGES = ('paykit-lib', 'paykit-sdk', 'paykit-ffi')


def comparison(base, target, files):
    pair = f'{base}...{target}'
    return {'url': f'{API}/compare/{pair}', 'html_url': f'https://github.com/pubky/paykit-rs/compare/{pair}',
            'base_commit': {'sha': base}, 'merge_base_commit': {'sha': base},
            'status': 'identical' if base == target else 'ahead',
            'commits': [] if base == target else [{'sha': target}], 'files': files}


class Response(io.BytesIO):
    status = 200
    headers = {}


class PrepareDevelopmentTests(unittest.TestCase):
    def fixture(self, kind='tag', ref='synthetic/v-next'):
        self.assertTrue(SCRIPT.is_file(), 'Public-source preparation command is missing')
        spec = importlib.util.spec_from_file_location('prepare_development', SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        from test_release_source import allow_concrete_fixture
        allow_concrete_fixture(module)
        temporary = tempfile.TemporaryDirectory(prefix='synthetic-preparation-')
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name) / 'site'
        (root / 'automation/blueprints').mkdir(parents=True)
        (root / 'content/docs').mkdir(parents=True)
        source = {'repository': 'pubky/paykit-rs', 'kind': kind, 'ref': ref}
        (root / 'docs-generation.json').write_text(json.dumps({'source': source}))
        (root / 'content/docs/coming-soon.json').write_text(json.dumps({
            'version': {'commit': OLD}, 'lastUpdated': '2000-01-01'}))
        (root / 'automation/blueprints/coming-soon.json').write_text(json.dumps({
            'evidence': [{'path': 'paykit-lib/src/synthetic.rs'}]}))
        namespace = 'tags' if kind == 'tag' else 'heads'
        self.qualified = f'refs/{namespace}/{ref}'
        self.ref_url = API + '/git/ref/' + namespace + '/' + ref
        self.compare_url = API + f'/compare/{OLD}...{NEW}'
        self.replies = {
            self.ref_url: json.dumps({'ref': self.qualified, 'object': {
                'type': 'tag' if kind == 'tag' else 'commit', 'sha': OBJECT if kind == 'tag' else NEW}}).encode(),
            API + '/git/tags/' + OBJECT: json.dumps({'sha': OBJECT, 'object': {'type': 'commit', 'sha': NEW}}).encode(),
            self.compare_url: json.dumps(comparison(OLD, NEW, [
                {'filename': 'docs/synthetic-change.md', 'status': 'modified'},
                {'filename': 'vectors/huge.json', 'status': 'modified'},
                {'filename': 'deleted.rs', 'status': 'removed'}])).encode(),
        }
        self.files = {p: ('Synthetic public fixture: ' + p + '\n').encode() for p in (
            'README.md', 'CHANGELOG.md', 'skills/paykit/SKILL.md',
            'paykit-lib/src/synthetic.rs', 'docs/synthetic-change.md')}
        for number, package in enumerate(PACKAGES, 1):
            self.files[package + '/Cargo.toml'] = (
                f'[package]\nname = "{package}"\nversion = "0.0.{number}-synthetic"\n'
                'rust-version = "1.80"\n[dependencies]\nfixture = { version = "1", features = ["synthetic"] }\n').encode()
            url = f'https://crates.io/api/v1/crates/{package}/0.0.{number}-synthetic'
            self.replies[url] = urllib.error.HTTPError(url, 404, 'Synthetic missing', {}, io.BytesIO(b'{"errors":[{"detail":"synthetic missing"}]}'))
        self.replies.update({f'{RAW}/{NEW}/{path}': data for path, data in self.files.items()})
        self.previous = b'[package]\nname = "paykit-lib"\nversion = "0.0.0-synthetic"\n'
        self.replies[f'{RAW}/{OLD}/paykit-lib/Cargo.toml'] = self.previous
        self.calls = []
        def http(request, timeout):
            self.assertEqual(timeout, 30)
            self.assertNotIn('Authorization', request.headers)
            self.calls.append(request.full_url)
            response = self.replies[request.full_url]
            if isinstance(response, Exception):
                raise response
            if isinstance(response, tuple):
                status, body = response
                response = Response(body)
                response.status = status
                return response
            return Response(response)
        self.http = http
        return root, Path(temporary.name) / 'frozen', module

    def prepare(self, module, root, output, commit=NEW):
        with patch.object(urllib.request.OpenerDirector, 'open', side_effect=self.http):
            return module.prepare_development(root, output, commit)


    def test_pinned_issue_template_config_is_inert_evidence_not_a_general_yaml_allowlist(self):
        root, output, module = self.fixture()
        name = '.github/ISSUE_TEMPLATE/config.yml'
        (root / 'automation/blueprints/coming-soon.json').write_text(json.dumps({'evidence': [{'path': name}]}))
        self.replies[f'{RAW}/{NEW}/{name}'] = b'blank_issues_enabled: false\n'
        self.prepare(module, root, output)
        self.assertEqual((output / name).read_bytes(), self.replies[f'{RAW}/{NEW}/{name}'])
        with self.assertRaises(ValueError):
            module.require_source_path('.github/workflows/build.yml')

    def test_a_renamed_evidence_file_is_not_required_at_its_old_path(self):
        root, output, module = self.fixture()
        old_path = 'paykit-lib/src/synthetic.rs'
        new_path = 'paykit-lib/src/renamed.rs'
        compare = json.loads(self.replies[self.compare_url])
        compare['files'].append({'filename': new_path, 'previous_filename': old_path, 'status': 'renamed'})
        self.replies[self.compare_url] = json.dumps(compare).encode()
        old_url = f'{RAW}/{NEW}/{old_path}'
        self.replies[f'{RAW}/{NEW}/{new_path}'] = self.replies.pop(old_url)
        self.prepare(module, root, output)
        index = json.loads((output / 'index.json').read_bytes())
        self.assertNotIn(old_url, self.calls)
        self.assertIn(new_path, {row['path'] for row in index['files']})

    def test_annotated_tag_freezes_renderer_inputs_with_exact_hashes(self):
        root, output, module = self.fixture()
        before = {p.relative_to(root): p.read_bytes() for p in root.rglob('*') if p.is_file()}
        self.prepare(module, root, output)
        index = json.loads((output / 'index.json').read_bytes())
        self.assertEqual({k: index[k] for k in ('repository', 'kind', 'ref', 'commit', 'previousCommit')}, {
            'repository': 'pubky/paykit-rs', 'kind': 'tag', 'ref': 'synthetic/v-next', 'commit': NEW, 'previousCommit': OLD})
        self.assertEqual({k: index['version'][k] for k in ('label', 'ref', 'tag', 'kind', 'qualifiedRef', 'object', 'commit', 'sourceUrl')}, {
            'label': 'synthetic/v-next', 'ref': 'synthetic/v-next', 'tag': 'synthetic/v-next', 'kind': 'tag',
            'qualifiedRef': self.qualified, 'object': OBJECT, 'commit': NEW,
            'sourceUrl': f'https://github.com/pubky/paykit-rs/tree/{NEW}'})
        self.assertNotIn('branch', index['version'])
        self.assertNotIn('lastUpdated', index)
        self.assertNotIn('lastUpdated', index['version'])
        self.assertNotIn('readiness', index['version'])
        rows = {row['path']: row for row in index['files']}
        self.assertEqual(set(rows), set(self.files))
        for path, data in self.files.items():
            self.assertEqual((output / path).read_bytes(), data)
            self.assertEqual(rows[path], {'path': path, 'url': f'{RAW}/{NEW}/{path}',
                'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
        self.assertEqual((output / 'previous/paykit-lib/Cargo.toml').read_bytes(), self.previous)
        self.assertEqual(index['previousLibraryManifest']['commit'], OLD)
        self.assertEqual(index['previousLibraryManifest']['sha256'], hashlib.sha256(self.previous).hexdigest())
        for number, package in enumerate(PACKAGES, 1):
            self.assertEqual(index['version']['packages'][package], {'version': f'0.0.{number}-synthetic',
                'rustVersion': '1.80', 'dependencies': {'fixture': {'version': '1', 'features': ['synthetic']}}, 'published': False})
        for name, url in (('ref.json', self.ref_url), ('tag.json', API + '/git/tags/' + OBJECT), ('compare.json', self.compare_url)):
            self.assertEqual((output / name).read_bytes(), self.replies[url])
        observations = json.loads((output / 'registry-observations.json').read_bytes())
        self.assertEqual([row['status'] for row in observations], [404, 404, 404])
        for row in observations:
            self.assertIn(b'synthetic missing', (output / row['bodyPath']).read_bytes())
        self.assertEqual(before, {p.relative_to(root): p.read_bytes() for p in root.rglob('*') if p.is_file()})

    def test_moved_ref_is_rejected_before_source_downloads_or_writes(self):
        root, output, module = self.fixture()
        self.replies[API + '/git/tags/' + OBJECT] = json.dumps({
            'sha': OBJECT, 'object': {'type': 'commit', 'sha': 'd' * 40}}).encode()
        with self.assertRaisesRegex(ValueError, 'moved|expected commit'):
            self.prepare(module, root, output)
        self.assertFalse(output.exists())
        self.assertEqual(self.calls, [self.ref_url, API + '/git/tags/' + OBJECT])

    def test_bad_literal_ref_is_not_normalized_or_looked_up(self):
        root, output, module = self.fixture(ref='synthetic//v-next')
        with self.assertRaisesRegex(ValueError, 'Invalid source ref'):
            self.prepare(module, root, output)
        self.assertEqual(self.calls, [])
        self.assertFalse(output.exists())

    def test_invalid_selection_identity_is_rejected_before_http(self):
        for field, value in (('repository', 'other/paykit-rs'), ('kind', 'revision')):
            with self.subTest(field=field):
                root, output, module = self.fixture()
                path = root / 'docs-generation.json'
                config = json.loads(path.read_bytes())
                config['source'][field] = value
                path.write_text(json.dumps(config))
                self.replies[API + '/git/ref/heads/synthetic/v-next'] = self.replies[self.ref_url]
                with self.assertRaisesRegex(ValueError, 'Unsupported public source'):
                    self.prepare(module, root, output)
                self.assertEqual(self.calls, [])
                self.assertFalse(output.exists())
        for value in ('B' * 40, NEW + ' ', 'not-a-commit'):
            with self.subTest(commit=value):
                root, output, module = self.fixture()
                with self.assertRaisesRegex(ValueError, 'Invalid commit'):
                    self.prepare(module, root, output, commit=value)
                self.assertEqual(self.calls, [])
        root, output, module = self.fixture()
        (root / 'content/docs/coming-soon.json').write_text(json.dumps({'version': {'commit': 'bad'}}))
        self.replies[API + f'/compare/bad...{NEW}'] = self.replies[self.compare_url]
        self.replies[f'{RAW}/bad/paykit-lib/Cargo.toml'] = self.previous
        with self.assertRaisesRegex(ValueError, 'Invalid commit'):
            self.prepare(module, root, output)
        self.assertEqual(self.calls, [])

    def test_ref_receipt_must_match_exact_namespace_and_object(self):
        for fault in ('wrong-namespace', 'bad-object', 'different-tag-object'):
            with self.subTest(fault=fault):
                root, output, module = self.fixture()
                selected = json.loads(self.replies[self.ref_url])
                if fault == 'wrong-namespace':
                    selected['ref'] = 'refs/heads/synthetic/v-next'
                elif fault == 'bad-object':
                    selected['object']['sha'] = 'not-a-sha'
                    self.replies[API + '/git/tags/not-a-sha'] = self.replies[API + '/git/tags/' + OBJECT]
                else:
                    tag = json.loads(self.replies[API + '/git/tags/' + OBJECT])
                    tag['sha'] = 'd' * 40
                    self.replies[API + '/git/tags/' + OBJECT] = json.dumps(tag).encode()
                self.replies[self.ref_url] = json.dumps(selected).encode()
                with self.assertRaisesRegex(ValueError, 'ref receipt|tag object'):
                    self.prepare(module, root, output)
                self.assertFalse(output.exists())

    def test_published_registry_metadata_is_validated_and_retained(self):
        root, output, module = self.fixture()
        url = 'https://crates.io/api/v1/crates/paykit-lib/0.0.1-synthetic'
        self.replies[url] = json.dumps({'version': {'crate': 'paykit-lib', 'num': '0.0.1-synthetic',
            'yanked': True, 'checksum': 'd' * 64}}).encode()
        self.prepare(module, root, output)
        package = json.loads((output / 'index.json').read_bytes())['version']['packages']['paykit-lib']
        self.assertTrue(package['published'])
        self.assertEqual({key: package.get(key) for key in ('yanked', 'checksum', 'referenceUrl')}, {
            'yanked': True, 'checksum': 'd' * 64,
            'referenceUrl': 'https://docs.rs/paykit-lib/0.0.1-synthetic/paykit_lib/'})
        observations = json.loads((output / 'registry-observations.json').read_bytes())
        self.assertEqual(observations[0]['status'], 200)
        self.assertEqual((output / observations[0]['bodyPath']).read_bytes(), self.replies[url])

    def test_registry_success_cannot_claim_a_different_or_malformed_package(self):
        for field, value in (('crate', 'unrelated'), ('num', '9.9.9'), ('yanked', 0), ('checksum', 'bad')):
            with self.subTest(field=field):
                root, output, module = self.fixture()
                registry = {'crate': 'paykit-lib', 'num': '0.0.1-synthetic', 'yanked': False, 'checksum': 'd' * 64}
                registry[field] = value
                self.replies['https://crates.io/api/v1/crates/paykit-lib/0.0.1-synthetic'] = json.dumps({'version': registry}).encode()
                with self.assertRaisesRegex(ValueError, 'Registry'):
                    self.prepare(module, root, output)
                self.assertFalse(output.exists())

    def test_unsafe_source_paths_are_rejected_before_download_or_write(self):
        for origin in ('evidence', 'compare'):
            with self.subTest(origin=origin):
                root, output, module = self.fixture()
                path = '../escaped.md'
                if origin == 'evidence':
                    (root / 'automation/blueprints/coming-soon.json').write_text(json.dumps({'evidence': [{'path': path}]}))
                else:
                    compare = json.loads(self.replies[self.compare_url])
                    compare['files'].append({'filename': path, 'status': 'modified'})
                    self.replies[self.compare_url] = json.dumps(compare).encode()
                self.replies[f'{RAW}/{NEW}/{path}'] = b'Synthetic traversal probe'
                with self.assertRaisesRegex(ValueError, 'Unsafe source path'):
                    self.prepare(module, root, output)
                self.assertNotIn(f'{RAW}/{NEW}/{path}', self.calls)
                self.assertFalse(output.exists())
                self.assertFalse((output.parent / 'escaped.md').exists())

    def test_output_must_be_empty_and_not_a_symlink_before_http(self):
        for mode in ('nonempty', 'symlink'):
            with self.subTest(mode=mode):
                root, output, module = self.fixture()
                if mode == 'nonempty':
                    output.mkdir()
                    (output / 'sentinel').write_bytes(b'Synthetic owned sentinel')
                else:
                    target = output.parent / 'empty-target'
                    target.mkdir()
                    output.symlink_to(target, target_is_directory=True)
                with self.assertRaisesRegex(ValueError, 'empty.*absolute|symlink'):
                    self.prepare(module, root, output)
                self.assertEqual(self.calls, [])
                if mode == 'nonempty':
                    self.assertEqual(list(output.iterdir()), [output / 'sentinel'])
                else:
                    self.assertEqual(list(target.iterdir()), [])

    def test_wrong_or_capped_compare_is_not_treated_as_complete(self):
        for fault in ('wrong-base', 'capped-files'):
            with self.subTest(fault=fault):
                root, output, module = self.fixture()
                compare = json.loads(self.replies[self.compare_url])
                if fault == 'wrong-base':
                    compare['base_commit']['sha'] = 'd' * 40
                else:
                    compare['files'] = [compare['files'][0]] * 300
                self.replies[self.compare_url] = json.dumps(compare).encode()
                with self.assertRaisesRegex(ValueError, 'compare|Compare'):
                    self.prepare(module, root, output)
                self.assertFalse(any(url.startswith(RAW) for url in self.calls))
                self.assertFalse(output.exists())

    def test_nonforward_comparisons_still_require_target_evidence(self):
        for status in ('behind', 'diverged'):
            with self.subTest(status=status):
                root, output, module = self.fixture()
                good = json.loads(self.replies[self.compare_url])
                if status == 'behind':
                    good.update(status=status, merge_base_commit={'sha': NEW}, commits=[], files=[])
                    wrong = {**good, 'merge_base_commit': {'sha': OLD}}
                else:
                    good.update(status=status, merge_base_commit={'sha': 'd' * 40})
                    wrong = {**good, 'commits': [{'sha': NEW}, {'sha': OLD}]}
                self.replies[self.compare_url] = json.dumps(wrong).encode()
                with self.assertRaisesRegex(ValueError, 'compare'):
                    self.prepare(module, root, output)
                self.assertFalse(output.exists())
                self.replies[self.compare_url] = json.dumps(good).encode()
                self.prepare(module, root, output)
                self.assertEqual((output / 'compare.json').read_bytes(), self.replies[self.compare_url])

    def test_identical_compare_needs_matching_identity_and_empty_delta(self):
        root, output, module = self.fixture()
        (root / 'content/docs/coming-soon.json').write_text(json.dumps({'version': {'commit': NEW}}))
        url = API + f'/compare/{NEW}...{NEW}'
        good = comparison(NEW, NEW, [])
        for field, wrong in [('url', self.compare_url), ('status', 'behind'), ('commits', [{'sha': NEW}]),
                             ('merge_base_commit', {'sha': OLD}), ('files', [{'filename': 'README.md', 'status': 'modified'}])]:
            with self.subTest(field=field):
                self.replies[url] = json.dumps({**good, field: wrong}).encode()
                bad_output = output.parent / field
                with self.assertRaisesRegex(ValueError, 'compare'):
                    self.prepare(module, root, bad_output)
                self.assertFalse(bad_output.exists())
        self.replies[url] = json.dumps(good).encode()
        self.prepare(module, root, output)
        self.assertEqual((output / 'compare.json').read_bytes(), self.replies[url])

    def test_only_bounded_text_source_files_are_frozen(self):
        for payload in (b'x' * 2_000_001, b'Synthetic binary\x00probe'):
            with self.subTest(size=len(payload)):
                root, output, module = self.fixture()
                self.replies[f'{RAW}/{NEW}/README.md'] = payload
                with self.assertRaisesRegex(ValueError, 'large|binary|text'):
                    self.prepare(module, root, output)
                self.assertFalse(output.exists())

    def test_redirects_cannot_contact_an_unapproved_host(self):
        root, output, module = self.fixture()
        foreign = 'https://unapproved.invalid/synthetic'
        def http(request):
            url = request.full_url
            self.calls.append(url)
            headers = Message()
            code, data = 200, self.replies.get(url)
            if url == self.ref_url:
                code, data = 302, b'Synthetic redirect'
                headers['Location'] = foreign
            elif url == foreign:
                data = self.replies[self.ref_url]
            if isinstance(data, Exception):
                raise data
            response = urllib.response.addinfourl(io.BytesIO(data), headers, url, code)
            response.msg = 'Synthetic HTTP fixture'
            return response
        with patch.object(urllib.request.HTTPSHandler, 'https_open', side_effect=http):
            with self.assertRaisesRegex(ValueError, 'redirect'):
                module.prepare_development(root, output, NEW)
        self.assertEqual(self.calls, [self.ref_url])
        self.assertFalse(output.exists())

    def test_cli_uses_explicit_commit_and_reports_failures_without_success(self):
        for offline in (False, True):
            with self.subTest(offline=offline):
                root, output, module = self.fixture()
                self.assertTrue(callable(getattr(module, 'main', None)), 'Preparation CLI entry point is missing')
                if offline:
                    self.replies[self.ref_url] = OSError('Synthetic offline error')
                stdout = io.StringIO()
                with patch.object(module, '__file__', str(root / 'automation/prepare_development.py')), \
                        patch.object(sys, 'argv', ['prepare_development.py', '--output', str(output), '--commit', NEW]), \
                        patch.object(urllib.request.OpenerDirector, 'open', side_effect=self.http), \
                        contextlib.redirect_stdout(stdout):
                    if offline:
                        with self.assertRaises(SystemExit) as stopped:
                            module.main()
                        self.assertEqual(stopped.exception.code, 1)
                    else:
                        module.main()
                result = json.loads(stdout.getvalue())
                self.assertEqual(result['action'], 'error' if offline else 'prepared')
                self.assertEqual((output / 'index.json').exists(), not offline)
                if not offline:
                    self.assertEqual(result['commit'], NEW)

    def test_registry_errors_are_never_reported_as_unpublished(self):
        for status in (201, 403, 429, 500):
            with self.subTest(status=status):
                root, output, module = self.fixture()
                url = 'https://crates.io/api/v1/crates/paykit-lib/0.0.1-synthetic'
                self.replies[url] = ((status, b'Synthetic unexpected success') if status == 201 else
                    urllib.error.HTTPError(url, status, 'Synthetic registry error', {}, io.BytesIO(b'Synthetic failure')))
                with self.assertRaises((OSError, ValueError)):
                    self.prepare(module, root, output)
                self.assertFalse(output.exists())

    def test_package_metadata_cannot_use_a_different_manifest_name(self):
        root, output, module = self.fixture()
        url = f'{RAW}/{NEW}/paykit-lib/Cargo.toml'
        self.replies[url] = self.replies[url].replace(b'name = "paykit-lib"', b'name = "unrelated"')
        with self.assertRaisesRegex(ValueError, 'manifest'):
            self.prepare(module, root, output)
        self.assertFalse(output.exists())

    def test_branch_and_lightweight_tag_keep_exclusive_identity(self):
        for kind in ('branch', 'tag'):
            with self.subTest(kind=kind):
                root, output, module = self.fixture(kind=kind)
                self.replies[self.ref_url] = json.dumps({'ref': self.qualified,
                    'object': {'type': 'commit', 'sha': NEW}}).encode()
                self.prepare(module, root, output)
                version = json.loads((output / 'index.json').read_bytes())['version']
                self.assertEqual(version[kind], 'synthetic/v-next')
                self.assertEqual(version['object'], NEW)
                self.assertEqual(version['qualifiedRef'], self.qualified)
                self.assertNotIn('tag' if kind == 'branch' else 'branch', version)
                self.assertEqual(self.calls[0], self.ref_url)
                self.assertFalse((output / 'tag.json').exists())

    def test_network_and_malformed_registry_failures_leave_no_snapshot(self):
        for error in (TimeoutError('Synthetic timeout'), b'{not-json'):
            with self.subTest(error=repr(error)):
                root, output, module = self.fixture()
                self.replies['https://crates.io/api/v1/crates/paykit-lib/0.0.1-synthetic'] = error
                with self.assertRaises((OSError, ValueError)):
                    self.prepare(module, root, output)
                self.assertFalse(output.exists())
        root, output, module = self.fixture()
        url = f'{RAW}/{NEW}/README.md'
        self.replies[url] = urllib.error.HTTPError(url, 404, 'Synthetic missing source', {}, io.BytesIO(b'Synthetic failure'))
        with self.assertRaises(urllib.error.HTTPError):
            self.prepare(module, root, output)
        self.assertFalse(output.exists())

    def test_nested_annotated_tags_are_peeled_without_losing_selected_object(self):
        root, output, module = self.fixture()
        inner = 'd' * 40
        self.replies[API + '/git/tags/' + OBJECT] = json.dumps({
            'sha': OBJECT, 'object': {'type': 'tag', 'sha': inner}}).encode()
        self.replies[API + '/git/tags/' + inner] = json.dumps({
            'sha': inner, 'object': {'type': 'commit', 'sha': NEW}}).encode()
        try:
            self.prepare(module, root, output)
        except ValueError as error:
            self.fail('Valid synthetic nested tag must resolve: ' + str(error))
        version = json.loads((output / 'index.json').read_bytes())['version']
        self.assertEqual((version['object'], version['commit']), (OBJECT, NEW))
        self.assertEqual((output / f'tag-{inner}.json').read_bytes(), self.replies[API + '/git/tags/' + inner])

    def policy_fixture(self):
        from test_release_source import POLICY, release
        root, output, module = self.fixture(ref='v0.1.1-rc9')
        source = {'repository': 'pubky/paykit-rs', 'kind': 'tag', 'ref': 'v0.1.1-rc9'}
        (root / 'docs-generation.json').write_text(json.dumps({'source': POLICY}))
        selected = release(tag=source['ref'])
        frozen = {'action': 'refresh_needed', 'sourcePolicy': POLICY, 'sourceSelection': source,
                  'sourceObject': OBJECT, 'qualifiedRef': self.qualified, 'sourceCommit': NEW, 'release': {k: selected[k] for k in ('id', 'tag_name', 'published_at', 'prerelease', 'html_url')}}
        selection = output.parent / 'gate.json'
        selection.write_text(json.dumps(frozen))
        self.replies[API + '/releases/' + str(selected['id'])] = json.dumps(selected).encode()
        return root, output, module, selection, frozen

    def test_frozen_gate_selection_prevents_midrun_retarget_to_a_new_release(self):
        from test_release_source import POLICY, release
        root, output, module, selection, frozen = self.policy_fixture()
        source, selected = frozen['sourceSelection'], frozen['release']
        # A newer release has appeared since the gate; preparation must never list it.
        self.replies[API + '/releases?per_page=100&page=1'] = json.dumps([release(99, 'newer-tag')]).encode()
        with patch.object(urllib.request.OpenerDirector, 'open', side_effect=self.http):
            try:
                module.prepare_development(root, output, NEW, selection=selection)
            except TypeError as error:
                self.fail('Preparation must consume the gate frozen selection: ' + str(error))
        index = json.loads((output / 'index.json').read_bytes())
        self.assertEqual({k: index[k] for k in source}, source)
        self.assertEqual(index['sourcePolicy'], POLICY)
        self.assertEqual(index['version']['release'], frozen['release'])
        self.assertEqual(index['version']['tag'], source['ref'])
        self.assertEqual(index['commit'], NEW)
        self.assertEqual(self.calls[0], API + '/releases/' + str(selected['id']))
        self.assertNotIn(API + '/releases?per_page=100&page=1', self.calls)
        self.assertEqual((output / 'release.json').read_bytes(), self.replies[self.calls[0]])

    def test_cli_accepts_frozen_gate_json_without_rediscovery(self):
        root, output, module, selection, frozen = self.policy_fixture()
        stdout = io.StringIO()
        with patch.object(module, '__file__', str(root / 'automation/prepare_development.py')), \
                patch.object(sys, 'argv', ['prepare_development.py', '--output', str(output), '--commit', NEW,
                                          '--selection', str(selection)]), \
                patch.object(urllib.request.OpenerDirector, 'open', side_effect=self.http), \
                contextlib.redirect_stdout(stdout):
            try:
                module.main()
            except SystemExit as error:
                self.fail('Preparation CLI must accept --selection: ' + str(error))
        self.assertEqual(json.loads(stdout.getvalue())['action'], 'prepared')
        index = json.loads((output / 'index.json').read_bytes())
        self.assertEqual(index['ref'], frozen['sourceSelection']['ref'])

    def test_dynamic_preparation_requires_frozen_selection_before_http(self):
        root, output, module, _, _ = self.policy_fixture()
        with patch.object(urllib.request.OpenerDirector, 'open', side_effect=self.http):
            with self.assertRaisesRegex(ValueError, 'frozen selection'):
                module.prepare_development(root, output, NEW)
        self.assertEqual(self.calls, [])
        self.assertFalse(output.exists())

    def test_frozen_selection_is_validated_against_policy_before_http(self):
        root, output, module, selection, frozen = self.policy_fixture()
        (root / 'docs-generation.json').write_text(json.dumps({'source': {
            **frozen['sourcePolicy'], 'kind': 'tag', 'ref': frozen['sourceSelection']['ref']}}))
        with patch.object(urllib.request.OpenerDirector, 'open', side_effect=self.http):
            with self.assertRaisesRegex(ValueError, 'selection|policy'):
                module.prepare_development(root, output, NEW, selection=selection)
        self.assertEqual(self.calls, [])
        self.assertFalse(output.exists())

    def test_explicit_config_cannot_be_overridden_by_a_frozen_gate(self):
        root, output, module, selection, frozen = self.policy_fixture()
        (root / 'docs-generation.json').write_text(json.dumps({'source': {
            'repository': 'pubky/paykit-rs', 'kind': 'tag', 'ref': 'different-explicit-tag'}}))
        with patch.object(urllib.request.OpenerDirector, 'open', side_effect=self.http):
            with self.assertRaisesRegex(ValueError, 'selection|source'):
                module.prepare_development(root, output, NEW, selection=selection)
        self.assertEqual(self.calls, [])
        self.assertFalse(output.exists())

    def test_anonymous_prepared_index_satisfies_resources_public_source_contract(self):
        from refresh_glossary import _validate_resources
        root, output, module, selection, frozen = self.policy_fixture()
        with patch.object(urllib.request.OpenerDirector, 'open', side_effect=self.http):
            module.prepare_development(root, output, NEW, selection=selection)
        index = json.loads((output / 'index.json').read_bytes())
        rows = {row['path']: row for row in index['files']}
        self.assertEqual(len(rows), len(index['files']))
        for path, data in self.files.items():
            self.assertEqual((output / path).read_bytes(), data)
            self.assertEqual(rows[path], {'path': path, 'url': f'{RAW}/{NEW}/{path}',
                'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
        self.assertEqual(index['commit'], NEW)
        self.assertEqual(index['ref'], frozen['sourceSelection']['ref'])
        self.assertTrue(self.calls)
        self.assertTrue(all(url.startswith((API + '/', RAW + '/', 'https://crates.io/api/v1/crates/'))
                            for url in self.calls))
        self.assertNotIn(API + '/releases?per_page=100&page=1', self.calls)
        page = {'title': 'Resources', 'group': 'Reference', 'kind': 'reference', 'sections': [
            {'id': 'get-started', 'title': 'Get started', 'paragraphs': ['Synthetic README reference.'],
             'evidence': ['synthetic-readme'], 'links': [{'label': 'README',
                'href': f'https://github.com/pubky/paykit-rs/blob/{NEW}/README.md'}]}]}
        document = {'version': {'commit': NEW}, 'pages': []}
        _validate_resources(page, document, 'coming-soon', output, index, [{'path': 'README.md'}])
        self.assertIs(index.get('publicOnly'), True)

    def stable_fixture(self, previous='d' * 40):
        from test_release_source import POLICY, release
        root, output, module = self.fixture(ref='v1.2.3')
        (root / 'docs-generation.json').write_text(json.dumps({'source': POLICY}))
        document = root / 'content/docs/coming-soon.json'
        document.write_text(json.dumps({'version': {'commit': previous}}))
        files = [] if previous == NEW else json.loads(self.replies[self.compare_url])['files']
        compare = comparison(previous, NEW, files)
        self.replies[API + f'/compare/{previous}...{NEW}'] = json.dumps(compare).encode()
        self.replies.setdefault(f'{RAW}/{previous}/paykit-lib/Cargo.toml', self.previous)
        row = release(tag='v1.2.3', prerelease=False)
        frozen = {'sourceSelection': {'repository': 'pubky/paykit-rs', 'kind': 'tag', 'ref': row['tag_name']},
                  'sourcePolicy': POLICY, 'release': {k: v for k, v in row.items() if k != 'draft'},
                  'sourceCommit': NEW, 'sourceObject': OBJECT, 'qualifiedRef': self.qualified,
                  'documentationCommit': previous, 'documentationContentHash': hashlib.sha256(document.read_bytes()).hexdigest()}
        self.replies[API + '/releases/' + str(row['id'])] = json.dumps(row).encode()
        gate = output.parent / 'gate.json'
        gate.write_text(json.dumps({'action': 'refresh_needed', 'refreshVersions': ['coming-soon'],
                                    'sourceCommit': 'e' * 40, 'selections': {'coming-soon': frozen}}))
        return root, output, module, gate, frozen

    def publish_fixture_package(self, package, *, yanked=False, fault=None):
        version = f'0.0.{PACKAGES.index(package) + 1}-synthetic'
        prefix = f'{package}-{version}'
        vcs = json.dumps({'git': {'sha1': OLD if fault == 'commit' else NEW}, 'path_in_vcs': package}).encode()
        rust = b'pub fn synthetic() {}\n'
        body = io.BytesIO()
        with tarfile.open(fileobj=body, mode='w:gz') as tar:
            members = [('.cargo_vcs_info.json', vcs), ('src/synthetic.rs', rust)]
            if fault == 'duplicate-vcs':
                members.insert(0, ('.cargo_vcs_info.json', b'null'))
            if fault == 'unsafe-path':
                members[1] = ('src/../../outside.rs', rust)
            for name, data in members:
                info = tarfile.TarInfo(f'{prefix}/{name}')
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        archive = body.getvalue()
        url = f'https://crates.io/api/v1/crates/{package}/{version}'
        self.replies[url] = json.dumps({'version': {'crate': package, 'num': version, 'yanked': yanked,
            'checksum': '0' * 64 if fault == 'checksum' else hashlib.sha256(archive).hexdigest()}}).encode()
        archive_url = f'https://static.crates.io/crates/{package}/{prefix}.crate'
        self.replies[archive_url] = archive
        self.replies[f'{RAW}/{NEW}/{package}/src/synthetic.rs'] = rust if fault != 'rust' else b'// Different source\n'
        return archive_url

    def test_stable_cli_uses_frozen_selection_and_reports_registry_observations(self):
        root, output, module, gate, frozen = self.stable_fixture()
        lib = self.publish_fixture_package('paykit-lib')
        sdk = self.publish_fixture_package('paykit-sdk')
        ffi = self.publish_fixture_package('paykit-ffi', yanked=True)
        stdout = io.StringIO()
        with patch.object(module, '__file__', str(root / 'automation/prepare_development.py')), \
                patch.object(sys, 'argv', ['prepare_development.py', '--version', 'coming-soon', '--output', str(output),
                                          '--commit', NEW, '--selection', str(gate)]), \
                patch.object(urllib.request.OpenerDirector, 'open', side_effect=self.http), \
                contextlib.redirect_stdout(stdout):
            module.main()
        self.assertEqual(json.loads(stdout.getvalue())['action'], 'prepared')
        index = json.loads((output / 'index.json').read_bytes())
        version = index['version']
        self.assertEqual(index['sourcePolicy'], frozen['sourcePolicy'])
        self.assertEqual(index['previousCommit'], frozen['documentationCommit'])
        self.assertEqual(index['previousLibraryManifest']['commit'], frozen['documentationCommit'])
        self.assertEqual(index['object'], version['object'])
        self.assertEqual(version['object'], frozen['sourceObject'])
        self.assertEqual(version['release'], frozen['release'])
        for package, archive in [('paykit-lib', lib), ('paykit-sdk', sdk), ('paykit-ffi', ffi)]:
            info = version['packages'][package]
            self.assertTrue(info['published'])
            self.assertEqual(info['yanked'], package == 'paykit-ffi')
            self.assertNotIn('verifiedSource', info)  # Git-pinned docs do not certify crate contents.
            self.assertNotIn(archive, self.calls)
        self.assertFalse(any('/releases?' in url for url in self.calls))

    def test_released_refuses_missing_frozen_selection_or_frozen_object_drift_before_downloads(self):
        root, output, module, gate, _ = self.stable_fixture()
        with patch.object(urllib.request.OpenerDirector, 'open', side_effect=self.http):
            with self.assertRaisesRegex(ValueError, 'frozen selection'):
                module.prepare_development(root, output, NEW, version='coming-soon')
            self.assertEqual(self.calls, [])
            # A new annotated tag object at the same commit must not pass.
            self.replies[self.ref_url] = json.dumps({'ref': self.qualified, 'object': {'type': 'tag', 'sha': '9' * 40}}).encode()
            self.replies[API + '/git/tags/' + '9' * 40] = json.dumps({'sha': '9' * 40, 'object': {'type': 'commit', 'sha': NEW}}).encode()
            with self.assertRaisesRegex(ValueError, 'object.*moved|object.*frozen'):
                module.prepare_development(root, output, NEW, selection=gate, version='coming-soon')
        self.assertFalse(output.exists())
        self.assertNotIn(API + '/git/tags/' + '9' * 40, self.calls)

    def test_stable_git_release_does_not_require_a_registry_publication(self):
        root, output, module, gate, _ = self.stable_fixture()
        with patch.object(urllib.request.OpenerDirector, 'open', side_effect=self.http):
            module.prepare_development(root, output, NEW, selection=gate)
        version = json.loads((output / 'index.json').read_bytes())['version']
        self.assertEqual(version['tag'], 'v1.2.3')
        self.assertTrue(all(not pkg['published'] for pkg in version['packages'].values()))

    def test_optional_crate_verifier_rejects_mismatched_downloads(self):
        from verify_stable_package import verify_published_package
        for fault, expected in [('commit', 'commit'), ('rust', 'implementation differs'), ('checksum', 'checksum'),
                                ('duplicate-vcs', 'VCS receipt'), ('unsafe-path', 'Unsafe source path')]:
            with self.subTest(fault=fault):
                _, _, module = self.fixture()
                url = self.publish_fixture_package('paykit-lib', fault=fault)
                version = '0.0.1-synthetic'
                index = json.loads(self.replies[f'https://crates.io/api/v1/crates/paykit-lib/{version}'])['version']
                def read(path):
                    module.require_source_path(path)
                    return self.replies[f'{RAW}/{NEW}/{path}']
                with self.assertRaisesRegex(ValueError, expected):
                    verify_published_package('paykit-lib', {'version': version, 'checksum': index['checksum']},
                                             NEW, self.replies[url], read)

    def test_versioned_gate_refuses_an_incomplete_or_wrong_version_selection_before_http(self):
        for fault in ('sourceObject', 'qualifiedRef', 'documentationContentHash', 'track'):
            with self.subTest(fault=fault):
                root, output, module, gate, _ = self.stable_fixture()
                body = json.loads(gate.read_bytes())
                selection = body['selections']['coming-soon']
                if fault == 'track':
                    body['selections']['WRONG'] = body['selections'].pop('coming-soon')
                elif fault == 'documentationContentHash':
                    selection[fault] = '0' * 64
                else:
                    del selection[fault]
                gate.write_text(json.dumps(body))
                with patch.object(urllib.request.OpenerDirector, 'open', side_effect=self.http):
                    with self.assertRaisesRegex(ValueError, 'selection|baseline'):
                        module.prepare_development(root, output, NEW, selection=gate, version='coming-soon')
                self.assertEqual(self.calls, [])
                self.assertFalse(output.exists())


    def test_real_weekly_gate_missing_selections_cannot_fall_back_to_flat_selection(self):
        from test_weekly_check import COMMIT, WeeklyCheckTests
        weekly = WeeklyCheckTests()
        self.addCleanup(weekly.doCleanups)
        root, producer, deployed, upcoming, stable = weekly.selected_fixture()
        preparation_root, output, preparation = self.fixture()
        (root / 'automation/blueprints').mkdir()
        (root / 'automation/blueprints/coming-soon.json').write_text('{"evidence":[]}')
        weekly.git(root, 'add', 'automation/blueprints/coming-soon.json')
        weekly.git(root, 'commit', '-m', 'prepare producer fixture blueprint')
        document = root / 'content/docs/coming-soon.json'
        original = document.read_bytes()
        selection = preparation_root.parent / 'weekly-gate.json'

        def resolve(repo, kind, ref):
            return {'sourceCommit': COMMIT if ref == upcoming['tag_name'] else 'd' * 40,
                    'sourceObject': OBJECT, 'qualifiedRef': 'refs/tags/' + ref}

        gate = producer.check_weekly(root, deployed, force=True, resolver=resolve,
                                     fetcher=lambda _: ([upcoming, stable], ''))
        self.assertIn('coming-soon', gate['refreshVersions'])
        self.assertEqual(gate['selections']['coming-soon']['documentationContentHash'],
                         hashlib.sha256(original).hexdigest())
        self.assertNotIn('documentationContentHash', gate)
        selection.write_text(json.dumps(gate))
        # Confirm the authentic, intact record can reach the first lookup; no real HTTP.
        with patch.object(preparation, 'read_public', side_effect=RuntimeError('first approved lookup')) as http:
            with self.assertRaisesRegex(RuntimeError, 'first approved lookup'):
                preparation.prepare_development(root, output, COMMIT, selection=selection)
            http.assert_called_once()
        self.assertFalse(output.exists())

        document.write_bytes(original + b'\n')  # Same Paykit commit, different baseline bytes.
        without_map = {key: value for key, value in gate.items() if key != 'selections'}
        selection.write_text(json.dumps(without_map))
        with patch.object(preparation, 'read_public', side_effect=AssertionError('Incomplete weekly gate reached HTTP')) as http:
            with self.assertRaisesRegex(ValueError, 'Weekly gate.*selections'):
                preparation.prepare_development(root, output, COMMIT, selection=selection)
            http.assert_not_called()
        self.assertFalse(output.exists())
        self.assertEqual(document.read_bytes(), original + b'\n')

    def test_versioned_preparation_requires_each_original_baseline_field_before_http(self):
        for version, fixture in (('coming-soon', self.stable_fixture), ('coming-soon', self.policy_fixture)):
            for absent in ('documentationCommit', 'documentationContentHash'):
                with self.subTest(version=version, absent=absent):
                    root, output, module, gate, frozen = fixture()
                    document = (root / f'content/docs/{version}.json').read_bytes()
                    frozen.update(documentationCommit=json.loads(document)['version']['commit'],
                                  documentationContentHash=hashlib.sha256(document).hexdigest(),
                                  sourceObject=OBJECT, qualifiedRef=self.qualified)
                    del frozen[absent]
                    gate.write_text(json.dumps({'action': 'refresh_needed', 'refreshVersions': [version],
                                               'selections': {version: frozen}}))
                    with patch.object(module, 'read_public', side_effect=AssertionError('Incomplete baseline reached HTTP')) as http:
                        with self.assertRaisesRegex(ValueError, 'baseline'):
                            module.prepare_development(root, output, NEW, selection=gate, version=version)
                    http.assert_not_called()
                    self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
