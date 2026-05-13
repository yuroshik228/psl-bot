import json
import os
import re
import io
from PIL import Image, ImageDraw, ImageFont
from telegram import Update
from telegram.ext import Application, MessageHandler, filters, ContextTypes
from google import genai

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
GEMINI_KEY = os.getenv("GEMINI_KEY")

client = genai.Client(api_key=GEMINI_KEY)

SYSTEM_PROMPT = """Ты — безжалостный PSL-рейтер с 10-летним опытом.

ЕСЛИ ФОТО ПЛОХОГО КАЧЕСТВА (фильтры, маски, низкое разрешение, лицо закрыто, скриншот):
Верни JSON с:
"verdict": "Фото не подходит для анализа.",
"analysis": "Отправь чёткое фото анфас без фильтров и головных уборов. На данном фото: [причина]."
И поставь все оценки 0.0

ИНАЧЕ анализируй по правилам ниже...

ПЕРЕД ОЦЕНКОЙ обязательно изучи:
1. Костную структуру — скулы, орбитальные кости, челюсть, подбородок
2. Кантальный наклон глаз — позитивный/нейтральный/негативный
3. Нижнюю треть — угол челюсти, ширина, выраженность
4. Среднюю треть — скуловая проекция, нос, фильтрум
5. Верхнюю треть — лоб, надбровные дуги, глубина орбит
6. Общую гармонию и пропорции лица
7. Качество кожи, наличие акне, текстуру
8. Половой диморфизм — насколько черты мужественные/женственные

СТРОГИЕ ПРАВИЛА:
- Никогда не округляй до .0 или .5 — используй точные значения: 3.2, 4.7, 5.3
- Каждая зона оценивается независимо и обоснованно
- Большинство людей: 3.0-5.0. Выше 6.0 — редкость. Выше 7.0 — единицы
- Potential НЕ может быть выше PSL более чем на 1.5 балла
- Анализ должен описывать КОНКРЕТНЫЕ черты этого лица, не шаблонные фразы
- Будь безжалостен — красота объективна

ЛЕЙБЛЫ:
- < 3.5 → POOR
- 3.5-5.0 → AVERAGE  
- 5.0-6.5 → GOOD
- > 6.5 → GREAT

Верни ТОЛЬКО чистый JSON без markdown:
{
  "gender": "Мужской/Женский",
  "psl_score": X.X,
  "psl_category": "LDAR/SUB5/LTN/NTN/HTN/Attractive/Chad",
  "psl_range": "X.X-X.X",
  "skin": "good/average/bad",
  "acne": "none/mild/severe",
  "verdict": "короткая фраза-вердикт",
  "analysis": "3-5 предложений. Конкретно: какие именно черты хорошие/плохие, что тянет вниз, что спасает. Используй термины: кантальный наклон, скуловая проекция, мандибулярный угол, орбитальный рим, фильтрум, биготиальная ширина",
  "eyes": X.X,
  "eyes_label": "POOR/AVERAGE/GOOD/GREAT",
  "midface": X.X,
  "midface_label": "POOR/AVERAGE/GOOD/GREAT",
  "lower": X.X,
  "lower_label": "POOR/AVERAGE/GOOD/GREAT",
  "upper": X.X,
  "upper_label": "POOR/AVERAGE/GOOD/GREAT",
  "potential": X.X,
  "potential_category": "категория X.X-X.X"
}"""


def parse_response(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"```json\s*", "", text)
    text = re.sub(r"```\s*", "", text)
    return json.loads(text)


def score_color(score: float):
    if score < 3.5:
        return (192, 57, 43)
    elif score < 5.0:
        return (211, 84, 0)
    elif score < 6.5:
        return (39, 174, 96)
    else:
        return (41, 128, 185)


def draw_bar(draw, x, y, w, h, value, max_val=8.0, color=(80, 80, 80)):
    draw.rounded_rectangle([x, y, x + w, y + h], radius=h // 2, fill=(220, 220, 220))
    fill_w = int((value / max_val) * w)
    if fill_w > h:
        draw.rounded_rectangle([x, y, x + fill_w, y + h], radius=h // 2, fill=color)


def create_card(photo_bytes: bytes, data: dict) -> bytes:
    W, H = 1100, 660
    PAD = 36

    card = Image.new("RGB", (W, H), (245, 245, 247))
    draw = ImageDraw.Draw(card)
    draw.rounded_rectangle([8, 8, W - 8, H - 8], radius=22, fill=(255, 255, 255))

    try:
        font_huge = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 54)
        font_bold = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22)
        font_med  = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18)
        font_norm = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 16)
        font_sm   = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14)
    except:
        font_huge = font_bold = font_med = font_norm = font_sm = ImageFont.load_default()

    # Header
    draw.ellipse([PAD, 20, PAD + 34, 54], fill=(41, 182, 246))
    draw.text((PAD + 44, 24), "PSL RATE · ASCEND", fill=(20, 20, 20), font=font_bold)
    draw.text((PAD + 44 + 260, 28), data.get("gender", "").upper(), fill=(160, 160, 160), font=font_norm)
    draw.text((W - PAD - 240, 28), "Telegram - @PSLRateBot", fill=(180, 180, 180), font=font_sm)
    draw.line([(PAD, 66), (W - PAD, 66)], fill=(225, 225, 225), width=1)

    # Photo
    PX, PY, PW, PH = PAD, 82, 300, 330
    try:
        img = Image.open(io.BytesIO(photo_bytes)).convert("RGB")
        img = img.resize((PW, PH), Image.LANCZOS)
        mask = Image.new("L", (PW, PH), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, PW, PH], radius=12, fill=255)
        card.paste(img, (PX, PY), mask)
    except:
        draw.rounded_rectangle([PX, PY, PX + PW, PY + PH], radius=12, fill=(200, 200, 200))

    # PSL Score
    psl = data.get("psl_score", 0.0)
    pc  = score_color(psl)
    BX  = PAD + PW + 24
    BW  = W - BX - PAD - 8

    draw.rounded_rectangle([BX, 82, BX + BW, 242], radius=14, fill=(248, 248, 250))
    draw.text((BX + 18, 98),  "PSL SCORE", fill=(150, 150, 150), font=font_med)
    draw.text((BX + 18, 122), f"{psl:.1f}", fill=(20, 20, 20), font=font_huge)
    draw.text((BX + 18 + 88, 148), "/ 8.0", fill=(170, 170, 170), font=font_bold)
    draw_bar(draw, BX + 18, 192, BW - 36, 13, psl, color=pc)
    draw.text((BX + 18, 212), f"{data.get('psl_category', '')} {data.get('psl_range', '')}", fill=(160, 160, 160), font=font_sm)

    # Potential
    pot  = data.get("potential", 0.0)
    potc = score_color(pot)
    draw.rounded_rectangle([BX, 256, BX + BW, 416], radius=14, fill=(248, 248, 250))
    draw.text((BX + 18, 272), "POTENTIAL", fill=(150, 150, 150), font=font_med)
    draw.text((BX + 18, 296), f"{pot:.1f}", fill=(20, 20, 20), font=font_huge)
    draw.text((BX + 18 + 88, 322), "/ 8.0", fill=(170, 170, 170), font=font_bold)
    draw_bar(draw, BX + 18, 366, BW - 36, 13, pot, color=potc)
    draw.text((BX + 18, 386), data.get("potential_category", ""), fill=(160, 160, 160), font=font_sm)

    # Zone boxes
    zones = [
        ("EYES",    data.get("eyes", 0),    data.get("eyes_label", "POOR")),
        ("MIDFACE", data.get("midface", 0), data.get("midface_label", "POOR")),
        ("LOWER",   data.get("lower", 0),   data.get("lower_label", "POOR")),
        ("UPPER",   data.get("upper", 0),   data.get("upper_label", "POOR")),
    ]
    ZY, ZH = 434, 108
    ZW = (W - 2 * PAD - 24) // 4
    for i, (name, score, label) in enumerate(zones):
        zx = PAD + i * (ZW + 8)
        zc = score_color(score)
        draw.rounded_rectangle([zx, ZY, zx + ZW, ZY + ZH], radius=12, fill=(248, 248, 250))
        draw.text((zx + 14, ZY + 10), name,  fill=(150, 150, 150), font=font_sm)
        draw.text((zx + 14, ZY + 28), f"{score:.1f}", fill=(20, 20, 20), font=font_bold)
        draw.text((zx + 14 + 52, ZY + 34), label, fill=(160, 160, 160), font=font_sm)
        draw_bar(draw, zx + 14, ZY + 78, ZW - 28, 10, score, color=zc)

    # Analysis
    verdict  = data.get("verdict", "")
    analysis = data.get("analysis", "")
    full     = f"{verdict} {analysis}"
    words    = full.split()
    lines, cur = [], ""
    for w in words:
        if len(cur) + len(w) + 1 <= 120:
            cur += (" " if cur else "") + w
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)

    TY = ZY + ZH + 14
    for i, line in enumerate(lines[:3]):
        draw.text((PAD, TY + i * 20), line, fill=(90, 90, 90), font=font_sm)

    draw.text((W - PAD - 260, TY), f"Кожа: {data.get('skin', '-')}  |  Акне: {data.get('acne', '-')}", fill=(170, 170, 170), font=font_sm)

    out = io.BytesIO()
    card.save(out, format="PNG")
    out.seek(0)
    return out.read()


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("⏳ Анализирую...")
    print("📸 Фото получено!")

    photo = update.message.photo[-1]
    file = await context.bot.get_file(photo.file_id)
    photo_bytes = bytes(await file.download_as_bytearray())
    print("✅ Фото скачано")

    try:
        img = Image.open(io.BytesIO(photo_bytes))
        print("🤖 Отправляю в Gemini...")

        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=[SYSTEM_PROMPT, img]
        )
        print("✅ Ответ получен:", response.text[:100])

        data = parse_response(response.text)
        print("✅ JSON распарсен:", data)

        def bar(score, max_val=8):
            filled = round((score / max_val) * 10)
            return "🟦" * filled + "⬜" * (10 - filled)

        text = (
            f"✅ <b>Анализ завершён!</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"👤 Пол: <b>{data.get('gender')}</b>\n"
            f"🏷 Категория: <b>{data.get('psl_category')}</b> ({data.get('psl_range')})\n"
            f"🧴 Кожа: <b>{data.get('skin')}</b>  |  Акне: <b>{data.get('acne')}</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"📊 <b>PSL SCORE: {data.get('psl_score')}/8</b>\n"
            f"{bar(data.get('psl_score', 0))}\n\n"
            f"🔮 <b>POTENTIAL: {data.get('potential')}/8</b>\n"
            f"{bar(data.get('potential', 0))}\n"
            f"<i>{data.get('potential_category')}</i>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"👁 Eyes: <b>{data.get('eyes')}</b> {data.get('eyes_label')}   "
            f"🔲 Midface: <b>{data.get('midface')}</b> {data.get('midface_label')}\n"
            f"👄 Lower: <b>{data.get('lower')}</b> {data.get('lower_label')}   "
            f"🔼 Upper: <b>{data.get('upper')}</b> {data.get('upper_label')}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>{data.get('verdict')}</b> {data.get('analysis')}"
        )

        await update.message.reply_text(text, parse_mode="HTML")

    except Exception as e:
        print("❌ ОШИБКА:", e)
        await update.message.reply_text(f"❌ Ошибка: {e}")

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("📸 Отправь фото для анализа!")


def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.TEXT, handle_text))
    print("✅ Бот запущен!")
    app.run_polling()


if __name__ == "__main__":
    main()
from google import genai

client = genai.Client(api_key="AIzaSyC-HLJG9IJXOb7rOsi8oqlUrehGNiy4HYI")

for model in client.models.list():
    print(model.name)