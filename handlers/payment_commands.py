from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from config import TOKEN_PRICE_RUB, logger
from database import create_or_update_user, create_payment_record, get_user_tokens
from api_clients.yookassa_client import YooKassaClient

yookassa_client = YooKassaClient()

async def buy_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /buy"""
    user = update.effective_user
    if not user:
        return
    
    # Проверяем аргументы
    if not context.args:
        # Показываем варианты покупки
        keyboard = [
            [InlineKeyboardButton("💎 1 токен - 5 руб.", callback_data="buy_1")],
            [InlineKeyboardButton("💎 10 токенов - 50 руб.", callback_data="buy_10")],
            [InlineKeyboardButton("💎 20 токенов - 100 руб.", callback_data="buy_20")],
            [InlineKeyboardButton("💎 50 токенов - 250 руб.", callback_data="buy_50")],
            [InlineKeyboardButton("💎 100 токенов - 500 руб.", callback_data="buy_100")]
        ]
        
        buy_message = f"""💰 <b>Покупка токенов</b>

💎 <b>1 токен = {TOKEN_PRICE_RUB} руб.</b>

🎬 Видео: 15 токенов  
🖼️ Изображение: 1 токен
🎭 Фигурка: 1 токен

💳 <b>Доступные способы оплаты:</b>
• Банковские карты (Visa, Mastercard, Мир)
• SberPay, T-Pay, Mir Pay
• YooMoney, QIWI, WebMoney
• FPS (Система быстрых платежей)
• Apple Pay, Google Pay
• Наличными через терминалы

Выберите количество токенов или введите <code>/buy [число]</code>"""

        reply_markup = InlineKeyboardMarkup(keyboard)
        if update.message:
            await update.message.reply_text(buy_message, reply_markup=reply_markup, parse_mode='HTML')
        return
    
    try:
        tokens_amount = int(context.args[0])
        
        if tokens_amount <= 0:
            if update.message:
                await update.message.reply_text("❌ Количество токенов должно быть больше 0")
            return
        
        if tokens_amount < 1:
            if update.message:
                await update.message.reply_text("❌ Минимальная покупка: 1 токен")
            return
        
        if tokens_amount > 1000:
            if update.message:
                await update.message.reply_text("❌ Максимальная покупка: 1000 токенов за раз")
            return
        
        await process_purchase(update, context, tokens_amount)
        
    except ValueError:
        if update.message:
            await update.message.reply_text(
                "❌ Неверный формат!\n\n"
                "Используйте: `/buy 20` для покупки 20 токенов"
            )

async def process_purchase(update: Update, context: ContextTypes.DEFAULT_TYPE, tokens_amount: int):
    """Обработка покупки токенов"""
    user = update.effective_user
    if not user:
        return
    
    # Определяем объект для отправки сообщений
    chat = update.effective_chat
    if not chat:
        return
    chat_id = chat.id
    
    # Обновляем пользователя в базе
    create_or_update_user(user.id, user.username, user.first_name, user.last_name)
    
    try:
        # Создаем платеж через YooKassa
        payment_info = yookassa_client.create_payment(user.id, tokens_amount)
        
        # Сохраняем платеж в базе
        create_payment_record(
            user.id, 
            payment_info['amount'], 
            tokens_amount, 
            payment_info['payment_id']
        )
        
        # Создаем кнопку для оплаты
        keyboard = [[InlineKeyboardButton("💳 Оплатить", url=payment_info['confirmation_url'])]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        payment_message = f"""💰 <b>Счет на оплату создан</b>

💎 Токенов: {tokens_amount}
💸 Сумма: {payment_info['amount']} руб.
🆔 ID платежа: <code>{payment_info['payment_id']}</code>

💳 <b>Доступные способы оплаты:</b>
• Карты Visa, Mastercard, Мир
• SberPay, T-Pay, Mir Pay  
• YooMoney, QIWI, WebMoney
• FPS, Apple Pay, Google Pay
• Наличными через терминалы

Нажмите кнопку "Оплатить" и выберите удобный способ оплаты."""

        await context.bot.send_message(chat_id=chat_id, text=payment_message, reply_markup=reply_markup, parse_mode='HTML')
        
        # Уведомляем о том, что нужно дождаться оплаты
        await context.bot.send_message(
            chat_id=chat_id,
            text="⏳ После оплаты токены автоматически зачислятся на ваш баланс.\n"
                 "🔄 Проверить баланс: /balance"
        )
        
        logger.info(f"Создан платеж {payment_info['payment_id']} для пользователя {user.id} на {tokens_amount} токенов")
        
    except Exception as e:
        logger.error(f"Ошибка создания платежа для пользователя {user.id}: {e}")
        await context.bot.send_message(
            chat_id=chat_id,
            text="❌ Ошибка создания платежа\n\n"
                 "Попробуйте позже или обратитесь в поддержку."
        )

async def handle_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик callback для кнопок покупки"""
    query = update.callback_query
    if not query or not query.data:
        return
    
    await query.answer()
    
    if query.data.startswith('buy_') and query.data != 'buy_tokens':
        tokens_amount = int(query.data.split('_')[1])
        
        # Обновляем сообщение
        await query.edit_message_text(f"💎 Покупка {tokens_amount} токенов...")
        
        # Обрабатываем покупку
        await process_purchase(update, context, tokens_amount)