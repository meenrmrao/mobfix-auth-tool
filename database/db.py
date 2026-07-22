"""
Database engine, session factory, and first-run seeding.
Both the bot process and the web/API process import get_session()
from this module and point at the same SQLite file, which is what
gives us realtime sync between the Admin Panel and the Bot.
"""
import os
from contextlib import contextmanager
from passlib.hash import bcrypt
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database.models import Base, User, Server, DownloadInfo, Setting

DB_PATH = os.getenv("DATABASE_URL", "sqlite:///./mobfix.db")

engine = create_engine(
    DB_PATH,
    connect_args={"check_same_thread": False} if DB_PATH.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

DEFAULT_SERVERS = [
    ("rpmb_all_model", "RPMB ALL MODEL"),
    ("infinix_tecno_itel_mtk_v6", "INFINIX / TECNO / ITEL MTK V6 AUTH"),
    ("infinix_tecno_itel_spd", "INFINIX / TECNO / ITEL SPD AUTH"),
    ("infinix_tecno_itel_mtk_v5", "INFINIX / TECNO / ITEL MTK V5 AUTH"),
    ("anti_crack_server", "ANTI-CRACK SERVER"),
    ("trigger_p7_server", "TRIGGER_P7 SERVER"),
    ("cpid_imei_server", "CPID / IMEI SERVER"),
]

DEFAULT_SETTINGS = {
    "website_url": "https://mobfixauthtool.netlify.app/",
    "telegram_group": "https://t.me/+x2irS4RivMgwNzE1",
    "official_reseller": "@JK_MASTER_FAST",
    "support_link": "https://t.me/JK_MASTER_FAST",
    "cmd_status_enabled": "true",
    "cmd_help_enabled": "true",
    "cmd_about_enabled": "true",
    "cmd_contact_enabled": "true",
    "cmd_download_enabled": "true",
    "cmd_news_enabled": "true",
    "cmd_website_enabled": "true",
    "cmd_reseller_enabled": "true",
}


def init_db():
    """Create tables and seed default data on first run."""
    Base.metadata.create_all(bind=engine)
    session = SessionLocal()
    try:
        # Seed default owner (change password immediately after first login)
        if not session.query(User).filter_by(username="admin").first():
            owner_password = os.getenv("OWNER_PASSWORD", "ChangeMe@123")
            session.add(User(
                username="admin",
                password_hash=bcrypt.hash(owner_password),
                is_owner=True,
            ))

        # Seed default servers
        if session.query(Server).count() == 0:
            for i, (key, name) in enumerate(DEFAULT_SERVERS):
                session.add(Server(key=key, name=name, is_online=(i == 0), sort_order=i))

        # Seed download info
        if not session.query(DownloadInfo).first():
            session.add(DownloadInfo(
                download_url="https://mobfixauthtool.netlify.app/download",
                version="1.0.0",
                release_date="2026-01-01",
                release_notes="Initial release.",
            ))

        # Seed settings
        for k, v in DEFAULT_SETTINGS.items():
            if not session.query(Setting).filter_by(key=k).first():
                session.add(Setting(key=k, value=v))

        session.commit()
    finally:
        session.close()


@contextmanager
def get_session():
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_setting(session, key, default=None):
    row = session.query(Setting).filter_by(key=key).first()
    return row.value if row else default


def log_event(session, category, message):
    from database.models import Log
    session.add(Log(category=category, message=message))
