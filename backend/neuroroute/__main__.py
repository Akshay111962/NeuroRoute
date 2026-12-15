from os import getenv

import uvicorn

from neuroroute.core.config import Settings
from neuroroute.core.logging import logging_config
from neuroroute.main import create_app


def main() -> None:
    settings = Settings()
    port = settings.port
    if settings.auth_mode == "remote" and (platform_port := getenv("PORT")) is not None:
        try:
            port = int(platform_port)
        except ValueError:
            raise SystemExit("PORT must be an integer from 1 to 65535") from None
        if not 1 <= port <= 65535:
            raise SystemExit("PORT must be an integer from 1 to 65535")
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=port,
        log_config=logging_config(settings.log_level),
        access_log=False,
        loop="asyncio:SelectorEventLoop"
        if (settings.remote_uploads_enabled or settings.remote_mcp_enabled)
        else "auto",
    )


if __name__ == "__main__":
    main()
