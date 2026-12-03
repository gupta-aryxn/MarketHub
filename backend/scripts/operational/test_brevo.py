
import os
import asyncio
import aiosmtplib
import pytest

from email.message import EmailMessage
from dotenv import load_dotenv

load_dotenv()

@pytest.mark.asyncio
async def test_email():
    login = os.getenv("BREVO_SMTP_LOGIN")
    key = os.getenv("BREVO_SMTP_KEY")
    host = os.getenv("BREVO_SMTP_HOST")
    port = os.getenv("BREVO_SMTP_PORT")
    sender = os.getenv("BREVO_SENDER_EMAIL")

    if not login or not key or not host or not port or not sender:
        pytest.skip("Brevo SMTP credentials not configured in environment")

    message = EmailMessage()
    message["From"] = f'MarketHub <{sender}>'
    message["To"] = sender
    message["Subject"] = "MarketHub SMTP Test"
    message.set_content("Congratulations! Brevo SMTP is working.")

    try:
        await aiosmtplib.send(
            message,
            hostname=host,
            port=int(port),
            username=login,
            password=key,
            start_tls=True,
            timeout=20
        )
        print("SUCCESS: Email sent through Brevo!")
    except Exception as error:
        pytest.fail(f"Brevo send failed: {error}")

if __name__ == "__main__":
    asyncio.run(test_email())
