from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from config import ADMIN_ID, VIDEO_TOKENS_COST, IMAGE_TOKENS_COST, TOKEN_PRICE_RUB, logger
from database import create_or_update_user, get_user_tokens, get_user_stats

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /start"""
    user = update.effective_user
    if not user:
        return
    
    # Создаем или обновляем пользователя в базе
    create_or_update_user(
        user_id=user.id,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name
    )
    
    # Получаем текущий баланс токенов
    tokens = get_user_tokens(user.id)
    
    welcome_message = f"""🎬 <b>Добро пожаловать в бота для генерации контента!</b>

💎 <b>Ваш баланс:</b> {tokens} токенов

🎯 Выберите что хотите создать:"""

    # Создаем клавиатуру с кнопками
    keyboard = [
        [InlineKeyboardButton("🎬 Создать видео (15 токенов)", callback_data="create_video")],
        [InlineKeyboardButton("🖼️ Создать изображение (1 токен)", callback_data="create_image")],
        [InlineKeyboardButton("💰 Купить токены", callback_data="buy_tokens")],
        [InlineKeyboardButton("ℹ️ Справка", callback_data="help_info"), 
         InlineKeyboardButton("💎 Баланс", callback_data="check_balance")]
    ]
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text(welcome_message, reply_markup=reply_markup, parse_mode='HTML')

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /help"""
    help_message = """📚 <b>Справочная информация</b>

🎨 <b>Примеры промтов:</b> https://t.me/CatiAiPromt

📝 <b>Как создать свой промт:</b> https://t.me/CatiAiPromt/51

🛠 <b>Тех поддержка:</b> @famezga"""

    # Добавляем кнопку возврата в главное меню
    keyboard = [
        [InlineKeyboardButton("🏠 Главное меню", callback_data="main_menu")]
    ]
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text(help_message, reply_markup=reply_markup, parse_mode='HTML')

async def balance_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /balance"""
    user = update.effective_user
    if not user:
        return
    
    tokens = get_user_tokens(user.id)
    
    # Подсчитываем на что хватает токенов
    videos_possible = tokens // VIDEO_TOKENS_COST
    images_possible = tokens // IMAGE_TOKENS_COST
    
    balance_message = f"""💎 <b>Ваш баланс токенов</b>

🔢 <b>Токенов:</b> {tokens}

📊 <b>Что можно создать:</b>
• 🎬 Видео: {videos_possible} шт. ({VIDEO_TOKENS_COST} токенов за видео)
• 🖼️ Изображений: {images_possible} шт. ({IMAGE_TOKENS_COST} токен за изображение)

💰 Пополнить баланс: /buy"""

    # Добавляем кнопки действий
    keyboard = [
        [InlineKeyboardButton("🎬 Создать видео", callback_data="create_video"),
         InlineKeyboardButton("🖼️ Создать изображение", callback_data="create_image")],
        [InlineKeyboardButton("💰 Купить токены", callback_data="buy_tokens")]
    ]
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text(balance_message, reply_markup=reply_markup, parse_mode='HTML')

async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /admin - только для администратора"""
    user = update.effective_user
    if not user or user.id != ADMIN_ID:
        await update.message.reply_text("❌ У вас нет прав администратора")
        return
    
    # Получаем статистику пользователей
    stats = get_user_stats()
    
    admin_keyboard = [
        [InlineKeyboardButton("📢 Рассылка", callback_data="admin_broadcast")],
        [InlineKeyboardButton("📊 Статистика", callback_data="admin_stats")],
        [InlineKeyboardButton("💎 Добавить токены", callback_data="admin_add_tokens")]
    ]
    
    admin_message = f"""🛠️ <b>Панель администратора</b>

📊 <b>Статистика:</b>
• Всего пользователей: {stats['total_users'] if stats else 0}
• Активны за день: {stats['active_day'] if stats else 0}
• Активны за неделю: {stats['active_week'] if stats else 0}
• Всего токенов у пользователей: {stats['total_tokens'] if stats else 0}

Выберите действие:"""

    reply_markup = InlineKeyboardMarkup(admin_keyboard)
    await update.message.reply_text(admin_message, reply_markup=reply_markup, parse_mode='HTML')