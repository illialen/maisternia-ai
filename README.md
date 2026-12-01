# Майстерня · Довідник

Вебзастосунок для учасника навчальної майстерні. Він знаходить правило за запитанням і показує перевірений витяг, джерело та спосіб отримання результату. Каталог і приклади синтетичні.

**Демонстрація:** [http://127.0.0.1:8080](http://127.0.0.1:8080) після запуску. Стандартний режим працює локально без ключа.

## Запуск у Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m app.serve
```

Команда запуску після встановлення — `python -m app.serve` з активованого середовища. Відкрий адресу й вибери «Запис на заняття», потім натисни «Знайти правило». Щоб перевірити чесну відмову, запитай «Яка ціна кави?».

## Справжня модель

Під час розробки використано локальну Qwen 2.5. Вона працює без платного API. За запущеної Ollama:

```powershell
ollama pull qwen2.5:0.5b
$env:WORKSHOP_PROVIDER = 'ollama'
.\.venv\Scripts\python.exe -m app.serve
```

Для перевірки з записами перевірених відповідей можна вибрати `WORKSHOP_PROVIDER=recorded`. Усі налаштування перелічено у [зразку середовища](.env.example). Передавайте їх через середовище процесу.

| Змінна | Призначення |
| --- | --- |
| WORKSHOP_PROVIDER, MODEL, BASE_URL, API_KEY | Адаптер, назва моделі, адреса та ключ провайдера |
| WORKSHOP_HOST, PORT, ALLOWED_HOSTS, MODE | Адреса, порт, дозволені імена хоста і режим доступу |
| WORKSHOP_ACCESS_USER, ACCESS_SECRET | Облікові дані захищеного режиму |
| WORKSHOP_DATABASE, LOG_FILE | SQLite і обмежений за розміром журнал |
| WORKSHOP_DAILY_CALLS, PER_MINUTE, CONCURRENT | Бюджет, ліміт користувача та паралельність |
| WORKSHOP_CONNECT_TIMEOUT, READ_TIMEOUT, DEADLINE | Таймаути з’єднання, читання й загальний дедлайн |
| WORKSHOP_AI_ENABLED, FALLBACK, CACHE_TTL | Вимикач моделі, деградація та час життя кешу |
| WORKSHOP_VERSION, COMMIT | Реліз застосунку й коміт |
| WORKSHOP_MOCK_FAILURE, MOCK_DELAY | Відтворення збоїв і затримок |

## Перевірка

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m eval.run --provider mock --k 3 --out eval/runs/local.json
```

[Паспорт](docs/passport.md) · [Архітектура](docs/architecture.md) · [API](docs/api.md) · [Пошук](docs/retrieval.md) · [Інтерфейс](docs/interface.md) · [Надійність](docs/reliability.md) · [Оцінювання](docs/evaluation.md) · [Розгортання](docs/deployment.md) · [Backlog](docs/backlog.md) · [Використання AI](AI_USAGE.md)

Відомі межі — каталог навчальний, за один запит обирається одне правило, лексичний пошук може пропустити новий синонім. Застосунок показує інструкції майстерні й не виконує операції з бронюванням.
