"""Summarize fresh CI reports without printing test properties or request data."""
import json
from pathlib import Path
import xml.etree.ElementTree as ET


print("### CampusLife verification\n")
print("| Suite | Passed | Failed or errored | Skipped |")
print("| --- | ---: | ---: | ---: |")
for suite, directory in [('Unit', 'surefire'), ('Integration', 'failsafe')]:
    files = sorted(Path(f'target/{directory}-reports').glob('TEST-*.xml'))
    if not files:
        print(f'| {suite} | No report | — | — |')
        continue
    reports = [ET.parse(path).getroot() for path in files]
    total, failures, errors, skipped = (
        sum(int(report.attrib[field]) for report in reports)
        for field in ('tests', 'failures', 'errors', 'skipped')
    )
    print(f'| {suite} | {total - failures - errors - skipped} | {failures + errors} | {skipped} |')

browser = Path('target/browser-tests/results.json')
if browser.is_file():
    report = json.loads(browser.read_text())
    scenarios = report['scenarios']
    passed = sum(item['passed'] for item in scenarios)
    print(f'| Browser | {passed} | {len(scenarios) - passed} | — |')
    if not report['passed']:
        print('\nBrowser run incomplete or failed. Only recorded scenarios are counted.')
else:
    print('| Browser | No report | — | — |')
