"""Structured errors shared by configuration, storage and workflows."""


class WorkflowError(ValueError):
    """A safe workflow failure carrying a stable machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
