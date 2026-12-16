class WendaNextError(Exception):
    """Base application error."""


class NotFoundError(WendaNextError):
    """Raised when an entity cannot be found."""


class PermissionDeniedError(WendaNextError):
    """Raised when a tool or operation is not allowed."""
