from telegram.ext import ContextTypes
from typing import Optional, Dict, Any
from telegram import Bot
from config import logger, TELEGRAM_TOKEN
from database import update_payment_status, update_user_tokens, get_db_cursor
from api_clients.yookassa_client import YooKassaClient
import json
import asyncio
import threading

# Создаем глобальный экземпляр бота для уведомлений от вебхуков
_webhook_bot = None
_webhook_bot_lock = threading.Lock()

def get_webhook_bot():
    """Получить экземпляр бота для отправки уведомлений из вебхуков (thread-safe)"""
    from config import USE_TELEGRAM_WEBHOOK
    global _webhook_bot
    
    # Thread-safe создание бота
    with _webhook_bot_lock:
        if _webhook_bot is None and TELEGRAM_TOKEN:
            logger.info(f"🤖 Создаем глобальный _webhook_bot (USE_TELEGRAM_WEBHOOK={USE_TELEGRAM_WEBHOOK})")
            _webhook_bot = Bot(token=TELEGRAM_TOKEN)
            logger.info(f"✅ Глобальный _webhook_bot создан")
    return _webhook_bot

async def send_telegram_message_safe(user_id: int, text: str):
    """Thread-safe отправка сообщения через Telegram бота"""
    try:
        bot = get_webhook_bot()
        if bot:
            # Создаем новый event loop если нужно
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
            
            # Отправляем сообщение
            await bot.send_message(
                chat_id=user_id,
                text=text,
                parse_mode='Markdown'
            )
            logger.info(f"✅ Уведомление отправлено пользователю {user_id}")
            return True
    except Exception as e:
        logger.error(f"❌ Не удалось отправить сообщение пользователю {user_id}: {e}")
        return False

yookassa_client = YooKassaClient()

async def handle_yookassa_webhook(request_data: dict, context: Optional[ContextTypes.DEFAULT_TYPE] = None):
    """Обработчик webhook-уведомлений от YooKassa"""
    try:
        logger.info(f"Получен webhook от YooKassa: {request_data.get('event', 'unknown')}")
        
        event = request_data.get('event')
        if not event:
            logger.warning("Webhook без события")
            return
        
        if event == 'payment.succeeded':
            await handle_payment_success(request_data, context)
        elif event == 'payment.canceled':
            await handle_payment_cancel(request_data, context)
        else:
            logger.info(f"Необработанное событие webhook: {event}")
            
    except Exception as e:
        logger.error(f"Ошибка обработки webhook: {e}")

# Создаем lock для предотвращения race conditions при обработке платежей
_payment_processing_lock = threading.Lock()
_payment_processing_cache = {}

async def handle_payment_success(request_data: dict, context: Optional[ContextTypes.DEFAULT_TYPE] = None):
    """Обработка успешной оплаты с thread-safe обработкой"""
    try:
        payment_data = request_data.get('object', {})
        payment_id = payment_data.get('id')
        
        if not payment_id:
            logger.error("Webhook без payment_id")
            return
        
        # Используем lock для предотвращения race conditions
        with _payment_processing_lock:
            # Проверяем, не обрабатывается ли уже этот платеж
            if payment_id in _payment_processing_cache:
                logger.info(f"⚠️ Платеж {payment_id} уже обрабатывается, пропускаем дубликат")
                return
            # Помечаем, что начали обработку
            _payment_processing_cache[payment_id] = True
        
        try:
            # Получаем информацию о платеже
            payment_info = yookassa_client.get_payment_info(payment_id)
            
            if not payment_info or not payment_info['paid']:
                logger.warning(f"Платеж {payment_id} не подтвержден")
                return
            
            user_id = payment_info['user_id']
            tokens_amount = payment_info['tokens_amount']
            amount_rub = payment_info['amount']
            
            # Проверяем, не был ли платеж уже обработан в БД (с блокировкой строки)
            with get_db_cursor() as cursor:
                # Используем FOR UPDATE для блокировки строки
                cursor.execute('SELECT status FROM payments WHERE payment_id = %s FOR UPDATE', (payment_id,))
                result = cursor.fetchone()
                
                if not result:
                    logger.error(f"Платеж {payment_id} не найден в базе данных")
                    return
                    
                # Получаем статус
                result_dict = dict(result) if result else {}
                current_status = result_dict.get('status')
                if current_status == 'succeeded':
                    logger.info(f"✅ Платеж {payment_id} уже был обработан в БД")
                    return
                
                # Обновляем статус платежа в той же транзакции
                cursor.execute('''
                    UPDATE payments 
                    SET status = %s, paid_at = CURRENT_TIMESTAMP
                    WHERE payment_id = %s
                ''', ('succeeded', payment_id))
                cursor.connection.commit()
            
            # Начисляем токены пользователю
            update_user_tokens(
                user_id, 
                tokens_amount, 
                'purchase', 
                f'Покупка токенов за {amount_rub} руб.',
                payment_id
            )
            
            # Уведомляем пользователя через thread-safe метод
            message_text = (
                f"✅ **Оплата получена!**\n\n"
                f"💎 Начислено токенов: {tokens_amount}\n"
                f"💸 Сумма: {amount_rub} руб.\n"
                f"🆔 ID платежа: `{payment_id}`\n\n"
                f"Проверить баланс: /balance"
            )
            
            # Используем thread-safe отправку сообщения
            await send_telegram_message_safe(user_id, message_text)
            
            logger.info(f"✅ Успешно обработан платеж {payment_id}: {tokens_amount} токенов для пользователя {user_id}")
            
        finally:
            # Убираем платеж из кэша обработки
            with _payment_processing_lock:
                _payment_processing_cache.pop(payment_id, None)
        
    except Exception as e:
        logger.error(f"❌ Ошибка обработки успешного платежа: {e}")
        # Убираем платеж из кэша при ошибке (если payment_id определен)
        if 'payment_id' in locals():
            with _payment_processing_lock:
                _payment_processing_cache.pop(payment_id, None)

async def handle_payment_cancel(request_data: dict, context: Optional[ContextTypes.DEFAULT_TYPE] = None):
    """Обработка отмененного платежа"""
    try:
        payment_data = request_data.get('object', {})
        payment_id = payment_data.get('id')
        
        if not payment_id:
            logger.error("Webhook отмены без payment_id")
            return
        
        # Обновляем статус платежа
        update_payment_status(payment_id, 'canceled')
        
        logger.info(f"Платеж {payment_id} отменен")
        
    except Exception as e:
        logger.error(f"Ошибка обработки отмены платежа: {e}")

def manual_check_payments():
    """Ручная проверка статуса неоплаченных платежей"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute('''
                SELECT payment_id, user_id, tokens_amount, amount_rub
                FROM payments 
                WHERE status = 'pending' 
                AND created_at > NOW() - INTERVAL '24 hours'
            ''')
            
            pending_payments = cursor.fetchall()
            
            for payment in pending_payments:
                try:
                    # Получаем данные платежа - get_db_cursor() по умолчанию возвращает RealDictCursor
                    # Приводим к словарю для исправления типов
                    payment_dict = dict(payment) if payment else {}
                    payment_id = payment_dict.get('payment_id')
                    user_id = payment_dict.get('user_id')
                    tokens_amount = payment_dict.get('tokens_amount')
                    amount_rub = payment_dict.get('amount_rub')
                    
                    payment_info = yookassa_client.get_payment_info(payment_id)
                    
                    if payment_info and payment_info['paid']:
                        # Обрабатываем как успешную оплату
                        update_payment_status(payment_id, 'succeeded')
                        update_user_tokens(
                            user_id, 
                            tokens_amount, 
                            'purchase', 
                            f'Покупка токенов за {amount_rub} руб.',
                            payment_id
                        )
                        
                        logger.info(f"Обработан просроченный платеж {payment_id}")
                    
                except Exception as e:
                    # Логируем ошибку с payment_id
                    try:
                        payment_dict = dict(payment) if payment else {}
                        payment_id_log = payment_dict.get('payment_id', 'unknown')
                    except (TypeError, ValueError):
                        payment_id_log = str(payment)
                    logger.error(f"Ошибка проверки платежа {payment_id_log}: {e}")
                    
    except Exception as e:
        logger.error(f"Ошибка ручной проверки платежей: {e}")