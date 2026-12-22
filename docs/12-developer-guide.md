# Руководство программиста confbackup

> День 18 практики, 21.12.2026. Как запустить проект, проверить и изменить.

## 1. Зависимости

* Python 3.11 и новее. Во время работы — только стандартная библиотека.
* Для разработки: `pytest`, `pytest-cov`, `ruff` (группа `dev` в
  `pyproject.toml`).

## 2. Окружение

```sh
git clone https://github.com/Organcheski/practica.pm.git && cd practica.pm
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
confbackup --config configs/config.test.json run      # копии в ./var
confbackup --config configs/config.test.json web      # http://127.0.0.1:8080
```

Без установки: `PYTHONPATH=src python3 -m confbackup …`.

Демонстрационный контур (история за несколько дней, повреждённая и неполная
копии): `PYTHONPATH=src python3 tools/demo.py`, затем по подсказке скрипта.

## 3. Структура проекта

```text
src/confbackup/
  config.py      чтение, проверка и атомарное сохранение настроек
  models.py      dataclass-модели (настройки, копия, файл, событие)
  archiver.py    обход источника, маски, ссылки, упаковка tar.gz + manifest
  integrity.py   SHA-256, файл .sha256, проверка архива
  rotation.py    какие копии удалить
  restore.py     восстановление с защитой от выхода из каталога
  journal.py     SQLite: копии, файлы, события
  service.py     BackupService — сценарии run / verify / restore / rotate / status
  status.py      состояние источников для мониторинга
  formatting.py  подписи и сообщения для людей
  logs.py        настройка logging
  cli.py         командная строка
  web/           app.py (маршруты), views.py (HTML), server.py (HTTP)
tests/           модульные тесты; acceptance/run.py — приёмочные
deploy/          install.sh, systemd, cron, Zabbix
configs/         пример и тестовые настройки
testdata/        учебные конфигурации сервисов
tools/           demo.py, bench.py, docgen/ (диаграммы и документы)
docs/            документация этапов практики
```

Зависимости направлены вниз: `cli`/`web` → `service` → остальные модули.
Модули бизнес-логики не знают про интерфейс; SQLite трогает только
`journal`. Диаграммы — в [05-architecture.md](05-architecture.md).

## 4. Проверки

```sh
ruff check .
pytest --cov=confbackup --cov-report=term-missing    # 109 тестов, покрытие 92 %
python tests/acceptance/run.py                        # TC-01…TC-12
python tests/acceptance/run.py TC-03 TC-10            # выборочно
python tests/acceptance/run.py --command /usr/local/bin/confbackup
python tests/acceptance/run.py --report docs/09-test-cases.md
```

TC-04 и TC-09 проверяют права доступа и не работают от `root`. Общие
фикстуры (`project`, управляемые часы `Clock`) — в `tests/conftest.py`.

CI (`.github/workflows/ci.yml`) выполняет всё это на Python 3.11–3.13 и
дополнительно устанавливает `zipapp` и прогоняет по нему приёмочные тесты.

## 5. Сборка и установка

Отдельной сборки нет: `deploy/install.sh` упаковывает пакет в один файл
`zipapp` (`$PREFIX/bin/confbackup`), кладёт пример настроек (если их ещё нет)
и юниты systemd. Переменные `PREFIX`, `ETC`, `SYSTEMD_DIR` позволяют
установить в другое место:

```sh
PREFIX=$PWD/build ETC=$PWD/build/etc SYSTEMD_DIR= ./deploy/install.sh
```

## 6. Диаграммы и документы практики

```sh
python tools/docgen/render_diagrams.py         # Mermaid из docs/ → docs/diagrams (mmdc)
python tools/docgen/build.py                   # отчёт, слайды, дневник, акт → practice/
```

`build.py` требует `python-docx`, `python-pptx`, `pymupdf` и LibreOffice для
PDF; сведения о студенте — в `tools/docgen/facts.py`.

## 7. Форматы данных

Архив `<backup_dir>/<источник>/<источник>-ГГГГММДД-ЧЧММСС[-N].tar.gz`:

```text
files/<путь внутри источника>
manifest.json   {"format": 1, "source", "source_path", "created_at",
                 "files": [{"path", "size", "sha256", "mode", "mtime"}]}
```

Рядом — `<архив>.sha256` в формате `sha256sum` (проверяется и вручную:
`sha256sum -c`). Во время записи файл называется `*.part`; остатки прерванного
запуска удаляются при следующем.

Журнал — SQLite: `backups` (статус `ok`/`partial`/`failed`, сумма, результат
проверки, время удаления ротацией), `backup_files`, `events` (уровень,
действие, сообщение). Схема — в `journal.py`, ER-диаграмма — в архитектуре.

Все создаваемые файлы доступны только владельцу (`umask 077`); копирование
защищено блокировкой `<backup_dir>/.lock` (flock).

## 8. Как добавить возможность

* **Команда CLI:** функция `cmd_…(args, config)` и регистрация в
  `build_parser`; сообщения — на русском, код возврата 0/1/2.
* **Страница веб:** маршрут в `WebApp.__init__`, обработчик в `app.py`,
  разметка в `views.py` (экранировать все значения), POST — только с CSRF.
* **Сценарий:** метод в `BackupService`; события писать через `_event`.

Добавьте тест, запустите проверки из раздела 4.

## 9. Соглашения

* PEP 8, `ruff` (настройки в `pyproject.toml`), строки до 100 символов.
* Коммиты `Day N: описание`; теги этапов `pp01-stage1…5`.
* Секреты и производственные данные в репозиторий не добавлять.

## 10. Идеи на будущее (backlog)

Просмотр различий между копиями, уведомления по e-mail, шифрование архивов,
копирование на удалённый хост по SSH.
