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


get_stories.start_driver = start_driver
get_stories.swipe = swipe
util.gestures.long_press = long_press

if __name__ == '__main__':
    get_stories.main()
