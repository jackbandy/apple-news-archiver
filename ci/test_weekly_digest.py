import os
import unittest
from collections import Counter

os.environ.setdefault('GH_REPO', 'test/test')
from weekly_digest import normalize, source_of, source_table, story_key


class WeeklyDigestReviewTests(unittest.TestCase):
    def test_labeled_publishers_and_distinct_keys(self):
        first = {'publication': 'Video', 'headline': 'CBS News, First story'}
        second = {'publication': 'Apple News Plus', 'headline': 'The Washington Post, Second story'}
        self.assertEqual(source_of(first), 'CBS News')
        self.assertEqual(source_of(second), 'The Washington Post')
        self.assertNotEqual(story_key(first), story_key(second))

    def test_timestamp_and_byline_without_losing_real_headlines(self):
        for link in ('', 'https://example.com/story'):
            for headline in ('8 hours ago', '4 hours ago, Jesse David Fox',
                             '7 hours ago, Mwangi Enos and Dana Sullivan Kilroy'):
                with self.subTest(link=link, headline=headline):
                    self.assertEqual(source_of({'publication': 'Missouri man dies after eating cheesesteak',
                                                'headline': headline, 'link': link}), '')
            for headline in ('8 hours ago a story broke', '8 hours ago, This event happened'):
                with self.subTest(link=link, headline=headline):
                    self.assertEqual(normalize({'publication': 'CBS News', 'headline': headline, 'link': link}),
                                     ('CBS News', headline))

    def test_linkless_headline_variants_share_a_key(self):
        headline = 'I Wanted to Live in Asheville for 15 Years. Then I Found a Blue Ridge City.'
        swapped = {'publication': headline, 'headline': 'Ryleigh Nucilli'}
        normal = {'publication': '', 'headline': headline + ', Apple News Plus, Ryleigh Nucilli'}
        self.assertEqual(story_key(swapped), story_key(normal))

    def test_missing_sources_are_not_reported_as_no_stories(self):
        for section in ('top', 'trending'):
            missing = {'top': 0, 'trending': 0}
            missing[section] = 1
            tables = {'sources': {'top': Counter(), 'trending': Counter()}, 'no_source': missing}
            output = '\n'.join(source_table(tables))
            self.assertIn('Stories saved without a source', output)
            self.assertNotIn('No Top Stories or Trending stories were collected', output)


if __name__ == '__main__':
    unittest.main()
