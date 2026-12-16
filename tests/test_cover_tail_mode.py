import tempfile
import itertools
import json
import threading
import time
import urllib.request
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

    def test_independent_switches_and_history_do_not_run_story_analysis(self):
        agent.STATE['poster'] = ''
        with (patch.object(agent, 'cached_analyse', side_effect=AssertionError('story analysis ran')),
              patch.object(agent, 'story_cuts', side_effect=AssertionError('unexpected cut'))):
            for cover, tail, clean, srt in itertools.product([False, True], repeat=4):
                settings = dict(self.settings, target=94, coverEnabled=cover, tailEnabled=tail,
                                removeText=clean, exportSrt=srt)
                result = agent.plan(settings, lambda *_: None)
                self.assertEqual(result['target'], 2)
                self.assertEqual([(r['episode'], r['start'], r['end']) for r in result['plan']],
                                 [(20, 0, 125), (21, 0, 80)])
                agent.require_current_plan(settings)
            agent.STATE['sourceBounds'] = None
            agent.require_current_plan(dict(settings, target=3, minSeconds=25, maxSeconds=40))
            agent.restore()
            agent.require_current_plan(dict(settings, tailEnabled=False, removeText=False))

    def test_srt_only_endpoint_uses_current_cover_without_video_or_poster(self):
        agent.STATE['poster'] = ''
        settings = dict(self.settings, coverEnabled=False, tailEnabled=False, exportSrt=False)
        agent.plan(settings, lambda *_: None)
        server = agent.ThreadingHTTPServer(('127.0.0.1', 0), agent.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        events = [dict(start=1, end=2, kind='subtitle', text='Hello')]
        with (patch.object(agent.text_clean, 'analyze_text', return_value=events),
              patch.object(agent, 'cached_analyse', side_effect=AssertionError('story analysis ran')),
              patch.object(agent, 'export_one', side_effect=AssertionError('rendered video'))):
            for cover, expected in [(False, '00:00:01,000'), (True, '00:00:01,800')]:
                folder = Path(self.temp.name) / 'subtitles'
                data = dict(folder=str(folder), settings=dict(settings, coverEnabled=cover))
                request = urllib.request.Request(
                    f'http://127.0.0.1:{server.server_port}/export-srt',
                    data=json.dumps(data).encode(), headers={'X-Studio-Token':agent.TOKEN})
                with urllib.request.urlopen(request, timeout=5) as response:
                    self.assertEqual(response.status, 200)
                for _ in range(300):
                    if agent.STATE['job']['status'] != 'running':
                        break
                    time.sleep(.01)
                self.assertEqual(agent.STATE['job']['status'], 'done', agent.STATE['job']['error'])
                self.assertEqual(sorted(p.name for p in folder.iterdir()), ['20.srt','21.srt'])
                self.assertIn(expected, (folder/'20.srt').read_text())

    def test_clean_plus_srt_with_tail_off(self):
        agent.STATE['poster'] = ''
        settings = dict(self.settings, coverEnabled=False, tailEnabled=False, removeText=True,
                        exportSrt=True, srtFolder=str(agent.CACHE / 'srt'))
        rows = agent.plan(settings, lambda *_: None)['plan']
        destination = agent.CACHE / 'video'
        destination.mkdir()
        def render(row, options, path):
            self.assertTrue(options['removeText'])
            self.assertFalse(options['tailEnabled'])
            path.write_bytes(b'video')
            return str(path)
        with (patch.object(agent, 'export_one', side_effect=render),
              patch.object(agent.text_clean, 'analyze_text', return_value=[])):
            agent.require_current_plan(settings)
            agent.export_episodes(rows, settings, destination, lambda *_: None)
        self.assertEqual(sorted(p.name for p in destination.iterdir()), ['20.mp4','21.mp4'])
        self.assertEqual(sorted(p.name for p in (agent.CACHE/'srt').iterdir()), ['20.srt','21.srt'])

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
