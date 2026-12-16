# ORION and your apps: setup guide

ORION (Operational Reasoning and Intelligent Orchestration Network) is the assistant's name. You can change it in the config (`assistant_name`); the folders for new files and the wake word ("ORION, next song") follow the new name.

*Česká verze: [APPS_NAVOD.md](APPS_NAVOD.md)*

ORION can control music, your calendar (Google and Outlook), read your mail, turn spreadsheets attached to e-mails into calendar events, work with Microsoft 365 (OneDrive, To Do, Excel, Word, PowerPoint) and Google Workspace (Drive, Docs, Sheets, Slides), and open apps on Windows.

Everything is set in `server/configs/config.pc.yaml`, section `apps`. You sign in once, on your own PC, and the tokens stay in `server/data/apps` (never uploaded to GitHub).

Run every command below in `hugginggpt/server`.

**Language:** ORION answers in Czech by default (`language: cs` at the top of the config). Set `language: en` for English. Commands are understood in both languages either way ("next song" and "další písnička" both work).

## 0. Install

```
pip install -r requirements.txt
```

## 1. Google (Gmail, Calendar, Drive, Docs, Sheets, Slides)

1. Open https://console.cloud.google.com/ and create a project (e.g. "ORION").
2. In **APIs & Services → Library** enable: Gmail API, Google Calendar API, Google Drive API, Google Docs API, Google Sheets API, Google Slides API.
3. In **Google Auth Platform → Branding / Audience** make the app *External* and add your Gmail address as a *Test user*.
   Important: while the app is in *Testing*, Google ends the sign-in after 7 days. So afterwards click **Publish app** in **Audience** (Google warns about an unverified app, which is fine for a personal app; when signing in, click *Advanced → Go to ORION*).
4. In **Clients** create an OAuth client of type **Desktop app**, download the JSON and save it as `server/data/apps/google_client.json`.
5. Run `python apps_setup.py login google`, sign in in the browser and allow access.

ORION only reads mail (never sends or deletes) and never deletes or shares Drive files.

## 2. Microsoft 365 (Outlook mail and calendar, OneDrive, To Do, Excel, Word, PowerPoint)

1. Open https://portal.azure.com → **Microsoft Entra ID → App registrations → New registration**.
2. Name "ORION", account type **Accounts in any organizational directory and personal Microsoft accounts**.
3. Redirect URI: platform **Public client/native (mobile & desktop)**, address `http://localhost`.
4. In **Authentication** turn on **Allow public client flows**. No client secret is needed.
5. Copy the **Application (client) ID** into `apps.microsoft.client_id` in the config.
6. Run `python apps_setup.py login microsoft` and allow access (Mail.Read, Calendars.ReadWrite, Files.ReadWrite, Tasks.ReadWrite).

Word and PowerPoint work without signing in too: on the PC ORION looks for files in Documents, Desktop, Downloads and the OneDrive folder, and saves new ones to `Documents\ORION`. With Microsoft connected, new files go to OneDrive in the `ORION` folder (unless you say "on the PC").

If you don't use Outlook, leave `client_id` empty and remove `microsoft` from `apps.calendar.providers` and `apps.mail.providers`. If you don't use Google, remove `google` there and set `apps.google.enabled: false`.

## 3. Spotify

Without any setup, play/pause, next/previous and volume work for **any player** through the Windows media controls.

For "play Queen", the queue, "what's playing" or an exact volume:

1. At https://developer.spotify.com/dashboard create an app, tick **Web API** and add the Redirect URI `http://127.0.0.1:8888/callback`.
2. Copy the **Client ID** into `apps.spotify.client_id`.
3. Run `python apps_setup.py login spotify`.

Since February 2026 Spotify allows playback control through a developer app only with a **Premium** account. Without Premium, ORION opens the search in Spotify instead.

## 4. Check

```
python apps_setup.py check
python apps_setup.py try "what's on my calendar tomorrow"
```

`check` only reads (changes nothing) and prints OK or an error for each app.

## What you can say

- "next", "pause", "louder", "play the playlist Running", "what's playing?"
- "what do I have tomorrow?", "add the dentist on Friday at 8:15", "move the meeting to Thursday 2 pm", "cancel training on 11 December"
- "make calendar events from the spreadsheet in Peter's last e-mail" (or "...just show them to me" for a preview)
- "any unread e-mails from the bank?"
- "find the contract on OneDrive", "add a task buy presents by Friday", "tick off the milk task"
- "add a row to the Excel file Expenses: today, petrol, 1200", "what's in the Budget spreadsheet?"
- "write a party invitation in Word", "make a PowerPoint about our holiday", "what's in the document Contract?"
- "create a Google Doc with a party invitation", "make a presentation about a trip to the mountains"
- "open Spotify and Word"

## Safety

- ORION does everything that can be undone on its own. Before deleting something (such as cancelling a calendar event) it asks and waits for your "yes". The answer counts for 5 minutes; "no" or any other request drops the deletion.

- An event is never created twice: ORION remembers what it made from which table and also checks the calendar.
- When several events or tasks match, ORION asks which one you mean and changes nothing.
- A table with more than 100 events is not imported (`apps.email_to_calendar.max_events`).
- Automatic mail watching (`apps.email_to_calendar.watch`) is off. When on, it only handles e-mails from senders in `allowed_senders`.
- A new Word or PowerPoint file never overwrites an existing one. Before text is added to a file on the PC, a backup is saved; a file on OneDrive is replaced only if nobody changed it in the meantime (the previous version stays in the OneDrive version history).
- Before writing to an Excel file on the PC, a backup goes to a `.jarvis-backup` folder next to it. A workbook with charts or pictures is not edited on the PC (the library would lose them), but it is on OneDrive.
- Text that looks like a number or date (e.g. `00123`, `1/2`) is written to Sheets and Excel online as text, exactly as given.
- A deleted event is in the Google Calendar trash or the Outlook Deleted Items folder. Changes to Google files can be undone through Version history.
- Dates like 3/4/2027 in a table: Czech order (day/month) in Czech, US order (month/day) in English, unless a value such as 13/4 makes the order clear. Dates with dots (3.4.2027) are always day.month.
