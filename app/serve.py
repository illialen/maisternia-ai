import uvicorn

from .config import load_settings
from .main import make_app


if __name__ == "__main__":
    settings = load_settings()
    uvicorn.run(make_app(settings), host=settings.host, port=settings.port, access_log=False)
