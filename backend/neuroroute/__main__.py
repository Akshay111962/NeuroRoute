import uvicorn

from neuroroute.core.config import Settings
from neuroroute.core.logging import logging_config
from neuroroute.main import create_app


def main() -> None:
    settings = Settings()
    uvicorn.run(
        create_app(settings),
        host="127.0.0.1",
        port=settings.port,
        log_config=logging_config(settings.log_level),
        access_log=False,
        loop="asyncio:SelectorEventLoop" if settings.remote_uploads_enabled else "auto",
    )


if __name__ == "__main__":
    main()
