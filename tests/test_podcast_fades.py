import unittest

from podcast_fades import checked_rules, effective, feed_key


class PodcastFades(unittest.TestCase):
    def test_exact_feed_not_episode_or_another_query(self):
        base = 'https://EXAMPLE.test:443/podcasts/radio.xml?series=one'
        rule = {'url':base,'enabled':True,'in':.12,'out':.25,'curve':'power'}
        defaults = dict(enabled=True, **{'in':.5,'out':.7,'curve':'linear'})
        hit, source = effective('https://example.test/podcasts/radio.xml?series=one', [rule], defaults)
        self.assertEqual(source,'del feed')
        self.assertEqual([hit[k] for k in ('in','out','curve')],[.12,.25,'power'])
        for other in ('https://example.test/podcasts/radio.xml?series=two','https://example.test/episode.mp3','http://example.test/podcasts/radio.xml?series=one'):
            selected, source = effective(other,[rule],defaults)
            self.assertEqual(source,'global')
            self.assertEqual(selected['out'],.7)
        self.assertFalse(effective(base,[dict(rule,enabled=False)],defaults)[0]['enabled'])

    def test_invalid_rules_are_ignored_not_globalized(self):
        self.assertIsNone(feed_key('file:///rss.xml'))
        self.assertIsNone(feed_key('https://'))
        self.assertIsNone(feed_key('https://example.test:xyz/'))
        valid = {'url':'https://example.test/rss','name':'Prueba','in':.1,'out':.1,'enabled':True}
        self.assertEqual(checked_rules([valid, dict(valid,out=float('nan')), {'in':.7,'out':.8}]),[valid])
