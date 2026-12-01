# Контракт HTTP

JSON, UTF-8. Сеанс із непрозорим cookie після GET /. Під час захищеного розгортання HTML та API приймають HTTP Basic з обліковими даними з середовища. Окремі браузери мають незалежну історію. API не приймає власника від клієнта.

| Метод і шлях | Вхід | Результат |
| --- | --- | --- |
| GET / | — | HTML та cookie |
| GET /api/health | — | Готовність, версія, модель, пошук, SQLite та запобіжник; 503 якщо не готовий |
| GET /api/config | — | Межі питання |
| GET /api/sources/{source_id} | — | Правило, текст і витяг; 404 якщо невідоме |
| POST /api/jobs | question, fresh; Idempotency-Key | 202 і JobView; 409 якщо ключ використано з іншими даними |
| GET /api/jobs | — | До 20 останніх робіт сеансу |
| GET /api/jobs/{job_id} | — | JobView; 404 якщо чужа або відсутня |
| POST /api/jobs/{job_id}/cancel | — | JobView, повтор без побічних ефектів |

JobView містить id, request_id, state, stage, created_at та result/error. Стани queued, running, completed, failed, cancelled. Етапи search, model, validate. Результат має status, source, answer, mode, cached, model, prompt_version. Клієнт опитує job замість потоку сирих токенів. Idempotency-Key — 12–80 символів.

Усі помилки мають поля kind, message, request_id, retryable, fields. X-Request-ID містить серверний ідентифікатор. Повторні 429 можуть мати Retry-After у секундах. Стан job містить ідентифікатор первинного POST.

Провайдер async select(SelectionRequest) повертає ProviderOutput із JSON і метаданими. Єдина схема Selection визначає source_id як рядок або null. null позначає брак даних. Код перевіряє наявність ID у дозволених контекстом джерелах і формує відповідь із власного каталогу. Користувацький текст і сирий JSON не потрапляють у SQLite.
