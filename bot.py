import os
import html
import time
import random
import threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import telebot
from telebot import types

TOKEN = os.environ.get("BOT_TOKEN")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "1296990482"))

if not TOKEN:
    raise ValueError("Не задан BOT_TOKEN в переменных окружения!")

bot = telebot.TeleBot(TOKEN, parse_mode="HTML")

# --- БАЗА СЛОВ ---
LOCATIONS = [
    "Нудистский пляж", "Туалет в плацкарте", "Стриптиз-клуб", "Кабинет проктолога",
    "Секонд-хенд в день завоза", "Баня / Сауна", "Шаурмечная у вокзала",
    "Маршрутка в час пик", "Секс-шоп", "Очередь в поликлинике", "Сельская дискотека",
    "Гараж бати", "Застрявший лифт", "Обезьянник (отделение полиции)",
    "Школьная раздевалка", "Ломбард", "Биотуалет на концерте", "Аквапарк",
    "Караоке-бар", "Свадьба", "Кладбище ночью", "Детский утренник", "Качалка",
    "Тату-салон", "МакДональдс в 3 ночи",
    "Таможня на границе", "Свидание вслепую", "Съемки фильма", "Подпольное казино",
    "Вписка на хате", "Собеседование на работу", "Пункт приема металлолома",
    "Аукцион", "Допрос в полиции", "Рехаб", "Пейнтбол", "Секта", "Похороны",
    "Барахолка", "Бункер на случай войны", "Склад контрабанды", "Экскурсия в Чернобыль",
    "Рейв в лесу", "Комната страха", "Автомойка самообслуживания",
    "Пункт выдачи заказов", "Пластическая хирургия", "Вытрезвитель", "Бойцовский клуб",
    "Курилка в офисе", "Обыск квартиры", "Приют для животных", "Массажный салон",
    "Квест-комната", "Авторынок (Перекупы)", "Сдача на права", "Заброшка",
    "Студия звукозаписи", "Суд присяжных", "Хостел", "Мальчишник"
]

MEMES_OBJECTS = [
    "Бывшая / Бывший", "Шрек", "Ёршик для унитаза", "Похмелье", "Холодец",
    "Тамада", "Дырявый носок", "Голубь", "Стринги", "Доширак / Мивина",
    "Презерватив", "Таракан", "Теща", "Кондуктор", "Чеснок",
    "Бомж", "Унитаз", "Виагра", "Прыщ", "Кредит"
]

CUSTOM_WORDS = []

# --- СОСТОЯНИЕ ИГРЫ ---
players = {}       # {user_id: "Имя"}
spy_stats = {}     # {user_id: сколько раз был шпионом}
spy_bag = []       # Сбалансированный пул шпионов
used_words = set() # Использованные слова
game_number = 0

settings = {
    "target_players": 4,
    "spies_count": 1,
    "all_spies": False,
    "mode": "all"  # all | locations | memes
}

MODE_NAMES = {
    "all": "🔥 Всё вместе",
    "locations": "📍 Только локации",
    "memes": "🤡 Мемы и вещи"
}

MENU_BUTTONS = {"🎲 Новая игра", "⚙️ Настройки", "👥 Лобби", "➕ Добавить слово"}


# --- ЛОГИКА СЛОВ И БАЛАНСА ---
def get_active_pool():
    pool = []
    if settings["mode"] in ("all", "locations"):
        pool.extend((w, "📍 Локация") for w in LOCATIONS)
    if settings["mode"] in ("all", "memes"):
        pool.extend((w, "🃏 Слово") for w in MEMES_OBJECTS)
    pool.extend((w, "✍️ Своё слово") for w in CUSTOM_WORDS)
    return pool


def get_balanced_spies(player_ids, num_spies, all_spies=False):
    global spy_bag

    if all_spies or num_spies >= len(player_ids):
        for pid in player_ids:
            spy_stats[pid] = spy_stats.get(pid, 0) + 1
        return player_ids.copy()

    if num_spies <= 0:
        return []

    spy_bag = [pid for pid in spy_bag if pid in player_ids]
    chosen = []

    while len(chosen) < num_spies:
        candidate = next((pid for pid in spy_bag if pid not in chosen), None)
        if candidate is None:
            b1 = player_ids.copy()
            b2 = player_ids.copy()
            random.shuffle(b1)
            random.shuffle(b2)
            if len(player_ids) >= 3:
                b1[-1], b2[0] = b2[0], b1[-1]
                random.shuffle(b1)
                random.shuffle(b2)
            spy_bag.extend(b1 + b2)
            candidate = next(pid for pid in spy_bag if pid not in chosen)

        spy_bag.remove(candidate)
        chosen.append(candidate)
        spy_stats[candidate] = spy_stats.get(candidate, 0) + 1

    return chosen


# --- КЛАВИАТУРЫ И ТЕКСТЫ ---
def get_admin_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    kb.add(
        types.KeyboardButton("🎲 Новая игра"),
        types.KeyboardButton("👥 Лобби"),
        types.KeyboardButton("⚙️ Настройки"),
        types.KeyboardButton("➕ Добавить слово"),
    )
    return kb


def get_settings_text():
    return (
        f"⚙️ <b>Настройки игры</b>\n"
        f"Слов в активном паке: <b>{len(get_active_pool())}</b>\n"
        f"<i>• Шпионов можно ставить любое число (не привязано к игрокам).\n"
        f"• 0 шпионов = пранк, все мирные.\n"
        f"• «Все шпионы» = шпионят вообще все в лобби.</i>"
    )


def get_settings_inline():
    kb = types.InlineKeyboardMarkup(row_width=3)
    # Игроки (2..50)
    kb.add(
        types.InlineKeyboardButton("➖", callback_data="pl_dec"),
        types.InlineKeyboardButton(f"👥 Игроков: {settings['target_players']}", callback_data="noop"),
        types.InlineKeyboardButton("➕", callback_data="pl_inc"),
    )
    # Шпионы (0..50, отдельно от числа игроков)
    spies_label = "ВСЕ" if settings["all_spies"] else str(settings["spies_count"])
    kb.add(
        types.InlineKeyboardButton("➖", callback_data="sp_dec"),
        types.InlineKeyboardButton(f"🕵️ Шпионов: {spies_label}", callback_data="noop"),
        types.InlineKeyboardButton("➕", callback_data="sp_inc"),
    )
    # Быстрый переключатель "Все шпионы"
    all_status = "ВКЛ ✅" if settings["all_spies"] else "ВЫКЛ"
    kb.add(types.InlineKeyboardButton(f"😈 Все шпионы: {all_status}", callback_data="toggle_all_spies"))
    # Пак слов
    kb.add(types.InlineKeyboardButton(f"📦 Пак: {MODE_NAMES[settings['mode']]}", callback_data="toggle_mode"))
    return kb


def get_lobby_text_and_kb():
    if not players:
        return "Лобби пустое.", None

    lines = []
    kb = types.InlineKeyboardMarkup(row_width=1)
    for i, (uid, name) in enumerate(players.items(), 1):
        safe_name = html.escape(name)
        count = spy_stats.get(uid, 0)
        mark = " 👑" if uid == ADMIN_ID else ""
        lines.append(f"{i}. <b>{safe_name}</b>{mark} — шпионил: {count}")
        if uid != ADMIN_ID:
            kb.add(types.InlineKeyboardButton(f"❌ Кикнуть {name}", callback_data=f"kick_{uid}"))

    kb.add(types.InlineKeyboardButton("🗑 Очистить всё лобби", callback_data="clear_lobby"))
    text = (
        f"👥 <b>Лобби ({len(players)}/{settings['target_players']}):</b>\n"
        + "\n".join(lines)
    )
    return text, kb


def launch_game(force=False):
    global game_number, used_words

    if len(players) < 2:
        bot.send_message(
            ADMIN_ID,
            f"⚠️ В лобби всего <b>{len(players)}</b> чел. Пусть кенты нажмут /start."
        )
        return

    if not force and len(players) != settings["target_players"]:
        kb = types.InlineKeyboardMarkup(row_width=1)
        kb.add(
            types.InlineKeyboardButton(f"▶️ Всё равно начать на {len(players)} чел.", callback_data="force_start"),
            types.InlineKeyboardButton("👥 Посмотреть / почистить лобби", callback_data="open_lobby")
        )
        bot.send_message(
            ADMIN_ID,
            f"⚠️ В настройках стоит <b>{settings['target_players']}</b> чел., а в лобби сейчас <b>{len(players)}</b>.\n"
            f"Начинаем так или подождем/кикнем лишнего?",
            reply_markup=kb
        )
        return

    pool = get_active_pool()
    available = [item for item in pool if item[0] not in used_words]
    if not available:
        used_words.clear()
        available = pool
        bot.send_message(ADMIN_ID, "🔄 Все слова из этого пака прокрутили! Сбрасываю историю слов.")

    word, word_label = random.choice(available)
    game_number += 1

    player_ids = list(players.keys())
    spies = get_balanced_spies(player_ids, settings["spies_count"], settings["all_spies"])

    # Не сжигаем слово, если шпионы вообще все
    if len(spies) < len(player_ids):
        used_words.add(word)

    first_asker = html.escape(players[random.choice(player_ids)])
    safe_word = html.escape(word)

    failed = []
    for pid in player_ids:
        try:
            if pid in spies:
                bot.send_message(
                    pid,
                    f"🎮 <b>Игра #{game_number}</b>\n\n"
                    f"🕵️‍♂️ <b>ТЫ ШПИОН!</b>\n"
                    f"Не спались и пойми, о чем говорят остальные.\n\n"
                    f"🎤 Первым задает вопрос: <b>{first_asker}</b>"
                )
            else:
                bot.send_message(
                    pid,
                    f"🎮 <b>Игра #{game_number}</b>\n\n"
                    f"{word_label}: <b>{safe_word}</b>\n"
                    f"Задавай вопросы с подвохом и вычисли шпиона!\n\n"
                    f"🎤 Первым задает вопрос: <b>{first_asker}</b>"
                )
        except Exception:
            failed.append(players[pid])

    if failed:
        bot.send_message(ADMIN_ID, f"⚠️ Не дошло до: {html.escape(', '.join(failed))} (заблочили бота).")
    else:
        bot.send_message(
            ADMIN_ID,
            f"🚀 <b>Игра #{game_number} пошла!</b>\n"
            f"Игроков: {len(player_ids)} | Шпионов: {len(spies)}\n"
            f"🎤 Первым спрашивает: <b>{first_asker}</b>"
        )


# --- ОБРАБОТЧИКИ ---
@bot.message_handler(commands=["start"])
def start_cmd(message):
    uid = message.from_user.id
    name = message.from_user.first_name or "Игрок"
    if message.from_user.username:
        name += f" (@{message.from_user.username})"

    is_new = uid not in players
    players[uid] = name
    spy_stats.setdefault(uid, 0)

    if uid == ADMIN_ID:
        bot.send_message(
            uid,
            f"👑 <b>Админка готова!</b>\n"
            f"Сейчас в лобби: <b>{len(players)}/{settings['target_players']}</b>\n"
            f"Пак: {MODE_NAMES[settings['mode']]} ({len(get_active_pool())} слов)",
            reply_markup=get_admin_kb()
        )
    else:
        bot.send_message(uid, "✅ Ты в лобби! Жди, пока хост запустит игру.")
        if is_new:
            status = f"({len(players)}/{settings['target_players']})"
            ready_note = "\n🔥 <b>Все в сборе! Жми «🎲 Новая игра»</b>" if len(players) == settings["target_players"] else ""
            try:
                bot.send_message(
                    ADMIN_ID,
                    f"➕ Зашел игрок: <b>{html.escape(name)}</b> {status}{ready_note}"
                )
            except Exception:
                pass


@bot.message_handler(func=lambda m: m.from_user.id == ADMIN_ID)
def admin_menu(message):
    text = message.text

    if text == "🎲 Новая игра":
        launch_game(force=False)

    elif text == "👥 Лобби":
        lobby_text, kb = get_lobby_text_and_kb()
        bot.send_message(ADMIN_ID, lobby_text, reply_markup=kb)

    elif text == "⚙️ Настройки":
        bot.send_message(ADMIN_ID, get_settings_text(), reply_markup=get_settings_inline())

    elif text == "➕ Добавить слово":
        msg = bot.send_message(
            ADMIN_ID,
            "✍️ Напиши слово (или сразу несколько через запятую).\n"
            "Чтобы отменить — просто нажми любую кнопку меню."
        )
        bot.register_next_step_handler(msg, process_new_word)


def process_new_word(message):
    if not message.text or message.text in MENU_BUTTONS or message.text.startswith("/"):
        bot.send_message(ADMIN_ID, "❌ Добавление отменено.", reply_markup=get_admin_kb())
        if message.text in MENU_BUTTONS:
            admin_menu(message)
        return

    existing_lower = {w.lower() for w in LOCATIONS + MEMES_OBJECTS + CUSTOM_WORDS}
    new_items = [w.strip() for w in message.text.split(",") if w.strip()]
    added = 0

    for item in new_items:
        if item.lower() not in existing_lower:
            CUSTOM_WORDS.append(item)
            existing_lower.add(item.lower())
            added += 1

    bot.send_message(
        ADMIN_ID,
        f"✅ Добавлено слов: <b>{added}</b>\nВсего доступно сейчас: <b>{len(get_active_pool())}</b>",
        reply_markup=get_admin_kb()
    )


def refresh_settings_msg(call):
    try:
        bot.edit_message_text(
            get_settings_text(),
            call.message.chat.id,
            call.message.message_id,
            reply_markup=get_settings_inline()
        )
    except Exception:
        pass


@bot.callback_query_handler(func=lambda c: c.from_user.id == ADMIN_ID)
def handle_callbacks(call):
    data = call.data

    if data == "noop":
        bot.answer_callback_query(call.id)
        return

    if data == "pl_inc":
        if settings["target_players"] < 50:
            settings["target_players"] += 1
        bot.answer_callback_query(call.id, f"Игроков: {settings['target_players']}")
        refresh_settings_msg(call)

    elif data == "pl_dec":
        if settings["target_players"] > 2:
            settings["target_players"] -= 1
        bot.answer_callback_query(call.id, f"Игроков: {settings['target_players']}")
        refresh_settings_msg(call)

    elif data == "sp_inc":
        settings["all_spies"] = False
        if settings["spies_count"] < 50:
            settings["spies_count"] += 1
        bot.answer_callback_query(call.id, f"Шпионов: {settings['spies_count']}")
        refresh_settings_msg(call)

    elif data == "sp_dec":
        settings["all_spies"] = False
        if settings["spies_count"] > 0:
            settings["spies_count"] -= 1
        bot.answer_callback_query(call.id, f"Шпионов: {settings['spies_count']}")
        refresh_settings_msg(call)

    elif data == "toggle_all_spies":
        settings["all_spies"] = not settings["all_spies"]
        msg = "Все будут шпионами 😈" if settings["all_spies"] else f"Обычный режим ({settings['spies_count']} шп.)"
        bot.answer_callback_query(call.id, msg)
        refresh_settings_msg(call)

    elif data == "toggle_mode":
        order = ["all", "locations", "memes"]
        idx = (order.index(settings["mode"]) + 1) % len(order)
        settings["mode"] = order[idx]
        bot.answer_callback_query(call.id, MODE_NAMES[settings["mode"]])
        refresh_settings_msg(call)

    elif data.startswith("kick_"):
        uid_to_kick = int(data.split("_")[1])
        kicked_name = players.pop(uid_to_kick, "Игрок")
        bot.answer_callback_query(call.id, f"Кикнул: {kicked_name}")
        lobby_text, kb = get_lobby_text_and_kb()
        try:
            bot.edit_message_text(lobby_text, call.message.chat.id, call.message.message_id, reply_markup=kb)
        except Exception:
            pass

    elif data == "clear_lobby":
        admin_name = players.get(ADMIN_ID, "Хост")
        players.clear()
        spy_bag.clear()
        spy_stats.clear()
        players[ADMIN_ID] = admin_name
        spy_stats[ADMIN_ID] = 0
        bot.answer_callback_query(call.id, "Лобби очищено!")
        lobby_text, kb = get_lobby_text_and_kb()
        try:
            bot.edit_message_text(lobby_text, call.message.chat.id, call.message.message_id, reply_markup=kb)
        except Exception:
            pass

    elif data == "force_start":
        bot.answer_callback_query(call.id, "Погнали!")
        try:
            bot.delete_message(call.message.chat.id, call.message.message_id)
        except Exception:
            pass
        launch_game(force=True)

    elif data == "open_lobby":
        bot.answer_callback_query(call.id)
        lobby_text, kb = get_lobby_text_and_kb()
        bot.send_message(ADMIN_ID, lobby_text, reply_markup=kb)


# --- СЕРВЕР ДЛЯ RENDER (WEBHOOK + HEALTHCHECK) ---
WEBHOOK_PATH = f"/{TOKEN}"


def process_update_async(raw_body):
    try:
        update = types.Update.de_json(raw_body.decode("utf-8"))
        if update:
            bot.process_new_updates([update])
    except Exception as e:
        print(f"Ошибка обработки апдейта: {e}")


class WebhookHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Spy Bot is alive!")

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def do_POST(self):
        if self.path != WEBHOOK_PATH:
            self.send_response(403)
            self.end_headers()
            return

        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)

        self.send_response(200)
        self.end_headers()

        threading.Thread(target=process_update_async, args=(body,), daemon=True).start()

    def log_message(self, format, *args):
        pass


if __name__ == "__main__":
    render_url = os.environ.get("RENDER_EXTERNAL_URL")

    if render_url:
        port = int(os.environ.get("PORT", 10000))
        webhook_url = f"{render_url.rstrip('/')}{WEBHOOK_PATH}"
        server = ThreadingHTTPServer(("0.0.0.0", port), WebhookHandler)

        def setup_webhook():
            time.sleep(1)
            try:
                info = bot.get_webhook_info()
                if info.url != webhook_url:
                    bot.set_webhook(url=webhook_url, drop_pending_updates=True)
                print(f"Webhook активен: {render_url}")
            except Exception as e:
                print(f"Ошибка установки вебхука: {e}")

        threading.Thread(target=setup_webhook, daemon=True).start()
        print(f"Бот Шпион запущен на Render (порт {port}, режим Webhook)!")
        server.serve_forever()
    else:
        bot.remove_webhook()
        print("Бот Шпион запущен локально (режим Polling)!")
        bot.infinity_polling(skip_pending=True, timeout=60, long_polling_timeout=60)
