"""Narrative-aware, source-preserving cut proposals for the desktop editor.

Evidence is deliberately conservative: words and sampled frames can suggest an
event, but never prove a character's intention or replace the editor's review.
"""
import json
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ENGINE_VERSION = 'story-v1'

# These are cues for *candidate review*, not a semantic classifier.  A major
# event needs a safe speech boundary and corroborating audio/visual evidence.
MAJOR = {
    '真相/身份': (r'\b(?:secret|truth|identity|real (?:father|mother|name)|i am your|you are my|dna|paternity|proof|evidence|lied|betray(?:ed)?)\b|真相|身份|亲生|鉴定|证据|你骗|背叛', 76),
    '线索/伏笔': (r'\b(?:the report says|the message says|the contract|this photograph|the test result|the recording|here is the proof)\b|报告显示|短信说|合同写着|照片里|录音里|检测结果', 74),
    '反转/醒悟线索': (r'\b(?:i remember|i realize|wait a minute|it was you|it was (?:him|her)|impossible|how could you)\b|我想起来|我明白了|原来是你|不可能|怎么会', 74),
    '冲突/情绪爆发': (r'\b(?:how dare you|get out|never forgive|you betrayed me|stay away from)\b|你竟敢|滚出去|永不原谅|离我远点', 73),
    '爽点/危机解除': (r'\b(?:we won|you are safe|he is safe|she is safe|i saved|you are free|the charges are dropped)\b|我们赢了|安全了|得救了|赢回|洗清了', 72),
    '危机出现/升级': (r'\b(?:arrest\w*|fired|kill\w*|dead|die|emergency|we are trapped|he is missing|she is missing)\b|逮捕|辞退|杀|死|出事了|失踪了|被困', 73),
    '关键人物登场': (r'\b(?:he is here|she is here|i.m back|meet the (?:ceo|chairman|boss|heir))\b|他来了|她来了|我回来了|董事长来了|继承人来了', 72),
    '重大决策/关系变化': (r'\b(?:divorce|marry me|pregnan\w*|leave you|i quit|i refuse|i accept|we are done)\b|离婚|怀孕|决裂|拒绝|答应你|我们结束了', 73),
    '结果待揭/行动将启': (r'\b(?:open the envelope|read the result|the verdict is|the winner is|now we begin)\b|打开信封|宣读结果|获胜者是|现在开始', 72),
}
SECONDARY = {
    '悬念/未解问题': r'\?|？|\b(?:what happened|who is|where is|why did|what if|are you sure)\b|到底是谁|为什么|怎么办',
    '行动将启/关系变化': r'\b(?:now we|let us|let.s go|i will|we have to|never again|goodbye)\b|现在就|我要|我们必须|再也不|再见',
    '信息差/异常事件': r'\b(?:unknown caller|do not tell (?:him|her)|secretly|someone is watching)\b|陌生来电|别告诉他|别告诉她|有人在看',
    '目标/资源变化': r'\b(?:inherit\w*|new mission|new plan|power unlocked|we have the money)\b|继承|新任务|新计划|能力觉醒|拿到钱了',
    '阶段结束/时空转换': r'\b(?:years later|months later|the next day|it is over)\b|多年后|数月后|第二天|事情结束了',
}
CLUE = re.compile(r'\b(?:dna|test result|contract|proof|evidence|message|will|inheritance|paternity|report)\b|鉴定|合同|证据|遗嘱|报告|继承', re.I)


def classify(text):
    text = (text or '').strip()
    for label, (pattern, value) in MAJOR.items():
        if re.search(pattern, text, re.I):
            return label, value, 'P1'
    for label, pattern in SECONDARY.items():
        if re.search(pattern, text, re.I):
            return label, 64, 'P2'
    return '', 0, ''


def speech_boundary(time, speech, start, end):
    """Snap away from utterance interiors; an unresolved question may end safely."""
    for part in speech:
        a, b = float(part['start']), float(part['end'])
        if a + .12 < time < b - .12:
            if b - time <= 1.5 and b < end - 3:
                return round(b, 2)
            if time - a <= .8 and a > start + 3:
                return round(a, 2)
            return None
    return round(time, 2)


def evidence_candidates(acoustic, speech, text_events, start, end):
    """Combine local evidence without treating a shot or BGM change as a plot beat."""
    points = []
    for cue in acoustic:
        points.append((float(cue['time']), cue))
    for part in speech:
        label, _, _ = classify(part.get('text', ''))
        if label:
            points.append((float(part['end']), {'score': 0, 'reason': label}))
    for event in text_events:
        if CLUE.search(event.get('text', '')):
            points.append((float(event['end']), {'score': 0, 'reason': '画面文字线索'}))
    result = []
    for time, cue in points:
        if not start + 3 < time < end - 3:
            continue
        safe = speech_boundary(time, speech, start, end)
        if safe is None or not start + 3 < safe < end - 3:
            continue
        previous = [p for p in speech if 0 <= safe - float(p['end']) <= 2.2]
        previous.sort(key=lambda p: safe - float(p['end']))
        words = previous[0].get('text', '') if previous else ''
        label, story, priority = classify(words)
        nearby_text = [e for e in text_events if abs(float(e['end']) - safe) <= 1.5 and CLUE.search(e.get('text', ''))]
        if nearby_text and not label:
            label, story, priority = '画面文字线索', 70, 'P2'
        acoustic_score = min(4, max(0, float(cue.get('score', 0))))
        if not label:
            # A sound/shot cue alone remains a fallback for manual review.
            story = 40 + min(14, acoustic_score * 3)
            label = cue.get('reason', '自然边界')
            priority = '待复核'
        elif acoustic_score >= 1.8:
            story += 5
        if nearby_text and priority == 'P1':
            story += 3
        result.append({'time': safe, 'score': round(story, 1), 'reason': label,
                       'priority': priority, 'confidence': min(78, int(38 + acoustic_score * 5 + (15 if words else 0) + (8 if nearby_text else 0))),
                       'review': priority == '待复核' or label == '画面文字线索' or (priority == 'P1' and acoustic_score < 1.8 and not nearby_text)})
    result.sort(key=lambda c: (-c['score'], -c['confidence']))
    kept = []
    for cue in result:
        if all(abs(cue['time'] - x['time']) >= 2.0 for x in kept):
            kept.append(cue)
    return sorted(kept, key=lambda c: c['time'])


def choose_cuts(candidates, start, end, minimum, maximum):
    """Global optimization within one source; duration is a soft cost."""
    start, end = float(start), float(end)
    points = [dict(time=start)] + [dict(c) for c in candidates if start + 10 <= c['time'] <= end - 10] + [dict(time=end)]
    points[1:-1] = sorted(points[1:-1], key=lambda c: c['time'])
    n = len(points)
    best = [-float('inf')] * n
    parent = [-1] * n
    best[0] = 0
    for j in range(1, n):
        for i in range(j):
            length = points[j]['time'] - points[i]['time']
            if length < 10 and not (i == 0 and j == n - 1):
                continue
            # These penalties never create a cut by themselves. A strong P1
            # event may win outside the requested duration range.
            short = max(0, minimum - length) / max(1, minimum) * 7
            long = max(0, length - maximum) / max(1, maximum) * 7
            gain = (points[j].get('score', 0) - 63) if j != n - 1 else 0
            value = best[i] + gain - short - long
            if value > best[j]:
                best[j], parent[j] = value, i
    selected = []
    current = n - 1
    while parent[current] > 0:
        current = parent[current]
        selected.append(points[current])
    return list(reversed(selected))


def sample_text(path, acoustic, start, end, settings, cache, limit=14):
    """Read sparse story keyframes using bundled Vision OCR; never scan all frames."""
    if not shutil.which('episode-ocr'):
        return []
    candidates = sorted((c for c in acoustic if start + 1 < c['time'] < end - 1), key=lambda c: c['score'], reverse=True)
    selected = []
    for c in candidates:
        if all(abs(c['time'] - t) >= 4 for t in selected):
            selected.append(float(c['time']))
        if len(selected) >= limit:
            break
    selected.sort()
    if not selected:
        return []
    folder = Path(cache) / 'story-frames'
    folder.mkdir(parents=True, exist_ok=True)
    stat = Path(path).stat()
    key = hashlib.sha256(json.dumps([str(Path(path).resolve()), stat.st_size, stat.st_mtime_ns,
                                     selected, settings.get('language', 'en'), ENGINE_VERSION]).encode()).hexdigest()
    saved = folder / f'{key}.json'
    if saved.is_file():
        try:
            return json.loads(saved.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            pass
    with tempfile.TemporaryDirectory(dir=folder) as directory:
        frames = []
        for t in selected:
            target = Path(directory) / f'{len(frames):06d}.jpg'
            try:
                subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-ss', str(max(start, t - .25)),
                                '-i', str(path), '-frames:v', '1', '-vf', 'scale=540:-2', '-q:v', '4', str(target)],
                               capture_output=True, check=True, timeout=30)
                if target.is_file():
                    frames.append((t, target))
            except (OSError, subprocess.SubprocessError):
                continue
        if not frames:
            return []
        lang = 'zh-Hans' if settings.get('language') == 'zh' else 'en-US'
        try:
            output = subprocess.run(['episode-ocr', directory, lang], capture_output=True, text=True, check=True, timeout=max(30, len(frames) * 6)).stdout
            seen = [json.loads(line) for line in output.splitlines() if line.strip()]
        except (OSError, ValueError, subprocess.SubprocessError):
            return []
        events = []
        for frame in seen:
            index = int(frame.get('index', -1))
            if index < 0 or index >= len(frames):
                continue
            lines = [line.get('text', '') for line in frame.get('lines', [])
                     if float(line.get('confidence', 0)) >= .45 and len(line.get('text', '').strip()) > 3
                     and .1 < float(line.get('y', 0)) < .9]
            if lines:
                events.append({'start': max(start, frames[index][0] - .35), 'end': frames[index][0],
                               'text': ' '.join(lines[:3])})
        temporary = saved.with_suffix('.tmp')
        temporary.write_text(json.dumps(events, ensure_ascii=False), encoding='utf-8')
        os.replace(temporary, saved)
        return events


def add_visual_evidence(candidates, descriptions):
    """Visual reports only add cautious hints; never claim a mental state as fact."""
    for candidate in candidates:
        report = min(descriptions, key=lambda item: abs(item['time'] - candidate['time']), default=None)
        if not report or abs(report['time'] - candidate['time']) > 1.2:
            continue
        clue = report.get('reveal', 'none')
        emotion = report.get('expression_change', 'none')
        action = report.get('action_change', False)
        if clue not in {'none', ''}:
            candidate['score'] = max(candidate['score'], 69)
            candidate['reason'] += '、视觉线索（需复核）'
            candidate['review'] = True
        elif emotion not in {'none', ''} or action:
            candidate['score'] = min(85, candidate['score'] + 7)
            candidate['reason'] += '、表情/动作变化（需复核）'
            candidate['review'] = True
        candidate['confidence'] = min(80, candidate['confidence'] + 4)
    return candidates
