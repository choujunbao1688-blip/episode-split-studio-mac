import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent import agent


class CoverTailModeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.original_cache, self.original_state = agent.CACHE, dict(agent.STATE)
        self.addCleanup(self.restore)
        agent.CACHE = Path(self.temp.name) / 'cache'
        agent.CACHE.mkdir()
        source = Path(self.temp.name)
        self.paths = [source / '1.mp4', source / '2.mp4']
        for path in self.paths:
            path.write_bytes(f'original {path.stem}'.encode())
        poster = source / 'poster.png'
        poster.write_bytes(b'unchanged poster')
        agent.STATE.clear()
        agent.STATE.update(files=[{
            'path': str(path), 'name': path.name, 'duration': duration,
            'fps': 25, 'sourceOrdinal': index + 1, 'sourceNumber': index + 1,
            'headTrimFrames': 0, 'tailTrim': 0,
        } for index, (path, duration) in enumerate(zip(self.paths, [125, 80]))],
            poster=str(poster), orderConfirmed=True, plan=[], planParams=None,
            warnings=[], job=None)
        self.settings = dict(planMode='cover-tail', target=2, startEpisode=20,
                             minSeconds=44, maxSeconds=113, removeOld=True,
                             autoRemoveIntroCover=True, trimIntroFrames=0,
                             trimIntroSeconds=0, coverEnabled=True,
                             tailEnabled=True, removeText=False, exportSrt=False)

    def restore(self):
        agent.CACHE = self.original_cache
        agent.STATE.clear()
        agent.STATE.update(self.original_state)

    def test_one_to_one_skips_story_and_preserves_each_source(self):
        before = [path.read_bytes() for path in self.paths]
        with (patch.object(agent, 'cached_analyse', side_effect=AssertionError('story analysis ran')),
              patch.object(agent, 'cached_intro_cover_frames', side_effect=[1, 0])):
            result = agent.plan(self.settings, lambda *_: None)
        rows = result['plan']
        self.assertEqual([(r['episode'], r['source'], r['segment']) for r in rows],
                         [(20, 0, 1), (21, 1, 1)])
        self.assertEqual([(r['start'], r['end']) for r in rows], [(0.04, 125), (0, 80)])
        self.assertEqual([path.read_bytes() for path in self.paths], before)
        agent.require_current_plan(self.settings)
        with self.assertRaisesRegex(ValueError, '分集条件已更改'):
            agent.require_current_plan(dict(self.settings, planMode='story'))

    def test_target_mismatch_and_wrong_options_do_not_replace_plan(self):
        with self.assertRaisesRegex(ValueError, '目标集数等于'):
            agent.plan(dict(self.settings, target=3), lambda *_: None)
        with self.assertRaisesRegex(ValueError, '需要选择纯净海报'):
            agent.plan(dict(self.settings, coverEnabled=False), lambda *_: None)
        self.assertEqual(agent.STATE['plan'], [])

    def test_story_mode_keeps_beta8_history_key(self):
        legacy = {name: self.settings.get(name) for name in agent.PLAN_FIELDS}
        self.assertEqual(agent.plan_key(dict(self.settings, planMode='story')), legacy)
        self.assertEqual(agent.plan_key(self.settings)['planMode'], 'cover-tail')

    def test_equal_target_in_story_mode_still_uses_story_cuts(self):
        settings = dict(self.settings, planMode='story', autoRemoveIntroCover=False,
                        maxSeconds=60)
        def story(f):
            cuts = ([{'time': 56, 'score': 3.1, 'reason': '剧情变化'}]
                    if f['name'] == '1.mp4' else [])
            return cuts, 0, f['duration']
        with patch.object(agent, 'cached_analyse', side_effect=story):
            rows = agent.plan(settings, lambda *_: None)['plan']
        self.assertEqual([(r['episode'], r['source'], r['start'], r['end'])
                          for r in rows], [(20, 0, 0, 56), (21, 0, 56, 125),
                                           (22, 1, 0, 80)])


if __name__ == '__main__':
    unittest.main()
