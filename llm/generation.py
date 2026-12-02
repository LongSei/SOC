"""Capability adapter chung cho provider và wrappers; giữ fake generators cũ."""
def deadline_seconds(generator):
    return getattr(generator, "total_deadline_seconds", None)


def manages_call_budget(generator):
    return bool(getattr(generator, "manages_call_budget", False))


def last_call_metrics(generator):
    getter = getattr(generator, "get_last_call_metrics", None)
    return getter() if callable(getter) else None


def generate_with_context(generator, payload, *, budget_tracker=None, remaining_seconds=None):
    method = getattr(generator, "generate_with_context", None)
    if callable(method):
        return method(payload, budget_tracker=budget_tracker, remaining_seconds=remaining_seconds)
    return generator.generate(payload)

class ContextWrapper:
    """Forward context/metrics mà không nhận dạng exact class của provider."""
    @property
    def total_deadline_seconds(self):
        return deadline_seconds(self.generator)

    @property
    def manages_call_budget(self):
        return manages_call_budget(self.generator)

    @property
    def max_retries(self):
        return getattr(self.generator, "max_retries", 0)

    def get_last_call_metrics(self):
        return getattr(self._local, "metrics", None)

    def _reset_metrics(self, status="NOT_CALLED"):
        self._local.metrics = dict(attempts=0, provider_status=status,
                                   usage_available=False, prompt_tokens=0,
                                   completion_tokens=0, total_tokens=0)

    def _copy_metrics(self):
        self._local.metrics = last_call_metrics(self.generator)

