import os
import random
import requests
from flask import Flask, request, abort, send_from_directory
from dotenv import load_dotenv

from linebot import LineBotApi, WebhookHandler
from linebot.exceptions import InvalidSignatureError, LineBotApiError
from linebot.models import (
    MessageEvent, TextMessage, ImageMessage,
    TextSendMessage, ImageSendMessage,
    QuickReply, QuickReplyButton, MessageAction
)

from cards import TAROT_CARDS, PRICE_MESSAGE, BOOKING_MESSAGE, DETAIL_MESSAGE

load_dotenv()

app = Flask(__name__)

# ดึงค่าจาก Environment Variables บน Render
LINE_CHANNEL_ACCESS_TOKEN = os.getenv("LINE_CHANNEL_ACCESS_TOKEN")
LINE_CHANNEL_SECRET = os.getenv("LINE_CHANNEL_SECRET")
ADMIN_USER_ID = os.getenv("ADMIN_USER_ID")
GOOGLE_SHEET_WEBHOOK = os.getenv("GOOGLE_SHEET_WEBHOOK")
BASE_URL = os.getenv("BASE_URL", "https://zero-22-tarot-project.onrender.com").rstrip("/")

line_bot_api = LineBotApi(LINE_CHANNEL_ACCESS_TOKEN)
handler = WebhookHandler(LINE_CHANNEL_SECRET)

# คำปฏิเสธ (บอทจะเงียบ)
NEGATIVE_WORDS = ["ไม่", "อย่า", "หยุด", "พอ", "ยกเลิก", "ไม่เอา", "ไม่ต้อง"]

# คำทักทาย
GREETING_KEYWORDS = ["สวัสดี", "หวัดดี", "ดีค่ะ", "ดีครับ", "hello", "hi", "ทัก"]
GREETING_MESSAGE = (
    "สวัสดีค่ะ ยินดีต้อนรับสู่ร้าน 0 to 22 Tarot ✨\n\n"
    "🔮 พิมพ์ \"สุ่มไพ่\" หรือเลข 1-22 เพื่อสุ่มไพ่ประจำวันฟรี\n"
    "📋 พิมพ์ \"รายละเอียด\" เพื่อดูว่าแต่ละแบบได้คำตอบยังไง\n"
    "💰 พิมพ์ \"ราคา\" เพื่อดูเรทราคาแพ็กเกจ\n"
    "📝 พิมพ์ \"จองคิว\" เพื่อรับแบบฟอร์มและช่องทางโอนเงิน\n\n"
    "เลือกกดจากปุ่มด้านล่างได้เลยนะคะ"
)

def notify_admin(title, user_name, detail):
    """ส่งแจ้งเตือนเข้า LINE ส่วนตัวแม่หมอ และบันทึกลง Google Sheet (แท็บ คิวจอง)"""
    # 1. ส่งแจ้งเตือนเข้า LINE ส่วนตัว
    if ADMIN_USER_ID:
        try:
            msg = f"🔔 {title}\n👤 ลูกค้า: {user_name}\n📝 รายละเอียด:\n{detail}"
            line_bot_api.push_message(ADMIN_USER_ID, TextSendMessage(text=msg))
            print("Admin notify OK", flush=True)
        except Exception as e:
            print(f"Admin Notify Error: {e}", flush=True)
    else:
        print("ADMIN_USER_ID is empty!", flush=True)

    # 2. บันทึกลง Google Sheet
    if GOOGLE_SHEET_WEBHOOK:
        try:
            payload = {
                "user_name": user_name,
                "type": title,
                "detail": detail
            }
            res = requests.post(GOOGLE_SHEET_WEBHOOK, json=payload, timeout=15)
            print(f"Google Sheet status: {res.status_code}", flush=True)
        except Exception as e:
            print(f"Google Sheet Error: {e}", flush=True)
    else:
        print("GOOGLE_SHEET_WEBHOOK is empty!", flush=True)

def get_main_quick_reply():
    """ปุ่มเมนูหลักด้านล่างแชท (แยกดูราคากับจองคิว)"""
    return QuickReply(items=[
        QuickReplyButton(action=MessageAction(label="สุ่มไพ่ฟรี", text="สุ่มไพ่")),
        QuickReplyButton(action=MessageAction(label="รายละเอียดแพ็กเกจ", text="รายละเอียด")),
        QuickReplyButton(action=MessageAction(label="ดูราคา", text="ราคา")),
        QuickReplyButton(action=MessageAction(label="จองคิวเลย", text="จองคิว")),
    ])

def get_user_display_name(user_id):
    try:
        profile = line_bot_api.get_profile(user_id)
        return profile.display_name
    except Exception:
        return "ลูกค้า"

@app.route("/", methods=["GET", "HEAD"])
def health_check():
    return "0 to 22 Tarot Bot is running!", 200

@app.route("/img/<path:filename>")
def serve_image(filename):
    return send_from_directory("img", filename)

@app.route("/callback", methods=["POST"])
def callback():
    signature = request.headers.get("X-Line-Signature", "")
    body = request.get_data(as_text=True)

    try:
        handler.handle(body, signature)
    except InvalidSignatureError:
        abort(400)
    except LineBotApiError as e:
        print(f"LINE API Error: {e}", flush=True)

    return "OK", 200

@handler.add(MessageEvent, message=TextMessage)
def handle_message(event):
    user_msg = event.message.text.strip()
    user_msg_lower = user_msg.lower()

    # 1. ดักข้อมูลจองคิว/แจ้งโอน (เน้นชัวร์: แยกบันทึกทันที ไม่รอรวมกับสลิป)
    package_numbers = ["30", "99", "199", "299"]
    booking_words = ["โอนแล้ว", "แจ้งโอน", "ส่งสลิป", "คอนเฟิร์มคิว"]

    has_form = ("ชื่อเล่น" in user_msg and "แพ็กเกจ" in user_msg)
    has_booking_word = any(word in user_msg for word in booking_words)
    has_package_with_info = any(num in user_msg for num in package_numbers) and (
        "ชื่อ" in user_msg or "คำถาม" in user_msg or "โอน" in user_msg
    )

    if has_form or has_booking_word or has_package_with_info:
        user_name = get_user_display_name(event.source.user_id)
        notify_admin("มีข้อความจองคิว/แจ้งโอน!", user_name, user_msg)

        reply_text = (
            "ได้รับข้อมูลเรียบร้อยแล้วนะคะ ✨\n"
            "แม่หมอได้รับแจ้งเตือนแล้ว จะรีบเข้ามาตรวจสอบและตอบกลับโดยเร็วที่สุดค่ะ\n\n"
            "หากยังไม่ได้ส่งรูปสลิปโอนเงิน สามารถส่งแนบมาในแชทนี้ได้เลยนะคะ"
        )
        line_bot_api.reply_message(event.reply_token, TextSendMessage(text=reply_text))
        return

    # 2. ดักคำปฏิเสธ (บอทเงียบ)
    if any(word in user_msg for word in NEGATIVE_WORDS):
        return

    # 3. ดักคำสอบถามรายละเอียดแพ็กเกจ
    detail_keywords = ["รายละเอียด", "ต่างกันยังไง", "รีวิว", "ได้อะไรบ้าง", "อธิบาย", "ดูแบบไหนดี"]
    if any(word in user_msg for word in detail_keywords):
        line_bot_api.reply_message(
            event.reply_token,
            TextSendMessage(text=DETAIL_MESSAGE, quick_reply=get_main_quick_reply())
        )
        return

    # 4.1 ดักคำขอดูราคา
    if any(word in user_msg for word in ["ราคา", "เรทราคา", "เท่าไหร่", "กี่บาท"]):
        line_bot_api.reply_message(
            event.reply_token,
            TextSendMessage(text=PRICE_MESSAGE, quick_reply=get_main_quick_reply())
        )
        return

    # 4.2 ดักคำขอจองคิว (ส่งแบบฟอร์ม + พร้อมเพย์)
    if any(word in user_msg for word in ["จองคิว", "จอง", "คิว"]):
        line_bot_api.reply_message(
            event.reply_token,
            TextSendMessage(text=BOOKING_MESSAGE)
        )
        return

    # 5. สุ่มไพ่ (พิมพ์ "สุ่มไพ่" หรือเลข 1-22)
    is_number_1_to_22 = user_msg.isdigit() and 1 <= int(user_msg) <= 22
    if user_msg == "สุ่มไพ่" or is_number_1_to_22:
        card = random.choice(TAROT_CARDS)
        img_url = f"{BASE_URL}/img/{card['file']}"
        text_reply = card["text"]

        line_bot_api.reply_message(
            event.reply_token,
            [
                ImageSendMessage(original_content_url=img_url, preview_image_url=img_url),
                TextSendMessage(text=text_reply, quick_reply=get_main_quick_reply())
            ]
        )
        return

    # 6. คำทักทาย
    if any(word in user_msg_lower for word in GREETING_KEYWORDS):
        line_bot_api.reply_message(
            event.reply_token,
            TextSendMessage(text=GREETING_MESSAGE, quick_reply=get_main_quick_reply())
        )
        return

@handler.add(MessageEvent, message=ImageMessage)
def handle_image(event):
    """ดักเวลามีลูกค้าส่งรูปภาพ (สลิปโอนเงิน)"""
    user_name = get_user_display_name(event.source.user_id)
    notify_admin(
        "มีลูกค้าส่งรูปภาพ (อาจเป็นสลิปโอนเงิน)!",
        user_name,
        "กรุณาเข้าไปตรวจสอบรูปใน LINE OA Manager ค่ะ"
    )
    reply_text = "ได้รับรูปภาพแล้วนะคะ เดี๋ยวแม่หมอเข้ามาเช็กสลิปและคอนเฟิร์มคิวให้โดยเร็วที่สุดค่ะ ✨"
    line_bot_api.reply_message(event.reply_token, TextSendMessage(text=reply_text))

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)