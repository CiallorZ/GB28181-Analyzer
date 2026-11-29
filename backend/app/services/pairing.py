"""跨抓包启发式候选配对。

只在精确对齐（Call-ID / 设备通道）失败后给出候选，不写入数据库、
不自动绑定。候选依据时间窗（±3 秒）、SSRC / SDP y=、Payload Type
与设备通道共同打分，由工程师在前端确认后才传入对比快照。
"""
from __future__ import annotations

WINDOW_SECONDS = 3.0
CONFIDENCE_ORDER = {'high': 3, 'medium': 2, 'low': 1}


def _v(row, key, default=None):
    if isinstance(row, dict):
        return row.get(key, default)
    return getattr(row, key, default)


def _ssrc_int(value):
    if value is None or value == '':
        return None
    if isinstance(value, int):
        return value
    try:
        return int(str(value), 16)
    except ValueError:
        try:
            return int(str(value))
        except ValueError:
            return None


def _session_signals(session, streams):
    session_id = _v(session, 'id')
    own = [s for s in streams if _v(s, 'session_id') == session_id]
    ssrcs = {_v(s, 'ssrc') for s in own if _v(s, 'ssrc') is not None}
    for key in ('subject_ssrc', 'sdp_ssrc'):
        value = _ssrc_int(_v(session, key))
        if value is not None:
            ssrcs.add(value)
    payload_types = {_v(s, 'payload_type') for s in own
                     if _v(s, 'payload_type') is not None}
    return {
        'ssrcs': ssrcs,
        'payload_types': payload_types,
        'has_media': bool(own),
        'device_id': _v(session, 'device_id'),
        'channel_id': _v(session, 'channel_id'),
        'session_type': _v(session, 'session_type'),
        'call_ids': list(_v(session, 'call_ids') or []),
    }


def _interval(session, origin=0.0):
    start = _v(session, 'start_time')
    end = _v(session, 'end_time')
    if start is None:
        return None
    # session.start_time 是各抓包自己的相对时间；必须先加上抓包起点，
    # 否则两份互相独立的抓包会因“0 秒都开始”被误配。
    base = float(origin or 0.0)
    return (base + float(start), base + float(end if end is not None else start))


def _time_score(a, b, origin_a=0.0, origin_b=0.0):
    ia, ib = _interval(a, origin_a), _interval(b, origin_b)
    if not ia or not ib:
        return None, None
    if ia[0] <= ib[1] + WINDOW_SECONDS and ib[0] <= ia[1] + WINDOW_SECONDS:
        delta = 0.0 if ia[0] <= ib[1] and ib[0] <= ia[1] else round(
            min(abs(ia[0] - ib[1]), abs(ib[0] - ia[1])), 3)
        return delta, 20 if delta == 0 else 10
    return None, None


def _brief(session, signals):
    return {
        'id': _v(session, 'id'),
        'device_id': _v(session, 'device_id'),
        'channel_id': _v(session, 'channel_id'),
        'session_type': _v(session, 'session_type'),
        'start_time': _v(session, 'start_time'),
        'end_time': _v(session, 'end_time'),
        'call_ids': signals['call_ids'],
        'ssrcs': sorted(f'{v:08x}' for v in signals['ssrcs']),
        'payload_types': sorted(signals['payload_types']),
        'has_media': signals['has_media'],
    }


def _candidate(a, b, sa, sb, origin_a=0.0, origin_b=0.0):
    delta, time_weight = _time_score(a, b, origin_a, origin_b)
    if delta is None:
        return None
    evidence = []
    score = 0
    if time_weight:
        score += time_weight
        evidence.append({
            'key': 'time', 'weight': time_weight,
            'label': '时间窗重叠' if delta == 0 else f'相邻时间窗 {delta:.3f}s',
            'detail': f'A {_v(a, "start_time")}–{_v(a, "end_time")} / '
                      f'B {_v(b, "start_time")}–{_v(b, "end_time")}',
        })
    common_ssrc = sa['ssrcs'] & sb['ssrcs']
    if common_ssrc:
        score += 40
        evidence.append({
            'key': 'ssrc', 'weight': 40, 'label': 'SSRC 一致',
            'detail': ', '.join(f'{v:08x}' for v in sorted(common_ssrc)),
        })
    if sa['device_id'] and sa['device_id'] == sb['device_id']:
        score += 15
        evidence.append({'key': 'device', 'weight': 15, 'label': '设备标识一致',
                         'detail': sa['device_id']})
    if (sa['channel_id'] and sa['channel_id'] == sb['channel_id']
            and sa['channel_id'] != sa['device_id']):
        score += 10
        evidence.append({'key': 'channel', 'weight': 10, 'label': '通道标识一致',
                         'detail': sa['channel_id']})
    common_pt = sa['payload_types'] & sb['payload_types']
    if common_pt:
        score += 10
        evidence.append({
            'key': 'payload_type', 'weight': 10, 'label': 'Payload Type 一致',
            'detail': ', '.join(str(v) for v in sorted(common_pt)),
        })
    if sa['session_type'] and sa['session_type'] == sb['session_type']:
        score += 5
        evidence.append({'key': 'session_type', 'weight': 5, 'label': '会话类型一致',
                         'detail': sa['session_type']})

    if score < 25:
        return None
    strong = bool(common_ssrc)
    confidence = ('high' if strong and score >= 60
                  else 'medium' if score >= 40 else 'low')
    return {
        'session_a': _brief(a, sa),
        'session_b': _brief(b, sb),
        'score': score,
        'confidence': confidence,
        'time_delta': delta,
        'evidence': evidence,
        'source': 'time+ssrc' if strong else 'time+feature',
        'auto_bound': False,
    }


def candidates(sessions_a, streams_a, sessions_b, streams_b, limit=20,
               origin_a=None, origin_b=None):
    """返回排序后的候选，绝不自动写入对比快照。

    origin_a/origin_b 是两份抓包的绝对起点（epoch 秒）。缺失时无法把
    各自的相对时间换算到同一基准，直接返回空候选并说明原因。
    """
    if origin_a is None or origin_b is None:
        return {'items': [], 'window_seconds': WINDOW_SECONDS,
                'auto_bound': False,
                'reason': '缺少抓包绝对起点，无法对齐两份抓包的相对时间；不生成候选'}
    sig_a = {_v(s, 'id'): _session_signals(s, streams_a) for s in sessions_a}
    sig_b = {_v(s, 'id'): _session_signals(s, streams_b) for s in sessions_b}
    items = []
    for a in sessions_a:
        for b in sessions_b:
            item = _candidate(a, b, sig_a[_v(a, 'id')], sig_b[_v(b, 'id')],
                              origin_a, origin_b)
            if item:
                items.append(item)
    items.sort(key=lambda item: (-item['score'],
                                 CONFIDENCE_ORDER.get(item['confidence'], 0),
                                 item['time_delta'],
                                 item['session_a']['id'], item['session_b']['id']))
    # 同一 A 侧会话只保留前 5 个候选，避免界面被近似组合淹没。
    per_a = {}
    kept = []
    for item in items:
        key = item['session_a']['id']
        if per_a.get(key, 0) >= 5:
            continue
        per_a[key] = per_a.get(key, 0) + 1
        kept.append(item)
        if len(kept) >= limit:
            break
    reason = None
    if not kept:
        overlap = any(_time_score(a, b, origin_a, origin_b)[0] is not None
                      for a in sessions_a for b in sessions_b)
        reason = ('两侧会话有重叠时间窗，但没有 SSRC / Payload Type / 设备通道等'
                  '足够强的共同信号' if overlap
                  else '两侧没有重叠时间窗（±3 秒），无法给出候选；请确认两个抓包覆盖同一时段')
    return {
        'items': kept,
        'window_seconds': WINDOW_SECONDS,
        'auto_bound': False,
        'reason': reason,
    }