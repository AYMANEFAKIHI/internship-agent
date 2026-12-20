import smtplib
from email.message import EmailMessage
from pathlib import Path


class GmailSMTP:
    def __init__(self, address: str, app_password: str):
        self.address, self.pw = address, app_password.replace(" ", "")  # Google shows it in 4 groups

    def send(self, to: str, subject: str, body: str, attachments: list[str]) -> None:
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = self.address, to, subject
        m.set_content(body)
        for a in attachments:
            p = Path(a)
            m.add_attachment(p.read_bytes(), maintype="application", subtype="octet-stream", filename=p.name)
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
            s.login(self.address, self.pw)
            s.send_message(m)
