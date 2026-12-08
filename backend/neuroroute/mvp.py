"""Local MVP launcher enabling workflows and the lightweight web dashboard on loopback."""

import uvicorn

from neuroroute.core.config import Settings
from neuroroute.core.logging import configure_logging
from neuroroute.main import create_app


def main() -> None:
    settings = Settings(workflows_enabled=True, dashboard_enabled=True)
    configure_logging(settings.log_level)
    print(f"NeuroRoute MVP running on http://127.0.0.1:{settings.port}/dashboard")
    uvicorn.run(
        create_app(settings),
        host="127.0.0.1",
        port=settings.port,
        log_config=None,
        log_level=settings.log_level.lower(),
        access_log=False,
    )


if __name__ == "__main__":
    main()
