import logging
import time
from pathlib import Path
from contextlib import asynccontextmanager

import requests
from dotenv import load_dotenv

load_dotenv()
from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from data import cache
from db import postgres
from db.connection import get_db, init_db, prune_expired
from web.middleware.session import RequiresLogin
from web.routes.auth import router as auth_router
from web.routes.common import unknown_auth_shell_context
from web.routes.health import router as health_router
from web.routes.home import router as home_router
from web.routes.moves import public_router as moves_public_router
from web.routes.moves import router as moves_router
from web.routes.overview import public_router as overview_public_router
from web.routes.overview import router as overview_router
from web.routes.projection import public_router as projection_public_router
from web.routes.projection import router as projection_router
from web.routes.season import public_router as season_public_router
from web.routes.season import router as season_router
from web.routes.waiver import public_router as waiver_public_router
from web.routes.waiver import router as waiver_router
from web.templates import templates


# On Vercel (DATABASE_URL set) the Yahoo data cache lives in Postgres, not local files.
if postgres.database_url():
    cache.set_store(postgres.PostgresCacheStore())


logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Runs on every cold start on Vercel, so all of it must be cheap and repeatable.
    # A database that can't be reached (e.g. Supabase paused in the off-season) must
    # not stop the app from starting: demo pages and the landing page still work, and
    # signed-in pages fail on their own request instead.
    try:
        conn = get_db()
        try:
            init_db(conn)
            prune_expired(conn, time.time())
        finally:
            conn.close()
    except Exception:
        logger.exception("session database unavailable at startup")
    cache.sweep_stale_temp_files()
    yield


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")


@app.exception_handler(RequiresLogin)
def requires_login_handler(request: Request, exc: RequiresLogin) -> RedirectResponse:
    return RedirectResponse("/auth/login", status_code=302)


@app.exception_handler(requests.HTTPError)
def http_error_handler(request: Request, exc: requests.HTTPError):
    return templates.TemplateResponse(
        request,
        "error.html",
        {
            "detail": "Couldn't load data from Yahoo or the NHL schedule. Please try again.",
            **unknown_auth_shell_context(),
        },
        status_code=502,
    )


@app.exception_handler(500)
def internal_error_handler(request: Request, exc: Exception):
    return templates.TemplateResponse(
        request,
        "error.html",
        {
            "detail": "Something went wrong.",
            **unknown_auth_shell_context(),
        },
        status_code=500,
    )


app.include_router(health_router)
app.include_router(auth_router)
app.include_router(home_router)
app.include_router(overview_public_router)
app.include_router(overview_router)
app.include_router(waiver_public_router)
app.include_router(waiver_router)
app.include_router(projection_public_router)
app.include_router(projection_router)
app.include_router(moves_public_router)
app.include_router(moves_router)
app.include_router(season_public_router)
app.include_router(season_router)
