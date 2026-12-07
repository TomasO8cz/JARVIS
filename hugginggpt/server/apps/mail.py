"""Find e-mails with spreadsheet attachments in Gmail or Outlook (read-only).

A message is a dict: {"id", "provider", "subject", "from", "date", "attachments"}, where
each attachment is {"filename", "data" (bytes)} and only spreadsheet files are kept.
"""
import base64
import datetime as dt
import email.utils

from . import google_auth, ms_auth
from .calendars import _fold
from .common import AppError, tr
from .sheets import EXTENSIONS, is_spreadsheet


class GmailSource:
    name = "google"
    label = "Gmail"

    def __init__(self, settings):
        self.settings = settings

    def _api(self):
        return google_auth.service(self.settings, "gmail", "v1").users()

    def find(self, sender=None, subject=None, days=14, limit=5, words=None):
        names = " OR ".join(f"filename:{ext[1:]}" for ext in EXTENSIONS)
        query = f"has:attachment ({names}) newer_than:{max(int(days), 1)}d"
        if sender:
            query += f' from:("{sender}")'
        if subject:
            query += f' subject:("{subject}")'
        if words:
            query += f" {words}"
        listing = self._api().messages().list(userId="me", q=query, maxResults=min(int(limit) * 2, 50)).execute()
        found = []
        for ref in listing.get("messages", []):
            message = self._message(ref["id"])
            if message["attachments"]:
                found.append(message)
            if len(found) >= limit:
                break
        return found

    def recent(self, sender=None, subject=None, days=7, limit=10, unread_only=False, words=None):
        query = f"newer_than:{max(int(days), 1)}d in:inbox"
        if unread_only:
            query += " is:unread"
        if sender:
            query += f' from:("{sender}")'
        if subject:
            query += f' subject:("{subject}")'
        if words:
            query += f" {words}"
        listing = self._api().messages().list(userId="me", q=query, maxResults=min(int(limit), 25)).execute()
        result = []
        for ref in listing.get("messages", []):
            raw = self._api().messages().get(userId="me", id=ref["id"], format="metadata",
                                             metadataHeaders=["From", "Subject", "Date"]).execute()
            headers = {h["name"].lower(): h["value"] for h in raw.get("payload", {}).get("headers", [])}
            result.append({"provider": self.name, "subject": headers.get("subject", ""), "from": headers.get("from", ""),
                           "date": headers.get("date", ""), "preview": raw.get("snippet", ""),
                           "unread": "UNREAD" in raw.get("labelIds", [])})
        return result

    def _message(self, message_id):
        api = self._api()
        raw = api.messages().get(userId="me", id=message_id, format="full").execute()
        headers = {h["name"].lower(): h["value"] for h in raw.get("payload", {}).get("headers", [])}
        attachments = []
        stack = [raw.get("payload", {})]
        while stack:
            part = stack.pop()
            stack += part.get("parts", []) or []
            filename = part.get("filename")
            if not filename or not is_spreadsheet(filename):
                continue
            body = part.get("body", {})
            data = body.get("data")
            if not data and body.get("attachmentId"):
                data = api.messages().attachments().get(userId="me", messageId=message_id, id=body["attachmentId"]).execute()["data"]
            if data:
                attachments.append({"filename": filename, "data": base64.urlsafe_b64decode(data)})
        date = None
        if headers.get("date"):
            try:
                date = email.utils.parsedate_to_datetime(headers["date"]).isoformat()
            except (TypeError, ValueError):
                date = headers["date"]
        return {"id": message_id, "provider": self.name, "subject": headers.get("subject", ""),
                "from": headers.get("from", ""), "date": date, "attachments": attachments}


class OutlookSource:
    name = "microsoft"
    label = "Outlook"

    def __init__(self, settings):
        self.settings = settings

    def find(self, sender=None, subject=None, days=14, limit=5, words=None):
        since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=max(int(days), 1))).strftime("%Y-%m-%dT%H:%M:%SZ")
        params = {"$filter": f"receivedDateTime ge {since} and hasAttachments eq true",  # Graph: the $orderby property must come first
                  "$orderby": "receivedDateTime desc", "$top": "50",
                  "$select": "id,subject,from,receivedDateTime"}
        page = ms_auth.graph(self.settings, "GET", "/me/messages", params=params)
        found = []
        for item in page.get("value", []):
            address = (item.get("from") or {}).get("emailAddress") or {}
            who = f"{address.get('name', '')} <{address.get('address', '')}>"
            if sender and _fold(sender) not in _fold(who):
                continue
            if subject and _fold(subject) not in _fold(item.get("subject")):
                continue
            if words and not all(_fold(w) in _fold(item.get("subject")) for w in str(words).split()):
                continue
            attachments = self._attachments(item["id"])
            if attachments:
                found.append({"id": item["id"], "provider": self.name, "subject": item.get("subject", ""),
                              "from": who, "date": item.get("receivedDateTime"), "attachments": attachments})
            if len(found) >= limit:
                break
        return found

    def recent(self, sender=None, subject=None, days=7, limit=10, unread_only=False, words=None):
        since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=max(int(days), 1))).strftime("%Y-%m-%dT%H:%M:%SZ")
        flt = f"receivedDateTime ge {since}" + (" and isRead eq false" if unread_only else "")
        params = {"$filter": flt, "$orderby": "receivedDateTime desc", "$top": "50",
                  "$select": "subject,from,receivedDateTime,bodyPreview,isRead"}
        result = []
        for item in ms_auth.graph(self.settings, "GET", "/me/mailFolders/inbox/messages", params=params).get("value", []):
            address = (item.get("from") or {}).get("emailAddress") or {}
            who = f"{address.get('name', '')} <{address.get('address', '')}>"
            if sender and _fold(sender) not in _fold(who):
                continue
            if subject and _fold(subject) not in _fold(item.get("subject")):
                continue
            if words and not all(_fold(w) in _fold(f"{item.get('subject')} {item.get('bodyPreview')}") for w in str(words).split()):
                continue
            result.append({"provider": self.name, "subject": item.get("subject", ""), "from": who,
                           "date": item.get("receivedDateTime", ""), "preview": item.get("bodyPreview", "")[:300],
                           "unread": not item.get("isRead")})
            if len(result) >= limit:
                break
        return result

    def _attachments(self, message_id):
        listing = ms_auth.graph(self.settings, "GET", f"/me/messages/{message_id}/attachments",
                                params={"$select": "id,name,size"})
        result = []
        for item in listing.get("value", []):
            if item.get("@odata.type", "").endswith("fileAttachment") and is_spreadsheet(item.get("name")):
                full = ms_auth.graph(self.settings, "GET", f"/me/messages/{message_id}/attachments/{item['id']}")
                result.append({"filename": item["name"], "data": base64.b64decode(full["contentBytes"])})
        return result


SOURCES = {"google": GmailSource, "microsoft": OutlookSource}


READ_SYSTEM = """The user asks about their e-mail (read only: you can never send, delete or move e-mails). Turn the request into ONLY this JSON object:
{{"mail": one of {mails} or null (null = all), "from": sender or null, "subject": subject words or null, "words": other search words or null,
 "days": how many days back (default 7), "unread_only": true/false, "limit": how many e-mails at most (default 10)}}"""


class MailReader:
    def __init__(self, sources):
        self.sources = sources

    def run(self, text, llm):
        from .common import ask_json
        if not self.sources:
            raise AppError(tr("Žádná pošta není zapnutá (apps.mail.providers).", "No mailbox is enabled (apps.mail.providers)."))
        command = ask_json(llm, READ_SYSTEM.format(mails=list(self.sources)), text)
        names = [command["mail"]] if command.get("mail") in self.sources else list(self.sources)
        limit = min(int(command.get("limit") or 10), 25)
        found = []
        for name in names:
            found += self.sources[name].recent(sender=command.get("from"), subject=command.get("subject"),
                                               days=command.get("days") or 7, limit=limit,
                                               unread_only=bool(command.get("unread_only")), words=command.get("words"))
        if not found:
            return {"generated text": tr("Žádné takové e-maily jsem nenašel.", "I found no such e-mails.")}
        lines = [f"- {tr('[nepřečtený] ', '[unread] ') if m['unread'] else ''}{m['from']}: {m['subject']} ({str(m['date'])[:16]})\n  {m['preview'][:200]}"
                 for m in found[:limit]]
        return {"generated text": tr(f"E-maily ({len(lines)}):\n", f"E-mails ({len(lines)}):\n") + "\n".join(lines)}
