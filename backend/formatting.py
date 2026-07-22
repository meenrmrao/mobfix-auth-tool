"""
Formats the live status message. Used by the Telegram bot AND by the
/api/status endpoint so the text is always identical everywhere.
"""
from datetime import datetime
from database.models import Server, Setting, DownloadInfo


def status_icon(server: Server) -> str:
    if server.is_maintenance:
        return "🟡"
    return "🟢" if server.is_online else "🔴"


def status_word(server: Server) -> str:
    if server.is_maintenance:
        return f"MAINTENANCE" + (f" - {server.custom_message}" if server.custom_message else "")
    return "ONLINE" if server.is_online else "OFFLINE"


def build_status_message(session) -> str:
    servers = session.query(Server).order_by(Server.sort_order.asc()).all()
    website = session.query(Setting).filter_by(key="website_url").first()
    reseller = session.query(Setting).filter_by(key="official_reseller").first()

    lines = ["📱 MOBFIX AUTH TOOL 📱", ""]
    for s in servers:
        lines.append(f"{status_icon(s)} {s.name} : {status_word(s)}")

    lines.append("")
    lines.append("━━━━━━━━━━━━━━━━━━")
    lines.append("")
    lines.append("🌐 Website")
    lines.append(website.value if website else "https://mobfixauthtool.netlify.app/")
    lines.append("")
    lines.append("👤 Official Reseller")
    lines.append(reseller.value if reseller else "@JK_MASTER_FAST")
    lines.append("")
    lines.append("━━━━━━━━━━━━━━━━━━")
    lines.append("")
    now = datetime.now()
    lines.append("Last Updated")
    lines.append(now.strftime("%Y-%m-%d"))
    lines.append(now.strftime("%H:%M:%S"))

    return "\n".join(lines)


def build_help_message() -> str:
    return (
        "📱 MOBFIX AUTH TOOL - HELP 📱\n\n"
        "/status - Live server status\n"
        "/help - Show this help menu\n"
        "/about - About this bot\n"
        "/contact - Contact support\n"
        "/download - Get download link\n"
        "/news - Latest announcements\n"
        "/website - Official website\n"
        "/reseller - Official reseller info"
    )


def build_about_message() -> str:
    return (
        "📱 MOBFIX AUTH TOOL 📱\n\n"
        "Official server status bot for MOBFIX AUTH TOOL.\n"
        "This bot reports live, realtime status for all authentication "
        "and unlock servers used by the tool.\n\n"
        "Type /status anytime to check current server availability."
    )


def build_download_message(session) -> str:
    d = session.query(DownloadInfo).first()
    if not d:
        return "Download info not configured yet."
    return (
        "⬇️ MOBFIX AUTH TOOL - DOWNLOAD ⬇️\n\n"
        f"Version: {d.version}\n"
        f"Release Date: {d.release_date}\n"
        f"Notes: {d.release_notes}\n\n"
        f"Download: {d.download_url}"
    )


def build_website_message(session) -> str:
    website = session.query(Setting).filter_by(key="website_url").first()
    return f"🌐 Official Website\n{website.value if website else 'N/A'}"


def build_reseller_message(session) -> str:
    reseller = session.query(Setting).filter_by(key="official_reseller").first()
    support = session.query(Setting).filter_by(key="support_link").first()
    group = session.query(Setting).filter_by(key="telegram_group").first()
    return (
        "👤 Official Reseller\n"
        f"{reseller.value if reseller else 'N/A'}\n\n"
        f"Support: {support.value if support else 'N/A'}\n"
        f"Group: {group.value if group else 'N/A'}"
    )


def build_contact_message(session) -> str:
    support = session.query(Setting).filter_by(key="support_link").first()
    return f"📞 Contact Support\n{support.value if support else 'N/A'}"
