class AutomationError(RuntimeError):
    """An operational error with a safe, user-readable message."""


class BudgetExceeded(AutomationError):
    """Local conservative request-attempt budget has been exhausted."""


class CrawloraError(AutomationError):
    """The provider did not return a usable response."""


class CrawloraUnavailable(CrawloraError):
    """Stop provider requests for this run, including other listing IDs."""


class DetailBudgetExceeded(BudgetExceeded):
    """Stop fresh detail requests while continuing to process cached listings."""
