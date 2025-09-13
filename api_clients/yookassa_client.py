from yookassa import Configuration, Payment
from config import YOOKASSA_SHOP_ID, YOOKASSA_SECRET_KEY, TOKEN_PRICE_RUB, logger
import uuid

class YooKassaClient:
    def __init__(self):
        if YOOKASSA_SHOP_ID and YOOKASSA_SECRET_KEY:
            Configuration.account_id = YOOKASSA_SHOP_ID
            Configuration.secret_key = YOOKASSA_SECRET_KEY
            logger.info("YooKassa клиент инициализирован")
        else:
            logger.warning("YooKassa credentials не настроены")
    
    def create_payment(self, user_id, tokens_amount):
        """Создать платеж через YooKassa"""
        if not YOOKASSA_SHOP_ID or not YOOKASSA_SECRET_KEY:
            raise ValueError("YooKassa credentials не настроены")
        
        amount_rub = tokens_amount * TOKEN_PRICE_RUB
        
        payment_data = {
            "amount": {
                "value": str(amount_rub),
                "currency": "RUB"
            },
            "confirmation": {
                "type": "redirect",
                "return_url": "https://t.me/bot_payment_success"
            },
            "capture": True,
            "description": f"Покупка {tokens_amount} токенов для бота генерации",
            "metadata": {
                "user_id": str(user_id),
                "tokens_amount": str(tokens_amount)
            },
            "receipt": {
                "customer": {
                    "email": "user@example.com"
                },
                "tax_system_code": 1,  # ОСНО
                "items": [{
                    "description": f"Токены для бота ({tokens_amount} шт.)",
                    "amount": {
                        "value": str(amount_rub),
                        "currency": "RUB"
                    },
                    "quantity": "1",
                    "vat_code": 2  # НДС 20%
                }]
            }
        }
        
        try:
            idempotence_key = str(uuid.uuid4())
            payment = Payment.create(payment_data, idempotence_key)
            
            logger.info(f"Создан платеж {payment.id} для пользователя {user_id} на {amount_rub} руб.")
            
            return {
                'payment_id': payment.id,
                'confirmation_url': payment.confirmation.confirmation_url if payment.confirmation else None,
                'amount': amount_rub,
                'tokens_amount': tokens_amount
            }
            
        except Exception as e:
            logger.error(f"Ошибка создания платежа: {e}")
            raise
    
    def check_payment_status(self, payment_id):
        """Проверить статус платежа"""
        try:
            payment = Payment.find_one(payment_id)
            logger.info(f"Статус платежа {payment_id}: {payment.status}")
            return payment
        except Exception as e:
            logger.error(f"Ошибка проверки статуса платежа: {e}")
            raise
    
    def get_payment_info(self, payment_id):
        """Получить информацию о платеже"""
        try:
            payment = Payment.find_one(payment_id)
            
            # Безопасное получение суммы
            amount = 0
            if payment.amount and payment.amount.value:
                amount = int(payment.amount.value)
            
            # Безопасное получение метаданных
            user_id = 0
            tokens_amount = 0
            if payment.metadata:
                user_id = int(payment.metadata.get('user_id', 0))
                tokens_amount = int(payment.metadata.get('tokens_amount', 0))
            
            return {
                'id': payment.id,
                'status': payment.status,
                'amount': amount,
                'user_id': user_id,
                'tokens_amount': tokens_amount,
                'paid': payment.status == 'succeeded'
            }
        except Exception as e:
            logger.error(f"Ошибка получения информации о платеже: {e}")
            raise