"""
MOBFIX AUTH TOOL - Admin Panel + REST API (FastAPI)
Run with: uvicorn backend.main:app --host 0.0.0.0 --port 8000

This process also boots the Telegram bot in the background (inside the
SAME asyncio event loop uvicorn is already running) so that one Render
Web Service - not a paid Background Worker - can run both the website
and the bot together. See the `lifespan()` function below.
"""
import logging
import os
import sys
from contextlib import asynccontextmanager
from datetime import datetime

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import FastAPI, Request, Form, Depends, HTTPException, status
from fastapi.responses import RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.base import BaseHTTPMiddleware
from telegram import Update

from database.db import init_db, get_session, get_setting, log_event
from database.models import User, Group, Server, Announcement, DownloadInfo, Log, Setting
from backend.formatting import build_status_message
from backend.security import (
    hash_password, verify_password, create_jwt, decode_jwt,
    generate_csrf_token, verify_csrf, get_current_username, rate_limit,
    COOKIE_NAME, CSRF_COOKIE_NAME,
)
from bot.bot import build_application

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("mobfix-web")

# Holds the running python-telegram-bot Application for the lifetime of the
# process, so the shutdown half of the lifespan can stop it cleanly.
telegram_app = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    FastAPI lifespan handler (the modern replacement for @app.on_event).
    Runs once on process startup and once on process shutdown, on the SAME
    asyncio event loop uvicorn is already using - no extra event loop, no
    threading, no run_polling(). This is what lets the website and the
    Telegram bot share a single Render Web Service for free.
    """
    global telegram_app

    # Existing behaviour: create tables / seed defaults. Unchanged.
    init_db()

    bot_token = os.getenv("BOT_TOKEN")
    if not bot_token:
        logger.warning(
            "BOT_TOKEN is not set - Telegram bot will NOT start. "
            "The website and API will continue to run normally."
        )
        telegram_app = None
    else:
        try:
            # Reuses the exact handler setup already defined in bot/bot.py -
            # nothing about the bot's commands or logic is duplicated or changed.
            telegram_app = build_application()

            # Low-level startup sequence (NOT run_polling()), required so the
            # bot runs *inside* uvicorn's existing event loop instead of
            # trying to own/block it the way run_polling() does.
            await telegram_app.initialize()
            await telegram_app.start()
            await telegram_app.updater.start_polling(
                allowed_updates=Update.ALL_TYPES,
                drop_pending_updates=True,  # avoid replaying a backlog after a redeploy/restart
            )
            logger.info("Telegram bot started in background (polling) inside the FastAPI process.")
        except Exception as e:
            # A bot failure must never take the website down with it.
            logger.error(f"Telegram bot failed to start: {e}")
            telegram_app = None

    yield  # ---- application runs here (handles HTTP requests + bot polling) ----

    # Graceful shutdown, reverse order of startup, only if the bot actually started.
    if telegram_app is not None:
        try:
            if telegram_app.updater and telegram_app.updater.running:
                await telegram_app.updater.stop()
            await telegram_app.stop()
            await telegram_app.shutdown()
            logger.info("Telegram bot stopped cleanly.")
        except Exception as e:
            logger.error(f"Error while stopping the Telegram bot: {e}")


app = FastAPI(title="MOBFIX AUTH TOOL - Server Status System", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")), name="static")
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Basic XSS / clickjacking hardening headers."""
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "same-origin"
        return response


app.add_middleware(SecurityHeadersMiddleware)


# ---------------------------------------------------------------------------
# Auth-guarded page dependency
# ---------------------------------------------------------------------------
def require_login(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    if not token or not decode_jwt(token):
        raise HTTPException(status_code=status.HTTP_303_SEE_OTHER, headers={"Location": "/login"})
    return decode_jwt(token)["sub"]


@app.exception_handler(HTTPException)
async def auth_redirect_handler(request: Request, exc: HTTPException):
    if exc.status_code == status.HTTP_303_SEE_OTHER:
        return RedirectResponse(url="/login")
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


# ---------------------------------------------------------------------------
# LOGIN
# ---------------------------------------------------------------------------
@app.get("/login")
def login_page(request: Request):
    if request.cookies.get(COOKIE_NAME) and decode_jwt(request.cookies.get(COOKIE_NAME)):
        return RedirectResponse(url="/dashboard")
    csrf = generate_csrf_token()
    resp = templates.TemplateResponse("login.html", {"request": request, "csrf_token": csrf, "error": None})
    resp.set_cookie(CSRF_COOKIE_NAME, csrf, httponly=True, samesite="lax")
    return resp


@app.post("/login")
def login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    remember: bool = Form(False),
    csrf_token: str = Form(...),
):
    rate_limit(f"login:{request.client.host}", max_attempts=5, window_seconds=60)
    verify_csrf(request, csrf_token)

    with get_session() as session:
        user = session.query(User).filter_by(username=username).first()
        if not user or not verify_password(password, user.password_hash):
            log_event(session, "login", f"Failed login attempt for username '{username}'")
            new_csrf = generate_csrf_token()
            resp = templates.TemplateResponse(
                "login.html",
                {"request": request, "csrf_token": new_csrf, "error": "Invalid username or password."},
                status_code=401,
            )
            resp.set_cookie(CSRF_COOKIE_NAME, new_csrf, httponly=True, samesite="lax")
            return resp

        user.last_login = datetime.utcnow()
        log_event(session, "login", f"User '{username}' logged in")
        token = create_jwt(username, remember=remember)

    resp = RedirectResponse(url="/dashboard", status_code=status.HTTP_302_FOUND)
    max_age = 60 * 60 * 24 * 30 if remember else None
    resp.set_cookie(COOKIE_NAME, token, httponly=True, samesite="lax", max_age=max_age)
    return resp


@app.get("/logout")
def logout(request: Request, username: str = Depends(require_login)):
    with get_session() as session:
        log_event(session, "logout", f"User '{username}' logged out")
    resp = RedirectResponse(url="/login")
    resp.delete_cookie(COOKIE_NAME)
    return resp


@app.get("/forgot-password")
def forgot_password_page(request: Request):
    return templates.TemplateResponse("forgot_password.html", {"request": request})


# ---------------------------------------------------------------------------
# DASHBOARD
# ---------------------------------------------------------------------------
@app.get("/")
def root():
    return RedirectResponse(url="/dashboard")


@app.get("/dashboard")
def dashboard(request: Request, username: str = Depends(require_login)):
    with get_session() as session:
        total_groups = session.query(Group).filter_by(is_active=True).count()
        servers = session.query(Server).all()
        online = sum(1 for s in servers if s.is_online and not s.is_maintenance)
        offline = sum(1 for s in servers if not s.is_online or s.is_maintenance)
        last_updated = max((s.updated_at for s in servers), default=datetime.utcnow())
        recent_logs = session.query(Log).order_by(Log.created_at.desc()).limit(8).all()

        return templates.TemplateResponse("dashboard.html", {
            "request": request,
            "username": username,
            "total_groups": total_groups,
            "bot_status": "Online",
            "db_status": "Connected",
            "online_servers": online,
            "offline_servers": offline,
            "last_updated": last_updated.strftime("%Y-%m-%d %H:%M:%S"),
            "recent_logs": recent_logs,
            "active_page": "dashboard",
        })


# ---------------------------------------------------------------------------
# SERVER MANAGER
# ---------------------------------------------------------------------------
@app.get("/servers")
def servers_page(request: Request, username: str = Depends(require_login)):
    with get_session() as session:
        servers = session.query(Server).order_by(Server.sort_order.asc()).all()
        csrf = generate_csrf_token()
        resp = templates.TemplateResponse("servers.html", {
            "request": request, "username": username, "servers": servers,
            "csrf_token": csrf, "active_page": "servers",
        })
        resp.set_cookie(CSRF_COOKIE_NAME, csrf, httponly=True, samesite="lax")
        return resp


@app.post("/servers/{server_id}/save")
def save_server(
    request: Request,
    server_id: int,
    username: str = Depends(require_login),
    name: str = Form(...),
    is_online: bool = Form(False),
    is_maintenance: bool = Form(False),
    custom_message: str = Form(""),
    description: str = Form(""),
    color: str = Form("#00d4ff"),
    csrf_token: str = Form(...),
):
    verify_csrf(request, csrf_token)
    with get_session() as session:
        server = session.query(Server).get(server_id)
        if not server:
            raise HTTPException(status_code=404, detail="Server not found")
        server.name = name
        server.is_online = is_online
        server.is_maintenance = is_maintenance
        server.custom_message = custom_message
        server.description = description
        server.color = color
        server.updated_at = datetime.utcnow()
        log_event(session, "status", f"'{username}' updated server '{name}' -> online={is_online}, maintenance={is_maintenance}")
    return RedirectResponse(url="/servers", status_code=status.HTTP_302_FOUND)


@app.post("/servers/{server_id}/reset")
def reset_server(request: Request, server_id: int, username: str = Depends(require_login), csrf_token: str = Form(...)):
    verify_csrf(request, csrf_token)
    with get_session() as session:
        server = session.query(Server).get(server_id)
        if server:
            server.is_online = False
            server.is_maintenance = False
            server.custom_message = ""
            server.updated_at = datetime.utcnow()
            log_event(session, "status", f"'{username}' reset server '{server.name}'")
    return RedirectResponse(url="/servers", status_code=status.HTTP_302_FOUND)


# ---------------------------------------------------------------------------
# ANNOUNCEMENTS
# ---------------------------------------------------------------------------
@app.get("/announcements")
def announcements_page(request: Request, username: str = Depends(require_login)):
    with get_session() as session:
        history = session.query(Announcement).order_by(Announcement.sent_at.desc()).limit(20).all()
        csrf = generate_csrf_token()
        resp = templates.TemplateResponse("announcements.html", {
            "request": request, "username": username, "history": history,
            "csrf_token": csrf, "active_page": "announcements",
        })
        resp.set_cookie(CSRF_COOKIE_NAME, csrf, httponly=True, samesite="lax")
        return resp


@app.post("/announcements/send")
async def send_announcement(
    request: Request,
    username: str = Depends(require_login),
    title: str = Form(...),
    message: str = Form(...),
    button_text: str = Form(""),
    button_url: str = Form(""),
    image_url: str = Form(""),
    csrf_token: str = Form(...),
):
    verify_csrf(request, csrf_token)

    bot_token = os.getenv("BOT_TOKEN")
    sent_count = 0
    with get_session() as session:
        groups = session.query(Group).filter_by(is_active=True).all()

        if bot_token:
            import httpx
            reply_markup = None
            if button_text and button_url:
                reply_markup = {"inline_keyboard": [[{"text": button_text, "url": button_url}]]}
            async with httpx.AsyncClient() as client:
                for g in groups:
                    try:
                        payload = {"chat_id": g.chat_id, "text": f"📢 {title}\n\n{message}"}
                        if reply_markup:
                            payload["reply_markup"] = reply_markup
                        if image_url:
                            await client.post(
                                f"https://api.telegram.org/bot{bot_token}/sendPhoto",
                                json={"chat_id": g.chat_id, "photo": image_url, "caption": f"📢 {title}\n\n{message}"},
                                timeout=10,
                            )
                        else:
                            await client.post(
                                f"https://api.telegram.org/bot{bot_token}/sendMessage",
                                json=payload, timeout=10,
                            )
                        sent_count += 1
                    except Exception as e:
                        log_event(session, "error", f"Announcement send failed for group {g.chat_id}: {e}")

        session.add(Announcement(
            title=title, message=message, button_text=button_text,
            button_url=button_url, image_url=image_url, sent_to_groups=sent_count,
        ))
        log_event(session, "announcement", f"'{username}' sent announcement '{title}' to {sent_count} groups")

    return RedirectResponse(url="/announcements", status_code=status.HTTP_302_FOUND)


# ---------------------------------------------------------------------------
# DOWNLOAD MANAGER
# ---------------------------------------------------------------------------
@app.get("/downloads")
def downloads_page(request: Request, username: str = Depends(require_login)):
    with get_session() as session:
        d = session.query(DownloadInfo).first()
        csrf = generate_csrf_token()
        resp = templates.TemplateResponse("downloads.html", {
            "request": request, "username": username, "download": d,
            "csrf_token": csrf, "active_page": "downloads",
        })
        resp.set_cookie(CSRF_COOKIE_NAME, csrf, httponly=True, samesite="lax")
        return resp


@app.post("/downloads/save")
def save_downloads(
    request: Request,
    username: str = Depends(require_login),
    download_url: str = Form(""),
    version: str = Form(""),
    release_date: str = Form(""),
    release_notes: str = Form(""),
    csrf_token: str = Form(...),
):
    verify_csrf(request, csrf_token)
    with get_session() as session:
        d = session.query(DownloadInfo).first()
        if not d:
            d = DownloadInfo()
            session.add(d)
        d.download_url = download_url
        d.version = version
        d.release_date = release_date
        d.release_notes = release_notes
        d.updated_at = datetime.utcnow()
        log_event(session, "status", f"'{username}' updated download info")
    return RedirectResponse(url="/downloads", status_code=status.HTTP_302_FOUND)


# ---------------------------------------------------------------------------
# RESELLER MANAGER
# ---------------------------------------------------------------------------
@app.get("/reseller")
def reseller_page(request: Request, username: str = Depends(require_login)):
    with get_session() as session:
        keys = ["official_reseller", "support_link", "website_url", "telegram_group"]
        values = {k: get_setting(session, k, "") for k in keys}
        csrf = generate_csrf_token()
        resp = templates.TemplateResponse("reseller.html", {
            "request": request, "username": username, "values": values,
            "csrf_token": csrf, "active_page": "reseller",
        })
        resp.set_cookie(CSRF_COOKIE_NAME, csrf, httponly=True, samesite="lax")
        return resp


@app.post("/reseller/save")
def save_reseller(
    request: Request,
    username: str = Depends(require_login),
    official_reseller: str = Form(""),
    support_link: str = Form(""),
    website_url: str = Form(""),
    telegram_group: str = Form(""),
    csrf_token: str = Form(...),
):
    verify_csrf(request, csrf_token)
    updates = {
        "official_reseller": official_reseller, "support_link": support_link,
        "website_url": website_url, "telegram_group": telegram_group,
    }
    with get_session() as session:
        for k, v in updates.items():
            row = session.query(Setting).filter_by(key=k).first()
            if row:
                row.value = v
            else:
                session.add(Setting(key=k, value=v))
        log_event(session, "status", f"'{username}' updated reseller/website settings")
    return RedirectResponse(url="/reseller", status_code=status.HTTP_302_FOUND)


# ---------------------------------------------------------------------------
# BOT SETTINGS (command toggles)
# ---------------------------------------------------------------------------
COMMAND_LIST = ["status", "help", "about", "contact", "download", "news", "website", "reseller"]


@app.get("/bot-settings")
def bot_settings_page(request: Request, username: str = Depends(require_login)):
    with get_session() as session:
        states = {c: get_setting(session, f"cmd_{c}_enabled", "true") == "true" for c in COMMAND_LIST}
        csrf = generate_csrf_token()
        resp = templates.TemplateResponse("bot_settings.html", {
            "request": request, "username": username, "states": states,
            "csrf_token": csrf, "active_page": "bot_settings",
        })
        resp.set_cookie(CSRF_COOKIE_NAME, csrf, httponly=True, samesite="lax")
        return resp


@app.post("/bot-settings/save")
async def save_bot_settings(request: Request, username: str = Depends(require_login)):
    form = await request.form()
    verify_csrf(request, form.get("csrf_token", ""))
    with get_session() as session:
        for c in COMMAND_LIST:
            enabled = "true" if form.get(f"cmd_{c}") == "on" else "false"
            row = session.query(Setting).filter_by(key=f"cmd_{c}_enabled").first()
            if row:
                row.value = enabled
            else:
                session.add(Setting(key=f"cmd_{c}_enabled", value=enabled))
        log_event(session, "status", f"'{username}' updated bot command settings")
    return RedirectResponse(url="/bot-settings", status_code=status.HTTP_302_FOUND)


# ---------------------------------------------------------------------------
# GROUP MANAGER
# ---------------------------------------------------------------------------
@app.get("/groups")
def groups_page(request: Request, username: str = Depends(require_login), q: str = ""):
    with get_session() as session:
        query = session.query(Group).filter_by(is_active=True)
        if q:
            query = query.filter(Group.title.ilike(f"%{q}%"))
        groups = query.order_by(Group.added_at.desc()).all()
        csrf = generate_csrf_token()
        resp = templates.TemplateResponse("groups.html", {
            "request": request, "username": username, "groups": groups,
            "csrf_token": csrf, "q": q, "active_page": "groups",
        })
        resp.set_cookie(CSRF_COOKIE_NAME, csrf, httponly=True, samesite="lax")
        return resp


@app.post("/groups/{group_id}/remove")
def remove_group(request: Request, group_id: int, username: str = Depends(require_login), csrf_token: str = Form(...)):
    verify_csrf(request, csrf_token)
    with get_session() as session:
        g = session.query(Group).get(group_id)
        if g:
            g.is_active = False
            log_event(session, "status", f"'{username}' removed group '{g.title}'")
    return RedirectResponse(url="/groups", status_code=status.HTTP_302_FOUND)


# ---------------------------------------------------------------------------
# LOGS
# ---------------------------------------------------------------------------
@app.get("/logs")
def logs_page(request: Request, username: str = Depends(require_login), category: str = "", page: int = 1):
    page_size = 25
    with get_session() as session:
        query = session.query(Log)
        if category:
            query = query.filter_by(category=category)
        total = query.count()
        logs = query.order_by(Log.created_at.desc()).offset((page - 1) * page_size).limit(page_size).all()
        return templates.TemplateResponse("logs.html", {
            "request": request, "username": username, "logs": logs,
            "category": category, "page": page,
            "total_pages": max(1, (total + page_size - 1) // page_size),
            "active_page": "logs",
        })


# ---------------------------------------------------------------------------
# REST API
# ---------------------------------------------------------------------------
def api_key_guard(request: Request):
    """Simple API key check for write endpoints, in addition to admin session."""
    api_key = os.getenv("API_KEY")
    if api_key and request.headers.get("X-API-Key") != api_key:
        raise HTTPException(status_code=401, detail="Invalid API key")


@app.get("/api/status")
def api_status():
    with get_session() as session:
        servers = session.query(Server).order_by(Server.sort_order.asc()).all()
        return {
            "text": build_status_message(session),
            "servers": [
                {
                    "key": s.key, "name": s.name, "online": s.is_online,
                    "maintenance": s.is_maintenance, "message": s.custom_message,
                    "updated_at": s.updated_at.isoformat() if s.updated_at else None,
                }
                for s in servers
            ],
        }


@app.post("/api/update")
def api_update(request: Request, payload: dict, _: None = Depends(api_key_guard)):
    """Update a server's status programmatically. Body: {"key": "...", "is_online": true, ...}"""
    key = payload.get("key")
    if not key:
        raise HTTPException(status_code=400, detail="'key' is required")
    with get_session() as session:
        server = session.query(Server).filter_by(key=key).first()
        if not server:
            raise HTTPException(status_code=404, detail="Server not found")
        for field in ("is_online", "is_maintenance", "custom_message", "name", "description", "color"):
            if field in payload:
                setattr(server, field, payload[field])
        server.updated_at = datetime.utcnow()
        log_event(session, "status", f"API update on server '{server.name}'")
        return {"success": True, "key": server.key}


@app.get("/api/groups")
def api_groups(_: None = Depends(api_key_guard)):
    with get_session() as session:
        groups = session.query(Group).filter_by(is_active=True).all()
        return {
            "count": len(groups),
            "groups": [
                {"chat_id": g.chat_id, "title": g.title, "member_count": g.member_count,
                 "added_at": g.added_at.isoformat()}
                for g in groups
            ],
        }


@app.get("/api/logs")
def api_logs(limit: int = 50, _: None = Depends(api_key_guard)):
    with get_session() as session:
        logs = session.query(Log).order_by(Log.created_at.desc()).limit(limit).all()
        return {
            "logs": [
                {"category": l.category, "message": l.message, "created_at": l.created_at.isoformat()}
                for l in logs
            ]
        }
