import os
import random
import re
from dotenv import load_dotenv
from flask import Flask, request, abort, send_from_directory

from linebot import LineBotApi, WebhookHandler
from linebot.exceptions import InvalidSignatureError, LineBotApiError
from linebot.models import (
    MessageEvent,
    TextMessage,
    TextSendMessage,
    ImageSendMessage,
    QuickReply,
    QuickReplyButton,
    MessageAction,
)

from cards import TAROT_CARDS, BOOKING_MESSAGE

load_dotenv()

CHANNEL_SECRET = os.getenv("LINE_CHANNEL_SECRET", "").strip()
CHANNEL_ACCESS_TOKEN = os.getenv("LINE_CHANNEL_ACCESS_TOKEN", "").strip()

if not CHANNEL_SECRET or not CHANNEL_ACCESS_TOKEN:
    raise RuntimeError(
        "กรุณาตั้งค่า LINE_CHANNEL_SECRET และ LINE_CHANNEL_ACCESS_TOKEN ในไฟล์ .env ให้ครบก่อนรัน"
    )

app = Flask(__name__)
line_bot_api = LineBotApi(CHANNEL_ACCESS_TOKEN)
handler = WebhookHandler(CHANNEL_SECRET)

IMG_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "img")
THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")

QUICK_REPLY_BUTTONS = QuickReply(
    items=[
        QuickReplyButton(
            action=MessageAction(label="🔮 สุ่มไพ่ฟรี", text="สุ่มไพ่")
        ),
        QuickReplyButton(
            action=MessageAction(label="✨ ดูราคา / จองคิว", text="ราคา")
        ),
    ]
)

NEGATIVE_WORDS = ["ไม่", "อย่า", "ไม่ต้อง", "หยุด", "พอแล้ว", "เลิก"]
RANDOM_KEYWORDS = ["สุ่มไพ่", "เปิดไพ่", "ดูดวงฟรี", "เสี่ยงทาย", "สุ่ม"]
BOOKING_KEYWORDS = ["ราคา", "จองคิว", "จอง",
                    "แพ็กเกจ", "ค่าดู", "โปรโมชั่น", "เรทราคา"]
GREETING_KEYWORDS = ["สวัสดี", "หวัดดี", "ดีครับ",
                     "ดีค่ะ", "ดีจ้า", "ทักค่ะ", "ทักครับ", "hello", "hi"]
GREETING_MESSAGE = (
    "สวัสดีค่ะ ยินดีต้อนรับสู่ 0 to 22 Tarot ✨\n\n"
    "• กดปุ่ม '🔮 สุ่มไพ่ฟรี' หรือพิมพ์เลข 1-22 เพื่อสุ่มไพ่และดูคำแปลคร่าวๆ โดยระบบ\n"
    "• กดปุ่ม '✨ ดูราคา / จองคิว' เพื่อดูแพ็กเกจที่เปิดไพ่และทำนายโดยแม่หมอ (คนจริง)\n\n"
    "หากมีคำถามเพิ่มเติมพิมพ์ทิ้งไว้ได้เลยนะคะ เดี๋ยวแม่หมอเข้ามาตอบเองค่ะ"
)


def get_base_url() -> str:
    """ดึงลิงก์ HTTPS ปัจจุบันอัตโนมัติ (รองรับทั้ง ngrok และตอนขึ้น Render/Railway)"""
    host = request.headers.get("X-Forwarded-Host", request.host)
    return f"https://{host}"


def reply_with_menu(reply_token: str, text: str) -> None:
    try:
        line_bot_api.reply_message(
            reply_token,
            TextSendMessage(text=text, quick_reply=QUICK_REPLY_BUTTONS),
        )
    except LineBotApiError as e:
        app.logger.error(f"LINE API Error: {e}")


def reply_with_card(reply_token: str, card: dict) -> None:
    """ส่งรูปไพ่ + คำทำนายคู่กันในครั้งเดียว"""
    base_url = get_base_url()
    image_url = f"{base_url}/img/{card['file']}"
    message_text = (
        f"{card['text']}\n\n"
        "📌 แพ็กเกจฟรีจะเป็นการสุ่มไพ่และคำแปลคร่าวๆ โดยระบบนะคะ\n"
        "ถ้าอยากให้แม่หมอเปิดไพ่และทำนายเจาะลึกโดยคนจริง กดปุ่ม 'ดูราคา / จองคิว' ด้านล่างได้เลยค่ะ 🔮"
    )
    try:
        line_bot_api.reply_message(
            reply_token,
            [
                ImageSendMessage(
                    original_content_url=image_url,
                    preview_image_url=image_url,
                ),
                TextSendMessage(
                    text=message_text,
                    quick_reply=QUICK_REPLY_BUTTONS,
                ),
            ],
        )
    except LineBotApiError as e:
        app.logger.error(f"LINE API Error: {e}")


@app.route("/", methods=["GET"])
def health_check():
    return "0 to 22 Tarot Bot is running!", 200


@app.route("/img/<path:filename>", methods=["GET"])
def serve_card_image(filename):
    """เปิดให้ LINE ดึงรูปไพ่จากโฟลเดอร์ img ได้"""
    return send_from_directory(IMG_FOLDER, filename)


@app.route("/callback", methods=["POST"])
def callback():
    signature = request.headers.get("X-Line-Signature", "")
    body = request.get_data(as_text=True)

    try:
        handler.handle(body, signature)
    except InvalidSignatureError:
        app.logger.warning(
            "Invalid signature. ตรวจสอบ LINE_CHANNEL_SECRET ใน .env")
        abort(400)

    return "OK", 200


@handler.add(MessageEvent, message=TextMessage)
def handle_message(event):
    raw_text = event.message.text or ""
    text = raw_text.strip()

    if not text:
        return

    # 1. ดักคำปฏิเสธก่อนเสมอ (บอทจะเงียบสนิท)
    if any(word in text for word in NEGATIVE_WORDS):
        return

    # 2. เช็กกรณีลูกค้าพิมพ์ตัวเลข 1-22 (กิมมิค: พิมพ์เลขไหนก็สุ่มจากทั้ง 78 ใบ!)
    normalized_text = text.translate(THAI_DIGITS)
    if re.fullmatch(r"-?\d+", normalized_text):
        num = int(normalized_text)
        if 1 <= num <= 22:
            card = random.choice(TAROT_CARDS)
            reply_with_card(event.reply_token, card)
        else:
            reply_with_menu(
                event.reply_token,
                "กรุณาพิมพ์เลข 1 ถึง 22 นะคะ หรือพิมพ์ 'สุ่มไพ่' ให้บอทสุ่มให้ได้เลยค่ะ ✨",
            )
        return

    # 3. เช็กคำสั่งสุ่มไพ่
    if any(keyword in text for keyword in RANDOM_KEYWORDS):
        card = random.choice(TAROT_CARDS)
        reply_with_card(event.reply_token, card)
        return

    # 4. เช็กคำสั่งดูราคา / จองคิว
    if any(keyword in text for keyword in BOOKING_KEYWORDS):
        reply_with_menu(event.reply_token, BOOKING_MESSAGE)
        return

    # 5. เช็กคำทักทาย (รองรับตัวพิมพ์เล็ก-ใหญ่สำหรับ hi/hello)
    text_lower = text.lower()
    if any(keyword in text_lower for keyword in GREETING_KEYWORDS):
        reply_with_menu(event.reply_token, GREETING_MESSAGE)
        return

    # 6. ข้อความอื่นๆ (เช่น ลูกค้าพิมพ์เล่าปัญหาหรือสอบถามนอกเหนือคำสั่ง)
    # ปล่อยผ่านเงียบๆ เพื่อไม่ให้บอทตอบมั่ว และให้แม่หมอเข้ามาอ่าน/ตอบเองในแชท LINE OA


if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
