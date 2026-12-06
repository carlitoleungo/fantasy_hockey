import hashlib
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, Response

router = APIRouter()


@router.get("/health")
async def health():
    return {"status": "ok"}


_FAVICON = Path(__file__).resolve().parent.parent / "static" / "icons" / "favicon.ico"


@router.get("/favicon.ico", include_in_schema=False)
async def favicon():
    # Browsers and installers ask for /favicon.ico at the root whatever the page says.
    return FileResponse(_FAVICON, media_type="image/x-icon", headers={"Cache-Control": "public, max-age=86400"})


_STATIC = Path(__file__).resolve().parent.parent / "static"
_SW_FILES = ("sw.js", "launch.html", "icons/icon-192.png")


def _service_worker() -> str:
    # The worker's cache name carries a hash of the files it caches, so a change to the
    # launch screen (or the worker) makes browsers fetch them again.
    digest = hashlib.sha256(b"".join((_STATIC / f).read_bytes() for f in _SW_FILES)).hexdigest()[:12]
    return (_STATIC / "sw.js").read_text().replace("__VERSION__", digest)


_SW_BODY = _service_worker()


@router.get("/sw.js", include_in_schema=False)
async def service_worker():
    # Served from the root so its scope covers every page; never cached by the browser's
    # HTTP cache, so a new deploy's worker is picked up on the next visit.
    return Response(_SW_BODY, media_type="text/javascript", headers={"Cache-Control": "no-cache"})
