"""Reconcile the pinned Playwright list and list,json reporters' raw stdout."""
import argparse
import hashlib
import json
from pathlib import Path
import re


LOCATION = re.compile(r'(?:tests/browser/)?([\w-]+\.spec\.ts):([1-9]\d*):([1-9]\d*) › (\S.*)')
SUMMARY = re.compile(r'(\d+) passed \(\d+(?:\.\d+)?(?:ms|s|m|h|d)\)')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_fields(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), 'duplicate Playwright JSON field')
    return result


def identity(location):
    match = LOCATION.fullmatch(location)
    require(match, f'unexpected Playwright location: {location}')
    file, line, col, title = match.groups()
    return f'tests/browser/{file}:{line}:{col} › {title}'


def reconcile(list_bytes, run_bytes):
    lines = list_bytes.decode().strip().splitlines()
    require(len(lines) >= 3 and lines[0] == 'Listing tests:', 'missing browser test list')
    planned = [identity(line.strip()) for line in lines[1:-1]]
    count = re.fullmatch(r'Total: (\d+) tests? in (\d+) files?', lines[-1])
    require(count and int(count[1]) == len(planned) == len(set(planned))
            and int(count[2]) == len({s.split(':')[0] for s in planned}), 'browser list totals disagree')

    # The list reporter can write its pass summary either side of the JSON.
    # Start at the reporter's unindented object, not at a brace in a test title.
    text = run_bytes.decode()
    starts = list(re.finditer(r'(?m)^\{', text))
    require(len(starts) == 1, 'expected exactly one Playwright JSON report')
    report, end = json.JSONDecoder(object_pairs_hook=unique_fields).raw_decode(text, starts[0].start())
    trailer = text[end:].strip()
    before = [line.strip() for line in text[:starts[0].start()].splitlines() if SUMMARY.fullmatch(line.strip())]
    for summary in before + ([trailer] if trailer else []):
        match = SUMMARY.fullmatch(summary)
        require(match and int(match[1]) == len(planned), 'unexpected browser reporter trailer or pass count')
    require(report['errors'] == [], 'browser reporter errors')
    stats = report['stats']
    for key, value in (('expected', len(planned)), ('skipped', 0), ('flaky', 0), ('unexpected', 0)):
        require(type(stats[key]) is int and stats[key] == value, 'browser result totals do not match all passes')
    observed = []

    def collect(suite, titles):
        for spec in suite.get('specs', []):
            require(spec['ok'] is True and len(spec['tests']) == 1, 'browser case did not pass exactly once')
            test = spec['tests'][0]
            require(test['expectedStatus'] == 'passed' and test['status'] == 'expected' and len(test['results']) == 1
                    and test['results'][0]['status'] == 'passed', 'browser case was not a clean pass')
            title = ' › '.join([*titles, spec['title']])
            observed.append(identity(f"{spec['file']}:{spec['line']}:{spec['column']} › {title}"))
        for child in suite.get('suites', []):
            collect(child, [*titles, child['title']])

    for suite in report['suites']:
        collect(suite, [])
    require(sorted(planned) == sorted(observed), 'listed and passed browser identities differ')
    return planned


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--list', dest='listed', type=Path, required=True)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--candidate', required=True)
    args = parser.parse_args()
    require(re.fullmatch(r'[a-f0-9]{64}', args.candidate), 'invalid candidate fingerprint')
    data = [path.read_bytes() for path in (args.listed, args.run)]
    ids = reconcile(*data)
    result = dict(candidate=args.candidate, planned=len(ids), passed=len(ids), identities=ids)
    for key, path, body in zip(('rawList', 'rawRun'), (args.listed, args.run), data):
        result[key] = dict(path=str(path.absolute()), sha256=hashlib.sha256(body).hexdigest())
    print(json.dumps(result))


if __name__ == '__main__':
    main()
