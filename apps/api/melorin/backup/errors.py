"""One exception type for every expected backup/restore failure; ``code`` is stable so callers and tests can branch on it."""


class BackupError(Exception):
    def __init__(self, message: str, *, code: str = "backup_error") -> None:
        super().__init__(message)
        self.code = code
