"""Optional offline visual evidence for the bundled SmolVLM2 Mac edition."""
import base64
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

PROMPT = ("Compare the two frames immediately before and after a possible TV drama cut. "
          "Report only clearly visible changes, not thoughts, identities, or story facts you cannot see. "
          "Respond in compact JSON with exactly these keys: "
          "expression_change (none|anger|surprise|fear|relief), "
          "reveal (none|document|message|person|object), action_change (true|false). "
          "If unsure, use none or false. No other text.")


def bundled_paths():
    binary = shutil.which('llama-server')
    model = Path(os.environ.get('EPISODE_VISION_MODEL') or '/nonexistent')
    projector = Path(os.environ.get('EPISODE_VISION_PROJECTOR') or '/nonexistent')
    return binary, model, projector


def enabled():
    binary, model, projector = bundled_paths()
    return bool(binary and model.is_file() and projector.is_file())


class VisualAnalyzer:
    def __init__(self):
        self.proc = None
        self.url = None
        self.backend = None
        self.log_path = Path.home() / 'Library' / 'Logs' / '拆集工作台' / 'visual-model.log'

    def __enter__(self):
        if not enabled():
            return self
        binary, model, projector = bundled_paths()
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_path.write_text('本地视觉模型启动记录（仅保存在本机）\n', encoding='utf-8')
        failures = []
        for backend, layers in (('GPU', 99), ('CPU', 0)):
            reason = self._start(binary, model, projector, layers)
            if reason is None:
                self.backend = backend
                return self
            failures.append(f'{backend}：{reason}')
        raise RuntimeError('本地视觉模型启动失败；已尝试显卡和 CPU。'
                           f'原因：{"；".join(failures)}。详细日志：{self.log_path}')

    def _start(self, binary, model, projector, layers):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        self.url = f'http://127.0.0.1:{port}'
        with self.log_path.open('a', encoding='utf-8') as log:
            log.write(f'\n--- {"显卡" if layers else "CPU"} 启动 ---\n')
            log.flush()
            try:
                self.proc = subprocess.Popen([binary, '-m', str(model), '--mmproj', str(projector),
                                              '--host', '127.0.0.1', '--port', str(port),
                                              '-c', '4096', '-ngl', str(layers), '--no-webui',
                                              *(['--device', 'none', '--no-mmproj-offload'] if not layers else [])],
                                             stdin=subprocess.DEVNULL, stdout=log,
                                             stderr=subprocess.STDOUT)
            except OSError as exc:
                log.write(f'无法执行推理程序：{exc}\n')
                return f'无法执行推理程序（{exc.strerror or type(exc).__name__}）'
        deadline = time.monotonic() + 100
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                code = self.proc.returncode
                self.url = None
                return f'进程退出，状态码 {code}'
            try:
                with urllib.request.urlopen(self.url + '/health', timeout=2) as response:
                    if response.status == 200:
                        return None
            except (OSError, urllib.error.URLError):
                pass
            time.sleep(.5)
        self.__exit__(None, None, None)
        self.url = None
        return '等待启动超过 100 秒（请检查可用内存）'

    def __exit__(self, *_):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)

    def describe(self, before, after):
        def image(path):
            return {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + base64.b64encode(Path(path).read_bytes()).decode('ascii')}}
        request = urllib.request.Request(self.url + '/v1/chat/completions',
            data=json.dumps({'model': 'local', 'stream': False, 'temperature': 0, 'max_tokens': 85,
                             'messages': [{'role': 'user', 'content': [
                                 {'type': 'text', 'text': PROMPT}, image(before), image(after)]}]}).encode(),
            headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(request, timeout=80) as response:
            content = json.load(response)['choices'][0]['message']['content']
        match = re.search(r'\{[\s\S]*?\}', content if isinstance(content, str) else '')
        if not match:
            return {}
        try:
            data = json.loads(match.group())
        except ValueError:
            return {}
        return {'expression_change': data.get('expression_change', 'none')
                    if data.get('expression_change') in {'none', 'anger', 'surprise', 'fear', 'relief'} else 'none',
                'reveal': data.get('reveal', 'none')
                    if data.get('reveal') in {'none', 'document', 'message', 'person', 'object'} else 'none',
                'action_change': data.get('action_change') is True}

    def inspect(self, source, candidates, cache, limit=3):
        if not self.url:
            return []
        source = Path(source)
        stat = source.stat()
        _, model, projector = bundled_paths()
        key = hashlib.sha256(json.dumps([str(source.resolve()), stat.st_size, stat.st_mtime_ns,
                                         model.stat().st_size, projector.stat().st_size,
                                         [round(c['time'], 2) for c in candidates], limit, 1]).encode()).hexdigest()
        folder = Path(cache) / 'story-visual'
        folder.mkdir(parents=True, exist_ok=True)
        saved = folder / f'{key}.json'
        if saved.is_file():
            try:
                return json.loads(saved.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                pass
        known = sorted((c for c in candidates if c['priority'] != '待复核'), key=lambda c: c['score'], reverse=True)
        uncertain = sorted((c for c in candidates if c['priority'] == '待复核'), key=lambda c: c['confidence'], reverse=True)
        ranked = (known[:limit//2] + uncertain[:limit-len(known[:limit//2])])[:limit]
        if len(ranked) < limit:
            ranked += [c for c in known if c not in ranked][:limit-len(ranked)]
        reports = []
        with tempfile.TemporaryDirectory(dir=folder) as directory:
            for cue in ranked:
                images = []
                for offset in (-1.1, .3):
                    frame = Path(directory) / f'{len(reports)}-{len(images)}.jpg'
                    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-ss', str(max(0, cue['time'] + offset)),
                                    '-i', str(source), '-frames:v', '1', '-vf', 'scale=384:-2', '-q:v', '5', str(frame)],
                                   capture_output=True, check=True, timeout=30)
                    images.append(frame)
                if all(frame.is_file() for frame in images):
                    reports.append({'time': cue['time'], **self.describe(*images)})
        temp = saved.with_suffix('.tmp')
        temp.write_text(json.dumps(reports, ensure_ascii=False), encoding='utf-8')
        os.replace(temp, saved)
        return reports
