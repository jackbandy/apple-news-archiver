'''
ci/warm_up.py

A CI runner starts with a brand-new simulator, so Apple News shows its
first-launch screens (welcome, notifications, location). This script opens
News once, taps through those screens until the Today feed appears, and saves
a screenshot + page source of each step to ci_debug/ for troubleshooting.

get_stories.py runs with noReset=True afterwards, so the onboarding state
carries over to the real collection runs on the same simulator.
'''
import os
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.chdir(REPO)

from appium.webdriver.common.appiumby import AppiumBy  # noqa: E402

from config import (  # noqa: E402
    device_name_and_os, device_os, udid, APP_PATH, HEADLESS_SIMULATOR,
)
from util.appium_session import start_driver  # noqa: E402
from util.setup import (  # noqa: E402
    wda_needs_reinstall, clear_wda_derived_data, wait_for_wda_teardown,
    relaunch_simulator,
)

DEBUG_DIR = os.path.join(REPO, 'ci_debug')

# Tapped in this order of preference. Location is allowed (for local
# sections); notifications and other prompts are declined.
BUTTONS = [
    'Continue', 'Get Started', 'Start Reading',
    'Allow While Using App', 'Allow Once',
    'Don’t Allow', "Don't Allow", 'Not Now', 'No Thanks', 'Maybe Later',
    'Skip', 'Not now', 'OK', 'Done', 'Close',
    # Tip popovers ("Discover New Sections" etc.): the X button's name.
    'closeActionButton',
]


def dump(driver, tag):
    os.makedirs(DEBUG_DIR, exist_ok=True)
    try:
        driver.save_screenshot(os.path.join(DEBUG_DIR, 'warmup_{}.png'.format(tag)))
    except Exception as e:
        print('screenshot failed: {}'.format(e))
    try:
        with open(os.path.join(DEBUG_DIR, 'warmup_{}.xml'.format(tag)), 'w') as f:
            f.write(driver.page_source)
    except Exception as e:
        print('page source failed: {}'.format(e))


def popover_open(driver):
    for name in ('PopoverDismissRegion', 'bubbleTip'):
        if any(el.is_displayed() for el in driver.find_elements(AppiumBy.ACCESSIBILITY_ID, name)):
            return True
    return False


def feed_visible(driver):
    '''The Today tab bar is showing and nothing is covering the feed.'''
    today = [el for el in driver.find_elements(AppiumBy.ACCESSIBILITY_ID, 'Today')
             if el.get_attribute('type') == 'XCUIElementTypeButton']
    return bool(today) and not popover_open(driver)


def tap_system_alert(driver):
    '''System (SpringBoard) permission alerts are handled via mobile: alert.'''
    try:
        labels = driver.execute_script('mobile: alert', {'action': 'getButtons'}) or []
    except Exception:
        return None
    for label in BUTTONS:
        if label in labels:
            driver.execute_script('mobile: alert', {'action': 'accept', 'buttonLabel': label})
            return 'alert:' + label
    return None


def tap_app_button(driver):
    for label in BUTTONS:
        query = "type == 'XCUIElementTypeButton' AND (name == '{0}' OR label == '{0}')".format(
            label.replace("'", "\\'"))
        for el in driver.find_elements(AppiumBy.IOS_PREDICATE, query):
            try:
                if el.is_displayed():
                    el.click()
                    return label
            except Exception:
                pass
    # A popover with no recognised button: tap its dismiss region.
    for el in driver.find_elements(AppiumBy.ACCESSIBILITY_ID, 'PopoverDismissRegion'):
        try:
            if el.is_displayed():
                el.click()
                return 'PopoverDismissRegion'
        except Exception:
            pass
    return None


def swipe_feed(driver, up=True):
    size = driver.get_window_size()
    x = size['width'] // 2
    a, b = int(size['height'] * 0.7), int(size['height'] * 0.3)
    start, end = (a, b) if up else (b, a)
    driver.execute_script('mobile: dragFromToForDuration', {
        'duration': 0.3, 'fromX': x, 'fromY': start, 'toX': x, 'toY': end})


def clear_screens(driver, tag_prefix, max_steps=20):
    '''Tap through prompts/popovers until the feed is uncovered.'''
    idle = 0
    for step in range(1, max_steps + 1):
        tapped = tap_system_alert(driver) or tap_app_button(driver)
        if tapped:
            print('{} step {}: tapped {}'.format(tag_prefix, step, tapped))
            idle = 0
            time.sleep(3)
            dump(driver, '{}_{:02d}_{}'.format(
                tag_prefix, step, tapped.replace(':', '_').replace(' ', '_')))
            continue
        if feed_visible(driver):
            print('{}: feed visible and uncovered after {} steps'.format(tag_prefix, step))
            return True
        idle += 1
        if idle >= 4:
            print('{}: nothing to tap and feed not visible; giving up'.format(tag_prefix))
            return False
        time.sleep(4)
    return feed_visible(driver)


def probe_gestures(driver):
    '''Run the scraper's own long-press and swipe once and record what the
    screen shows, so a failed scrape can be diagnosed from ci_debug/.'''
    from util.gestures import long_press, swipe, tap
    size = driver.get_window_size()
    cells = sorted(
        [c for c in driver.find_elements(AppiumBy.CLASS_NAME, 'XCUIElementTypeCell')
         if c.size['height'] >= 60 and c.location['y'] >= 60],
        key=lambda c: c.location['y'])
    if not cells:
        print('probe: no story cells visible')
        return
    c = cells[0]
    x = c.location['x'] + c.size['width'] // 2
    y = c.location['y'] + c.size['height'] // 2
    first_y = c.location['y']
    print('probe: long-press at {}, {}'.format(x, y))
    long_press(driver, x, y, duration=1.5)
    for wait in (0.1, 1.0, 2.0):
        time.sleep(wait)
        found = driver.find_elements(AppiumBy.ACCESSIBILITY_ID, 'Copy Link')
        print('probe: +{}s Copy Link found: {}'.format(wait, bool(found)))
        if found:
            break
    dump(driver, 'probe_longpress')
    labels = [el.get_attribute('label') for el in driver.find_elements(
        AppiumBy.IOS_PREDICATE,
        "visible == 1 AND (type == 'XCUIElementTypeButton' OR type == 'XCUIElementTypeMenuItem')")]
    print('probe: visible buttons/menu items: {}'.format(labels[:30]))
    tap(driver, 200, 30)
    time.sleep(1.5)
    from_y = min(size['height'] // 2 + 50, size['height'] - 200)
    swipe(driver, 100, from_y, 100, max(100, from_y - 400))
    time.sleep(1.5)
    dump(driver, 'probe_swipe')
    cells = sorted(
        [c for c in driver.find_elements(AppiumBy.CLASS_NAME, 'XCUIElementTypeCell')
         if c.size['height'] >= 60],
        key=lambda c: c.location['y'])
    print('probe: first cell y before swipe {}, after {}'.format(
        first_y, cells[0].location['y'] if cells else None))
    swipe(driver, 100, max(100, from_y - 400), 100, from_y)
    time.sleep(1)


def main():
    print('Warm-up on {} iOS {} ({})'.format(device_name_and_os, device_os, udid))
    reinstall = wda_needs_reinstall(udid)
    driver = start_driver(
        app_path=APP_PATH,
        device_name=device_name_and_os,
        udid=udid,
        platform_version=device_os,
        rebuild_wda=reinstall,
        headless_mode=HEADLESS_SIMULATOR,
        clear_wda_derived_data_fn=clear_wda_derived_data,
    )
    try:
        time.sleep(10)
        dump(driver, '00_start')
        clear_screens(driver, 'launch')
        # Some tips only appear after the feed has been scrolled; scroll down
        # and back up, clearing anything that pops up along the way.
        for i in range(3):
            swipe_feed(driver, up=True)
            time.sleep(2)
            clear_screens(driver, 'scroll{}'.format(i), max_steps=5)
        for _ in range(3):
            swipe_feed(driver, up=False)
            time.sleep(1)
        clear_screens(driver, 'end', max_steps=5)
        dump(driver, 'final')
        try:
            probe_gestures(driver)
        except Exception as e:
            print('probe failed: {}'.format(e))
    finally:
        try:
            driver.terminate_app('com.apple.news')
        except Exception:
            pass
        driver.quit()
        wait_for_wda_teardown()
        relaunch_simulator(udid)


if __name__ == '__main__':
    main()
