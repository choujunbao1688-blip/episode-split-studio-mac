import unittest

from agent import story_analysis


class NarrativeCutTests(unittest.TestCase):
    def test_a_high_value_line_keeps_both_sides_of_the_source(self):
        speech = [{'start': 59, 'end': 62, 'text': 'The DNA report proves you are my father.'}]
        raw = [{'time': 62, 'score': 2.5, 'reason': '语音停顿'},
               {'time': 50, 'score': 3.5, 'reason': '镜头切换'}]
        candidates = story_analysis.evidence_candidates(raw, speech, [], 0, 125)
        cuts = story_analysis.choose_cuts(candidates, 0, 125, 44, 113)
        self.assertEqual([c['time'] for c in cuts], [62])
        self.assertEqual([62 - 0, 125 - 62], [62, 63])
        self.assertEqual(cuts[0]['priority'], 'P1')

    def test_no_story_evidence_does_not_force_a_cut_to_hit_duration(self):
        cuts = story_analysis.choose_cuts(
            [{'time': 55, 'score': 48, 'priority': '待复核'}], 0, 130, 44, 113)
        self.assertEqual(cuts, [])

    def test_speech_inside_sentence_is_rejected_or_moved_to_boundary(self):
        speech = [{'start': 24, 'end': 29, 'text': 'I know who your real father is.'}]
        self.assertIsNone(story_analysis.speech_boundary(26, speech, 0, 60))
        self.assertEqual(story_analysis.speech_boundary(28.5, speech, 0, 60), 29)

    def test_visual_hint_is_reviewable_and_not_trusted_as_fact(self):
        cues = [{'time': 55, 'score': 47, 'reason': '镜头切换', 'confidence': 38,
                 'priority': '待复核', 'review': True}]
        story_analysis.add_visual_evidence(cues, [{'time': 55, 'reveal': 'document',
                                                   'expression_change': 'surprise', 'action_change': False}])
        self.assertEqual(cues[0]['score'], 47)
        self.assertTrue(cues[0]['review'])
        self.assertIn('需人工核对', cues[0]['reason'])
        self.assertEqual(story_analysis.choose_cuts(cues, 0, 120, 44, 113), [])

    def test_clue_and_ordinary_shot_are_not_equal_priority(self):
        label, score, priority = story_analysis.classify('Read the secret DNA report.')
        self.assertEqual(priority, 'P1')
        self.assertGreater(score, 70)
        self.assertEqual(story_analysis.classify('The camera changes angle.'), ('', 0, ''))


if __name__ == '__main__':
    unittest.main()
