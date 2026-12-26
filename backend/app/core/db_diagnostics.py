"""Sanitized exceptions raised outside the original exception handler.

Suppressing display with ``from None`` alone retains a raw __context__. These
boundaries discard that chain as well. Traceback locals / hostile debuggers are
outside the logging contract: never enable local-variable dumps with secrets.
"""
from functools import wraps
from inspect import iscoroutinefunction


def secret_free_errors(error_type):
    def decorate(function):
        if iscoroutinefunction(function):
            @wraps(function)
            async def asynchronous(*args, **kwargs):
                try:
                    return await function(*args, **kwargs)
                except Exception:
                    pass
                raise error_type("Database safety boundary refused or failed; details withheld.") from None
            return asynchronous

        @wraps(function)
        def synchronous(*args, **kwargs):
            try:
                return function(*args, **kwargs)
            except Exception:
                pass
            raise error_type("Database safety boundary refused or failed; details withheld.") from None
        return synchronous
    return decorate
