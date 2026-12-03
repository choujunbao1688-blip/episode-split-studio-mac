import json
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

from agent import agent


class JobEventTests(unittest.TestCase):
    def setUp(self):
        self.original_job = agent.STATE.get('job')
        self.original_events = list(agent.JOB_EVENTS)
        self.original_sequence = agent.JOB_EVENT_SEQUENCE
        agent.STATE['job'] = None
        agent.JOB_EVENTS.clear()
        agent.JOB_EVENT_SEQUENCE = 0

    def tearDown(self):
        agent.STATE['job'] = self.original_job
        agent.JOB_EVENTS.clear()
        agent.JOB_EVENTS.extend(self.original_events)
        agent.JOB_EVENT_SEQUENCE = self.original_sequence

    def wait_for(self, seq):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if agent.job_events_after(0)['latest'] >= seq:
                return
            time.sleep(.01)
        self.fail('任务结束事件未写入队列')

    def test_fast_consecutive_jobs_are_returned_in_order(self):
        agent.start_job('plan', lambda _: {'count': 40})
        self.wait_for(1)
        agent.start_job('export-clean', lambda _: {'files': 43, 'folder': '/private/nas'})
        self.wait_for(2)
        events = agent.job_events_after(0)['events']
        self.assertEqual([e['kind'] for e in events], ['plan', 'export-clean'])
        self.assertEqual([e['seq'] for e in events], [1, 2])
        self.assertEqual(events[1]['result'], {'files': 43})
        self.assertEqual([e['seq'] for e in agent.job_events_after(1)['events']], [2])

    def test_failed_job_is_available_to_authenticated_app_monitor(self):
        def fail(_):
            raise RuntimeError('NAS 连接中断')

        agent.start_job('export-srt', fail)
        self.wait_for(1)
        server = ThreadingHTTPServer(('127.0.0.1', 0), agent.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f'http://127.0.0.1:{server.server_port}/job-events?after=0'
            request = urllib.request.Request(url, headers={'X-Studio-Token': agent.TOKEN})
            with urllib.request.urlopen(request, timeout=3) as response:
                body = json.load(response)
            self.assertEqual(body['events'][0]['status'], 'error')
            self.assertIn('NAS 连接中断', body['events'][0]['error'])
            self.assertEqual(body['latest'], 1)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    unittest.main()
