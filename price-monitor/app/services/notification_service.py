import aiosmtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Optional

import aiohttp

from app.config import get_settings
from app.models.database import Notification

settings = get_settings()


class NotificationService:
    async def send_email_notification(self, notification: Notification) -> dict:
        subject = f"Цена упала ниже {notification.product_monitor.target_price} USD!"
        body = (
            f"Текущая цена товара '{notification.product_monitor.product_name or 'Неизвестный товар'}': "
            f"{notification.product_monitor.price_history[-1].price if notification.product_monitor.price_history else 'N/A'} "
            f"{notification.product_monitor.currency}\n"
            f"Ваша целевая цена: {notification.product_monitor.target_price} {notification.product_monitor.currency}\n"
            f"Ссылка на товар: {notification.product_monitor.product_url}"
        )

        msg = MIMEMultipart()
        msg["From"] = settings.from_email
        msg["To"] = notification.user.email
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain"))

        await aiosmtplib.send(
            msg,
            hostname=settings.smtp_host,
            port=settings.smtp_port,
        )

        return {"status": "sent"}

    async def send_telegram_notification(self, notification: Notification) -> dict:
        if not settings.telegram_bot_token or not settings.telegram_chat_id:
            return {"status": "skipped", "reason": "telegram_not_configured"}

        text = (
            f"\U0001F4F0 Цена упала ниже целевой!\n\n"
            f"Товар: {notification.product_monitor.product_name or 'Неизвестный товар'}\n"
            f"Текущая цена: {notification.product_monitor.price_history[-1].price if notification.product_monitor.price_history else 'N/A'} "
            f"{notification.product_monitor.currency}\n"
            f"Целевая цена: {notification.product_monitor.target_price} {notification.product_monitor.currency}\n\n"
            f"<a href=\"{notification.product_monitor.product_url}\">Открыть товар</a>"
        )

        url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
        async with aiohttp.ClientSession() as session:
            async with session.post(
                url,
                json={
                    "chat_id": settings.telegram_chat_id,
                    "text": text,
                    "parse_mode": "HTML",
                },
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                return {"status": "sent", "response_code": resp.status}

    async def send_notification(self, notification: Notification) -> dict:
        if notification.channel == "telegram":
            return await self.send_telegram_notification(notification)
        return await self.send_email_notification(notification)


notification_service = NotificationService()