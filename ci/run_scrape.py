'''
ci/run_scrape.py

Runs get_stories.main() on a GitHub Actions runner with three CI-only
adjustments, leaving get_stories.py itself unchanged:

1. After the scraper's Appium session starts, clear any first-launch prompt
   or tip popover (the same routine as ci/warm_up.py). These reappear when
   News relaunches on a fresh simulator and cover the feed.
2. Scroll with a short press before the drag. The scraper's swipe holds for
   1 s first, which on the runner reads as a long-press and never scrolls.
3. Save a screenshot of the feed when collection starts to ci_debug/.
4. Stop scrolling the home page after SCRAPE_SOFT_SECONDS (default 900)
   and save the stories found so far. get_stories.py's own limit
   (MAX_RUN_SECONDS) exits without saving anything, and a scrape on a
   hosted runner takes 9-15 minutes, so a slow runner lost the whole run.
   That hard limit is raised to SCRAPE_HARD_SECONDS (default 1320) so the
   soft stop gets there first.
5. Keep the stories already found when collection stops early. An error
   inside collect_home_page (for example a story cell that disappears
   while it is being read) made main() skip saving; the wrapper returns
   the stories collected up to that point instead. If the hard limit
   fires, it saves them before exiting.
6. Make sure News is on the Today feed, not inside an article. If a
   long-press opens a story and the edge swipe doesn't go back, or News
   reopens on the last article it showed, the scraper is left on a page
   it can't scroll or collect from. The wrapper taps the article's Back
   button when one is showing, at the start and after each swipe back.
7. When a run finds fewer than CI_FEW_STORIES (default 5) stories, print
   a short summary of what is on screen to the job log. Screenshots are
   only in the run's artifact, which isn't always reachable.
8. Close Apple's promotional sheet (AMSUIEngagementView, which shows
   "Cannot Connect" on the runner) when it covers the feed. It appears a
   few seconds after News opens for the second time on the same
   simulator, after the start-up check has passed, so it is checked again
   at the start of each scroll attempt.
'''
import os
import sys
import time
import xml.etree.ElementTree as ET

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, 'ci'))
os.chdir(REPO)

from selenium.webdriver.common.action_chains import ActionChains  # noqa: E402
from selenium.webdriver.common.actions.action_builder import ActionBuilder  # noqa: E402
from selenium.webdriver.common.actions.pointer_input import PointerInput  # noqa: E402
from selenium.webdriver.common.actions import interaction  # noqa: E402

from appium.webdriver.common.appiumby import AppiumBy  # noqa: E402

import get_stories  # noqa: E402
import warm_up  # noqa: E402

_start_driver = get_stories.start_driver
_driver = {}
FEW_STORIES = int(os.environ.get('CI_FEW_STORIES', '5'))


def screen_summary(driver, tag, limit=60):
    '''Print the named, on-screen elements: enough to tell which page News is on.'''
    try:
        root = ET.fromstring(driver.page_source)
    except Exception as e:
        print('CI screen [{}]: no page source ({})'.format(tag, type(e).__name__))
        return
    lines = []
    for el in root.iter():
        kind = (el.get('type') or el.tag).replace('XCUIElementType', '')
        name = el.get('name') or el.get('label') or ''
        if kind in ('CollectionView', 'ScrollView', 'NavigationBar', 'Sheet', 'Alert'):
            pass  # always useful, even when XCUITest marks them not visible
        elif el.get('visible') != 'true' or len(name) < 3:
            continue
        elif kind not in ('Button', 'Cell', 'Other', 'StaticText', 'Link', 'Image', 'Window'):
            continue
        lines.append('{} "{}" at {},{} size {}x{}'.format(
            kind, name[:80], el.get('x'), el.get('y'), el.get('width'), el.get('height')))
    print('CI screen [{}]: {} named elements{}'.format(
        tag, len(lines), '' if len(lines) <= limit else ', first {}'.format(limit)))
    for line in lines[:limit]:
        print('  ' + line)


def _shown(driver, by, value):
    out = []
    for el in driver.find_elements(by, value):
        try:
            if el.is_displayed():
                out.append(el)
        except Exception:
            pass
    return out


def leave_article(driver, why):
    '''Tap Back until no article's Back button is showing (at most 3 times).'''
    for _ in range(3):
        backs = _shown(driver, AppiumBy.ACCESSIBILITY_ID, 'BackButton')
        if not backs:
            return
        print('CI: {}: an article is open; tapping Back'.format(why))
        try:
            backs[0].click()
        except Exception as e:
            print('CI: Back tap failed ({})'.format(type(e).__name__))
        time.sleep(2)
    screen_summary(driver, why + ', still not on the feed')


ENGAGEMENT_SHEETS = ('AMSUIEngagementView', 'AMSUIEngagementWrapperView')
# The sheet's dismiss button is usually Close; its "Cannot Connect" variant shows Cancel.
CLOSE_BUTTON = ("type == 'XCUIElementTypeButton' AND "
                "(name == 'Close' OR label == 'Close' OR name == 'Cancel' OR label == 'Cancel')")


def close_engagement_sheet(driver, why):
    '''Tap Close (or Cancel) on Apple's promotional sheet if it is covering the feed.'''
    try:
        if not any(driver.find_elements(AppiumBy.ACCESSIBILITY_ID, name)
                   for name in ENGAGEMENT_SHEETS):
            return False
        for el in _shown(driver, AppiumBy.IOS_PREDICATE, CLOSE_BUTTON):
            print('CI: {}: promotional sheet is covering the feed; tapping Close/Cancel'.format(why))
            el.click()
            time.sleep(2)
            return True
    except Exception as e:
        print('CI: closing the promotional sheet failed ({})'.format(type(e).__name__))
    return False


def start_driver(**kwargs):
    driver = _start_driver(**kwargs)
    _driver['d'] = driver
    time.sleep(8)
    warm_up.clear_screens(driver, 'scrape', max_steps=8)
    leave_article(driver, 'start')
    time.sleep(5)
    close_engagement_sheet(driver, 'start')
    warm_up.dump(driver, 'scrape_start')
    return driver


_back_swipe = get_stories.back_swipe


def back_swipe(driver, window_height):
    # collect_home_page calls this after a long-press opened a story.
    _back_swipe(driver, window_height)
    time.sleep(1.5)
    leave_article(driver, 'after swiping back')


def swipe(driver, from_x, from_y, to_x, to_y, duration=1.0):
    actions = ActionChains(driver)
    actions.w3c_actions = ActionBuilder(
        driver, mouse=PointerInput(interaction.POINTER_TOUCH, 'touch'))
    actions.w3c_actions.pointer_action.move_to_location(from_x, from_y)
    actions.w3c_actions.pointer_action.pointer_down()
    actions.w3c_actions.pointer_action.pause(0.05)
    actions.w3c_actions.pointer_action.move_to_location(to_x, to_y)
    actions.w3c_actions.pointer_action.pause(0.05)
    actions.w3c_actions.pointer_action.release()
    actions.perform()


SOFT_SECONDS = int(os.environ.get('SCRAPE_SOFT_SECONDS', '900'))
HARD_SECONDS = int(os.environ.get('SCRAPE_HARD_SECONDS', '1320'))
_run_start = {'t': time.time()}
_builtin_range = range


def _range(*args):
    # collect_home_page scrolls with `for attempt in range(40)`. Ending that
    # loop early makes it return the stories collected so far, which main()
    # then saves. Every other range() call is left alone.
    if args != (40,):
        return _builtin_range(*args)

    def attempts():
        for i in _builtin_range(40):
            elapsed = time.time() - _run_start['t']
            if elapsed > SOFT_SECONDS:
                print('CI soft limit: stopping home-page collection after '
                      '{:.0f}s to save what was found'.format(elapsed))
                return
            if 'd' in _driver:
                close_engagement_sheet(_driver['d'], 'attempt {}'.format(i + 1))
            yield i
    return attempts()


_collect_home_page = get_stories.collect_home_page


def _stories_so_far(tb):
    # The traceback keeps collect_home_page's frame alive; read its list.
    while tb is not None:
        if tb.tb_frame.f_code is _collect_home_page.__code__:
            return list(tb.tb_frame.f_locals.get('stories') or [])
        tb = tb.tb_next
    return []


def collect_home_page(driver, run_time):
    stories = _collect_or_recover(driver, run_time)
    if len(stories) < FEW_STORIES:
        screen_summary(driver, 'only {} stories'.format(len(stories)))
    return stories


def _collect_or_recover(driver, run_time):
    try:
        return _collect_home_page(driver, run_time)
    except Exception as e:
        stories = _stories_so_far(e.__traceback__)
        print('CI: collection stopped by {}; keeping the {} stories found so far'
              .format(type(e).__name__, len(stories)))
        return stories
    except SystemExit as e:
        # get_stories.py's hard time limit. main() won't save, so save here.
        stories = _stories_so_far(e.__traceback__)
        if stories:
            get_stories.save_stories(stories)
            get_stories.save_json(stories, run_time)
            print('CI: hard limit hit; saved the {} stories found so far'
                  .format(len(stories)))
        raise


get_stories.collect_home_page = collect_home_page
get_stories.start_driver = start_driver
get_stories.back_swipe = back_swipe
get_stories.swipe = swipe
get_stories.range = _range
get_stories.MAX_RUN_SECONDS = HARD_SECONDS

if __name__ == '__main__':
    _run_start['t'] = time.time()
    get_stories.main()
