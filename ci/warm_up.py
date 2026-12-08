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
]

FEED_MARKERS = ['Top Stories', 'Today', 'Trending Stories']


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


def feed_visible(driver):
    for marker in FEED_MARKERS:
        for el in driver.find_elements(AppiumBy.ACCESSIBILITY_ID, marker):
            try:
                if el.is_displayed() and el.get_attribute('type') != 'XCUIElementTypeButton':
                    return marker
            except Exception:
                pass
    return None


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
        for el in driver.find_elements(AppiumBy.ACCESSIBILITY_ID, label):
            try:
                if el.is_displayed() and el.get_attribute('type') == 'XCUIElementTypeButton':
                    el.click()
                    return label
            except Exception:
                pass
    return None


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
        idle = 0
        for step in range(1, 21):
            tapped = tap_system_alert(driver) or tap_app_button(driver)
            if tapped:
                print('step {}: tapped {}'.format(step, tapped))
                idle = 0
                time.sleep(3)
                dump(driver, '{:02d}_{}'.format(step, tapped.replace(':', '_').replace(' ', '_')))
                continue
            marker = feed_visible(driver)
            if marker:
                print('Feed visible ("{}") after {} steps'.format(marker, step))
                break
            idle += 1
            if idle >= 4:
                print('Nothing to tap and no feed marker found; giving up')
                break
            time.sleep(4)
        dump(driver, 'final')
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
