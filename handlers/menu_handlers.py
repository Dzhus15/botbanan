from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from config import TOKEN_PRICE_RUB, VIDEO_TOKENS_COST, FIGURE_TOKENS_COST, logger
from database import get_user_tokens, create_or_update_user
from handlers.generation_commands import user_states

async def handle_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик callback для кнопок меню"""
    query = update.callback_query
    user = update.effective_user
    
    if not query:
        return
    
    if not user:
        await query.answer("❌ Ошибка пользователя")
        return
    
    await query.answer()
    
    if not query.data:
        return
    
    if query.data == "main_menu":
        await show_main_menu(query, user)
    elif query.data == "create_video":
        await handle_create_video_callback(query, user)
    elif query.data == "create_image":
        await handle_create_figure_callback(query, user)
    elif query.data == "buy_tokens":
        await handle_buy_tokens_callback(query, user)
    elif query.data == "help_info":
        await handle_help_callback(query)
    elif query.data == "check_balance":
        await handle_balance_callback(query, user)

async def show_main_menu(query, user):
    """Показать главное меню"""
    # Обновляем пользователя в базе
    create_or_update_user(user.id, user.username, user.first_name, user.last_name)
    
    # Получаем баланс токенов
    tokens = get_user_tokens(user.id)
    
    welcome_message = f"""🎬 <b>Главное меню</b>

💎 <b>Ваш баланс:</b> {tokens} токенов

🎯 Выберите что хотите создать:"""

    # Создаем клавиатуру с кнопками
    keyboard = [
        [InlineKeyboardButton("🎬 Создать видео (15 токенов)", callback_data="create_video")],
        [InlineKeyboardButton("🎭 Создать фигурку (5 токенов)", callback_data="create_image")],
        [InlineKeyboardButton("💰 Купить токены", callback_data="buy_tokens")],
        [InlineKeyboardButton("ℹ️ Справка", callback_data="help_info"), 
         InlineKeyboardButton("💎 Баланс", callback_data="check_balance")]
    ]
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    await query.edit_message_text(welcome_message, reply_markup=reply_markup, parse_mode='HTML')

async def handle_create_video_callback(query, user):
    """Обработчик создания видео через кнопку"""
    user_states[user.id] = 'waiting_for_video_prompt'
    
    video_message = """🎬 <b>Создание видео</b>

📝 Отправьте описание для видео:

<i>Пример: Кот играет в парке на солнце</i>

💎 <b>Стоимость:</b> 15 токенов

⚡ <b>Характеристики:</b>
• Длительность: 8 секунд
• Качество: 720p
• Время генерации: 30-120 сек"""

    keyboard = [[InlineKeyboardButton("❌ Отмена", callback_data="main_menu")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(video_message, reply_markup=reply_markup, parse_mode='HTML')

async def handle_create_figure_callback(query, user):
    """Обработчик создания фигурки через кнопку"""
    user_states[user.id] = 'waiting_for_figure_name'
    
    figure_message = """🎭 <b>Создание фигурки</b>

📝 Напишите название для фигурки <b>на английском языке</b>:

<i>Пример: Anime Girl, Superhero Character, Cute Cat</i>

💎 <b>Стоимость:</b> 5 токенов

⚡ <b>Характеристики:</b>
• Высокое качество 3D модели
• Время генерации: 30-180 сек
• Требует загрузку ваших изображений"""

    keyboard = [[InlineKeyboardButton("❌ Отмена", callback_data="main_menu")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(figure_message, reply_markup=reply_markup, parse_mode='HTML')

async def handle_buy_tokens_callback(query, user):
    """Обработчик покупки токенов через кнопку"""
    buy_message = f"""💰 <b>Покупка токенов</b>

💎 <b>1 токен = {TOKEN_PRICE_RUB} руб.</b>

🎬 Видео: 15 токенов  
🎭 Фигурка: 5 токенов

💳 <b>Доступные способы оплаты:</b>
• Банковские карты (Visa, Mastercard, Мир)
• SberPay, T-Pay, Mir Pay
• YooMoney, QIWI, WebMoney
• FPS (Система быстрых платежей)
• Apple Pay, Google Pay
• Наличными через терминалы

Выберите количество токенов:"""

    keyboard = [
        [InlineKeyboardButton("💎 10 токенов - 50 руб.", callback_data="buy_10")],
        [InlineKeyboardButton("💎 20 токенов - 100 руб.", callback_data="buy_20")],
        [InlineKeyboardButton("💎 50 токенов - 250 руб.", callback_data="buy_50")],
        [InlineKeyboardButton("💎 100 токенов - 500 руб.", callback_data="buy_100")],
        [InlineKeyboardButton("🏠 Главное меню", callback_data="main_menu")]
    ]
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    await query.edit_message_text(buy_message, reply_markup=reply_markup, parse_mode='HTML')

async def handle_help_callback(query):
    """Обработчик справки через кнопку"""
    help_message = """📚 <b>Справочная информация</b>

🎨 <b>Примеры промтов:</b> https://t.me/CatiAiPromt

📝 <b>Как создать свой промт:</b> https://t.me/CatiAiPromt/51

🛠 <b>Тех поддержка:</b> @famezga"""

    keyboard = [[InlineKeyboardButton("🏠 Главное меню", callback_data="main_menu")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(help_message, reply_markup=reply_markup, parse_mode='HTML')

async def handle_balance_callback(query, user):
    """Обработчик проверки баланса через кнопку"""
    tokens = get_user_tokens(user.id)
    videos_possible = tokens // VIDEO_TOKENS_COST
    figures_possible = tokens // FIGURE_TOKENS_COST
    
    balance_message = f"""💎 <b>Ваш баланс токенов</b>

🔢 <b>Токенов:</b> {tokens}

📊 <b>Что можно создать:</b>
• 🎬 Видео: {videos_possible} шт. ({VIDEO_TOKENS_COST} токенов за видео)
• 🎭 Фигурок: {figures_possible} шт. ({FIGURE_TOKENS_COST} токенов за фигурку)

💰 Пополнить баланс можно через главное меню"""

    keyboard = [
        [InlineKeyboardButton("🎬 Создать видео", callback_data="create_video"),
         InlineKeyboardButton("🎭 Создать фигурку", callback_data="create_image")],
        [InlineKeyboardButton("💰 Купить токены", callback_data="buy_tokens")],
        [InlineKeyboardButton("🏠 Главное меню", callback_data="main_menu")]
    ]
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    await query.edit_message_text(balance_message, reply_markup=reply_markup, parse_mode='HTML')