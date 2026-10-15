"""Application services, without loading optional desktop/model dependencies."""

__all__ = ["AppContext"]


def __getattr__(name):
    if name == "AppContext":
        from services.app_context import AppContext
        return AppContext
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
