"""Choose and freeze documentation sources from the public release catalog."""
from datetime import datetime
import re
import subprocess
import json
import urllib.error
import urllib.request
import urllib.parse

API = 'https://api.github.com/repos/pubky/paykit-rs'
RELEASE_PATHS = ('/repos/pubky/paykit-rs/releases', '/repositories/1100020143/releases')
REPOSITORY = 'pubky/paykit-rs'
POLICY = {'repository': REPOSITORY, 'selection': 'stable-with-0.1.1-rc'}
RELEASE_FIELDS = ('id', 'tag_name', 'published_at', 'prerelease', 'html_url')
SHA = re.compile(r'[0-9a-f]{40}')
SEMVER_CORE = r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)'


def configured_sources(config):
    if ('releasedSource' in config or config.get('defaultVersion', 'coming-soon') != 'coming-soon'
            or type(config.get('schemaVersion', 1)) is not int or config.get('schemaVersion', 1) != 1):
        raise ValueError('Unsupported documentation source configuration')
    source = config['source']
    if source != POLICY:
        raise ValueError('Unsupported public source selection policy')
    return {'coming-soon': source}


def require_selected_corpus(root):
    directory = root / 'content/docs'
    only = directory / 'coming-soon.json'
    if set(directory.rglob('*.json')) != {only} or only.is_symlink() or not only.is_file():
        raise ValueError('Checkout documentation corpus must contain only the selected document')


def qualified_ref(repository, kind, ref):
    if repository != REPOSITORY or kind not in ('branch', 'tag'):
        raise ValueError('Unsupported public source repository or ref kind')
    if not isinstance(ref, str) or len(ref.encode()) > 255 or '\x00' in ref:
        raise ValueError('Invalid source ref')
    qualified = 'refs/' + ('tags/' if kind == 'tag' else 'heads/') + ref
    if not ref or subprocess.run(['git', 'check-ref-format', qualified], capture_output=True).returncode:
        raise ValueError('Invalid source ref')
    return qualified


def release_identity(record):
    if (not isinstance(record, dict) or not set(RELEASE_FIELDS) <= record.keys()
            or type(record['id']) is not int or record['id'] <= 0 or not isinstance(record['html_url'], str)
            or type(record['prerelease']) is not bool or record.get('draft', False) is not False):
        raise ValueError('Invalid published release identity')
    published = record['published_at']
    if not isinstance(published, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z', published):
        raise ValueError('Invalid release publication timestamp')
    datetime.fromisoformat(published)
    ref = record['tag_name']
    qualified_ref(REPOSITORY, 'tag', ref)
    url = urllib.parse.urlsplit(record['html_url'])
    if (url.scheme != 'https' or url.netloc != 'github.com' or url.query or url.fragment
            or urllib.parse.unquote(url.path) != '/pubky/paykit-rs/releases/tag/' + ref):
        raise ValueError('Invalid public release URL')
    return {key: record[key] for key in RELEASE_FIELDS}


def stable_version(release):
    """Stable SemVer precedence; leading v is the Git tag convention, not normalized output."""
    if release['prerelease']:
        return None
    match = re.fullmatch(r'v?' + SEMVER_CORE + r'(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?',
                         release['tag_name'])
    return tuple(map(int, match.groups())) if match else None


def rc_number(release):
    # The repository uses rc9 as well as conventional SemVer rc.9. Never rewrite its tag.
    match = re.fullmatch(r'v?0\.1\.1-rc\.?(0|[1-9][0-9]*)', release['tag_name'])
    return int(match[1]) if match else None


def choose_release(rows):
    stable = [(key, row) for row in rows if (key := stable_version(row)) is not None]
    # Publication/ID break equal precedence ties only (e.g. build metadata).
    rank = lambda pair: (pair[0], pair[1]['published_at'], pair[1]['id'])
    highest, record = max(stable, key=rank, default=(None, None))
    if highest is None or highest < (0, 1, 1):
        candidates = [(n, row) for row in rows if (n := rc_number(row)) is not None]
        if candidates:
            _, record = max(candidates, key=rank)
    if record is None:
        raise ValueError('No published stable SemVer or eligible 0.1.1 release candidate is available')
    return record


def validate_frozen(source, frozen, commit, *, require_object=False):
    selection = frozen['sourceSelection']
    if source == POLICY:
        release = release_identity(frozen['release'])
        if stable_version(release) is None and rc_number(release) is None:
            raise ValueError('Frozen release is not an eligible published release')
        expected = {'repository': source['repository'], 'kind': 'tag', 'ref': release['tag_name']}
        if frozen.get('sourcePolicy') != source or selection != expected:
            raise ValueError('Frozen source selection does not match the release policy')
    elif 'selection' in source or selection != source:
        raise ValueError('Frozen source selection does not match the configured source')
    if frozen['sourceCommit'] != commit:
        raise ValueError('Frozen source selection does not match the expected commit')
    if source == POLICY or require_object or 'sourceObject' in frozen or 'qualifiedRef' in frozen:
        qualified = qualified_ref(selection['repository'], selection['kind'], selection['ref'])
        if (frozen.get('qualifiedRef') != qualified or not SHA.fullmatch(frozen.get('sourceObject') or '')
                or not SHA.fullmatch(commit)):
            raise ValueError('Frozen source selection requires the exact qualified ref, object and commit')


def source_matches(version, frozen):
    selection = frozen['sourceSelection']
    return (version['commit'] == frozen['sourceCommit'] and
            ('sourcePolicy' not in frozen or (version.get('kind', 'tag') == 'tag'
             and version.get('ref', version.get('tag')) == selection['ref']))
            and ('sourceObject' not in frozen or version.get('object', frozen['sourceObject']) == frozen['sourceObject']))


def source_metadata_issues(version, frozen):
    """Check every published identity copy, not just the primary ref used for selection."""
    selection = frozen['sourceSelection']
    repository, kind, ref = (selection[key] for key in ('repository', 'kind', 'ref'))
    commit = frozen['sourceCommit']
    release = frozen.get('release')
    deep_fields = {'qualifiedRef', 'object', 'release'}
    ref_fields = {'ref', 'kind'}
    display_fields = deep_fields | ref_fields | {'label', 'sourceUrl'}
    # An explicit commit-only lookup and a bare legacy snapshot have no frozen
    # ref-object proof. Preserve that historical skip, not a partial modern one.
    if ('sourcePolicy' not in frozen and 'sourceObject' not in frozen
            and (display_fields | {'branch', 'releaseUrl'}).isdisjoint(version)):
        return []
    # Retained tag/commit snapshots may carry labels/URLs without the modern bundle.
    modern = ('sourcePolicy' in frozen or not deep_fields.isdisjoint(version)
              or ('sourceObject' in frozen and not ref_fields.isdisjoint(version)))
    expected = {}
    if 'sourcePolicy' in frozen or not display_fields.isdisjoint(version):
        expected.update(label=ref, sourceUrl=f'https://github.com/{repository}/tree/{commit}')
    for key, value in (('kind', kind), ('ref', ref), (kind, ref)):
        if modern or key in version:
            expected[key] = value
    if modern:
        expected.update(qualifiedRef=frozen.get('qualifiedRef'), object=frozen.get('sourceObject'))
    if 'releaseUrl' in version:
        expected['releaseUrl'] = (release['html_url'] if release else
                                  f'https://github.com/{repository}/releases/tag/' + urllib.parse.quote(ref, safe='/')
                                  if kind == 'tag' else None)
    issues = [key for key, value in expected.items() if value is None or version.get(key) != value]
    opposite = 'branch' if kind == 'tag' else 'tag'
    if opposite in version:
        issues.append(opposite)
    if 'release' in version or (modern and release is not None):
        record = version.get('release')
        if (release is None or not isinstance(record, dict) or set(record) != set(release)
                or any(type(record[key]) is not type(value) or record[key] != value for key, value in release.items())):
            issues.append('release')
    return issues


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('Public-source HTTP redirects are not allowed')


def read_public(url, *, limit=2_000_000, missing=False):
    """Bound anonymous reads. Callers construct URLs at the approved, fixed origins."""
    request = urllib.request.Request(url, headers={
        'User-Agent': 'paykit-docs-public-source', 'Cache-Control': 'no-cache'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    try:
        with opener.open(request, timeout=30) as response:
            status, data, headers = response.status, response.read(limit + 1), response.headers
    except urllib.error.HTTPError as error:
        with error:
            if not missing or error.code != 404:
                raise
            status, data, headers = error.code, error.read(limit + 1), error.headers
    if status != 200 and not (missing and status == 404):
        raise ValueError('Unexpected public HTTP status: ' + str(status))
    if len(data) > limit:
        raise ValueError('Public response too large: ' + url)
    return status, data, headers


def fetch_release_page(url):
    _, data, headers = read_public(url)
    return json.loads(data), headers.get('Link', '')


def release_catalog(fetcher):
    rows = []
    for number in range(1, 26):
        page, link = fetcher(f'{API}/releases?per_page=100&page={number}')
        if not isinstance(page, list):
            raise ValueError('Invalid public release list')
        for row in page:
            if (not isinstance(row, dict) or type(row.get('draft')) is not bool
                    or 'published_at' not in row):
                raise ValueError('Invalid public release record')
            if not row['draft'] and row['published_at'] is not None:
                rows.append(release_identity(row))
        next_page = re.search(r'<([^>]+)>;\s*rel="next"', link)
        if not next_page:
            break
        location = urllib.parse.urlsplit(next_page[1])
        if (location.scheme != 'https' or location.netloc != 'api.github.com'
                or location.path not in RELEASE_PATHS or location.fragment
                or urllib.parse.parse_qs(location.query, keep_blank_values=True) != {
                    'per_page': ['100'], 'page': [str(number + 1)]}):
            raise ValueError('Invalid public release pagination')
    else:
        raise ValueError('Public release pagination exceeds the scan limit')
    if not rows:
        raise ValueError('No published public releases are available')
    return rows


def select_sources(policies, resolver, fetcher=None, *, require_object=False):
    if set(policies) != {'coming-soon'}:
        raise ValueError('Unsupported documentation track')
    return {'coming-soon': select_source(policies['coming-soon'], resolver, fetcher, require_object=require_object)}


def select_source(source, resolver, fetcher=None, *, require_object=False):
    result = {}
    if 'selection' in source:
        if source != POLICY:
            raise ValueError('Unsupported public source selection policy')
        record = choose_release(release_catalog(fetcher or fetch_release_page))
        selection = {'repository': REPOSITORY, 'kind': 'tag', 'ref': record['tag_name']}
        result.update(sourcePolicy=dict(source), release=record)
    else:
        selection = dict(source)
    resolution = resolver(*(selection[key] for key in ('repository', 'kind', 'ref')))
    if isinstance(resolution, str):  # A release catalog lookup always requires the full object identity.
        resolution = {'sourceCommit': resolution}
    result.update(resolution, sourceSelection=selection)
    validate_frozen(source, result, result['sourceCommit'], require_object=require_object)
    return result


def read_ref(repository, kind, ref, record, *, expected_object=None):
    """Resolve the exact named ref and peel annotated tags, retaining the outer object."""
    qualified = qualified_ref(repository, kind, ref)
    selected = record(API + '/git/ref/' + urllib.parse.quote(qualified[5:], safe='/'), 'ref.json')
    target = selected['object']
    object_sha = target['sha']
    if selected['ref'] != qualified or not SHA.fullmatch(object_sha):
        raise ValueError('Invalid exact ref receipt')
    if expected_object is not None and object_sha != expected_object:
        raise ValueError('Source ref object moved since the frozen selection')
    seen = set()
    while kind == 'tag' and target['type'] == 'tag':
        sha = target['sha']
        if sha in seen or len(seen) >= 16 or not SHA.fullmatch(sha):
            raise ValueError('Invalid or cyclic tag object')
        tag = record(API + '/git/tags/' + sha, 'tag.json' if not seen else f'tag-{sha}.json')
        seen.add(sha)
        if tag['sha'] != sha:
            raise ValueError('Mismatched tag object')
        target = tag['object']
    if target['type'] != 'commit' or not SHA.fullmatch(target['sha']):
        raise ValueError('Source ref did not resolve to a commit')
    return {'qualifiedRef': qualified, 'sourceObject': object_sha, 'sourceCommit': target['sha']}
