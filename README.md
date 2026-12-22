# confbackup — резервное копирование конфигураций

[![CI](https://github.com/Organcheski/practica.pm/actions/workflows/ci.yml/badge.svg)](https://github.com/Organcheski/practica.pm/actions/workflows/ci.yml)

Проект производственной практики ПМ.01 (индивидуальное задание № 23): модуль
делает копии файлов настроек внутренних сервисов (nginx, PostgreSQL, Redis,
портал), проверяет их целостность по SHA-256, удаляет старые по правилам
ротации и восстанавливает файлы в отдельный каталог.

![Веб-интерфейс](docs/screenshots/web-index.png)

* командная строка и веб-интерфейс (только стандартная библиотека Python);
* архив `tar.gz` с манифестом и контрольными суммами, журнал SQLite;
* расписание systemd или cron, состояние для Zabbix;
* 109 модульных и 12 приёмочных тестов, покрытие 92 %, CI на Python 3.11–3.13.

## Быстрый старт

```sh
git clone https://github.com/Organcheski/practica.pm.git && cd practica.pm
PYTHONPATH=src python3 tools/demo.py                     # демонстрационные данные
export CONFBACKUP_CONFIG=$PWD/var/demo/config.json
PYTHONPATH=src python3 -m confbackup status
PYTHONPATH=src python3 -m confbackup web                 # http://127.0.0.1:8080/
```

Установка на сервер: `sudo ./deploy/install.sh` — подробности в
[руководстве пользователя](docs/11-user-guide.md).

## Документация

| Этап | Документы |
|---|---|
| I. Анализ (дни 1–3) | [предприятие](docs/01-enterprise.md), [требования](docs/02-interview.md), [ТЗ](docs/03-tz.md), [WBS](docs/04-wbs.md) |
| II. Проектирование (4–6) | [архитектура](docs/05-architecture.md), [защита проекта](docs/06-design-review.md) |
| III. Разработка (7–12) | [отчёт о разработке и дефекты](docs/07-development.md) |
| IV. Тестирование (13–15) | [тест-план](docs/08-test-plan.md), [тест-кейсы](docs/09-test-cases.md), [рефакторинг](docs/10-refactoring.md) |
| V. Сдача (16–18) | [руководство пользователя](docs/11-user-guide.md), [руководство программиста](docs/12-developer-guide.md), [документы практики](practice/README.md) |

## Сведения о практике

* Студент: Николаев Роман Антонович, группа Ф3405с9-1
* Предприятие: ООО «Рост», наставник — Кузнецов Дмитрий Борисович
* Руководитель практики от филиала: Кураев Максим Иванович
* Срок: 01.12.2026 — 21.12.2026 (18 дней, 108 часов)
* Теги этапов: `pp01-stage1` … `pp01-stage5`
