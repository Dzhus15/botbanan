#!/usr/bin/env python3
"""
Тест для проверки работы SensitiveFilter
Проверяет маскировку различных типов токенов и чувствительной информации
"""

import logging
import sys
import os

# Добавляем текущую директорию в путь для импорта config
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import SensitiveFilter

def test_sensitive_filter():
    """Тестирует работу SensitiveFilter с различными типами данных"""
    
    # Создаем тестовый логгер
    test_logger = logging.getLogger('test_filter')
    test_logger.setLevel(logging.INFO)
    
    # Создаем handler для вывода в консоль
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    console_handler.setFormatter(formatter)
    
    # Добавляем фильтр
    sensitive_filter = SensitiveFilter()
    console_handler.addFilter(sensitive_filter)
    
    test_logger.addHandler(console_handler)
    
    print("=== ТЕСТ МАСКИРОВКИ ЧУВСТВИТЕЛЬНЫХ ДАННЫХ ===\n")
    
    test_cases = [
        # Telegram bot токены
        ("Telegram Bot Token", "bot123456789:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"),
        
        # API ключи
        ("API Key", "sk-1234567890abcdef1234567890abcdef12345678"),
        ("Another API Key", "api_key_abcdef1234567890abcdef1234567890"),
        
        # Bearer токены
        ("Bearer Token", "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"),
        
        # Authorization headers
        ("Auth Header", "Authorization: Bearer sk-1234567890abcdef"),
        
        # Telegram API URLs
        ("Telegram API URL", "https://api.telegram.org/bot123456789:ABC-DEF1234ghIkl-zyx57W2v1u123ew11/getMe"),
        
        # URL с токенами в параметрах
        ("URL with token param", "https://api.example.com/endpoint?token=abc123def456&other=value"),
        ("URL with api_key param", "https://service.com/api?api_key=sk-1234567890abcdef&format=json"),
        
        # Обычные сообщения (не должны маскироваться)
        ("Normal message", "This is a normal log message without sensitive data"),
        ("User data", "User john_doe logged in successfully"),
        
        # Комбинированные случаи
        ("Mixed content", "Processing request with bot token bot999:secretTokenHere123 for user"),
        
        # Пограничные случаи
        ("Short token", "key=abc123"),  # Короткий - не должен маскироваться полностью
        ("Password mention", "Failed to authenticate with password"),  # Содержит ключевое слово
        
        # Сложные случаи
        ("Complex URL", "POST https://api.telegram.org/bot987654321:XYZ-ABC123defGHI456jkl789MNO/sendMessage"),
        ("JSON with secrets", '{"api_key": "sk-1234567890abcdef", "bot_token": "bot123:secret"}'),
    ]
    
    for test_name, test_message in test_cases:
        print(f"\n--- {test_name} ---")
        print(f"Оригинал: {test_message}")
        print("Лог вывод: ", end="")
        test_logger.info(test_message)
        
    print("\n=== ТЕСТ ЗАВЕРШЕН ===")
    print("\nПроверьте вывод выше:")
    print("- Токены должны быть замаскированы как ***MASKED***")
    print("- Обычные сообщения должны остаться без изменений")
    print("- URL с токенами должны быть частично замаскированы")

if __name__ == "__main__":
    test_sensitive_filter()