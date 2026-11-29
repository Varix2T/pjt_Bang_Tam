"""Per-request accounting and bounded dispatch, including worker threads."""
import math
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from django.conf import settings

_active = ContextVar('search_budget', default=None)
_stage = ContextVar('search_stage', default='search')


class SearchBudgetExceeded(Exception):
    pass


class SearchBudget:
    def __init__(self):
        self.started = time.monotonic()
        self.lock = threading.Lock()
        self.calls = self.estimated_input_tokens = self.prompt_tokens = self.completion_tokens = 0
        self.raw_cache_hits = self.verification_cache_hits = 0
        self.exhausted = None
        self.max_calls = getattr(settings, 'SEARCH_MAX_GMS_CALLS', 90)
        self.max_tokens = getattr(settings, 'SEARCH_MAX_INPUT_TOKENS', 240000)
        self.ranking_reserve = getattr(settings, 'SEARCH_RANKING_RESERVE_TOKENS', 60000)
        self.seconds = getattr(settings, 'SEARCH_TIMEOUT_SECONDS', 120)

    def reserve(self, messages):
        # Conservative estimate, not a tokenizer or a guarantee of billed usage.
        estimate = math.ceil(sum(len(m['content'].encode('utf-8')) for m in messages) / 3) + 32
        final = _stage.get() == 'ranking'
        with self.lock:
            reason = None
            if self.calls >= self.max_calls - (0 if final else 1):
                reason = 'gms_call_budget'
            elif self.estimated_input_tokens + estimate > self.max_tokens - (0 if final else self.ranking_reserve):
                reason = 'estimated_input_token_budget'
            elif not final and time.monotonic() - self.started >= self.seconds:
                reason = 'dispatch_time_budget'
            if reason:
                self.exhausted = reason
                raise SearchBudgetExceeded(reason)
            self.calls += 1
            self.estimated_input_tokens += estimate

    def hit(self, name):
        with self.lock:
            setattr(self, name, getattr(self, name) + 1)

    def usage(self, data):
        with self.lock:
            self.prompt_tokens += data.get('prompt_tokens', 0)
            self.completion_tokens += data.get('completion_tokens', 0)

    def snapshot(self):
        with self.lock:
            return {name: getattr(self, name) for name in (
                'calls', 'estimated_input_tokens', 'prompt_tokens', 'completion_tokens',
                'raw_cache_hits', 'verification_cache_hits', 'exhausted')}


def current_budget():
    return _active.get()


@contextmanager
def search_scope(budget=None, stage='search'):
    token = _active.set(budget or SearchBudget())
    stage_token = _stage.set(stage)
    try:
        yield _active.get()
    finally:
        _stage.reset(stage_token)
        _active.reset(token)


@contextmanager
def ranking_stage():
    token = _stage.set('ranking')
    try:
        yield
    finally:
        _stage.reset(token)
