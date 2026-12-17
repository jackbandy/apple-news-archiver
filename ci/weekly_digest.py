"""Write a weekly summary of the Apple News collection as Markdown.

Usage: python ci/weekly_digest.py OUT.md [DAYS]

Counts the last DAYS days (default 7) of "Collect Apple News stories" runs
on master, sorts them into worked / never got a Mac / other failures, and
adds up the stories saved in data_output/json over the same days. Needs the
gh CLI with GH_TOKEN and GH_REPO set (the workflow does this).
"""
import glob
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

REPO = os.environ['GH_REPO']
NO_RUNNER = 'was not acquired by Runner'


def gh(path):
    out = subprocess.run(['gh', 'api', path], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def collect_runs(since):
    runs, page = [], 1
    while True:
        data = gh('repos/{}/actions/workflows/collect.yml/runs?branch=master'
                  '&per_page=100&page={}&created=>={}'.format(REPO, page, since.strftime('%Y-%m-%dT%H:%M:%SZ')))
        batch = data.get('workflow_runs', [])
        runs += batch
        if len(batch) < 100:
            return [r for r in runs if r.get('status') == 'completed']
        page += 1


def never_got_runner(run_id, attempt):
    jobs = gh('repos/{}/actions/runs/{}/attempts/{}/jobs'.format(REPO, run_id, attempt)).get('jobs', [])
    for job in jobs:
        if job.get('conclusion') == 'cancelled' and not job.get('runner_name'):
            notes = gh('repos/{}/check-runs/{}/annotations'.format(REPO, job['id']))
            if any(NO_RUNNER in (n.get('message') or '') for n in notes):
                return True
    return False


def stories(since_local, until_local):
    scrapes = total = 0
    links = set()
    for path in glob.glob('data_output/json/*.json'):
        name = os.path.basename(path)[:-5]
        try:
            when = datetime.strptime(name, '%Y-%m-%d_%H-%M-%S')
        except ValueError:
            continue
        if not (since_local <= when < until_local):
            continue
        try:
            with open(path) as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        scrapes += 1
        total += int(data.get('story_count') or 0)
        # Apple News+ stories are saved without a link, so fall back to
        # publication and headline to tell them apart.
        links.update(s.get('link') or (s.get('publication'), s.get('headline'))
                     for s in data.get('stories', []))
    return scrapes, total, len(links)


def main():
    out = sys.argv[1]
    days = int(sys.argv[2]) if len(sys.argv) > 2 else 7
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)

    worked, no_mac, other = [], [], []
    saved_by_retry = 0
    for run in collect_runs(since):
        attempt = run.get('run_attempt') or 1
        if run.get('conclusion') == 'success':
            worked.append(run)
            # The retry workflow re-runs as github-actions[bot]; a re-run by
            # hand is credited to the person who pressed it.
            if attempt > 1 and (run.get('triggering_actor') or {}).get('login') == 'github-actions[bot]':
                saved_by_retry += 1
        elif never_got_runner(run['id'], attempt):
            no_mac.append(run)
        else:
            other.append(run)
    total_runs = len(worked) + len(no_mac) + len(other)

    # Story files are named in the scraper's local time (America/Chicago).
    tz_now = datetime.now()
    scrapes, story_total, unique = stories(tz_now - timedelta(days=days), tz_now)

    lines = [
        'Apple News collection for the {} days ending {}.'.format(days, now.strftime('%b %d, %Y')),
        '',
        '| | Count |',
        '|---|---|',
        '| Runs | {} |'.format(total_runs),
        '| Worked | {} |'.format(len(worked)),
        '| Never got a Mac runner | {} |'.format(len(no_mac)),
        '| Other failures | {} |'.format(len(other)),
        '| Saved by the automatic retry | {} |'.format(saved_by_retry),
        '| Scrapes saved | {} |'.format(scrapes),
        '| Stories collected | {} |'.format(story_total),
        '| Different stories | {} |'.format(unique),
    ]
    if other:
        lines += ['', 'Other failures, worth a look:']
        lines += ['- [{}]({})'.format(r['created_at'][:16].replace('T', ' ') + ' UTC', r['html_url']) for r in other]
    with open(out, 'w') as f:
        f.write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
