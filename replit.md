# Overview

This is a fully functional Telegram bot for AI content generation that integrates with Kie.ai services to generate videos and images. The bot uses a token-based payment system with YooKassa integration for purchasing tokens. Users can generate videos using Veo 3 Fast and images using Nano Banana (Gemini 2.5 Flash Image Preview) models through the Kie.ai API.

Key features:
- Video generation (15 tokens per video) - `/video` command
- Image generation (1 token per image) - `/image` command  
- Figurine generation (1 token per figurine) - `/start_figure` command
- Token-based payment system (1 token = 5 rubles, minimum 1 token) - `/buy` command
- All YooKassa payment methods supported (cards, SberPay, YooMoney, QIWI, etc.)
- Real-time webhook notifications for instant token crediting
- Admin panel for user 1864913930 with mass broadcasting - `/admin` command
- Help system - `/help` command
- Balance checking - `/balance` command
- PostgreSQL database for user data, tokens, payments, and transaction logs
- Comprehensive logging and error handling with sensitive data filtering
- Modular architecture for easy maintenance and scaling

# Recent Updates (September 2025)

**Deployment Readiness & Security Improvements:**
- ✅ Fixed critical Telegram polling/webhook conflicts that caused deployment failures
- ✅ Resolved database type issues and LSP errors for clean development experience
- ✅ Enhanced security with blocked unauthorized webhook endpoints (USE_TELEGRAM_WEBHOOK flag)
- ✅ Fixed path traversal vulnerability in image serving with safe path validation
- ✅ Improved deployment configuration for proper health checks and port binding
- ✅ All critical security vulnerabilities patched and ready for production deployment

# User Preferences

Preferred communication style: Simple, everyday language.

# System Architecture

## Database Layer
- **PostgreSQL Integration**: Uses psycopg2 for database connectivity with connection pooling
- **Context Manager Pattern**: Implements safe database operations with automatic transaction management
- **Thread-Safe Operations**: Database operations are protected with threading locks
- **Schema Design**: User management, payment tracking, and generation logging tables

## Bot Architecture
- **Modular Handler System**: Organized into separate handler modules (basic_commands, generation_commands, payment_commands, admin_commands)
- **Async/Await Pattern**: Full asynchronous implementation using python-telegram-bot v20+
- **State Management**: Maintains admin broadcast states in memory
- **Error Handling**: Comprehensive error handling with logging throughout the application

## API Integration Layer
- **Kie.ai Client**: Custom client for video (Veo 3 Fast) and image (Nano Banana) generation
- **Async Task Management**: Handles long-running AI generation tasks with status polling
- **Rate Limiting**: Built-in handling for API rate limits and timeouts

## Payment System
- **YooKassa Integration**: Full payment processing with multiple payment methods
- **Token Economy**: 1 token = 5 RUB pricing model
- **Webhook Processing**: Handles payment confirmations and automatic token crediting
- **Transaction Logging**: Complete audit trail of all payment operations

## Security & Monitoring
- **Sensitive Data Filtering**: Custom logging filter to hide API keys and tokens
- **Admin Access Control**: Role-based access with admin-only functions
- **Environment Configuration**: All sensitive data stored in environment variables
- **Comprehensive Logging**: Structured logging with different levels for debugging and monitoring

## Content Generation Flow
- **Request Validation**: Checks user token balance before processing
- **Async Generation**: Non-blocking AI content generation with user feedback
- **Resource Management**: Automatic cleanup of temporary files and connections
- **Fallback Mechanisms**: Error recovery and user notification systems

# External Dependencies

## AI Services
- **Kie.ai API**: Primary service for AI content generation
  - Veo 3 Fast for video generation (80 credits per 8-second video)
  - Nano Banana/Gemini 2.5 Flash for image generation ($0.020 per image)
  - API endpoint: https://api.kie.ai

## Payment Processing
- **YooKassa**: Russian payment gateway supporting 20+ payment methods
  - Credit/debit cards, SberPay, T-Pay, Mir Pay
  - Digital wallets (YooMoney, QIWI, WebMoney)
  - Mobile payments (Apple Pay, Google Pay)
  - Bank transfers and cash payments

## Database
- **PostgreSQL**: Primary database for production deployment
- **Connection Management**: psycopg2-binary for Python PostgreSQL connectivity

## Telegram Infrastructure
- **python-telegram-bot**: Official Telegram Bot API wrapper (v20+)
- **Webhook Support**: Configured for both polling and webhook modes
- **Rich Media Support**: Image and video file handling

## Development Tools
- **Logging Framework**: Python's built-in logging with custom filters
- **Environment Management**: python-decouple for configuration management
- **HTTP Client**: requests library for external API calls

## Deployment Considerations
- **Replit Compatibility**: Configured for Replit's development and production environments
- **Always-On Requirements**: Needs persistent hosting for webhook operations
- **Database Persistence**: Requires external PostgreSQL for production deployments
- **Single-Server Architecture**: Runs combined HTTP server (port 8000) serving both images and webhooks + Telegram bot
- **Webhook Configuration**: YooKassa webhook URL should be set to: `https://your-domain.repl.co/webhook/yookassa`

## YooKassa Webhook Setup Instructions

After deployment, configure YooKassa webhook notifications:

1. **Login to YooKassa Merchant Panel**
   - Go to https://yookassa.ru/my
   - Navigate to Settings → Notifications

2. **Add Webhook URL**
   - URL: `https://your-deployed-repl-domain/webhook/yookassa`
   - Events: Select `payment.succeeded` and `payment.canceled`
   - HTTP Method: POST
   - Format: JSON

3. **Test Webhook**
   - Make a test payment through the bot
   - Verify webhook receives notifications
   - Check that tokens are credited automatically
   - Confirm user receives payment confirmation message

4. **Monitoring**
   - Check webhook server health: `https://your-domain/health`
   - Monitor logs for webhook processing errors
   - Verify payment status updates in database