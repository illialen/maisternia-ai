from .models import ErrorView, Kind

CATALOG = {
    "validation": (422, "Перевірте введені дані.", False),
    "auth": (401, "Відкрийте застосунок і перевірте доступ.", False),
    "not_found": (404, "Ресурс не знайдено.", False),
    "conflict": (409, "Цей ключ запиту вже використано з іншими даними.", False),
    "rate_limit": (429, "Забагато запитів. Спробуйте після паузи.", True),
    "busy": (503, "Усі місця обробки зайняті. Спробуйте після паузи.", True),
    "budget": (429, "Денний бюджет викликів вичерпано.", False),
    "provider_rate": (429, "Провайдер обмежив частоту запитів.", True),
    "unavailable": (503, "Модель тимчасово недоступна.", True),
    "timeout": (504, "Час очікування моделі вичерпано.", True),
    "invalid_output": (502, "Не вдалося перевірити результат моделі.", False),
    "component": (503, "Пошук у довіднику тимчасово недоступний.", True),
    "internal": (500, "Сталася внутрішня помилка.", False),
}


class Failure(Exception):
    def __init__(self, kind: Kind, retry_after: int | None = None):
        self.kind = kind
        self.retry_after = retry_after
        super().__init__(kind)

    def view(self, request_id: str, fields=None):
        _, message, retryable = CATALOG[self.kind]
        return ErrorView(kind=self.kind, message=message, retryable=retryable,
                         request_id=request_id, fields=fields or {})
