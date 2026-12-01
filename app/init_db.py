from .config import load_settings
from .store import Store

if __name__ == "__main__":
    Store(load_settings().database)
    print("Схема SQLite готова.")
