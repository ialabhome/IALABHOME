"""Pieza de IALABHOME dentro del motor: deja en «ialabhome_token» la llave con la que IALABHOME habla con él."""
from datetime import timedelta
from pathlib import Path
import time

from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.auth.models import TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN

DOMAIN = "ialabhome_puente"


async def async_setup(hass, config):
    f = Path(hass.config.path("ialabhome_token"))
    if f.exists() and hass.auth.async_validate_access_token(f.read_text().strip()):
        return True
    usuarios = [u for u in await hass.auth.async_get_users() if u.name == "IALABHOME" and not u.system_generated]
    u = usuarios[0] if usuarios else await hass.auth.async_create_user("IALABHOME", group_ids=[GROUP_ID_ADMIN],
                                                                       local_only=True)
    rt = await hass.auth.async_create_refresh_token(u, client_name=f"IALABHOME {int(time.time())}",
                                                    token_type=TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN,
                                                    access_token_expiration=timedelta(days=3650))
    tok = hass.auth.async_create_access_token(rt)

    def escribir():
        f.write_text(tok)
        f.chmod(0o600)

    await hass.async_add_executor_job(escribir)
    return True
