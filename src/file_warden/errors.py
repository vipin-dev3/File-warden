"""Custom exception hierarchy and exit code mapping for file_warden."""

from __future__ import annotations


class FileWardenError(Exception):
    """Base exception for all expected file-warden domain and CLI errors."""

    exit_code: int = 1

    def __init__(
        self, message: str, *, hint: str | None = None, exit_code: int | None = None
    ) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        if exit_code is not None:
            self.exit_code = exit_code


class PathNotFoundError(FileWardenError):
    """Raised when a target file or directory does not exist."""

    exit_code: int = 2


class InvalidTargetError(FileWardenError):
    """Raised when a target path is not of the expected kind (e.g., file instead of directory)."""

    exit_code: int = 2


class PermissionDeniedError(FileWardenError):
    """Raised when file-warden lacks filesystem permissions for a required operation."""

    exit_code: int = 3


class ConfigError(FileWardenError):
    """Raised when configuration cannot be read, parsed, or initialized."""

    exit_code: int = 4


class ConfigValidationError(ConfigError):
    """Raised when configuration values fail schema or type validation."""

    exit_code: int = 4


class UndoError(FileWardenError):
    """Raised when an organize undo log is missing, corrupt, or cannot be applied."""

    exit_code: int = 5


class HashingError(FileWardenError):
    """Raised when a file cannot be hashed due to I/O failure."""

    exit_code: int = 6


class UserCancelledError(FileWardenError):
    """Raised when the user aborts a destructive operation at a confirmation prompt."""

    exit_code: int = 130
