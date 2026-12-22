"""Исключения модуля: все наследуются от ConfBackupError."""


class ConfBackupError(Exception):
    """Базовая ошибка модуля."""


class ConfigError(ConfBackupError):
    """Неверная конфигурация."""


class SourceNotFoundError(ConfBackupError):
    """Источника с таким именем нет в конфигурации."""


class BackupNotFoundError(ConfBackupError):
    """Копии с таким номером нет в журнале."""


class EmptySourceError(ConfBackupError):
    """В источнике не нашлось ни одного файла, который можно скопировать."""

    def __init__(self, message: str, problems: tuple = ()):
        super().__init__(message)
        self.problems = problems


class RestoreError(ConfBackupError):
    """Восстановление невозможно."""


class LockError(ConfBackupError):
    """Копирование уже выполняется другим процессом."""
