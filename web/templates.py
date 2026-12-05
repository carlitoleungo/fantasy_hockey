import hashlib
from pathlib import Path

from fastapi.templating import Jinja2Templates

templates = Jinja2Templates(directory="web/templates")

_STATIC = Path(__file__).parent / "static"


def _static_version(name: str = "app.css") -> str:
    """Short content hash of a static file, used to bust browser caches."""
    try:
        return hashlib.sha256((_STATIC / name).read_bytes()).hexdigest()[:10]
    except OSError:
        return "dev"


templates.env.globals["static_version"] = _static_version()
templates.env.globals["motion_version"] = _static_version("motion.js")

