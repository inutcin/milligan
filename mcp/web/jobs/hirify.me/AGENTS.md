# mcp/web/jobs/hirify.me

MCP-сервер для поиска вакансий на hirify.me: поиск по сайту, получение полной
информации о вакансии и справочник фильтров.

Сервер работает с публичными страницами сайта `hirify.me` без токенов и
официального Agent API. Данные берутся из серверного Nuxt-состояния
(`__NUXT_DATA__`) и JSON-LD `JobPosting`, с HTML-фолбэком при изменении вёрстки.

## Файлы

- `mcp` — исполняемый CLI-скрипт MCP-сервера (JSON-RPC по stdio).
- `.env.sample` — пример настроечного файла; скопируйте в `.env` при необходимости.
- `.env` — локальные настройки (не читать агентам).

## Настройки (.env)

- `HIRIFY_USER_AGENT` — User-Agent для запросов к hirify.me (по умолчанию браузерный).
- `HIRIFY_BASE_URL` — базовый адрес сайта (по умолчанию `https://hirify.me`).
- `HIRIFY_TIMEOUT` — таймаут запросов в секундах (по умолчанию `30`).
- `HIRIFY_MIN_INTERVAL` — минимальный интервал между HTTP-запросами в секундах
  (по умолчанию `1.0`). Жёсткий минимум — `1.0` (не более 1 запроса в секунду);
  значения меньше `1.0` игнорируются. Запросы к hirify.me выполняются строго
  последовательно: на время запроса ставится блокировка, параллельные запросы
  не выполняются.
- `HIRIFY_MAX_RETRIES` — число повторов при HTTP 403/429/503 или антибот-защите
  (по умолчанию `2`).
- `HIRIFY_RETRY_DELAY` — базовая пауза перед повтором в секундах, растёт
  экспоненциально (по умолчанию `5`).
- `HIRIFY_RETRY_MAX_DELAY` — максимальная пауза перед повтором в секундах
  (по умолчанию `60`).
- `HIRIFY_CACHE_TTL` — время жизни кэша полученных вакансий в секундах
  (по умолчанию `3600`; `0` отключает кэш).
- `HIRIFY_CACHE_MAX_SIZE` — максимальное число вакансий в кэше (по умолчанию
  `200`).

API-ключ не требуется: сервер не использует официальный Agent API Hirify.

## Инструменты MCP

- `search_vacancies` — поиск вакансий.
  - Параметры: `text`, `page` (с 1, по 15 вакансий), фильтры сайта
    (`grade`, `excluded_grade`, `specializations`, `skills`, `excluded_skills`,
    `main_stack`, `work_format`, `excluded_work_format`, `work_type`,
    `excluded_work_type`, `countries`, `excluded_countries`, `my_location`,
    `worldwide_remote`, `remote_regions`, `excluded_remote_regions`, `city`,
    `relocation`, `excluded_relocation`, `any_relocation`, `visa_sponsorship`,
    `hide_visa_required`, `salary_from`, `show_no_salary`, `currency`,
    `excluded_currency`, `english_level`, `excluded_english_level`,
    `vacancy_language`, `excluded_vacancy_language`, `period`, `sort_by`,
    `sources`, `only_direct_contact` и др.), а также объект `filters` для
    остальных документированных ключей.
  - Нужно указать `text` или хотя бы один фильтр.
  - `period`: `day`, `week`, `month`, `year`, `all` (по умолчанию всё время).
  - Возвращает: `found`, `page`, `pages`, `count`, `vacancies` (id, название,
    работодатель или `company_hidden`, зарплата, грейды, формат и тип работы,
    регион, город, навыки, даты публикации, ссылка).
- `get_vacancy` — полная вакансия по числовому `id`, ссылке
  `https://hirify.me/jobs/<id>-<slug>` или slug с числовым префиксом: зарплата
  и `salary_data`, работодатель, формат и тип работы, грейд, регионы, города,
  навыки, язык вакансии, английский, источник, даты публикации, краткое
  описание (`summary`) и полное описание без HTML.
- `list_filters` — справочник фильтров hirify.me: ключи, описания, частые
  значения, география и правила пагинации.

## Примеры использования

Поиск Python-вакансий за неделю:

```json
{
  "name": "search_vacancies",
  "arguments": {
    "text": "python",
    "period": "week",
    "grade": ["middle", "senior"],
    "work_format": ["remote"],
    "page": 1
  }
}
```

Поиск по фильтрам без текстового запроса (через объект `filters`):

```json
{
  "name": "search_vacancies",
  "arguments": {
    "filters": {
      "specializations": ["backend_dev"],
      "countries": ["russia"],
      "salary_from": 200000,
      "currency": "RUB"
    }
  }
}
```

Получение полной вакансии по id:

```json
{
  "name": "get_vacancy",
  "arguments": {"id": "1638948"}
}
```

Или по ссылке:

```json
{
  "name": "get_vacancy",
  "arguments": {
    "id": "https://hirify.me/jobs/1638948-ml-developer-search-personalization"
  }
}
```

Справочник фильтров:

```json
{
  "name": "list_filters",
  "arguments": {}
}
```

## Примечания

- Сервер не требует токенов и не обращается к официальному Agent API.
- Сервер делает не более 1 HTTP-запроса в секунду и не выполняет запросы
  параллельно (блокировка на время запроса). При HTTP 403/429/503 или
  антибот-защите сервер делает ретраи с экспоненциальной паузой. Если ретраи
  исчерпаны, в тексте ошибки указывается, через сколько секунд можно повторить
  запрос.
- Успешно полученные `get_vacancy` вакансии кэшируются на `HIRIFY_CACHE_TTL`.
- При ошибках сети, HTTP 404/410, защите или недоступности возвращается ответ
  MCP с `isError: true` и понятным текстом ошибки.
- Ответы инструментов — JSON в текстовом поле content.
- Hirify в `llms.txt` и Terms of Service просит не скрапить каталог и
  рекомендует официальный Agent API; используйте сервер умеренно, не уменьшайте
  `HIRIFY_MIN_INTERVAL` без необходимости.
