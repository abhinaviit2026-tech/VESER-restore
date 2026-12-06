"""Simple Gmail SMTP sender — no OAuth, no Google Cloud, just an App Password.

Reads credentials from _smtp_creds.json (gitignored) so nothing secret is typed
into the terminal/chat:

    {
      "user": "youraddress@gmail.com",   # the Gmail you send FROM
      "app_password": "abcd efgh ijkl mnop"   # 16-char App Password (spaces ok)
    }
"""
import json
import smtplib
import sys
from email.mime.text import MIMEText
from pathlib import Path

CREDS = Path(__file__).with_name("_smtp_creds.json")

TO = "pinkeys741@gmail.com"
SUBJECT = "Resignation Letter"
BODY = ("Dear Sir,\n\nI hereby tender my resignation from my position, "
        "effective immediately. Thank you for the opportunity given to me.\n\n"
        "Regards,\nPinkey")

if not CREDS.exists():
    print(f"!! {CREDS.name} not found. Create it with your Gmail + App Password.")
    sys.exit(1)

c = json.loads(CREDS.read_text(encoding="utf-8"))
user = c["user"].strip()
pw = c["app_password"].replace(" ", "").strip()

msg = MIMEText(BODY)
msg["From"] = user
msg["To"] = TO
msg["Subject"] = SUBJECT

try:
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
        s.login(user, pw)
        s.sendmail(user, [TO], msg.as_string())
    print(f">> SUCCESS: email sent from {user} to {TO}")
except Exception as e:
    print(f">> FAILED: {type(e).__name__}: {e}")
    sys.exit(1)
