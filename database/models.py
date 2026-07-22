"""
MOBFIX AUTH TOOL - Database Models
All tables shared between the Telegram Bot and the Admin Panel.
Because both processes read/write the SAME SQLite file, any status
change made in the Admin Panel is immediately visible to the bot on
its very next query - no restart required (true live sync).
"""
from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Boolean, DateTime, Text, ForeignKey, BigInteger
)
from sqlalchemy.orm import relationship, declarative_base

Base = declarative_base()


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(64), unique=True, nullable=False, index=True)
    password_hash = Column(String(256), nullable=False)
    is_owner = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    last_login = Column(DateTime, nullable=True)


class Group(Base):
    __tablename__ = "groups"

    id = Column(Integer, primary_key=True, index=True)
    chat_id = Column(BigInteger, unique=True, nullable=False, index=True)
    title = Column(String(256), nullable=True)
    member_count = Column(Integer, default=0)
    added_at = Column(DateTime, default=datetime.utcnow)
    is_active = Column(Boolean, default=True)


class Server(Base):
    __tablename__ = "servers"

    id = Column(Integer, primary_key=True, index=True)
    key = Column(String(64), unique=True, nullable=False, index=True)  # slug, stable id
    name = Column(String(128), nullable=False)
    is_online = Column(Boolean, default=False)
    is_maintenance = Column(Boolean, default=False)
    custom_message = Column(String(256), nullable=True)
    description = Column(Text, nullable=True)
    color = Column(String(16), default="#00d4ff")
    sort_order = Column(Integer, default=0)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Announcement(Base):
    __tablename__ = "announcements"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(256), nullable=False)
    message = Column(Text, nullable=False)
    button_text = Column(String(64), nullable=True)
    button_url = Column(String(512), nullable=True)
    image_url = Column(String(512), nullable=True)
    sent_at = Column(DateTime, default=datetime.utcnow)
    sent_to_groups = Column(Integer, default=0)


class DownloadInfo(Base):
    __tablename__ = "downloads"

    id = Column(Integer, primary_key=True, index=True)
    download_url = Column(String(512), nullable=True)
    version = Column(String(32), nullable=True)
    release_date = Column(String(32), nullable=True)
    release_notes = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Log(Base):
    __tablename__ = "logs"

    id = Column(Integer, primary_key=True, index=True)
    category = Column(String(32), nullable=False)  # login, logout, status, broadcast, announce, error
    message = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)


class Setting(Base):
    __tablename__ = "settings"

    id = Column(Integer, primary_key=True, index=True)
    key = Column(String(64), unique=True, nullable=False, index=True)
    value = Column(Text, nullable=True)
