# Архитектура и модель данных

> День 4 практики, 03.12.2026. Уточнения после защиты проекта — в
> [06-design-review.md](06-design-review.md).

## 1. Слои модуля

<!-- diagram: architecture -->
```mermaid
flowchart TB
    subgraph UI["Интерфейсный слой"]
        direction LR
        CLI["cli<br/>командная строка"]
        WEB["web<br/>веб-интерфейс"]
    end
    subgraph BL["Бизнес-логика"]
        direction LR
        SVC["service<br/>BackupService"]
        ARC["archiver<br/>сбор и упаковка"]
        INT["integrity<br/>SHA-256, проверка"]
        ROT["rotation<br/>правила хранения"]
        RST["restore<br/>восстановление"]
    end
    subgraph DL["Слой данных"]
        direction LR
        CFG["config<br/>JSON"]
        JRN["journal<br/>SQLite"]
        FS[("Каталог копий<br/>tar.gz + sha256")]
    end
    CLI --> SVC
    WEB --> SVC
    CLI --> CFG
    WEB --> CFG
    SVC --> ARC
    SVC --> INT
    SVC --> ROT
    SVC --> RST
    SVC --> JRN
    ARC --> FS
    INT --> FS
    RST --> FS
```

С этапа IV `web` — пакет: `app` (маршруты и действия), `views` (разметка),
`server` (HTTP-сервер).

Правила: интерфейс читает конфигурацию через `ConfigStore` и передаёт её в
`BackupService`; к SQLite и файлам копий напрямую не обращается;
модули бизнес-логики (`archiver`, `integrity`, `rotation`, `restore`) не знают
про интерфейс и журнал — их можно тестировать по отдельности.

## 2. Диаграмма классов

<!-- diagram: classes -->
```mermaid
classDiagram
    direction LR
    class CLI {
        <<module>>
        +main(argv) int
    }
    class WebApp {
        +get(path, query) Response
        +post(path, form) Response
    }
    class ConfigStore {
        +path: Path
        +load() AppConfig
        +add_source(data)
        +update_source(name, data)
        +remove_source(name)
    }
    class AppConfig {
        +backup_dir: Path
        +journal_path: Path
        +keep_last: int
        +max_age_days: int
        +sources: tuple
        +source(name) SourceConfig
    }
    class SourceConfig {
        +name: str
        +path: Path
        +include: tuple
        +exclude: tuple
        +enabled: bool
        +keep_last: int
    }
    class BackupService {
        +run(names) list
        +verify(backup_id) VerifyResult
        +rotate(names, dry_run) list
        +restore(backup_id, dest) RestoreResult
        +status() list
    }
    class Journal {
        +add_backup(record, files) int
        +get_backup(id) BackupRecord
        +list_backups(source) list
        +set_verification(id, status)
        +mark_deleted(id)
        +add_event(level, action, message)
        +add_events(events, action)
        +list_events(limit) list
        +list_files(id) list
    }
    class archiver {
        <<module>>
        +collect_files(source, max_size) CollectResult
        +create_archive(source, files, dest, created_at) ArchiveResult
    }
    class integrity {
        <<module>>
        +sha256_file(path) str
        +write_sidecar(archive, digest)
        +verify_archive(archive, expected) VerifyResult
    }
    class rotation {
        <<module>>
        +select_expired(backups, keep_last, max_age, now) list
    }
    class restore {
        <<module>>
        +restore_archive(archive, dest, overwrite) RestoreResult
    }
    CLI --> BackupService
    WebApp --> BackupService
    CLI --> ConfigStore
    WebApp --> ConfigStore
    ConfigStore ..> AppConfig : создаёт
    AppConfig *-- SourceConfig
    BackupService --> AppConfig
    BackupService --> Journal
    BackupService ..> archiver
    BackupService ..> integrity
    BackupService ..> rotation
    BackupService ..> restore
```

## 3. Модель данных

Источники копирования хранятся в конфигурационном файле (их редактирует
администратор), а в SQLite — только факты: копии, их файлы и события.

<!-- diagram: er -->
```mermaid
erDiagram
    BACKUPS ||--o{ BACKUP_FILES : "содержит"
    BACKUPS |o--o{ EVENTS : "о копии"
    BACKUPS {
        INTEGER id PK
        TEXT source
        TEXT created_at
        TEXT status "ok, partial, failed"
        TEXT archive_path
        INTEGER size_bytes
        TEXT sha256
        INTEGER files_count
        INTEGER errors_count
        INTEGER warnings_count
        INTEGER duration_ms
        TEXT verify_status "ok, corrupted, missing"
        TEXT verified_at
        TEXT deleted_at "удалена ротацией"
    }
    BACKUP_FILES {
        INTEGER id PK
        INTEGER backup_id FK
        TEXT path
        INTEGER size
        TEXT sha256
    }
    EVENTS {
        INTEGER id PK
        TEXT ts
        TEXT level "INFO, WARNING, ERROR"
        TEXT action "backup, verify, rotate, restore"
        TEXT source
        INTEGER backup_id FK
        TEXT message
    }
```

### Структура хранения копий

```
<backup_dir>/
├── journal.db
├── nginx/
│   ├── nginx-20261209-020000.tar.gz
│   └── nginx-20261209-020000.tar.gz.sha256
└── postgresql/
    └── ...
```

Внутри архива: `manifest.json` (версия формата, источник, время, список файлов
с размером, SHA-256, правами и временем изменения) и каталог `files/` с
копиями файлов в исходной структуре.

## 4. Ключевые сценарии

### 4.1. Создание копии

<!-- diagram: seq-backup -->
```mermaid
%%{init: {"sequence": {"actorMargin": 12, "width": 118, "messageMargin": 24, "boxMargin": 6, "diagramMarginX": 8, "diagramMarginY": 8, "actorFontSize": 17, "messageFontSize": 17}, "themeVariables": {"fontSize": "17px"}}}%%
sequenceDiagram
    actor A as Администратор / cron
    participant UI as CLI / Web
    participant S as BackupService
    participant AR as archiver
    participant IN as integrity
    participant J as Journal
    participant FS as Файловая система
    A->>UI: run
    UI->>S: run(names)
    loop каждый включённый источник
        S->>AR: collect_files(source)
        AR->>FS: обход каталога
        FS-->>AR: файлы и ошибки доступа
        S->>AR: create_archive(files)
        AR->>FS: запись .part и переименование
        S->>IN: sha256_file, write_sidecar
        S->>IN: verify_archive (контрольное чтение)
        S->>J: add_backup, add_event
        S->>S: ротация источника
    end
    S-->>UI: результаты
    UI-->>A: отчёт и код возврата
```

### 4.2. Проверка целостности

<!-- diagram: seq-verify -->
```mermaid
%%{init: {"sequence": {"actorMargin": 12, "width": 118, "messageMargin": 24, "boxMargin": 6, "diagramMarginX": 8, "diagramMarginY": 8, "actorFontSize": 17, "messageFontSize": 17}, "themeVariables": {"fontSize": "17px"}}}%%
sequenceDiagram
    actor A as Администратор
    participant UI as CLI / Web
    participant S as BackupService
    participant J as Journal
    participant IN as integrity
    A->>UI: verify 7
    UI->>S: verify(7)
    S->>J: get_backup(7)
    J-->>S: путь и SHA-256
    S->>IN: verify_archive(путь, SHA-256)
    alt архив отсутствует
        IN-->>S: missing
    else сумма не совпала или архив повреждён
        IN-->>S: corrupted и причины
    else всё совпало
        IN-->>S: ok
    end
    S->>J: set_verification, add_event
    S-->>UI: VerifyResult
    UI-->>A: результат и код возврата
```

### 4.3. Восстановление

<!-- diagram: seq-restore -->
```mermaid
%%{init: {"sequence": {"actorMargin": 12, "width": 118, "messageMargin": 24, "boxMargin": 6, "diagramMarginX": 8, "diagramMarginY": 8, "actorFontSize": 17, "messageFontSize": 17}, "themeVariables": {"fontSize": "17px"}}}%%
sequenceDiagram
    actor A as Администратор
    participant UI as CLI / Web
    participant S as BackupService
    participant IN as integrity
    participant R as restore
    participant FS as Каталог назначения
    A->>UI: restore 7 в каталог
    UI->>S: restore(7, каталог)
    S->>IN: verify_archive
    alt копия повреждена
        S-->>UI: восстановление запрещено
    else копия исправна
        S->>R: restore_archive
        loop каждый файл манифеста
            R->>R: путь внутри каталога?
            R->>FS: запись файла
        end
        R-->>S: восстановлено и пропущено
        S-->>UI: RestoreResult
    end
    UI-->>A: отчёт
```

## 5. Жизненный цикл копии

<!-- diagram: backup-states -->
```mermaid
stateDiagram-v2
    state "Создаётся" as NEW
    state "ok" as OK
    state "partial" as PART
    state "failed" as FAIL
    state "повреждена" as BAD
    state "удалена ротацией" as DEL
    [*] --> NEW
    NEW --> OK : все файлы скопированы
    NEW --> PART : были ошибки доступа
    NEW --> FAIL : источник недоступен или пуст
    OK --> BAD : verify не прошла
    PART --> BAD : verify не прошла
    OK --> DEL : ротация
    PART --> DEL : ротация
    BAD --> DEL : ротация
    FAIL --> [*]
    DEL --> [*]
```

## 6. Размещение

<!-- diagram: deployment -->
```mermaid
%%{init: {"flowchart": {"wrappingWidth": 300, "nodeSpacing": 30, "rankSpacing": 45}}}%%
flowchart TB
    ADMIN(["Администратор"])
    ZBX["Zabbix"]
    subgraph HOST["Сервер с сервисами (web-01, app-01, db-01)"]
        TIMER["systemd timer / cron<br/>ежедневно в 02:00"]
        APP["confbackup"]
        CFG[/"config.json"/]
        SRC[/"конфигурации<br/>сервисов"/]
        TIMER --> APP
        APP --> CFG
        SRC -->|только чтение| APP
    end
    STORE[("backup-01:/srv/backups<br/>(смонтирован в /mnt/backups)<br/>архивы и journal.db")]
    APP --> STORE
    ADMIN -->|CLI по SSH, веб на 127.0.0.1| APP
    ZBX -->|"status --json"| APP
```
