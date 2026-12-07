@echo off
title SutraFlow TradingView & Broker Webhook Listener (Port 8787)
echo ============================================================
echo   SUTRAFLOW TRADINGVIEW WEBHOOK LISTENER (PORT 8787)
echo ============================================================
echo.
echo Local Endpoint:  http://127.0.0.1:8787/tv-webhook
echo Health Check:    http://127.0.0.1:8787/health
echo.
echo To expose to TradingView Alerts, run in another terminal:
echo   cloudflared tunnel --url http://127.0.0.1:8787
echo.
python "%~dp0engine\tv_webhook_server.py"
pause
