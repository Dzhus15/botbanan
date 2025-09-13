from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from config import ADMIN_ID, logger
from database import get_all_users_for_broadcast, update_user_tokens, get_user_stats
import asyncio

# Состояние для рассылки
broadcast_state = {}

async def handle_admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик callback для админ панели"""
    query = update.callback_query
    user = update.effective_user
    
    if not user or user.id != ADMIN_ID:
        await query.answer("❌ Нет прав доступа", show_alert=True)
        return
    
    await query.answer()
    
    if query.data == "admin_stats":
        stats = get_user_stats()
        stats_message = f"""📊 **Статистика системы**

👥 **Пользователи:**
• Всего: {stats['total_users'] if stats else 0}
• Активны за день: {stats['active_day'] if stats else 0}
• Активны за неделю: {stats['active_week'] if stats else 0}

💎 **Токены:**
• Всего у пользователей: {stats['total_tokens'] if stats else 0}

📈 **Активность:** Данные обновляются в реальном времени"""

        await query.edit_message_text(stats_message)
    
    elif query.data == "admin_broadcast":
        broadcast_state[user.id] = {'waiting_for_message': True}
        await query.edit_message_text(
            "📢 **Массовая рассылка**\n\n"
            "Отправьте сообщение (текст, фото с подписью), "
            "которое нужно разослать всем пользователям.\n\n"
            "Для отмены отправьте /cancel"
        )
    
    elif query.data == "admin_add_tokens":
        broadcast_state[user.id] = {'waiting_for_token_command': True}
        await query.edit_message_text(
            "💎 **Добавление токенов пользователю**\n\n"
            "Формат: `user_id количество`\n"
            "Пример: `123456789 50` - добавить 50 токенов пользователю\n\n"
            "Для отмены отправьте /cancel"
        )

async def handle_broadcast_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка сообщения для рассылки"""
    user = update.effective_user
    if not user or user.id != ADMIN_ID:
        return
    
    if user.id not in broadcast_state or not broadcast_state[user.id].get('waiting_for_message'):
        return
    
    # Сбрасываем состояние
    broadcast_state[user.id] = {}
    
    # Получаем всех пользователей
    all_users = get_all_users_for_broadcast()
    
    if not all_users:
        await update.message.reply_text("❌ Нет пользователей для рассылки")
        return
    
    # Начинаем рассылку
    broadcast_msg = await update.message.reply_text(
        f"📢 Начинаю рассылку {len(all_users)} пользователям..."
    )
    
    sent_count = 0
    failed_count = 0
    
    for user_id in all_users:
        try:
            # Если сообщение с фото
            if update.message.photo:
                await context.bot.send_photo(
                    chat_id=user_id,
                    photo=update.message.photo[-1].file_id,
                    caption=update.message.caption
                )
            # Если текстовое сообщение
            elif update.message.text:
                await context.bot.send_message(
                    chat_id=user_id,
                    text=update.message.text
                )
            
            sent_count += 1
            
            # Небольшая задержка для избежания rate limit
            await asyncio.sleep(0.1)
            
        except Exception as e:
            failed_count += 1
            logger.warning(f"Не удалось отправить сообщение пользователю {user_id}: {e}")
    
    # Обновляем статистику рассылки
    await broadcast_msg.edit_text(
        f"📢 **Рассылка завершена**\n\n"
        f"✅ Успешно: {sent_count}\n"
        f"❌ Ошибки: {failed_count}\n"
        f"📊 Всего: {len(all_users)}"
    )
    
    logger.info(f"Админ {user.id} отправил рассылку: {sent_count} успешно, {failed_count} ошибок")

async def handle_add_tokens_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка добавления токенов"""
    user = update.effective_user
    if not user or user.id != ADMIN_ID:
        return
    
    if user.id not in broadcast_state or not broadcast_state[user.id].get('waiting_for_token_command'):
        return
    
    # Сбрасываем состояние
    broadcast_state[user.id] = {}
    
    try:
        parts = update.message.text.strip().split()
        if len(parts) != 2:
            raise ValueError("Неверный формат")
        
        target_user_id = int(parts[0])
        tokens_amount = int(parts[1])
        
        if tokens_amount <= 0:
            raise ValueError("Количество токенов должно быть больше 0")
        
        # Добавляем токены пользователю
        update_user_tokens(
            target_user_id, 
            tokens_amount, 
            'admin_add', 
            f'Добавлено администратором {user.id}'
        )
        
        # Уведомляем пользователя
        try:
            await context.bot.send_message(
                chat_id=target_user_id,
                text=f"💎 Вам начислено {tokens_amount} токенов от администрации!\n"
                     f"Проверить баланс: /balance"
            )
        except:
            pass  # Пользователь может быть неактивен
        
        await update.message.reply_text(
            f"✅ Успешно добавлено {tokens_amount} токенов пользователю {target_user_id}"
        )
        
        logger.info(f"Админ {user.id} добавил {tokens_amount} токенов пользователю {target_user_id}")
        
    except ValueError as e:
        await update.message.reply_text(
            f"❌ Ошибка: {e}\n\n"
            "Формат: `user_id количество`\n"
            "Пример: `123456789 50`"
        )

async def cancel_admin_action(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Отмена админ действия"""
    user = update.effective_user
    if not user or user.id != ADMIN_ID:
        return
    
    if user.id in broadcast_state:
        broadcast_state[user.id] = {}
        await update.message.reply_text("✅ Действие отменено")
    else:
        await update.message.reply_text("❌ Нет активных действий для отмены")