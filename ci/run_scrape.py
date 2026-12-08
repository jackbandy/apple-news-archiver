'''
ci/run_scrape.py

Runs get_stories.main() on a GitHub Actions runner with three CI-only
adjustments, leaving get_stories.py itself unchanged:

1. After the scraper's Appium session starts, clear any first-launch prompt
   or tip popover (the same routine as ci/warm_up.py). These reappear when
   News relaunches on a fresh simulator and cover the feed.
2. Scroll with a short press before the drag. The scraper's swipe holds for
   1 s first, which on the runner reads as a long-press and never scrolls.
3. Save screenshots after the first long-presses to ci_debug/.
4. Stop scrolling the home page after SCRAPE_SOFT_SECONDS (default 900)
   and save the stories found so far. get_stories.py's own limit
   (MAX_RUN_SECONDS) exits without saving anything, and a scrape on a
   hosted runner takes 9-15 minutes, so a slow runner lost the whole run.
   That hard limit is raised to SCRAPE_HARD_SECONDS (default 1200) so the
   soft stop gets there first.
'''
import os
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, 'ci'))
os.chdir(REPO)

from selenium.webdriver.common.action_chains import ActionChains  # noqa: E402
from selenium.webdriver.common.actions.action_builder import ActionBuilder  # noqa: E402
from selenium.webdriver.common.actions.pointer_input import PointerInput  # noqa: E402
from selenium.webdriver.common.actions import interaction  # noqa: E402

import get_stories  # noqa: E402
import util.gestures  # noqa: E402
import warm_up  # noqa: E402

_start_driver = get_stories.start_driver
_long_press = util.gestures.long_press
_driver = {}
_presses = {'n': 0}


def start_driver(**kwargs):
    driver = _start_driver(**kwargs)
    _driver['d'] = driver
    time.sleep(8)
    warm_up.clear_screens(driver, 'scrape', max_steps=8)
    warm_up.dump(driver, 'scrape_start')
    return driver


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


def long_press(driver, x, y, duration=1.5):
    _long_press(driver, x, y, duration=duration)
    _presses['n'] += 1
    if _presses['n'] <= 2:
        warm_up.dump(driver, 'scrape_longpress_{}'.format(_presses['n']))


SOFT_SECONDS = int(os.environ.get('SCRAPE_SOFT_SECONDS', '900'))
HARD_SECONDS = int(os.environ.get('SCRAPE_HARD_SECONDS', '1200'))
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
            yield i
    return attempts()


get_stories.start_driver = start_driver
get_stories.swipe = swipe
get_stories.range = _range
get_stories.MAX_RUN_SECONDS = HARD_SECONDS
util.gestures.long_press = long_press

if __name__ == '__main__':
    _run_start['t'] = time.time()
    get_stories.main()
