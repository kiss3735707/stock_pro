"""Recompute saved input after repair, explicitly excluded from formal signals."""
import datetime as dt
import json
from pathlib import Path

import paper


def replay():
    started = paper.now()
    bundle, manifest, protocol, models = paper.active()
    source_dir = paper.ROOT / 'regression_fixtures/20261207_preopen_failure'
    original = paper.read(source_dir / 'record.json')
    target = original['target_date']
    items = paper.validate_sources(original, protocol, source_dir)
    out = paper.ROOT / '修复后离线回放' / started.strftime('%Y%m%dT%H%M%S%fZ')
    out.mkdir(parents=True, exist_ok=False)
    record = {
        'mode': 'repair_replay', 'status': 'repair_replay_complete_excluded_from_formal_sample',
        'target_date': target, 'started_at_utc': started.isoformat(),
        'original_input_started_at_utc': original['started_at_utc'],
        'original_input_completed_at_utc': original['completed_at_utc'],
        'source_run_directory': str(source_dir.relative_to(paper.ROOT)),
        'sources_sha256': paper.sha(source_dir / 'sources.json'),
        'bundle': str(bundle.relative_to(paper.ROOT)),
        'bundle_manifest_sha256': paper.sha(bundle / 'manifest.json'),
        'protocol_sha256': paper.sha(bundle / 'protocol.json'),
        'formal_publication': False, 'eligible_for_formal_scoring': False,
        'preopen_gate_reasons': ['repair_after_original_preopen_deadline', 'parser_revision_frozen_after_original_signal_time'],
        'actual_orders': 0, 'network_requests': 0, 'skipped_pairs': [], 'predictions': [],
        'note': 'Uses only retained original preopen inputs; computed after repair. Never a retroactive published signal.',
    }
    cal = paper.calendar(protocol)
    for pair in protocol['pairs']:
        values, detail = paper.features_for(pair, target, items, source_dir, protocol)
        for horizon in protocol['horizons']:
            pred = {'pair': pair, 'role': protocol['pairs'][pair]['role'], 'horizon': horizon,
                    'target_date': target, 'planned_exit_date': cal[cal.index(target) + horizon],
                    'features': values, 'input_evidence': detail, 'models': {}}
            for name in ('controls', 'augmented'):
                estimated = paper.forecast(models[f'{pair}/h{horizon}/{name}'], values)
                above = estimated['gross_return_prediction'] > protocol['entry_hurdle_strict']
                estimated.update(above_fixed_hurdle=above, paper_entry_candidate=(horizon == 2 and above))
                pred['models'][name] = estimated
            record['predictions'].append(pred)
    paper.completeness(record, protocol)
    record['completed_at_utc'] = paper.now().isoformat()
    paper.save(out / 'record.json', record)
    lines = ['# 2026年12月7日修复后离线回放', '',
             '使用今天08:50保留的原始行情，按修复后解析规则重新计算。',
             '这是晚间修复回放，不是今天早晨已发布的正式预测，不纳入正式样本。',
             '不含收盘后新行情，没有下单，收益为未扣费用的模型估计。',
             '实际回放开始：' + started.astimezone(paper.SH).isoformat(), '',
             '| 配对 | T+交易日 | 计划窗口结束 | 基准收益 | 加商品收益 | 基准上涨概率 | 加商品上涨概率 |',
             '| --- | --- | --- | --- | --- | --- | --- |']
    for p in record['predictions']:
        a, b = p['models']['controls'], p['models']['augmented']
        lines.append(f"| {p['pair']} | {p['horizon']} | {p['planned_exit_date']} | {a['gross_return_prediction']:.2%} | {b['gross_return_prediction']:.2%} | {a['positive_return_probability']:.2%} | {b['positive_return_probability']:.2%} |")
    paper.text_file(out / '回放结果.md', '\n'.join(lines) + '\n')
    return {'status': record['status'], 'actual_replayed_at_utc': record['completed_at_utc'],
            'record': str(out / 'record.json'), 'report': str(out / '回放结果.md'),
            'prediction_rows': len(record['predictions']), 'network_requests': 0,
            'formal_publication': False, 'eligible_for_formal_scoring': False}


if __name__ == '__main__':
    print(json.dumps(replay(), ensure_ascii=False, indent=2))
