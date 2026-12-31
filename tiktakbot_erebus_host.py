"""
Tic Tac Toe Bot  -  Group chat game  -  Hosted By Erebus | Owner Haze @Noxmirage
Same UI kit as the Free Fire Tournament Bot (small-caps font, blockquote headers, coloured buttons).
aiogram >= 3.25   (coloured buttons need the `style` field of InlineKeyboardButton)

.env
    BOT_TOKEN=123:abc          (required)
    OWNER_ID=123456789         (optional - only used to test premium emoji at start-up)
    USE_CUSTOM_EMOJI=1         (optional)
    DB_PATH=data/tictactoe.sqlite3
    TURN_TIMEOUT=90            seconds a player may think before forfeiting
    LOBBY_TIMEOUT=180          seconds an open challenge waits for an opponent
    REMATCH_WINDOW=300         seconds the Rematch button stays alive
    KEEP_ALIVE=1               tiny web server for Render (needs flask), set 0 to disable
"""
import asyncio
import html
import logging
import os
import random
import re
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import Thread
from typing import Optional

from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    BotCommand, BotCommandScopeAllGroupChats, BotCommandScopeDefault,
)

# ----------------------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------------------
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "8700370222") or 0)
USE_CUSTOM_EMOJI = os.getenv("USE_CUSTOM_EMOJI", "1") == "1"
DB_PATH = Path(os.getenv("DB_PATH", "data/tictactoe.sqlite3"))
TURN_TTL = int(os.getenv("TURN_TIMEOUT", "90"))
LOBBY_TTL = int(os.getenv("LOBBY_TIMEOUT", "180"))
DONE_TTL = int(os.getenv("REMATCH_WINDOW", "300"))
MAX_LIVE_PER_CHAT = int(os.getenv("MAX_GAMES_PER_CHAT", "6"))
DEV_HANDLE = "@Noxmirage"
ANON_ADMIN_ID = 1087968824          # Telegram's "GroupAnonymousBot"

if not BOT_TOKEN:
    raise RuntimeError("Set BOT_TOKEN in your .env file")

DB_PATH.parent.mkdir(parents=True, exist_ok=True)

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s", force=True)

bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

BOT_ID = 0
BOT_NAME = "Bot"
BOT_USERNAME = ""


# ----------------------------------------------------------------------------
# Optional keep-alive web page (Render web service)
# ----------------------------------------------------------------------------
def ErebusForeverHost():
    """Start the small Flask web server used by the Render web service."""
    if os.getenv("KEEP_ALIVE", "1") != "1":
        logging.info("Erebus web host disabled (KEEP_ALIVE=0)")
        return None

    try:
        from flask import Flask, render_template
    except ImportError:
        logging.exception("Flask is required for the Render web host. Add flask to requirements.txt.")
        raise

    web_app = Flask("Erebus")

    @web_app.route("/")
    def Erebus():
        if os.path.exists("templates/index.html"):
            return render_template("index.html")
        return "<h1>Erebus Render 24/7 Host</h1>"

    port = int(os.environ.get("PORT", 10000))
    server_thread = Thread(
        target=lambda: web_app.run(
            host="0.0.0.0",
            port=port,
            use_reloader=False,
            threaded=True,
        ),
        name="ErebusForeverHost",
        daemon=True,
    )
    server_thread.start()
    logging.info("Erebus web host starting on port %s", port)
    return server_thread



# ----------------------------------------------------------------------------
# UI kit (same as the tournament bot): font, emojis, panels, buttons
# ----------------------------------------------------------------------------
_SMALL_CAPS = str.maketrans(
    "abcdefghijklmnopqrstuvwxyz",
    "ᴀʙᴄᴅᴇғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ",
)


def sc(text):
    """Bot font: 'free plan' -> 'Fʀᴇᴇ Pʟᴀɴ'. ACRONYMS, numbers, @names and /commands stay untouched."""
    def word(w):
        if any(c.isdigit() or c in "@/₹_<>&" for c in w) or (w.isupper() and len(w) > 1):
            return w
        m = re.search(r"[A-Za-z]", w)
        if not m:
            return w
        i = m.end()
        return w[:i - 1] + w[i - 1].upper() + w[i:].translate(_SMALL_CAPS)
    return "".join(p if p.isspace() else word(p) for p in re.split(r"(\s+)", text))


EMOJI = {
    "title": "✨", "star": "⭐", "bolt": "⚡", "user": "👤", "ok": "✅", "err": "❌", "warn": "⚠️",
    "time": "⏱", "group": "👥", "stats": "📊", "ghost": "👻", "party": "🎉", "pin": "📝",
    "spin": "🌀", "wait": "⏳", "dot": "🔹", "dot2": "🔸", "lock": "🔒", "bell": "🔔",
    "link": "🔗", "game": "🎮", "trophy": "🏆", "crown": "👑", "medal": "🏅", "dev": "👨‍💻",
    "plus": "➕", "info": "ℹ️", "cat": "🐈‍⬛", "home": "🏠",
}
EMOJI_IDS = {}
if USE_CUSTOM_EMOJI:
    EMOJI_IDS.update({
        "title": "5424972470023104089", "star": "5438496463044752972", "bolt": "5224607267797606837",
        "ok": "5206607081334906820", "err": "5210952531676504517", "time": "5440621591387980068",
        "bell": "5458603043203327669", "group": "5332724926216428039", "stats": "5231200819986047254",
        "lock": "5296369303661067030", "ghost": "5431609822288033666", "party": "5276032951342088188",
        "pin": "5397782960512444700", "spin": "5375338737028841420", "warn": "4915853119839011973",
        "wait": "5039579582764680065", "user": "6237927637906364256", "dot": "5039753786638205957",
        "dot2": "5042020176455795565", "link": "5271604874419647061", "cat": "5039653765439816618",
    })

# Both flags are set by setup_emoji() at start-up after really testing Telegram.
MSG_EMOJI_OK = False
BTN_ICON_OK = False


def E(name):
    fallback = EMOJI.get(name, "•")
    cid = EMOJI_IDS.get(name) if MSG_EMOJI_OK else None
    return f'<tg-emoji emoji-id="{cid}">{fallback}</tg-emoji>' if cid else fallback


_BTN_FIELDS = InlineKeyboardButton.model_fields
HAS_ICON = "icon_custom_emoji_id" in _BTN_FIELDS     # needs aiogram >= 3.25
HAS_STYLE = "style" in _BTN_FIELDS


def btn(text, emoji=None, style=None, **kw):
    """Inline button in the bot font with an icon.
    style: 'primary' (blue) / 'success' (green) / 'danger' (red)."""
    label = sc(text)
    extra = {}
    cid = EMOJI_IDS.get(emoji) if (emoji and BTN_ICON_OK) else None
    if cid and HAS_ICON:
        extra["icon_custom_emoji_id"] = cid
    elif emoji:
        label = f"{EMOJI.get(emoji, '')} {label}"
    if style and HAS_STYLE:
        extra["style"] = style
    return InlineKeyboardButton(text=label, **extra, **kw)


SEP = "──────────────────"


def bq(text):
    return f"<blockquote>{text}</blockquote>"


def head(emoji, title, tail=""):
    return f"{E(emoji)} <b>{sc(title)}</b>{tail}"


def row(emoji, label, value):
    return f"{E(emoji)} <b>{sc(label)}</b> ➛ {value}"


def esc(value):
    return html.escape(str(value if value is not None else ""))


_TASKS = set()


def spawn(coro):
    task = asyncio.create_task(coro)
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
    return task


async def _delete(chat_id, message_id):
    try:
        await bot.delete_message(chat_id, message_id)
    except Exception:
        pass


async def _delete_later(chat_id, message_id, ttl):
    await asyncio.sleep(ttl)
    await _delete(chat_id, message_id)


async def notice(chat_id, text, ttl=8, **kw):
    """Short message that cleans itself up (keeps group chats tidy)."""
    try:
        msg = await bot.send_message(chat_id, text, **kw)
    except Exception:
        logging.exception("notice to %s failed", chat_id)
        return None
    spawn(_delete_later(chat_id, msg.message_id, ttl))
    return msg


# ----------------------------------------------------------------------------
# Database (per-group leaderboard, PvP games only)
# ----------------------------------------------------------------------------
@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS stats (
            chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL, name TEXT,
            wins INTEGER NOT NULL DEFAULT 0, losses INTEGER NOT NULL DEFAULT 0,
            draws INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (chat_id, user_id))""")


def _bump(con, chat_id, player, w, l, d):
    con.execute("""INSERT INTO stats(chat_id, user_id, name, wins, losses, draws) VALUES(?,?,?,?,?,?)
                   ON CONFLICT(chat_id, user_id) DO UPDATE SET name=excluded.name,
                   wins=wins+excluded.wins, losses=losses+excluded.losses, draws=draws+excluded.draws""",
                (chat_id, player.id, player.name, w, l, d))


def record_result(chat_id, a, b, winner):
    try:
        with db() as con:
            if winner is None:
                _bump(con, chat_id, a, 0, 0, 1)
                _bump(con, chat_id, b, 0, 0, 1)
            else:
                loser = b if winner.id == a.id else a
                _bump(con, chat_id, winner, 1, 0, 0)
                _bump(con, chat_id, loser, 0, 1, 0)
    except Exception:
        logging.exception("could not save stats")


# ----------------------------------------------------------------------------
# Game model + logic
# ----------------------------------------------------------------------------
WINS = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6)]
SYM = {"X": "❌", "O": "⭕"}
CELL_TXT = {"X": "𝗫", "O": "𝗢"}       # bold letters look great on coloured buttons
LEVEL_LABEL = {"easy": "Easy", "hard": "Hard"}
MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}


@dataclass
class Player:
    id: int
    name: str
    bot: bool = False


@dataclass
class Game:
    chat_id: int
    x: Player
    private: bool = False
    challenged: Optional[Player] = None
    o: Optional[Player] = None
    msg_id: int = 0
    state: str = "lobby"                # lobby / playing / done / closed
    board: list = field(default_factory=lambda: [""] * 9)
    turn: str = "X"
    round: int = 1
    vs_bot: bool = False
    level: str = "hard"
    line: Optional[tuple] = None
    winner: Optional[Player] = None
    win_sym: Optional[str] = None
    reason: Optional[str] = None
    closed: bool = False
    last: float = field(default_factory=time.monotonic)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def current(self):
        return self.x if self.turn == "X" else self.o

    def players(self):
        return [p for p in (self.x, self.o) if p]


GAMES = {}      # (chat_id, message_id) -> Game


def other(sym):
    return "O" if sym == "X" else "X"


def check(board):
    for a, b, c in WINS:
        if board[a] and board[a] == board[b] == board[c]:
            return board[a], (a, b, c)
    if all(board):
        return "draw", None
    return None, None


def _negamax(board, turn, depth):
    res, _ = check(board)
    if res == "draw":
        return 0
    if res:
        return depth - 10               # the player who just moved won -> bad for `turn`
    best = -99
    for i in range(9):
        if not board[i]:
            board[i] = turn
            best = max(best, -_negamax(board, other(turn), depth + 1))
            board[i] = ""
    return best


def choose_move(board, turn, level):
    empty = [i for i, v in enumerate(board) if not v]
    if level == "easy":
        for i in empty:                 # easy bot still grabs an instant win
            board[i] = turn
            res, _ = check(board)
            board[i] = ""
            if res == turn:
                return i
        return random.choice(empty)
    if len(empty) == 9:
        return random.choice([0, 2, 4, 6, 8])
    best, picks = -99, []
    for i in empty:
        board[i] = turn
        score = -_negamax(board, other(turn), 1)
        board[i] = ""
        if score > best:
            best, picks = score, [i]
        elif score == best:
            picks.append(i)
    return random.choice(picks)


def live_games(chat_id):
    return [g for g in GAMES.values() if g.chat_id == chat_id and g.state in ("lobby", "playing")]


def live_game_of(chat_id, user_id):
    for g in live_games(chat_id):
        if any(p.id == user_id for p in g.players()):
            return g
    return None


def find(cb: CallbackQuery):
    return GAMES.get((cb.message.chat.id, cb.message.message_id)) if cb.message else None


def pname(user):
    return (user.first_name or user.username or "Player")[:20]


def mention(p):
    if p is None:
        return "—"
    if p.bot:
        return f"{E('cat')} <b>{esc(p.name)}</b>"
    return f'<a href="tg://user?id={p.id}">{esc(p.name)}</a>'


# ----------------------------------------------------------------------------
# Screens + keyboards
# ----------------------------------------------------------------------------
def game_text(g):
    if g.state == "lobby":
        lines = [
            bq(f"{E('game')} {sc('Tic Tac Toe')}"),
            head("title", "New Challenge", " ❗️"),
            "",
            row("user", "Host", mention(g.x)),
        ]
        if g.challenged:
            lines.append(row("bell", "Challenged", mention(g.challenged)))
        lines += [
            row("wait", "Status", sc("Waiting for an opponent")),
            SEP,
            f"{E('bolt')} {sc('Private chat: pick a bot level.' if g.private else 'Tap Join Game to play, or let the host pick a bot.')}",
        ]
        return "\n".join(lines)

    lines = [
        bq(f"{E('game')} {sc('Tic Tac Toe')} · {sc('Round')} {g.round}"),
        "",
        f"❌ <b>X</b> ➛ {mention(g.x)}",
        f"⭕ <b>O</b> ➛ {mention(g.o)}",
    ]
    if g.vs_bot:
        lines.append(row("cat", "Mode", sc(f"Vs Bot · {LEVEL_LABEL[g.level]}")))
    lines.append(SEP)

    if g.state == "playing":
        lines.append(row("bolt", "Turn", f"{mention(g.current())} {SYM[g.turn]}"))
        lines.append(row("time", "Timer", f"{TURN_TTL}s {sc('per move')}"))
        return "\n".join(lines)

    # finished
    if g.winner:
        lines.append(head("party", "Victory", " ❗️"))
        lines.append(row("trophy", "Winner", f"{mention(g.winner)} {SYM[g.win_sym]}"))
    else:
        lines.append(head("ok", "It's A Draw", " ❗️"))
        lines.append(row("dot", "Result", sc("Nobody wins this time")))
    if g.reason:
        lines.append(row("warn", "Reason", sc(g.reason)))
    lines.append(SEP)
    if g.vs_bot:
        lines.append(f"{E('info')} {sc('Games against the bot do not count for the leaderboard.')}")
    lines.append(f"{E('bolt')} {sc('Tap Rematch to play again. Sides are swapped.')}")
    return "\n".join(lines)


def cell(g, i):
    v = g.board[i]
    style = None
    if v:
        text = CELL_TXT[v] if HAS_STYLE else SYM[v]
        style = "danger" if v == "X" else "primary"
        if g.line and i in g.line:
            style = "success"            # winning line turns green
    else:
        text = "▫️"
    data = f"m:{i}" if (g.state == "playing" and not v) else "noop"
    extra = {"style": style} if (style and HAS_STYLE) else {}
    return InlineKeyboardButton(text=text, callback_data=data, **extra)


def kb_for(g):
    if g.state == "lobby":
        rows = []
        if not g.private:
            rows.append([btn("Join Game", "ok", style="success", callback_data="join")])
        rows.append([btn("Bot · Easy", "cat", style="primary", callback_data="bot:easy"),
                     btn("Bot · Hard", "bolt", style="danger", callback_data="bot:hard")])
        rows.append([btn("Cancel", "err", callback_data="cancel")])
        return InlineKeyboardMarkup(inline_keyboard=rows)
    rows = [[cell(g, r * 3 + c) for c in range(3)] for r in range(3)]
    if g.state == "playing":
        rows.append([btn("Resign", "err", style="danger", callback_data="resign")])
    elif g.state == "done" and not g.closed:
        rows.append([btn("Rematch", "spin", style="success", callback_data="rematch")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def start_text(name):
    return "\n".join([
        bq(f"{E('user')} {sc('Welcome')}, {esc(name or 'friend')}"),
        head("title", "Tic Tac Toe Bot", " ❗️"),
        "",
        row("group", "Group Play", sc("Add me to a group and send /ttt")),
        row("cat", "Solo Play", sc("Send /ttt here to play against me")),
        row("trophy", "Leaderboard", sc("/top shows the best players of a group")),
        SEP,
        f"{E('bolt')} {sc('Reply to someone with /ttt to challenge them directly.')}",
    ])


def help_text():
    return "\n".join([
        bq(f"{E('pin')} {sc('How to play')}"),
        "",
        row("dot", "/ttt", sc("Open a new challenge in the group")),
        row("dot", "Reply + /ttt", sc("Challenge one specific person")),
        row("dot", "Join Game", sc("Anyone can accept an open challenge")),
        row("dot", "Bot", sc("Host can start a game against the bot")),
        row("dot", "/top", sc("Top players of this group")),
        row("dot", "/mystats", sc("Your wins, losses and draws")),
        SEP,
        f"{E('time')} {sc(f'You have {TURN_TTL} seconds per move, or you forfeit.')}",
        f"{E('lock')} {sc('Only the player whose turn it is can tap the board.')}",
        f"{E('party')} {sc('Winning line turns green.')}",
    ])


def start_keyboard():
    rows = []
    if BOT_USERNAME:
        rows.append([btn("Add To Group", "plus", style="primary",
                         url=f"https://t.me/{BOT_USERNAME}?startgroup=true")])
    rows.append([btn("Play Now", "game", style="success", callback_data="solo"),
                 btn("How To Play", "pin", callback_data="help")])
    rows.append([btn("Developer", "dev", url=f"https://t.me/{DEV_HANDLE.lstrip('@')}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ----------------------------------------------------------------------------
# Rendering + game flow
# ----------------------------------------------------------------------------
async def render(g):
    for _ in range(2):
        try:
            await bot.edit_message_text(game_text(g), chat_id=g.chat_id, message_id=g.msg_id,
                                        reply_markup=kb_for(g))
            return
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after + 0.5)
        except TelegramBadRequest as e:
            msg = str(e).lower()
            if "not modified" in msg:
                return
            if "not found" in msg:       # somebody deleted the game message
                g.state = "closed"
                GAMES.pop((g.chat_id, g.msg_id), None)
                return
            logging.warning("render failed: %s", e)
            return
        except Exception:
            logging.exception("render failed")
            return


def finish(g, res, line=None, reason=None):
    """res: 'X' / 'O' (that symbol won) or 'draw'."""
    g.state = "done"
    g.line = line
    g.reason = reason
    g.last = time.monotonic()
    if res == "draw":
        g.winner, g.win_sym = None, None
    else:
        g.win_sym = res
        g.winner = g.x if res == "X" else g.o
    if not g.vs_bot and g.o:
        record_result(g.chat_id, g.x, g.o, g.winner)


async def bot_move(g):
    await asyncio.sleep(0.7)             # feels natural and avoids flood limits
    idx = await asyncio.to_thread(choose_move, g.board[:], g.turn, g.level)
    g.board[idx] = g.turn
    g.last = time.monotonic()
    await settle(g)


async def settle(g):
    """Called right after a move was placed on the board."""
    res, line = check(g.board)
    if res:
        finish(g, res, line)
        return await render(g)
    g.turn = other(g.turn)
    await render(g)
    if g.current().bot:
        await bot_move(g)


async def begin_round(g):
    g.board = [""] * 9
    g.turn = "X"
    g.line = g.winner = g.win_sym = g.reason = None
    g.state = "playing"
    g.last = time.monotonic()
    await render(g)
    if g.current().bot:
        await bot_move(g)


# ----------------------------------------------------------------------------
# Creating a game
# ----------------------------------------------------------------------------
async def create_lobby(chat, user, challenged=None):
    if live_game_of(chat.id, user.id):
        return await notice(chat.id, f"{E('warn')} {sc('You are already in a game here. Finish it first.')}", ttl=6)
    if len(live_games(chat.id)) >= MAX_LIVE_PER_CHAT:
        return await notice(chat.id, f"{E('warn')} {sc('Too many games are running in this chat. Try again soon.')}", ttl=6)
    g = Game(chat_id=chat.id, x=Player(user.id, pname(user)), private=(chat.type == "private"),
             challenged=challenged)
    msg = await bot.send_message(chat.id, game_text(g), reply_markup=kb_for(g))
    g.msg_id = msg.message_id
    GAMES[(chat.id, msg.message_id)] = g
    return g


@dp.message(CommandStart())
async def cmd_start(message: Message):
    if message.chat.type != "private":
        return await notice(message.chat.id, f"{E('game')} {sc('Send /ttt to start a game.')}", ttl=8)
    await message.answer(start_text(message.from_user.first_name), reply_markup=start_keyboard())


@dp.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(help_text())


@dp.message(Command("ttt", "tictactoe", "xo"))
async def cmd_ttt(message: Message):
    user = message.from_user
    if user is None or message.sender_chat or user.id == ANON_ADMIN_ID:
        return await notice(message.chat.id, f"{E('warn')} {sc('Turn off anonymous admin mode to play.')}", ttl=8)
    challenged = None
    rep = message.reply_to_message
    if rep and rep.from_user and not rep.from_user.is_bot and rep.from_user.id != user.id:
        challenged = Player(rep.from_user.id, pname(rep.from_user))
    await _delete(message.chat.id, message.message_id)       # keep the group clean (needs delete right)
    await create_lobby(message.chat, user, challenged)


@dp.callback_query(F.data == "solo")
async def cb_solo(callback: CallbackQuery):
    await callback.answer()
    if callback.message:
        await create_lobby(callback.message.chat, callback.from_user)


@dp.callback_query(F.data == "help")
async def cb_help(callback: CallbackQuery):
    try:
        await callback.message.edit_text(help_text(), reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [btn("Back", "home", callback_data="start")]]))
    except TelegramBadRequest:
        pass
    await callback.answer()


@dp.callback_query(F.data == "start")
async def cb_start(callback: CallbackQuery):
    try:
        await callback.message.edit_text(start_text(callback.from_user.first_name), reply_markup=start_keyboard())
    except TelegramBadRequest:
        pass
    await callback.answer()


# ----------------------------------------------------------------------------
# Lobby buttons
# ----------------------------------------------------------------------------
EXPIRED = "This game has expired. Start a new one with /ttt"


@dp.callback_query(F.data == "join")
async def cb_join(callback: CallbackQuery):
    g = find(callback)
    if not g:
        return await callback.answer(EXPIRED, show_alert=True)
    async with g.lock:
        u = callback.from_user
        if g.state != "lobby":
            return await callback.answer("This game already started.")
        if u.id == g.x.id:
            return await callback.answer("You are the host. Wait for an opponent.", show_alert=True)
        if g.challenged and g.challenged.id != u.id:
            return await callback.answer(f"This challenge is for {g.challenged.name}.", show_alert=True)
        if live_game_of(g.chat_id, u.id):
            return await callback.answer("You are already in a game here.", show_alert=True)
        g.o = Player(u.id, pname(u))
        if random.random() < 0.5:        # fair coin flip for who goes first
            g.x, g.o = g.o, g.x
        await callback.answer("Game on!")
        await begin_round(g)


@dp.callback_query(F.data.startswith("bot:"))
async def cb_bot(callback: CallbackQuery):
    g = find(callback)
    if not g:
        return await callback.answer(EXPIRED, show_alert=True)
    async with g.lock:
        if g.state != "lobby":
            return await callback.answer("This game already started.")
        if callback.from_user.id != g.x.id:
            return await callback.answer("Only the host can pick a bot.", show_alert=True)
        g.level = "easy" if callback.data.endswith("easy") else "hard"
        g.o = Player(BOT_ID, BOT_NAME, bot=True)
        g.vs_bot = True
        g.challenged = None
        await callback.answer("Bot accepted!")
        await begin_round(g)


@dp.callback_query(F.data == "cancel")
async def cb_cancel(callback: CallbackQuery):
    g = find(callback)
    if not g:
        return await callback.answer(EXPIRED, show_alert=True)
    async with g.lock:
        if g.state != "lobby":
            return await callback.answer()
        if callback.from_user.id != g.x.id:
            return await callback.answer("Only the host can cancel.", show_alert=True)
        g.state = "closed"
        GAMES.pop((g.chat_id, g.msg_id), None)
        await callback.answer("Cancelled.")
        await _delete(g.chat_id, g.msg_id)


# ----------------------------------------------------------------------------
# Board buttons
# ----------------------------------------------------------------------------
@dp.callback_query(F.data == "noop")
async def cb_noop(callback: CallbackQuery):
    await callback.answer()


@dp.callback_query(F.data.startswith("m:"))
async def cb_move(callback: CallbackQuery):
    g = find(callback)
    if not g:
        return await callback.answer(EXPIRED, show_alert=True)
    async with g.lock:
        if g.state != "playing":
            return await callback.answer()
        uid = callback.from_user.id
        if uid not in (g.x.id, g.o.id):
            return await callback.answer("You are not in this game. Start one with /ttt", show_alert=True)
        if uid != g.current().id:
            return await callback.answer("Not your turn!", show_alert=True)
        i = int(callback.data.split(":")[1])
        if not 0 <= i <= 8 or g.board[i]:
            return await callback.answer("That cell is taken.")
        g.board[i] = g.turn
        g.last = time.monotonic()
        await callback.answer()
        await settle(g)


@dp.callback_query(F.data == "resign")
async def cb_resign(callback: CallbackQuery):
    g = find(callback)
    if not g:
        return await callback.answer(EXPIRED, show_alert=True)
    async with g.lock:
        if g.state != "playing":
            return await callback.answer()
        uid = callback.from_user.id
        if uid not in (g.x.id, g.o.id):
            return await callback.answer("Only the players can resign.", show_alert=True)
        winner_sym = "O" if uid == g.x.id else "X"
        finish(g, winner_sym, None, "Resigned")
        await callback.answer("You resigned.")
        await render(g)


@dp.callback_query(F.data == "rematch")
async def cb_rematch(callback: CallbackQuery):
    g = find(callback)
    if not g:
        return await callback.answer(EXPIRED, show_alert=True)
    async with g.lock:
        if g.state != "done":
            return await callback.answer()
        uid = callback.from_user.id
        if uid not in (g.x.id, g.o.id):
            return await callback.answer("Only the players can start a rematch.", show_alert=True)
        g.x, g.o = g.o, g.x              # swap sides so the other player starts
        g.round += 1
        await callback.answer("Rematch!")
        await begin_round(g)


# ----------------------------------------------------------------------------
# Leaderboard + stats (commands)
# ----------------------------------------------------------------------------
@dp.message(Command("top"))
async def cmd_top(message: Message):
    if message.chat.type == "private":
        return await notice(message.chat.id, f"{E('group')} {sc('Leaderboards are per group. Use /top inside a group.')}", ttl=8)
    with db() as con:
        rows = con.execute("SELECT * FROM stats WHERE chat_id=? ORDER BY wins DESC, losses ASC, draws DESC LIMIT 10",
                           (message.chat.id,)).fetchall()
    lines = [bq(f"{E('crown')} {sc('Top players')}"), ""]
    if not rows:
        lines.append(sc("No games played yet. Start one with /ttt"))
    for i, r in enumerate(rows, 1):
        lines.append(f"{MEDALS.get(i, f'{i}.')} <b>{esc(r['name'])}</b> ➛ {r['wins']} {sc('wins')} · "
                     f"{r['losses']} {sc('losses')} · {r['draws']} {sc('draws')}")
    await message.answer("\n".join(lines))


@dp.message(Command("mystats"))
async def cmd_mystats(message: Message):
    if message.chat.type == "private":
        return await notice(message.chat.id, f"{E('group')} {sc('Stats are per group. Use /mystats inside a group.')}", ttl=8)
    target = message.from_user
    rep = message.reply_to_message
    if rep and rep.from_user and not rep.from_user.is_bot:
        target = rep.from_user
    with db() as con:
        r = con.execute("SELECT * FROM stats WHERE chat_id=? AND user_id=?", (message.chat.id, target.id)).fetchone()
    if not r:
        return await notice(message.chat.id, f"{E('info')} {sc('No games recorded for')} {esc(pname(target))} {sc('yet.')}", ttl=8)
    total = r["wins"] + r["losses"] + r["draws"]
    rate = round(100 * r["wins"] / total) if total else 0
    await message.answer("\n".join([
        bq(f"{E('stats')} {sc('Player stats')}"), "",
        row("user", "Player", esc(r["name"])),
        row("ok", "Wins", r["wins"]),
        row("err", "Losses", r["losses"]),
        row("dot", "Draws", r["draws"]),
        row("stats", "Win Rate", f"{rate}%"),
    ]))


# ----------------------------------------------------------------------------
# Watchdog: lobby expiry, move timeouts, closing old finished games
# ----------------------------------------------------------------------------
async def _check_game(g, now):
    async with g.lock:
        if g.state == "lobby" and now - g.last > LOBBY_TTL:
            g.state = "closed"
            GAMES.pop((g.chat_id, g.msg_id), None)
            try:
                await bot.edit_message_text(
                    f"{E('wait')} {sc('Challenge expired. Nobody joined.')}", chat_id=g.chat_id, message_id=g.msg_id)
                spawn(_delete_later(g.chat_id, g.msg_id, 15))
            except Exception:
                pass
        elif g.state == "playing" and now - g.last > TURN_TTL:
            finish(g, other(g.turn), None, "Timed out")      # player on turn forfeits
            await render(g)
        elif g.state == "done" and now - g.last > DONE_TTL:
            g.closed = True
            GAMES.pop((g.chat_id, g.msg_id), None)
            try:
                await bot.edit_message_reply_markup(chat_id=g.chat_id, message_id=g.msg_id, reply_markup=kb_for(g))
            except Exception:
                pass


async def watchdog():
    while True:
        await asyncio.sleep(5)
        now = time.monotonic()
        for g in list(GAMES.values()):
            try:
                await _check_game(g, now)
            except Exception:
                logging.exception("watchdog error")


# ----------------------------------------------------------------------------
# Premium emoji: real start-up test (same idea as the tournament bot)
# ----------------------------------------------------------------------------
async def setup_emoji():
    """Tests whether premium emoji really work for this bot. Whatever does not work is switched
    off cleanly (normal emoji are used instead), so you never see broken icons."""
    global MSG_EMOJI_OK, BTN_ICON_OK
    MSG_EMOJI_OK = BTN_ICON_OK = False
    if not EMOJI_IDS:
        return "Premium emoji: disabled (USE_CUSTOM_EMOJI=0)"
    if not OWNER_ID:
        return "Premium emoji: OFF (set OWNER_ID in .env to test them)"
    notes = []
    ids = sorted(set(EMOJI_IDS.values()))
    try:
        valid = set()
        for i in range(0, len(ids), 200):
            for s in await bot.get_custom_emoji_stickers(ids[i:i + 200]):
                valid.add(s.custom_emoji_id)
        for name in [n for n, c in EMOJI_IDS.items() if c not in valid]:
            EMOJI_IDS.pop(name)
            notes.append(f"invalid ID removed: {name}")
    except Exception as e:
        notes.append(f"ID check failed: {e}")
    if not EMOJI_IDS:
        return "Premium emoji: no valid IDs left\n" + "\n".join(notes)
    name, cid = next(iter(EMOJI_IDS.items()))
    try:
        m = await bot.send_message(OWNER_ID, f'<tg-emoji emoji-id="{cid}">{EMOJI.get(name, "•")}</tg-emoji>')
        MSG_EMOJI_OK = any(e.type == "custom_emoji" for e in (m.entities or []))
        await _delete(OWNER_ID, m.message_id)
    except Exception as e:
        notes.append(f"message test failed: {e}")
    if HAS_ICON:
        try:
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="test", icon_custom_emoji_id=cid)]])
            m = await bot.send_message(OWNER_ID, "test", reply_markup=kb)
            BTN_ICON_OK = True
            await _delete(OWNER_ID, m.message_id)
        except Exception as e:
            notes.append(f"button test failed: {e}")
    else:
        notes.append("buttons: upgrade aiogram to >= 3.25")
    return "\n".join([f"Premium emoji in messages: {'ON' if MSG_EMOJI_OK else 'OFF'}",
                      f"Premium emoji on buttons: {'ON' if BTN_ICON_OK else 'OFF'}",
                      f"Coloured buttons: {'ON' if HAS_STYLE else 'OFF (upgrade aiogram to >= 3.25)'}"] + notes)


# ----------------------------------------------------------------------------
# Run
# ----------------------------------------------------------------------------
async def main():
    global BOT_ID, BOT_NAME, BOT_USERNAME
    ErebusForeverHost()
    init_db()
    me = await bot.get_me()
    BOT_ID, BOT_NAME, BOT_USERNAME = me.id, me.first_name[:20], me.username or ""
    cmds = [BotCommand(command="ttt", description="Start a Tic Tac Toe game"),
            BotCommand(command="top", description="Top players of this group"),
            BotCommand(command="mystats", description="Your wins, losses and draws"),
            BotCommand(command="help", description="How to play")]
    try:
        await bot.set_my_commands(cmds, scope=BotCommandScopeAllGroupChats())
        await bot.set_my_commands([BotCommand(command="start", description="Open the menu")] + cmds,
                                  scope=BotCommandScopeDefault())
    except Exception:
        logging.exception("could not set commands")
    await bot.delete_webhook(drop_pending_updates=True)
    report = await setup_emoji()
    print(report)
    if OWNER_ID:
        await notice(OWNER_ID, f"{E('info')} <code>{esc(report)}</code>", ttl=60)
    spawn(watchdog())
    logging.info("Tic Tac Toe bot running as @%s", BOT_USERNAME)
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())
