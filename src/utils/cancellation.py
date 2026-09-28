"""Cooperative cancellation shared by the worker and long-running clients."""


class JobCancelled(Exception):
    """Raised when a job's cancel flag is observed mid-flight.

    Distinct from a failure: a cancelled job is not retried and does not mark
    the topic as failed.
    """

    def __init__(self, reason: str = "cancelled"):
        super().__init__(reason)
        self.reason = reason
