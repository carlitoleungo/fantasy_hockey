from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

router = APIRouter()


@router.get("/health")
async def health():
    return {"status": "ok"}


_FAVICON = Path(__file__).resolve().parent.parent / "static" / "icons" / "favicon.ico"


@router.get("/favicon.ico", include_in_schema=False)
async def favicon():
    # Browsers and installers ask for /favicon.ico at the root whatever the page says.
    return FileResponse(_FAVICON, media_type="image/x-icon", headers={"Cache-Control": "public, max-age=86400"})
