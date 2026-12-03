from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any


class JobQueue(ABC):
    """Abstract background job queue (local worker now, Redis worker later)."""

    @abstractmethod
    def enqueue(self, task_fn: Callable[..., Any], *args: Any, **kwargs: Any) -> str:
        """Enqueue a background job and return a job identifier."""


class LocalInProcessJobQueue(JobQueue):
    """Minimal local development worker abstraction."""

    def enqueue(self, task_fn: Callable[..., Any], *args: Any, **kwargs: Any) -> str:
        raise NotImplementedError("Background job execution will be implemented in later tasks.")
