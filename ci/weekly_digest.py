"""Write a weekly summary of the Apple News collection as Markdown.

Usage: python ci/weekly_digest.py OUT.md [DAYS]

Counts the last DAYS days (default 7) of "Collect Apple News stories" runs
on master, sorts them into worked / never got a Mac / other failures, and
adds up the stories saved in data_output/json over the same days. It then
adds two tables for the week: the top sources in Top Stories and in Trending
side by side, and the hour (Chicago time) when new stories first showed up.
Needs the gh CLI with GH_TOKEN and GH_REPO set (the workflow does this).
"""
import glob
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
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


# Labels the feed shows in place of the publisher; the real publisher is
# then the first part of the headline ("CBS News, Senate defeats ...").
LABELS = {'video', 'developing', 'breaking', 'live', 'apple news plus'}
# A "headline" that is only a time and maybe a byline ("8 hours ago",
# "4 hours ago, Jesse David Fox"). On those cards the real headline was
# saved in `publication`.
TIME_ONLY = re.compile(
    r'^(?:\d+\s+(?:minute|hour|day|week)s?\s+ago|yesterday|just now)(?:,\s*(.{1,60}))?$', re.I)
BYLINE = re.compile(r"[^\W\d_][\w.'’\-]*(?:\s+[^\W\d_][\w.'’\-]*){0,7}")
# Suffixes the feed adds after a headline: ", 3 hours ago", ", Apple News Plus, Byline".
TRAILING = re.compile(
    r',\s*(?:\d+\s+(?:minute|hour|day|week)s?\s+ago|apple news plus)\b.*$', re.I)


def timestamp_only(headline):
    match = TIME_ONLY.fullmatch(headline)
    if not match:
        return False
    byline = match.group(1)
    if not byline:
        return True
    words = byline.split()
    return bool(BYLINE.fullmatch(byline) and all(
        word[0].isupper() or (word == 'and' and 0 < i < len(words) - 1)
        for i, word in enumerate(words)))


def normalize(story):
    """Return (publication, headline) with the scraper's known mix-ups undone.

    publication is '' when the scraper didn't capture one.
    """
    pub = (story.get('publication') or '').strip()
    headline = (story.get('headline') or '').strip()
    if pub.lower() in LABELS:
        pub, _, rest = headline.partition(', ')
        if not rest:
            pub, rest = '', headline
        headline = rest
    elif timestamp_only(headline) or len(pub.split()) > 6:
        # Headline saved as the publication; what's in `headline` is a time
        # or a byline (e.g. "Ryleigh Nucilli").
        pub, headline = '', pub
    for label in ('DEVELOPING', 'BREAKING', 'LIVE', 'Video'):
        if headline.startswith(label + ', '):
            headline = headline[len(label) + 2:]
    return pub, TRAILING.sub('', headline).strip()


def source_of(story):
    """The story's publication, or '' when the scraper didn't capture one."""
    return normalize(story)[0]


def story_key(story):
    # Apple News+ stories are saved without a link. The same card can be
    # saved with or without its publisher and with a changing "N hours ago"
    # suffix, so key on the cleaned-up headline alone.
    if story.get('link'):
        return story['link']
    pub, headline = normalize(story)
    return ('', headline.casefold() or pub.casefold())


def scrape_files():
    """Yield (time, data) for every saved scrape, oldest first."""
    found = []
    for path in glob.glob('data_output/json/*.json'):
        name = os.path.basename(path)[:-5]
        try:
            found.append((datetime.strptime(name, '%Y-%m-%d_%H-%M-%S'), path))
        except ValueError:
            continue
    for when, path in sorted(found):
        try:
            with open(path) as f:
                yield when, json.load(f)
        except (OSError, ValueError):
            continue


def stories(since_local, until_local):
    """Totals for the week, plus what the weekly tables need.

    Reads every scrape, older ones too, so a story only counts as new in
    the hour table if it was never collected before this week.
    """
    scrapes = total = 0
    links = set()
    first_seen = set()
    sources = {'top': defaultdict(set), 'trending': defaultdict(set)}
    no_source = {'top': set(), 'trending': set()}
    new_by_hour = {'top': Counter(), 'trending': Counter()}
    scrapes_by_hour = Counter()
    for when, data in scrape_files():
        if when >= until_local:
            break
        in_week = when >= since_local
        if in_week:
            scrapes += 1
            scrapes_by_hour[when.hour] += 1
            total += int(data.get('story_count') or 0)
        for s in data.get('stories', []):
            key = story_key(s)
            section = s.get('section')
            if key not in first_seen:
                first_seen.add(key)
                if in_week and section in new_by_hour:
                    new_by_hour[section][when.hour] += 1
            if not in_week:
                continue
            links.add(key)
            if section in sources:
                pub = source_of(s)
                if pub:
                    sources[section][pub].add(key)
                else:
                    no_source[section].add(key)
    tables = {
        'sources': {sec: Counter({p: len(k) for p, k in by_pub.items()}) for sec, by_pub in sources.items()},
        'no_source': {sec: len(k) for sec, k in no_source.items()},
        'new_by_hour': new_by_hour,
        'scrapes_by_hour': scrapes_by_hour,
    }
    return scrapes, total, len(links), tables


def cell(text):
    return str(text).replace('|', '\\|')


def ranked(counter, n):
    return sorted(counter.items(), key=lambda kv: (-kv[1], kv[0].lower()))[:n]


def source_table(tables, n=10):
    top = ranked(tables['sources']['top'], n)
    trend = ranked(tables['sources']['trending'], n)
    missing = tables['no_source']
    if not top and not trend and not missing['top'] and not missing['trending']:
        return ['', 'No Top Stories or Trending stories were collected this week.']
    lines = [
        '', '**Top sources this week** (different stories from each source)', '',
        '| # | Top Stories | Stories | Trending | Stories |',
        '|---|---|---|---|---|',
    ]
    for i in range(max(len(top), len(trend))):
        a = top[i] if i < len(top) else ('', '')
        b = trend[i] if i < len(trend) else ('', '')
        lines.append('| {} | {} | {} | {} | {} |'.format(i + 1, cell(a[0]), a[1], cell(b[0]), b[1]))
    if missing['top'] or missing['trending']:
        lines += ['', 'Stories saved without a source, left out above: {} in Top Stories, {} in Trending.'.format(
            missing['top'], missing['trending'])]
    return lines


def hour_label(h):
    return '{} {}'.format(h % 12 or 12, 'AM' if h < 12 else 'PM')


def hour_table(tables):
    new, runs = tables['new_by_hour'], tables['scrapes_by_hour']
    lines = [
        '', '**When new stories first showed up** (Chicago time; a story counts in the hour of the first scrape that saw it)', '',
        '| Hour | Scrapes | New in Top Stories | New in Trending |',
        '|---|---|---|---|',
    ]
    for h in range(24):
        lines.append('| {} | {} | {} | {} |'.format(hour_label(h), runs[h], new['top'][h], new['trending'][h]))
    lines.append('| **Total** | {} | {} | {} |'.format(
        sum(runs.values()), sum(new['top'].values()), sum(new['trending'].values())))
    return lines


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
    scrapes, story_total, unique, tables = stories(tz_now - timedelta(days=days), tz_now)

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
    lines += source_table(tables)
    lines += hour_table(tables)
    with open(out, 'w') as f:
        f.write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
