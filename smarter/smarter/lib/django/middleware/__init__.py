"""Django middleware that doesn't depend on any app."""

from .cors import SmarterCorsMiddleware
from .excessive_404 import SmarterBlockExcessive404Middleware
from .html_minify import HTMLMinifyMiddleware
from .json import SmarterJsonErrorMiddleware
from .sensitive_files import SmarterBlockSensitiveFilesMiddleware

__all__ = [
    "SmarterCorsMiddleware",
    "SmarterBlockSensitiveFilesMiddleware",
    "SmarterBlockExcessive404Middleware",
    "HTMLMinifyMiddleware",
    "SmarterJsonErrorMiddleware",
]
