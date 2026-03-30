"""
Telegram casino demo bot (aiogram 3.x)

Установка:
    python -m pip install aiogram aiosqlite

Настрой:
    BOT_TOKEN = "..."
    ADMIN_IDS = {123456789}

Запуск:
    python casino_bot_working.py
"""

from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass

import aiosqlite
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

BOT_TOKEN = "8796715784:AAGoPXua2dm8KwvdsI_Qh28Uf-ZH9gMqbDo"
ADMIN_IDS = {8039924340}
DB_PATH = "casino.db"
START_BALANCE = 5000

dp = Dispatcher()
db: "Database | None" = None
blackjack_games: dict[int, "BJGame"] = {}


@dataclass
class BJGame:
    bet: int
    player_total: int
    dealer_total: int


class Database:
    def __init__(self, path: str):
        self.path = path
        self.conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        self.conn = await aiosqlite.connect(self.path)
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                balance INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        await self.conn.commit()

    async def close(self) -> None:
        if self.conn is not None:
            await self.conn.close()

    async def ensure_user(self, user_id: int, username: str | None) -> None:
        assert self.conn is not None
        cur = await self.conn.execute("SELECT user_id FROM users WHERE user_id = ?", (user_id,))
        row = await cur.fetchone()
        await cur.close()
        if row is None:
            await self.conn.execute(
                "INSERT INTO users (user_id, username, balance) VALUES (?, ?, ?)",
                (user_id, username, START_BALANCE),
            )
        else:
            await self.conn.execute(
                "UPDATE users SET username = ? WHERE user_id = ?",
                (username, user_id),
            )
        await self.conn.commit()

    async def get_balance(self, user_id: int) -> int:
        assert self.conn is not None
        cur = await self.conn.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,))
        row = await cur.fetchone()
        await cur.close()
        return int(row[0]) if row else 0

    async def add_balance(self, user_id: int, amount: int) -> int:
        assert self.conn is not None
        await self.conn.execute(
            "UPDATE users SET balance = balance + ? WHERE user_id = ?",
            (amount, user_id),
        )
        await self.conn.commit()
        return await self.get_balance(user_id)

    async def set_balance(self, user_id: int, amount: int) -> int:
        assert self.conn is not None
        await self.conn.execute(
            "UPDATE users SET balance = ? WHERE user_id = ?",
            (amount, user_id),
        )
        await self.conn.commit()
        return await self.get_balance(user_id)

    async def transfer(self, sender_id: int, target_id: int, amount: int) -> bool:
        if amount <= 0:
            return False
        sender_balance = await self.get_balance(sender_id)
        if sender_balance < amount:
            return False
        assert self.conn is not None
        await self.conn.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (amount, sender_id))
        await self.conn.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, target_id))
        await self.conn.commit()
        return True

    async def top_users(self, limit: int = 10) -> list[tuple[int, str | None, int]]:
        assert self.conn is not None
        cur = await self.conn.execute(
            "SELECT user_id, username, balance FROM users ORDER BY balance DESC LIMIT ?",
            (limit,),
        )
        rows = await cur.fetchall()
        await cur.close()
        return [(int(r[0]), r[1], int(r[2])) for r in rows]


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def card_value() -> int:
    return random.choice([2, 3, 4, 5, 6, 7, 8, 9, 10, 10, 10, 10, 11])


def fmt_money(value: int) -> str:
    return f"{value:,}".replace(",", " ") + " 💵"


def main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🎰 Слоты", callback_data="menu:slots"),
                InlineKeyboardButton(text="🎡 Рулетка", callback_data="menu:roulette"),
            ],
            [
                InlineKeyboardButton(text="🃏 Блэкджек", callback_data="menu:blackjack"),
                InlineKeyboardButton(text="🏆 Топ", callback_data="menu:top"),
            ],
            [
                InlineKeyboardButton(text="💰 Баланс", callback_data="menu:balance"),
                InlineKeyboardButton(text="📘 Помощь", callback_data="menu:help"),
            ],
            [
                InlineKeyboardButton(text="🛠 Админ", callback_data="menu:admin"),
            ],
        ]
    )


def bet_menu(prefix: str) -> InlineKeyboardMarkup:
    amounts = [100, 250, 500, 1000]
    rows = []
    for i in range(0, len(amounts), 2):
        row = []
        for amount in amounts[i:i+2]:
            row.append(InlineKeyboardButton(text=f"{amount} 💵", callback_data=f"{prefix}:{amount}"))
        rows.append(row)
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def roulette_color_menu(bet: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔴 Красное", callback_data=f"roulette:red:{bet}")],
            [InlineKeyboardButton(text="⚫ Чёрное", callback_data=f"roulette:black:{bet}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:home")],
        ]
    )


def blackjack_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="➕ Ещё", callback_data="blackjack:hit"),
                InlineKeyboardButton(text="✋ Стоп", callback_data="blackjack:stand"),
            ],
            [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu:home")],
        ]
    )


async def ensure_user_from_message(message: Message) -> int:
    assert db is not None
    user = message.from_user
    if user is None:
        raise RuntimeError("Не удалось определить пользователя")
    await db.ensure_user(user.id, user.username)
    return user.id


async def ensure_user_from_callback(call: CallbackQuery) -> int:
    assert db is not None
    user = call.from_user
    await db.ensure_user(user.id, user.username)
    return user.id


async def safe_edit_or_send(call: CallbackQuery, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> None:
    try:
        await call.message.edit_text(text, reply_markup=reply_markup)
    except Exception:
        await call.message.answer(text, reply_markup=reply_markup)
    await call.answer()


@dp.message(Command("start"))
async def cmd_start(message: Message) -> None:
    assert db is not None
    user_id = await ensure_user_from_message(message)
    balance = await db.get_balance(user_id)
    await message.answer(
        "🎰 <b>Добро пожаловать в Casino Bot</b>\n\n"
        f"Стартовый баланс: <b>{fmt_money(balance)}</b>\n"
        "Выбирай игру ниже.",
        reply_markup=main_menu(),
    )


@dp.message(Command("menu"))
async def cmd_menu(message: Message) -> None:
    await ensure_user_from_message(message)
    await message.answer("🏠 <b>Главное меню</b>", reply_markup=main_menu())


@dp.message(Command("balance"))
async def cmd_balance(message: Message) -> None:
    assert db is not None
    user_id = await ensure_user_from_message(message)
    balance = await db.get_balance(user_id)
    await message.answer(f"💰 Баланс: <b>{fmt_money(balance)}</b>")


@dp.message(Command("top"))
async def cmd_top(message: Message) -> None:
    assert db is not None
    await ensure_user_from_message(message)
    rows = await db.top_users(10)
    text = "🏆 <b>Топ игроков</b>\n\n"
    if not rows:
        text += "Пока игроков нет."
    else:
        for i, (user_id, username, balance) in enumerate(rows, start=1):
            name = f"@{username}" if username else str(user_id)
            text += f"{i}. {name} — <b>{fmt_money(balance)}</b>\n"
    await message.answer(text)


@dp.message(Command("admin"))
async def cmd_admin(message: Message) -> None:
    user_id = await ensure_user_from_message(message)
    if not is_admin(user_id):
        await message.answer("⛔ Нет доступа.")
        return
    await message.answer(
        "🛠 <b>Админ-панель</b>\n\n"
        "<code>/give user_id сумма</code> — выдать деньги\n"
        "<code>/setbal user_id сумма</code> — установить баланс"
    )


@dp.message(Command("give"))
async def cmd_give(message: Message) -> None:
    assert db is not None
    admin_id = await ensure_user_from_message(message)
    if not is_admin(admin_id):
        await message.answer("⛔ Только админ может выдавать деньги.")
        return

    parts = (message.text or "").split()
    if len(parts) != 3:
        await message.answer("Использование: <code>/give user_id сумма</code>")
        return

    try:
        target_id = int(parts[1])
        amount = int(parts[2])
    except ValueError:
        await message.answer("❌ user_id и сумма должны быть числами.")
        return

    if amount <= 0:
        await message.answer("❌ Сумма должна быть больше нуля.")
        return

    await db.ensure_user(target_id, None)
    new_balance = await db.add_balance(target_id, amount)
    await message.answer(
        f"✅ Выдано <b>{fmt_money(amount)}</b>\n"
        f"Игрок: <code>{target_id}</code>\n"
        f"Новый баланс: <b>{fmt_money(new_balance)}</b>"
    )


@dp.message(Command("setbal"))
async def cmd_setbal(message: Message) -> None:
    assert db is not None
    admin_id = await ensure_user_from_message(message)
    if not is_admin(admin_id):
        await message.answer("⛔ Только админ может менять баланс.")
        return

    parts = (message.text or "").split()
    if len(parts) != 3:
        await message.answer("Использование: <code>/setbal user_id сумма</code>")
        return

    try:
        target_id = int(parts[1])
        amount = int(parts[2])
    except ValueError:
        await message.answer("❌ user_id и сумма должны быть числами.")
        return

    if amount < 0:
        await message.answer("❌ Баланс не может быть отрицательным.")
        return

    await db.ensure_user(target_id, None)
    new_balance = await db.set_balance(target_id, amount)
    await message.answer(
        f"✅ Баланс игрока <code>{target_id}</code> установлен: <b>{fmt_money(new_balance)}</b>"
    )


@dp.message(Command("pay"))
async def cmd_pay(message: Message) -> None:
    assert db is not None
    sender_id = await ensure_user_from_message(message)

    parts = (message.text or "").split()
    target_id: int | None = None
    amount: int | None = None

    if message.reply_to_message and len(parts) == 2:
        try:
            amount = int(parts[1])
        except ValueError:
            await message.answer("❌ Сумма должна быть числом.")
            return
        if message.reply_to_message.from_user is None:
            await message.answer("❌ Не удалось определить получателя.")
            return
        target = message.reply_to_message.from_user
        target_id = target.id
        await db.ensure_user(target.id, target.username)
    elif len(parts) == 3:
        try:
            target_id = int(parts[1])
            amount = int(parts[2])
        except ValueError:
            await message.answer("❌ user_id и сумма должны быть числами.")
            return
        await db.ensure_user(target_id, None)
    else:
        await message.answer(
            "Использование:\n"
            "<code>/pay user_id сумма</code>\n"
            "или ответом на сообщение:\n"
            "<code>/pay сумма</code>"
        )
        return

    if target_id is None or amount is None:
        await message.answer("❌ Не удалось выполнить перевод.")
        return
    if target_id == sender_id:
        await message.answer("❌ Нельзя переводить самому себе.")
        return
    if amount <= 0:
        await message.answer("❌ Сумма должна быть больше нуля.")
        return

    ok = await db.transfer(sender_id, target_id, amount)
    if not ok:
        await message.answer("❌ Недостаточно средств.")
        return

    sender_balance = await db.get_balance(sender_id)
    await message.answer(
        f"💸 Перевод выполнен\n"
        f"Кому: <code>{target_id}</code>\n"
        f"Сумма: <b>{fmt_money(amount)}</b>\n"
        f"Твой баланс: <b>{fmt_money(sender_balance)}</b>"
    )


@dp.callback_query(F.data == "menu:home")
async def cb_home(call: CallbackQuery) -> None:
    await ensure_user_from_callback(call)
    await safe_edit_or_send(call, "🏠 <b>Главное меню</b>\nВыбери игру:", main_menu())


@dp.callback_query(F.data == "menu:balance")
async def cb_balance(call: CallbackQuery) -> None:
    assert db is not None
    user_id = await ensure_user_from_callback(call)
    balance = await db.get_balance(user_id)
    await safe_edit_or_send(call, f"💰 Баланс: <b>{fmt_money(balance)}</b>", main_menu())


@dp.callback_query(F.data == "menu:help")
async def cb_help(call: CallbackQuery) -> None:
    await ensure_user_from_callback(call)
    text = (
        "📘 <b>Помощь</b>\n\n"
        "Команды:\n"
        "/start — запуск\n"
        "/menu — меню\n"
        "/balance — баланс\n"
        "/top — топ игроков\n"
        "/pay user_id сумма — перевод\n"
        "/pay сумма — перевод ответом на сообщение\n"
        "/admin — админ-команды\n\n"
        "Игры:\n"
        "🎰 Слоты — 3 одинаковых символа дают большой выигрыш\n"
        "🎡 Рулетка — угадай цвет\n"
        "🃏 Блэкджек — доберись ближе к 21"
    )
    await safe_edit_or_send(call, text, main_menu())


@dp.callback_query(F.data == "menu:admin")
async def cb_admin(call: CallbackQuery) -> None:
    user_id = await ensure_user_from_callback(call)
    if not is_admin(user_id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await safe_edit_or_send(
        call,
        "🛠 <b>Админ-панель</b>\n\n"
        "<code>/give user_id сумма</code>\n"
        "<code>/setbal user_id сумма</code>",
        main_menu(),
    )


@dp.callback_query(F.data == "menu:top")
async def cb_top(call: CallbackQuery) -> None:
    assert db is not None
    await ensure_user_from_callback(call)
    rows = await db.top_users(10)
    text = "🏆 <b>Топ игроков</b>\n\n"
    if not rows:
        text += "Пока игроков нет."
    else:
        for i, (user_id, username, balance) in enumerate(rows, start=1):
            name = f"@{username}" if username else str(user_id)
            text += f"{i}. {name} — <b>{fmt_money(balance)}</b>\n"
    await safe_edit_or_send(call, text, main_menu())


@dp.callback_query(F.data == "menu:slots")
async def cb_slots_menu(call: CallbackQuery) -> None:
    await ensure_user_from_callback(call)
    await safe_edit_or_send(call, "🎰 <b>Слоты</b>\nВыбери ставку:", bet_menu("slots"))


@dp.callback_query(F.data == "menu:roulette")
async def cb_roulette_menu(call: CallbackQuery) -> None:
    await ensure_user_from_callback(call)
    await safe_edit_or_send(call, "🎡 <b>Рулетка</b>\nВыбери ставку:", bet_menu("roulettebet"))


@dp.callback_query(F.data == "menu:blackjack")
async def cb_blackjack_menu(call: CallbackQuery) -> None:
    await ensure_user_from_callback(call)
    await safe_edit_or_send(call, "🃏 <b>Блэкджек</b>\nВыбери ставку:", bet_menu("blackjackstart"))


@dp.callback_query(F.data.startswith("slots:"))
async def cb_slots_play(call: CallbackQuery) -> None:
    assert db is not None
    user_id = await ensure_user_from_callback(call)
    try:
        bet = int(call.data.split(":")[1])
    except Exception:
        await call.answer("Ошибка ставки", show_alert=True)
        return

    balance = await db.get_balance(user_id)
    if balance < bet:
        await call.answer("Недостаточно денег", show_alert=True)
        return

    await db.add_balance(user_id, -bet)
    symbols = ["🍒", "🍋", "💎", "7️⃣", "⭐"]

    try:
        await call.message.edit_text("🎰 Крутим...")
        for _ in range(3):
            spin = " | ".join(random.choice(symbols) for _ in range(3))
            await asyncio.sleep(0.35)
            await call.message.edit_text(f"🎰 <b>Слоты</b>\n\n<code>{spin}</code>")
    except Exception:
        pass

    result = [random.choice(symbols) for _ in range(3)]
    line = " | ".join(result)

    if len(set(result)) == 1:
        win = bet * (8 if result[0] == "7️⃣" else 5)
        await db.add_balance(user_id, win)
        text = (
            "🎰 <b>Слоты</b>\n\n"
            f"<code>{line}</code>\n\n"
            f"🔥 Джекпот: <b>{fmt_money(win)}</b>\n"
            f"Баланс: <b>{fmt_money(await db.get_balance(user_id))}</b>"
        )
    elif len(set(result)) == 2:
        win = bet * 2
        await db.add_balance(user_id, win)
        text = (
            "🎰 <b>Слоты</b>\n\n"
            f"<code>{line}</code>\n\n"
            f"✨ Совпадение: <b>{fmt_money(win)}</b>\n"
            f"Баланс: <b>{fmt_money(await db.get_balance(user_id))}</b>"
        )
    else:
        text = (
            "🎰 <b>Слоты</b>\n\n"
            f"<code>{line}</code>\n\n"
            "😢 Не повезло.\n"
            f"Баланс: <b>{fmt_money(await db.get_balance(user_id))}</b>"
        )

    await safe_edit_or_send(call, text, main_menu())


@dp.callback_query(F.data.startswith("roulettebet:"))
async def cb_roulette_bet(call: CallbackQuery) -> None:
    await ensure_user_from_callback(call)
    try:
        bet = int(call.data.split(":")[1])
    except Exception:
        await call.answer("Ошибка ставки", show_alert=True)
        return
    await safe_edit_or_send(call, f"🎡 <b>Рулетка</b>\nСтавка: <b>{fmt_money(bet)}</b>\nВыбери цвет:", roulette_color_menu(bet))


@dp.callback_query(F.data.startswith("roulette:"))
async def cb_roulette_play(call: CallbackQuery) -> None:
    assert db is not None
    user_id = await ensure_user_from_callback(call)
    parts = call.data.split(":")
    if len(parts) != 3:
        await call.answer("Ошибка", show_alert=True)
        return
    color = parts[1]
    try:
        bet = int(parts[2])
    except ValueError:
        await call.answer("Ошибка ставки", show_alert=True)
        return

    balance = await db.get_balance(user_id)
    if balance < bet:
        await call.answer("Недостаточно денег", show_alert=True)
        return

    await db.add_balance(user_id, -bet)

    try:
        await call.message.edit_text("🎡 Крутим рулетку...")
        await asyncio.sleep(0.9)
    except Exception:
        pass

    number = random.randint(0, 36)
    real_color = random.choice(["red", "black"])
    color_text = "🔴 Красное" if real_color == "red" else "⚫ Чёрное"

    if color == real_color:
        win = bet * 2
        await db.add_balance(user_id, win)
        text = (
            "🎡 <b>Рулетка</b>\n\n"
            f"Выпало: <b>{number}</b> — {color_text}\n"
            f"🎉 Выигрыш: <b>{fmt_money(win)}</b>\n"
            f"Баланс: <b>{fmt_money(await db.get_balance(user_id))}</b>"
        )
    else:
        text = (
            "🎡 <b>Рулетка</b>\n\n"
            f"Выпало: <b>{number}</b> — {color_text}\n"
            "😢 Ставка проиграла.\n"
            f"Баланс: <b>{fmt_money(await db.get_balance(user_id))}</b>"
        )

    await safe_edit_or_send(call, text, main_menu())


@dp.callback_query(F.data.startswith("blackjackstart:"))
async def cb_blackjack_start(call: CallbackQuery) -> None:
    assert db is not None
    user_id = await ensure_user_from_callback(call)
    try:
        bet = int(call.data.split(":")[1])
    except Exception:
        await call.answer("Ошибка ставки", show_alert=True)
        return

    balance = await db.get_balance(user_id)
    if balance < bet:
        await call.answer("Недостаточно денег", show_alert=True)
        return

    await db.add_balance(user_id, -bet)

    player = card_value() + card_value()
    dealer = card_value() + card_value()
    blackjack_games[user_id] = BJGame(bet=bet, player_total=player, dealer_total=dealer)

    if player == 21:
        win = int(bet * 2.5)
        await db.add_balance(user_id, win)
        blackjack_games.pop(user_id, None)
        await safe_edit_or_send(
            call,
            "🃏 <b>Блэкджек</b>\n\n"
            f"У тебя: <b>{player}</b>\n"
            f"У дилера: <b>{dealer}</b>\n\n"
            f"🔥 Натуральный блэкджек! <b>{fmt_money(win)}</b>\n"
            f"Баланс: <b>{fmt_money(await db.get_balance(user_id))}</b>",
            main_menu(),
        )
        return

    await safe_edit_or_send(
        call,
        "🃏 <b>Блэкджек</b>\n\n"
        f"Твоя сумма: <b>{player}</b>\n"
        f"У дилера скрыто. Видно: <b>{max(2, dealer - 1)}</b>+\n"
        f"Ставка: <b>{fmt_money(bet)}</b>",
        blackjack_menu(),
    )


@dp.callback_query(F.data == "blackjack:hit")
async def cb_blackjack_hit(call: CallbackQuery) -> None:
    assert db is not None
    user_id = await ensure_user_from_callback(call)
    game = blackjack_games.get(user_id)
    if game is None:
        await call.answer("Игра не найдена", show_alert=True)
        return

    game.player_total += card_value()

    if game.player_total > 21:
        blackjack_games.pop(user_id, None)
        await safe_edit_or_send(
            call,
            "🃏 <b>Блэкджек</b>\n\n"
            f"Твоя сумма: <b>{game.player_total}</b>\n"
            "💥 Перебор. Проигрыш.\n"
            f"Баланс: <b>{fmt_money(await db.get_balance(user_id))}</b>",
            main_menu(),
        )
        return

    await safe_edit_or_send(
        call,
        "🃏 <b>Блэкджек</b>\n\n"
        f"Твоя сумма: <b>{game.player_total}</b>\n"
        f"У дилера скрыто. Видно: <b>{max(2, game.dealer_total - 1)}</b>+\n"
        f"Ставка: <b>{fmt_money(game.bet)}</b>",
        blackjack_menu(),
    )


@dp.callback_query(F.data == "blackjack:stand")
async def cb_blackjack_stand(call: CallbackQuery) -> None:
    assert db is not None
    user_id = await ensure_user_from_callback(call)
    game = blackjack_games.get(user_id)
    if game is None:
        await call.answer("Игра не найдена", show_alert=True)
        return

    while game.dealer_total < 17:
        game.dealer_total += card_value()

    if game.dealer_total > 21 or game.player_total > game.dealer_total:
        win = game.bet * 2
        await db.add_balance(user_id, win)
        result = f"🎉 Победа! Выигрыш: <b>{fmt_money(win)}</b>"
    elif game.player_total == game.dealer_total:
        await db.add_balance(user_id, game.bet)
        result = f"🤝 Ничья. Возврат ставки: <b>{fmt_money(game.bet)}</b>"
    else:
        result = "😢 Проигрыш."

    blackjack_games.pop(user_id, None)
    await safe_edit_or_send(
        call,
        "🃏 <b>Блэкджек</b>\n\n"
        f"Твоя сумма: <b>{game.player_total}</b>\n"
        f"Сумма дилера: <b>{game.dealer_total}</b>\n\n"
        f"{result}\n"
        f"Баланс: <b>{fmt_money(await db.get_balance(user_id))}</b>",
        main_menu(),
    )


@dp.message()
async def fallback(message: Message) -> None:
    await ensure_user_from_message(message)
    await message.answer("Не понял сообщение. Используй /start или /menu")


async def main() -> None:
    global db
    if BOT_TOKEN == "PASTE_TOKEN_HERE":
        raise RuntimeError("Вставь токен в переменную BOT_TOKEN")

    db = Database(DB_PATH)
    await db.connect()

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    print("BOT STARTED")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()
        await db.close()


if __name__ == "__main__":
    asyncio.run(main())
