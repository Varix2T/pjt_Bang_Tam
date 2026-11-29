"""Profile real cold searches by stage without changing prompts or the game DB.

Each run uses new caches. Timed stage totals include concurrent work and must
not be summed as wall-clock latency. Calls use GMS credits.
"""
import argparse
from contextlib import ExitStack
from contextvars import ContextVar
from functools import wraps
import threading
import time

from benchmark_retrieval import ALL_CASES, measure, save, engine
from django.test import override_settings
from pathlib import Path
from datetime import datetime, timezone


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', required=True)
    parser.add_argument('--cases', default='1,7')
    parser.add_argument('--workers', type=int, default=3)
    parser.add_argument('--run', action='store_true')
    args = parser.parse_args()
    if not args.run:
        parser.error('Real GMS calls require --run')
    numbers = {int(n) for n in args.cases.split(',')}
    cases = [c for c in ALL_CASES if c['number'] in numbers]
    if numbers != {c['number'] for c in cases}:
        parser.error('Unknown case number')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')
    path = Path('evaluation_reports') / f'{stamp}_{args.stage}_first_search.json'
    path.parent.mkdir(exist_ok=True)
    report = {'workers_requested': args.workers, 'isolated_cold_cache': True, 'records': []}
    stage = ContextVar('profile_stage', default='other')
    lock = threading.Lock()
    timings = {}

    def timed(name, fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            token = stage.set(name)
            started = time.perf_counter()
            try:
                return fn(*a, **kw)
            finally:
                with lock:
                    row = timings.setdefault(name, {'runs': 0, 'total_seconds': 0, 'gms_calls': 0, 'gms_seconds': 0})
                    row['runs'] += 1
                    row['total_seconds'] += time.perf_counter() - started
                stage.reset(token)
        return wrapper

    original = engine.gms.chat_json
    def call(*a, **kw):
        name, started = stage.get(), time.perf_counter()
        try:
            return original(*a, **kw)
        finally:
            with lock:
                row = timings.setdefault(name, {'runs': 0, 'total_seconds': 0, 'gms_calls': 0, 'gms_seconds': 0})
                row['gms_calls'] += 1
                row['gms_seconds'] += time.perf_counter() - started

    from unittest.mock import patch
    from recommendations import services
    with override_settings(SEARCH_WRITE_FEATURES=False, SEARCH_VERIFY_WORKERS=args.workers,
            SEARCH_CACHE_DIR=str(path.parent / f'.first-{stamp}'),
            SEARCH_VERIFICATION_CACHE_DIR=str(path.parent / f'.verified-first-{stamp}')), ExitStack() as stack:
        for name in ('prepare_candidate_pool', 'expand_terms', 'audit_checks', 'review_support', 'rank_results'):
            stack.enter_context(patch.object(engine, name, timed(name, getattr(engine, name))))
        stack.enter_context(patch.object(services, 'extract_general_intent', timed('intent', engine.extract_general_intent)))
        stack.enter_context(patch.object(engine.gms, 'chat_json', call))
        print(path, flush=True)
        for case in cases:
            for repeat in range(2):
                timings.clear()
                row = measure(case, False)
                row.update(repeat=repeat, stages={k: {f: round(v, 3) if isinstance(v, float) else v for f,v in value.items()} for k,value in timings.items()})
                report['records'].append(row)
                save(path, report)
                print({k: row.get(k) for k in ('number','repeat','elapsed_seconds','metrics','checked_count','final_expected_missing','status','error')}, flush=True)


if __name__ == '__main__':
    main()
