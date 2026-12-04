import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent import visual_model


class VisualStartupTests(unittest.TestCase):
    def test_gpu_failure_tries_cpu_and_records_warning_backend(self):
        with tempfile.TemporaryDirectory() as directory:
            analyzer = visual_model.VisualAnalyzer()
            analyzer.log_path = Path(directory) / 'visual-model.log'
            with patch.object(visual_model, 'enabled', return_value=True), \
                 patch.object(visual_model, 'bundled_paths', return_value=('llama-server', Path('model'), Path('projector'))), \
                 patch.object(analyzer, '_start', side_effect=['退出，状态码 1', None]) as start:
                self.assertIs(analyzer.__enter__(), analyzer)
            self.assertEqual([call.args[-1] for call in start.call_args_list], [99, 0])
            self.assertEqual(analyzer.backend, 'CPU')
            self.assertTrue(analyzer.log_path.exists())

    def test_both_failures_give_readable_log_path(self):
        with tempfile.TemporaryDirectory() as directory:
            analyzer = visual_model.VisualAnalyzer()
            analyzer.log_path = Path(directory) / 'visual-model.log'
            with patch.object(visual_model, 'enabled', return_value=True), \
                 patch.object(visual_model, 'bundled_paths', return_value=('llama-server', Path('model'), Path('projector'))), \
                 patch.object(analyzer, '_start', side_effect=['状态码 1', '状态码 2']):
                with self.assertRaisesRegex(RuntimeError, 'GPU：状态码 1；CPU：状态码 2') as caught:
                    analyzer.__enter__()
            self.assertIn(str(analyzer.log_path), str(caught.exception))


if __name__ == '__main__':
    unittest.main()
