"""Os testes nunca falam com os serviços reais, mesmo com o .env preenchido nesta máquina."""
import pytest

REAL = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_OWNER_CHAT_ID",
        "IG_ACCESS_TOKEN", "IG_USER_ID", "TG_RELAY_URL", "RELAY_SECRET", "META_APP_ID", "META_APP_SECRET")


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    for key in REAL:
        monkeypatch.delenv(key, raising=False)
