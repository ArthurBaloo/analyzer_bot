import os
import tempfile
import pandas as pd
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler,
    filters, ContextTypes
)
from telegram.constants import ParseMode

# === НАСТРОЙКА ===
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")

if not TELEGRAM_TOKEN:
    raise RuntimeError("Не задан TELEGRAM_TOKEN")

# Временное хранилище: user_id → путь к файлу
user_files = {}

def parse_time_safe(val):
    if pd.isna(val):
        return None
    if isinstance(val, str):
        for fmt in ["%H:%M:%S", "%H:%M", "%H:%M:%S.%f"]:
            try:
                t = datetime.strptime(val, fmt).time()
                return datetime.combine(datetime.today(), t)
            except:
                continue
    elif hasattr(val, "time"):
        return val
    return None

def generate_report(df):
    exclude = ["(без ответственного)", "IT Отдел"]
    df = df[~df["Сотрудник"].isin(exclude)].copy()

    df["Время_dt"] = df["Время"].apply(parse_time_safe)
    df = df[df["Время_dt"].notna()].copy()

    if df.empty:
        return "Нет данных после фильтрации."

    df["Минута"] = df["Время_dt"].dt.floor("min")
    df["Минута_str"] = df["Минута"].dt.strftime("%H:%M")

    minutes = sorted(df["Минута_str"].unique())[-10:]

    blocks = []

    for minute in minutes:
        group = df[df["Минута_str"] == minute]
        total = len(group)
        if total == 0:
            continue

        ao = group["Результат"].str.contains(
            r"Автоответчик|Обнаружен автоответчик \(системный\)",
            na=False, regex=True
        ).sum()

        silence = (group["Результат"] == "Тишина").sum()
        managers = group["Сотрудник"].nunique()

        avg = round(total / managers, 2) if managers else 0
        pct_ao = round(ao / total * 100, 2)
        pct_silence = round(silence / total * 100, 2)

        blocks.append(
            f"<b>Статистика с {minute} по {minute}</b>\n"
            f"- Звонков: {total}\n"
            f"- АО: {ao}\n"
            f"- Тишина: {silence}\n"
            f"- Процент АО: {pct_ao}%\n"
            f"- Процент Тишина: {pct_silence}%\n"
            f"- В среднем звонков: {avg}\n"
        )

    return "\n".join(blocks).strip() or "Нет данных за последние 10 минут."

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Отправьте Excel-файл с отчётом.")

async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    doc = update.message.document

    if not doc.file_name.endswith((".xlsx", ".xls")):
        await update.message.reply_text("Нужен Excel-файл (.xlsx).")
        return

    file = await doc.get_file()
    with tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp:
        await file.download_to_drive(tmp.name)
        user_files[update.effective_user.id] = tmp.name

    keyboard = [[InlineKeyboardButton("Сформировать отчет", callback_data="report")]]
    await update.message.reply_text(
        "Файл получен. Нажмите кнопку для анализа.",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    user_id = update.effective_user.id
    file_path = user_files.get(user_id)

    if not file_path or not os.path.exists(file_path):
        await query.edit_message_text("Файл утерян. Отправьте заново.")
        return

    try:
        df = pd.read_excel(file_path)

        if all(str(col).startswith("Unnamed") for col in df.columns[:3]):
            df = pd.read_excel(file_path, header=None)
            df.columns = ["Время", "Результат", "Сотрудник"] + [
                f"col_{i}" for i in range(3, df.shape[1])
            ]

        report = generate_report(df)

        await query.edit_message_text(report, parse_mode=ParseMode.HTML)

    except Exception as e:
        await query.edit_message_text(f"Ошибка анализа:\n{e}")

    finally:
        try:
            os.unlink(file_path)
        except:
            pass
        user_files.pop(user_id, None)

def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.Document.ALL, handle_document))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.run_polling()

if __name__ == "__main__":
    main()
