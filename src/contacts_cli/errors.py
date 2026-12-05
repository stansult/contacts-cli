"""User-facing failures without raw API responses or credential contents."""


class SyncError(Exception):
    """A failure that should be reported without a traceback."""


class MissingToken(SyncError):
    """No saved token file exists; interactive authorization may be offered."""


class InsufficientScopes(SyncError):
    """Saved credentials lack required permissions; reauthorization may be offered."""


class ReauthorizationRequired(SyncError):
    """Google rejected the saved refresh grant; browser authorization may be offered."""


class WriteUnverified(SyncError):
    """A write may have occurred, but its result could not be verified."""


class ContactFailure(SyncError):
    """A rejected or stale individual contact; independent contacts may continue."""


class ContactNotFound(ContactFailure):
    """Google explicitly reported that the requested contact does not exist."""


class ContactVerificationFailure(WriteUnverified):
    """A contact-specific content mismatch after submission, not a transport failure."""


class CompanySourceNotFound(SyncError):
    """A saved-source lookup miss; interactive search may retry."""
