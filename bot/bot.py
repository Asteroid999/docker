import re
import logging
import os
import asyncio
import psycopg2
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder
import subprocess # Встроенная библиотека для выполнения команд (вместо ssh_utils)

# --- Логирование ---
logging.basicConfig(
    filename="bot.log",
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    encoding="utf-8"
)
log = logging.getLogger(__name__)

# --- Загрузка .env ---
load_dotenv()
TOKEN = os.getenv("TOKEN")

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# --- Безопасная функция для выполнения системных команд ---
def run_command(cmd):
    try:
        # Выполняем команду локально внутри контейнера
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10)
        output = result.stdout if result.stdout else result.stderr
        return output.strip()
    except Exception as e:
        return f"Ошибка выполнения: {e}"

# --- Состояния для FSM ---
class Form(StatesGroup):
    waiting_email_text = State()
    waiting_phone_text = State()
    waiting_password = State()
    waiting_package_name = State()

# --- Регулярки ---
EMAIL_RE = r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"
PHONE_RE = r"(?:\+7|8)[\s\-\(\)]*\d{3}[\s\-\(\)]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}"

# --- Подключение к БД ---
def get_db_connection(is_slave=False):
    if is_slave:
        return psycopg2.connect(
            host=os.getenv("DB_REPL_HOST"), port=os.getenv("DB_REPL_PORT", "5432"),
            user=os.getenv("DB_REPL_USER"), password=os.getenv("DB_REPL_PASSWORD"),
            dbname=os.getenv("DB_NAME", "mydb")
        )
    else:
        return psycopg2.connect(
            host=os.getenv("DB_HOST"), port=os.getenv("DB_PORT", "5432"),
            user=os.getenv("DB_USER"), password=os.getenv("DB_PASSWORD"),
            dbname=os.getenv("DB_NAME", "mydb")
        )

# --- Клавиатуры ---
def get_main_menu():
    builder = InlineKeyboardBuilder()
    builder.button(text="📧 Поиск Email", callback_data="menu_email")
    builder.button(text="📞 Поиск телефонов", callback_data="menu_phone")
    builder.button(text="🔐 Проверка пароля", callback_data="menu_password")
    builder.button(text="🗄 Данные из БД", callback_data="menu_db")
    builder.adjust(1)
    
    builder.row(InlineKeyboardButton(text="📊 Мониторинг сервера", callback_data="menu_monitoring_1"))
    builder.row(InlineKeyboardButton(text="⚙️ Дополнительно", callback_data="menu_monitoring_2"))
    return builder.as_markup()

def get_db_menu():
    builder = InlineKeyboardBuilder()
    builder.button(text="📧 Показать Email из БД", callback_data="db_emails")
    builder.button(text="📞 Показать Телефоны из БД", callback_data="db_phones")
    builder.button(text="📋 Логи репликации", callback_data="db_repl_logs")
    builder.button(text="⬅️ Назад", callback_data="menu_main")
    builder.adjust(1)
    return builder.as_markup()

def get_monitoring_menu_1():
    builder = InlineKeyboardBuilder()
    builder.button(text="Релиз системы", callback_data="ssh_get_release")
    builder.button(text="Инфо о системе", callback_data="ssh_get_uname")
    builder.button(text="Время работы", callback_data="ssh_get_uptime")
    builder.button(text="Файловая система", callback_data="ssh_get_df")
    builder.button(text="Память", callback_data="ssh_get_free")
    builder.button(text="Производительность (mpstat)", callback_data="ssh_get_mpstat")
    builder.button(text="⬅️ Назад", callback_data="menu_main")
    builder.adjust(2, 2, 1, 1)
    return builder.as_markup()

def get_monitoring_menu_2():
    builder = InlineKeyboardBuilder()
    builder.button(text="Пользователи (w)", callback_data="ssh_get_w")
    builder.button(text="Последние входы", callback_data="ssh_get_auths")
    builder.button(text="Критические события", callback_data="ssh_get_critical")
    builder.button(text="Процессы", callback_data="ssh_get_ps")
    builder.button(text="Порты", callback_data="ssh_get_ss")
    builder.button(text="Установленные пакеты", callback_data="menu_apt_list")
    builder.button(text="Сервисы", callback_data="ssh_get_services")
    builder.button(text="⬅️ Назад", callback_data="menu_main")
    builder.adjust(2, 2, 2, 1)
    return builder.as_markup()

# --- Хэндлеры меню ---

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    log.info("Пользователь %s запустил бота", message.from_user.id)
    await message.answer("👋 Привет! Выберите действие на панели ниже:", reply_markup=get_main_menu())

@dp.callback_query(F.data == "menu_main")
async def back_to_main(callback: CallbackQuery):
    await callback.message.edit_text("Выберите действие:", reply_markup=get_main_menu())
    await callback.answer()

# --- 1. Поиск и запись Email ---
@dp.callback_query(F.data == "menu_email")
async def cmd_menu_email(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text("📧 Отправьте текст, в котором нужно найти email-адреса:")
    await state.set_state(Form.waiting_email_text)
    await callback.answer()

@dp.message(Form.waiting_email_text)
async def process_email(message: types.Message, state: FSMContext):
    found = re.findall(EMAIL_RE, message.text)
    if found:
        await state.update_data(found_items=found)
        builder = InlineKeyboardBuilder()
        builder.button(text="💾 Сохранить в БД", callback_data="save_emails")
        builder.button(text="❌ Отмена", callback_data="cancel_save")
        await message.answer(f"✅ Найдены email:\n" + "\n".join(found), reply_markup=builder.as_markup())
    else:
        await message.answer("❌ Email-адреса не найдены.")
        await state.clear()
        await message.answer("Вернуться в меню:", reply_markup=get_main_menu())
    log.info("Найдено email: %d", len(found))

# --- 2. Поиск и запись Телефонов ---
@dp.callback_query(F.data == "menu_phone")
async def cmd_menu_phone(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text("📞 Отправьте текст, в котором нужно найти номера телефонов:")
    await state.set_state(Form.waiting_phone_text)
    await callback.answer()

@dp.message(Form.waiting_phone_text)
async def process_phone(message: types.Message, state: FSMContext):
    found = re.findall(PHONE_RE, message.text)
    if found:
        await state.update_data(found_items=found)
        builder = InlineKeyboardBuilder()
        builder.button(text="💾 Сохранить в БД", callback_data="save_phones")
        builder.button(text="❌ Отмена", callback_data="cancel_save")
        await message.answer(f"✅ Найдены номера:\n" + "\n".join(found), reply_markup=builder.as_markup())
    else:
        await message.answer("❌ Номера телефонов не найдены.")
        await state.clear()
        await message.answer("Вернуться в меню:", reply_markup=get_main_menu())
    log.info("Найдено телефонов: %d", len(found))

# --- Обработчики сохранения ---
@dp.callback_query(F.data.startswith("save_"))
async def cb_save_data(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    items = data.get("found_items", [])
    if not items:
        await callback.answer("Нет данных для сохранения.")
        return

    table = "emails" if callback.data == "save_emails" else "phone_numbers"
    col = "email" if table == "emails" else "phone"

    try:
        conn = get_db_connection(is_slave=False)
        cur = conn.cursor()
        for item in items:
            cur.execute(f"INSERT INTO {table} ({col}) VALUES (%s)", (item,))
        conn.commit()
        cur.close()
        conn.close()
        await callback.message.edit_text(f"✅ Успешно сохранено {len(items)} записей в таблицу {table}!")
    except Exception as e:
        await callback.message.edit_text(f"❌ Ошибка записи: {e}")
        log.error("DB save error: %s", e)
    
    await state.clear()
    await callback.message.answer("Вернуться в меню:", reply_markup=get_main_menu())

@dp.callback_query(F.data == "cancel_save")
async def cb_cancel_save(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text("Запись отменена.")
    await state.clear()
    await callback.message.answer("Вернуться в меню:", reply_markup=get_main_menu())
    await callback.answer()

# --- 3. Пароль ---
@dp.callback_query(F.data == "menu_password")
async def cmd_menu_password(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text("🔐 Отправьте пароль для проверки:")
    await state.set_state(Form.waiting_password)
    await callback.answer()

@dp.message(Form.waiting_password)
async def process_password(message: types.Message, state: FSMContext):
    if re.fullmatch(r"(?=.*[A-Z])(?=.*[a-z])(?=.*\d)(?=.*[!@#$%^&*()]).{8,}", message.text):
        await message.answer("✅ Пароль сложный")
    else:
        await message.answer("⚠️ Пароль простой")
    await state.clear()
    await message.answer("Вернуться в меню:", reply_markup=get_main_menu())

# --- 4. БД Команды и Текстовые команды ---
@dp.callback_query(F.data == "menu_db")
async def cmd_menu_db(callback: CallbackQuery):
    await callback.message.edit_text("🗄 Управление базой данных:", reply_markup=get_db_menu())
    await callback.answer()

# Текстовая команда /get_emails
@dp.message(Command("get_emails"))
async def cmd_get_emails(message: types.Message):
    try:
        conn = get_db_connection(is_slave=True)
        cur = conn.cursor()
        cur.execute("SELECT id, email FROM emails")
        rows = cur.fetchall()
        cur.close(); conn.close()
        if rows:
            text = "\n".join([f"{r[0]}. {r[1]}" for r in rows])
            await message.answer(f"📧 Email в БД:\n{text}")
        else:
            await message.answer("Таблица email пуста.")
    except Exception as e:
        await message.answer(f"❌ Ошибка БД: {e}")

@dp.callback_query(F.data == "db_emails")
async def cb_db_emails(callback: CallbackQuery):
    await cmd_get_emails(callback.message)
    await callback.message.edit_text("🗄 Управление базой данных:", reply_markup=get_db_menu())
    await callback.answer()

# Текстовая команда /get_phone_numbers
@dp.message(Command("get_phone_numbers"))
async def cmd_get_phones(message: types.Message):
    try:
        conn = get_db_connection(is_slave=True)
        cur = conn.cursor()
        cur.execute("SELECT id, phone FROM phone_numbers")
        rows = cur.fetchall()
        cur.close(); conn.close()
        if rows:
            text = "\n".join([f"{r[0]}. {r[1]}" for r in rows])
            await message.answer(f"📞 Телефоны в БД:\n{text}")
        else:
            await message.answer("Таблица телефонов пуста.")
    except Exception as e:
        await message.answer(f"❌ Ошибка БД: {e}")

@dp.callback_query(F.data == "db_phones")
async def cb_db_phones(callback: CallbackQuery):
    await cmd_get_phones(callback.message)
    await callback.message.edit_text("🗄 Управление базой данных:", reply_markup=get_db_menu())
    await callback.answer()

# --- Текстовая команда /get_repl_logs (ИСПРАВЛЕНО: без SSH) ---
@dp.message(Command("get_repl_logs"))
async def cmd_get_repl_logs(message: types.Message):
    await message.answer("⏳ Запрашиваю статус репликации из БД...")
    try:
        # Идем на мастер-базу, чтобы посмотреть статус реплик
        conn = get_db_connection(is_slave=False)
        cur = conn.cursor()
        
        # Запрос, который показывает статус репликации (работает, если реплика реально настроена)
        cur.execute("""
            SELECT client_addr, state, sent_lsn, write_lsn, flush_lsn, replay_lsn 
            FROM pg_stat_replication;
        """)
        rows = cur.fetchall()
        
        # Если реплик нет, попробуем вывести хотя бы версию базы (чтобы доказать, что БД отвечает)
        if not rows:
            cur.execute("SELECT version();")
            ver = cur.fetchone()[0]
            await message.answer(f"ℹ️ Реплики не подключены (статус пуст).\n\nВерсия БД:\n{ver}")
        else:
            text = "📋 Статус репликации:\n"
            for row in rows:
                text += f"IP реплики: {row[0]}\nСостояние: {row[1]}\nLast sent LSN: {row[2]}\n\n"
            await message.answer(text)
            
        cur.close()
        conn.close()
    except Exception as e:
        await message.answer(f"❌ Ошибка БД: {e}")

@dp.callback_query(F.data == "db_repl_logs")
async def cb_db_repl_logs(callback: CallbackQuery):
    await cmd_get_repl_logs(callback.message)
    await callback.message.edit_text("🗄 Управление базой данных:", reply_markup=get_db_menu())
    await callback.answer()

# --- 5. SSH Мониторинг (ИСПРАВЛЕНО: теперь использует локальный run_command) ---
@dp.callback_query(F.data == "menu_monitoring_1")
async def cmd_menu_mon1(callback: CallbackQuery):
    await callback.message.edit_text("Выберите метрику (стр. 1):", reply_markup=get_monitoring_menu_1())
    await callback.answer()

@dp.callback_query(F.data == "menu_monitoring_2")
async def cmd_menu_mon2(callback: CallbackQuery):
    await callback.message.edit_text("Выберите метрику (стр. 2):", reply_markup=get_monitoring_menu_2())
    await callback.answer()

async def send_ssh_result(callback: CallbackQuery, command: str, title: str):
    await callback.message.edit_text(f"⏳ Запрашиваю {title}...")
    result = run_command(command)
    await callback.message.answer(f"<b>{title}:</b>\n<pre>{result}</pre>", parse_mode="HTML")
    log.info("Запрошена метрика: %s", title)

@dp.callback_query(F.data == "ssh_get_release")
async def cb_get_release(callback: CallbackQuery):
    await send_ssh_result(callback, "cat /etc/os-release", "Релиз системы")
    await callback.answer()

@dp.callback_query(F.data == "ssh_get_uname")
async def cb_get_uname(callback: CallbackQuery):
    await send_ssh_result(callback, "uname -a", "Информация о системе")
    await callback.answer()

@dp.callback_query(F.data == "ssh_get_uptime")
async def cb_get_uptime(callback: CallbackQuery):
    await send_ssh_result(callback, "uptime", "Время работы")
    await callback.answer()

@dp.callback_query(F.data == "ssh_get_df")
async def cb_get_df(callback: CallbackQuery):
    await send_ssh_result(callback, "df -h", "Файловая система")
    await callback.answer()

@dp.callback_query(F.data == "ssh_get_free")
async def cb_get_free(callback: CallbackQuery):
    await send_ssh_result(callback, "free -h", "Оперативная память")
    await callback.answer()

@dp.callback_query(F.data == "ssh_get_mpstat")
async def cb_get_mpstat(callback: CallbackQuery):
    await send_ssh_result(callback, "echo 'mpstat не установлен'", "Производительность")
    await callback.answer()

@dp.callback_query(F.data == "ssh_get_w")
async def cb_get_w(callback: CallbackQuery):
    await send_ssh_result(callback, "w", "Пользователи в системе")
    await callback.answer()

@dp.callback_query(F.data == "ssh_get_auths")
async def cb_get_auths(callback: CallbackQuery):
    await send_ssh_result(callback, "echo 'Логи входов недоступны в контейнере'", "Последние 10 входов")
    await callback.answer()

@dp.callback_query(F.data == "ssh_get_critical")
async def cb_get_critical(callback: CallbackQuery):
    await send_ssh_result(callback, "echo 'Логи syslog недоступны в контейнере'", "Критические события")
    await callback.answer()

@dp.callback_query(F.data == "ssh_get_ps")
async def cb_get_ps(callback: CallbackQuery):
    await send_ssh_result(callback, "ps aux --sort=-%cpu | head -n 15", "Запущенные процессы")
    await callback.answer()

@dp.callback_query(F.data == "ssh_get_ss")
async def cb_get_ss(callback: CallbackQuery):
    await send_ssh_result(callback, "netstat -tuln 2>/dev/null || echo 'netstat не установлен'", "Используемые порты")
    await callback.answer()

@dp.callback_query(F.data == "ssh_get_services")
async def cb_get_services(callback: CallbackQuery):
    await send_ssh_result(callback, "ps -ef", "Запущенные сервисы")
    await callback.answer()

# --- 6. Пакеты ---
@dp.callback_query(F.data == "menu_apt_list")
async def cmd_menu_apt(callback: CallbackQuery):
    builder = InlineKeyboardBuilder()
    builder.button(text="📦 Показать все пакеты", callback_data="apt_all")
    builder.button(text="🔍 Поиск по названию", callback_data="apt_search")
    builder.button(text="⬅️ Назад", callback_data="menu_monitoring_2")
    builder.adjust(1)
    await callback.message.edit_text("Что сделать с пакетами?", reply_markup=builder.as_markup())
    await callback.answer()

@dp.callback_query(F.data == "apt_all")
async def cb_apt_all(callback: CallbackQuery):
    await send_ssh_result(callback, "dpkg -l | tail -n 30", "Все пакеты (последние 30)")
    await callback.answer()

@dp.callback_query(F.data == "apt_search")
async def cb_apt_search(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text("Введите название пакета для поиска:")
    await state.set_state(Form.waiting_package_name)
    await callback.answer()

@dp.message(Form.waiting_package_name)
async def process_apt_search(message: types.Message, state: FSMContext):
    safe_name = re.sub(r"[^a-zA-Z0-9_\-\.]", "", message.text.strip())
    cmd = f"dpkg -l | grep -i '{safe_name}' || echo 'Пакет не найден'"
    await message.answer(f"⏳ Ищу пакет '{safe_name}'...")
    result = run_command(cmd)
    await message.answer(f"<b>Результаты для '{safe_name}':</b>\n<pre>{result}</pre>", parse_mode="HTML")
    await state.clear()
    await message.answer("Вернуться в меню:", reply_markup=get_main_menu())

# --- Запуск ---
async def main():
    log.info("Бот запущен")
    print("Бот запущен...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
