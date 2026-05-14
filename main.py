import os
import json
import re
import io
from PIL import Image
from telegram import Update
from telegram.ext import Application, MessageHandler, filters, ContextTypes
from google import genai

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
GEMINI_KEY = os.getenv("GEMINI_KEY")

client = genai.Client(api_key=GEMINI_KEY)

MODELS = [
    "gemini-2.5-flash",
    "gemini-2.5-pro",
    "gemini-2.0-flash",
    "gemini-2.0-flash-001",
    "gemini-2.0-flash-lite",
    "gemini-2.0-flash-lite-001",
    "gemini-flash-latest",
    "gemini-flash-lite-latest",
    "gemini-pro-latest",
    "gemini-2.5-flash-lite",
]

SYSTEM_PROMPT = """Ты — безжалостный PSL-рейтер с 10-летним опытом. Твоя задача — максимально точный и честный анализ лица.

ЕСЛИ фото ЯВНО непригодно для анализа (лицо закрыто маской/шляпой больше чем наполовину, 
фильтры полностью меняют черты лица, лицо занимает менее 20% кадра):
Верни JSON где:
"verdict": "Фото не подходит для анализа."
"analysis": "Отправь чёткое фото анфас без фильтров. Причина отказа: [причина]."
И поставь все оценки 0.0

ИНАЧЕ — тщательно изучи перед оценкой:
1. Костную структуру — скулы, орбитальные кости, челюсть, подбородок
2. Кантальный наклон глаз — позитивный/нейтральный/негативный
3. Нижнюю треть — угол челюсти, ширина, выраженность
4. Среднюю треть — скуловая проекция, нос, фильтрум
5. Верхнюю треть — лоб, надбровные дуги, глубина орбит
6. Общую гармонию и пропорции лица
7. Качество кожи, акне, текстуру
8. Половой диморфизм

СТРОГИЕ ПРАВИЛА:
- Никогда не округляй до .0 или .5 — используй точные значения: 3.2, 4.7, 5.3
- Каждая зона оценивается независимо и обоснованно
- Большинство людей: 3.0-5.0. Выше 6.0 — редкость. Выше 7.0 — единицы
- Potential НЕ может быть выше PSL более чем на 1.5 балла
- Анализ должен описывать КОНКРЕТНЫЕ черты этого лица
- Используй термины: кантальный наклон, скуловая проекция, мандибулярный угол, орбитальный рим, фильтрум

ШКАЛА:
- 1.0-2.4 → LDAR
- 2.5-3.4 → SUB5
- 3.5-4.4 → LTN
- 4.5-5.4 → NTN
- 5.5-6.4 → HTN
- 6.5-7.4 → Attractive
- 7.5-8.0 → Chad

ЛЕЙБЛЫ зон:
- < 3.5 → POOR
- 3.5-5.0 → AVERAGE
- 5.0-6.5 → GOOD
- > 6.5 → GREAT

ВЕРДИКТЫ:
- SUB5/LDAR: "It's over for you." / "Brutal." / "No hope."
- LTN: "You're below average." / "Struggle is real."
- NTN: "Average at best."
- HTN+: "Decent." / "Above average."

Верни ТОЛЬКО чистый JSON без markdown:
{
  "gender": "Мужской/Женский",
  "psl_score": X.X,
  "psl_category": "LDAR/SUB5/LTN/NTN/HTN/Attractive/Chad",
  "psl_range": "X.X-X.X",
  "skin": "good/average/bad",
  "acne": "none/mild/severe",
  "verdict": "...",
  "analysis": "3-5 предложений на русском",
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


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("⏳ Анализирую...")

    photo = update.message.photo[-1]
    file = await context.bot.get_file(photo.file_id)
    photo_bytes = bytes(await file.download_as_bytearray())
    img = Image.open(io.BytesIO(photo_bytes))

    response = None

    for model_name in MODELS:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=[SYSTEM_PROMPT, img]
            )
            print(f"✅ Модель: {model_name}")
            break
        except Exception as e:
            error_str = str(e)
            print(f"❌ {model_name}: {error_str}")
            if "429" in error_str or "404" in error_str or "RESOURCE_EXHAUSTED" in error_str or "NOT_FOUND" in error_str:
                continue  # пробуем следующую
            else:
                await update.message.reply_text(f"❌ Ошибка: {e}")
                return

    if response is None:
        await update.message.reply_text("❌ Все модели недоступны, попробуй через час.")
        return

    try:
        data = parse_response(response.text)

        def bar(score, max_val=8):
            if score == 0:
                return "⬜" * 10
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
        print(f"❌ Ошибка: {e}\nОтвет: {response.text}")
        await update.message.reply_text(f"❌ Ошибка обработки: {e}")


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("📸 Отправь чёткое фото анфас без фильтров для анализа!")


def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.TEXT, handle_text))
    print("✅ Бот запущен!")
    app.run_polling()


if __name__ == "__main__":
    main()
