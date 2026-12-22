"""Приёмочные тесты «чёрным ящиком»: только командная строка и HTTP.

Каждый тест-кейс работает в своём временном каталоге с копией testdata/.

    python tests/acceptance/run.py                          # прогнать все
    python tests/acceptance/run.py --report docs/09-test-cases.md
    python tests/acceptance/run.py --command confbackup     # установленный модуль

Код возврата 1, если хотя бы один тест не пройден.
"""

from __future__ import annotations

import argparse
import base64
import filecmp
import json
import os
import platform
import re
import shlex
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ("nginx", "postgresql", "redis", "portal")


@dataclass
class Case:
    case_id: str
    kind: str  # smoke или regression
    title: str
    covers: str
    precondition: str
    steps: str
    expected: str
    run: Callable[[Stand], str]


CASES: list[Case] = []


def case(case_id: str, kind: str, title: str, covers: str, precondition: str, steps: str,
         expected: str):
    def register(function):
        CASES.append(Case(case_id, kind, title, covers, precondition, steps, expected, function))
        return function

    return register


def check(condition: object, message: str) -> None:
    if not condition:
        raise AssertionError(message)


class Stand:
    """Тестовый стенд: копия testdata/ и своя конфигурация."""

    def __init__(self, directory: Path, command: list[str]):
        self.dir = directory
        self.command = command
        self.services = directory / "services"
        shutil.copytree(ROOT / "testdata" / "services", self.services, symlinks=True)
        self.backups = directory / "backups"
        self.config_path = directory / "config.json"
        self.config = {
            "backup_dir": "backups",
            "log_file": "confbackup.log",
            "rotation": {"keep_last": 5},
            "allowed_source_roots": ["."],
            "sources": [
                {"name": name, "path": f"services/{name}", "exclude": ["*.bak"]}
                for name in SOURCES
            ],
        }
        self.save()
        self.env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}

    def save(self) -> None:
        self.config_path.write_text(json.dumps(self.config, indent=2), encoding="utf-8")

    def cli(self, *args: str) -> tuple[int, str]:
        process = subprocess.run(
            [*self.command, "--config", str(self.config_path), *args],
            capture_output=True, text=True, env=self.env, cwd=self.dir, timeout=120,
        )
        output = process.stdout + process.stderr
        check("Traceback" not in output, f"трассировка в выводе: {output[-300:]}")
        return process.returncode, output

    def archives(self, source: str) -> list[Path]:
        return sorted((self.backups / source).glob("*.tar.gz"))

    def copies(self, source: str) -> list[int]:
        code, output = self.cli("list", "-s", source)
        check(code == 0, output)
        return [int(n) for n in re.findall(r"^\s*(\d+)\s+" + source, output, re.M)]


# --- тест-кейсы ----------------------------------------------------------------


@case("TC-01", "smoke", "Создание копии всех источников", "AC-1, FR-02, FR-03, NFR-02",
      "4 источника тестового контура, копий нет", "`run`, затем `list`",
      "Код 0; для каждого источника архив и `.sha256` с правами 600; 4 копии в списке")
def create_backups(stand: Stand) -> str:
    code, output = stand.cli("run")
    check(code == 0, output)
    for source in SOURCES:
        archives = stand.archives(source)
        check(len(archives) == 1, f"{source}: архивов {len(archives)}")
        for path in (archives[0], Path(f"{archives[0]}.sha256")):
            mode = stat.S_IMODE(path.stat().st_mode)
            check(mode == 0o600, f"{path.name}: права {oct(mode)}")
    code, listing = stand.cli("list")
    check(code == 0 and len(re.findall(r"успешно", listing)) == 4, listing)
    return "Код 0, созданы 4 архива и 4 файла `.sha256` с правами 600, в списке 4 копии"


@case("TC-02", "smoke", "Контрольные суммы совпадают", "AC-2, FR-04, FR-05",
      "Есть копии всех источников", "`verify`; `sha256sum -c` в каталоге каждого источника",
      "Код 0, у всех копий «совпадают»; `sha256sum` отвечает OK")
def checksums_match(stand: Stand) -> str:
    stand.cli("run")
    code, output = stand.cli("verify")
    check(code == 0 and output.count("контрольные суммы совпадают") == 4, output)
    for source in SOURCES:
        directory = stand.backups / source
        sums = [p.name for p in directory.glob("*.sha256")]
        result = subprocess.run(["sha256sum", "-c", *sums], cwd=directory, capture_output=True)
        check(result.returncode == 0, f"sha256sum -c: {result.stdout!r}")
    return "Код 0, 4 копии проверены; `sha256sum -c` — OK для всех архивов"


@case("TC-03", "regression", "Изменение одного байта архива обнаруживается", "AC-2",
      "Есть копия источника nginx",
      "Инвертировать по очереди первый, средний и последний байт архива; после каждого `verify 1`",
      "Во всех трёх случаях код 1 и «повреждена»; после возврата байта — код 0")
def single_byte_change(stand: Stand) -> str:
    stand.cli("run", "-s", "nginx")
    archive = stand.archives("nginx")[0]
    original = archive.read_bytes()
    positions = (0, len(original) // 2, len(original) - 1)
    for position in positions:
        damaged = bytearray(original)
        damaged[position] ^= 0xFF
        archive.write_bytes(bytes(damaged))
        code, output = stand.cli("verify", "1")
        check(code == 1 and "повреждена" in output, f"байт {position}: код {code}\n{output}")
    archive.write_bytes(original)
    code, output = stand.cli("verify", "1")
    check(code == 0, output)
    return f"Изменения байтов {', '.join(map(str, positions))} из {len(original)} обнаружены"


@case("TC-04", "smoke", "Ошибка доступа к файлу фиксируется", "AC-3, FR-08",
      "Файл `pg_hba.conf` без права чтения (`chmod 000`), пользователь не root",
      "`run -s postgresql`; `log --level ERROR`",
      "Код 1, копия «частично», остальные файлы в копии; ERROR в журнале и в файле лога")
def access_error(stand: Stand) -> str:
    check(os.geteuid() != 0, "тест нужно запускать не от root")
    target = stand.services / "postgresql" / "pg_hba.conf"
    target.chmod(0)
    try:
        code, output = stand.cli("run", "-s", "postgresql")
    finally:
        target.chmod(0o644)
    check(code == 1 and "[ЧАСТИЧНО]" in output and "pg_hba.conf: Нет доступа" in output, output)
    check("файлов: 2" in output, output)
    _, journal = stand.cli("log", "--level", "ERROR")
    check("pg_hba.conf" in journal, journal)
    log_text = (stand.dir / "confbackup.log").read_text(encoding="utf-8")
    check(re.search(r"ERROR\s+backup \[postgresql\] pg_hba.conf", log_text), log_text)
    return "Код 1, копия «частично» с 2 файлами; ошибка есть в `log` и в файле лога"


@case("TC-05", "regression", "Пустой и отсутствующий источник не вытесняют копии",
      "FR-08, ТЗ 4.2.2", "`keep_last = 1`, есть копия redis",
      "Удалить файлы источника, `run -s redis`; затем удалить каталог и повторить",
      "Оба раза «ошибка» и код 1, новый архив не создаётся, прежняя копия цела")
def empty_and_missing_source(stand: Stand) -> str:
    stand.config["rotation"]["keep_last"] = 1
    stand.save()
    stand.cli("run", "-s", "redis")
    (stand.services / "redis" / "redis.conf").unlink()
    for attempt in ("пустой", "отсутствует"):
        code, output = stand.cli("run", "-s", "redis")
        check(code == 1 and "копия не создана" in output, f"{attempt}: {output}")
        check(len(stand.archives("redis")) == 1, f"{attempt}: архивы изменились")
        if attempt == "пустой":
            (stand.services / "redis").rmdir()
    code, output = stand.cli("verify", "1")
    check(code == 0, output)
    return "Оба запуска — «копия не создана», код 1; прежняя копия №1 проходит проверку"


@case("TC-06", "smoke", "Ротация и граничные значения `keep_last`", "AC-4, FR-07, FR-12",
      "Источник redis", "`keep_last` = 0, 1, 3; серии запусков; `rotate --dry-run`",
      "0 — ошибка настроек (код 2); 1 — остаётся 1 копия; 3 после 5 запусков — 3; "
      "`--dry-run` только показывает")
def rotation(stand: Stand) -> str:
    stand.config["rotation"]["keep_last"] = 0
    stand.save()
    code, output = stand.cli("run", "-s", "redis")
    check(code == 2 and "keep_last" in output, f"keep_last=0: код {code}: {output}")
    results = []
    for keep, runs in ((1, 3), (3, 5)):
        stand.config["rotation"]["keep_last"] = keep
        stand.save()
        for _ in range(runs):
            check(stand.cli("run", "-s", "redis")[0] == 0, "run")
        left = stand.copies("redis")
        check(len(left) == keep == len(stand.archives("redis")), f"keep_last={keep}: {left}")
        results.append(f"`keep_last={keep}` после {runs} запусков — {len(left)}")
    stand.config["rotation"]["keep_last"] = 2
    stand.save()
    code, output = stand.cli("rotate", "-s", "redis", "--dry-run")
    check(output.count("Будет удалена") == 1 and len(stand.copies("redis")) == 3, output)
    return "`keep_last=0` — код 2; " + "; ".join(results) + "; `--dry-run` ничего не удалил"


@case("TC-07", "regression", "Маски и граница размера файла", "FR-01",
      "Отдельный источник, `max_file_size_mb = 1`, `include: *.conf`, `exclude: *.bak`",
      "Файлы: 1 048 576 и 1 048 577 байт, `a.conf`, `a.conf.bak`, `notes.txt`; `run`, `show`",
      "В копии `a.conf` и файл ровно 1 МиБ; файл на 1 байт больше пропущен с предупреждением")
def masks_and_size(stand: Stand) -> str:
    source = stand.dir / "masks"
    source.mkdir()
    (source / "exact.conf").write_bytes(b"x" * 1048576)
    (source / "over.conf").write_bytes(b"x" * 1048577)
    for name in ("a.conf", "a.conf.bak", "notes.txt"):
        (source / name).write_text("k=v\n")
    stand.config.update(max_file_size_mb=1, sources=[
        {"name": "masks", "path": "masks", "include": ["*.conf"], "exclude": ["*.bak"]}])
    stand.save()
    code, output = stand.cli("run")
    check(code == 0 and "over.conf: Файл больше" in output, output)
    _, files = stand.cli("show", "1")
    names = set(re.findall(r"^\s+[0-9a-f]{12}\s+.*?\s(\S+)$", files, re.M))
    check(names == {"a.conf", "exact.conf"}, f"в копии: {names}")
    return "В копии `a.conf` и `exact.conf` (1 МиБ); `over.conf` пропущен с предупреждением"


@case("TC-08", "smoke", "Восстановление из копии", "AC-6, FR-09",
      "Есть копия nginx",
      "`restore 1 --dest R`; повтор; изменить файл и `--force`; исказить архив и восстановить",
      "Файлы совпадают побайтно; без `--force` не перезаписываются; повреждённая копия не "
      "восстанавливается")
def restore(stand: Stand) -> str:
    stand.cli("run", "-s", "nginx")
    target = stand.dir / "restored"
    code, output = stand.cli("restore", "1", "--dest", str(target))
    check(code == 0, output)
    source = stand.services / "nginx"
    expected = sorted(p.relative_to(source).as_posix() for p in source.rglob("*")
                      if p.is_file() and p.suffix != ".bak")
    actual = sorted(p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file())
    check(expected == actual, f"{expected} != {actual}")
    for name in expected:
        check(filecmp.cmp(source / name, target / name, shallow=False), f"отличается {name}")
    (target / "nginx.conf").write_text("changed\n")
    _, output = stand.cli("restore", "1", "--dest", str(target))
    check("Пропущено" in output and (target / "nginx.conf").read_text() == "changed\n", output)
    stand.cli("restore", "1", "--dest", str(target), "--force")
    check(filecmp.cmp(source / "nginx.conf", target / "nginx.conf", shallow=False), "--force")
    archive = stand.archives("nginx")[0]
    archive.write_bytes(archive.read_bytes()[:-10])
    empty = stand.dir / "from-damaged"
    code, output = stand.cli("restore", "1", "--dest", str(empty))
    check(code == 1 and not empty.exists(), output)
    return (f"{len(expected)} файлов совпали побайтно; без `--force` пропущены; "
            "из повреждённой копии не восстановлено ничего (код 1)")


@case("TC-09", "regression", "Новый источник без изменения кода и статус для мониторинга",
      "AC-5, FR-11", "Конфигурация тестового стенда",
      "Добавить источник в конфигурацию; `run`; `status --json`; сделать файл нечитаемым, "
      "повторить",
      "Источник копируется; сначала `state: ok`, код 0; после ошибки `problem`, код 1")
def new_source_and_status(stand: Stand) -> str:
    check(os.geteuid() != 0, "тест нужно запускать не от root")
    extra = stand.dir / "extra"
    extra.mkdir()
    (extra / "app.ini").write_text("[app]\nport = 8000\n")
    stand.config["sources"].append({"name": "extra", "path": "extra"})
    stand.save()
    code, output = stand.cli("run")
    check(code == 0 and "extra" in output, output)
    code, output = stand.cli("status", "--json")
    report = json.loads(output)
    check(code == 0 and report["state"] == "ok" and len(report["sources"]) == 5, output)
    (extra / "app.ini").chmod(0)
    try:
        stand.cli("run", "-s", "extra")
    finally:
        (extra / "app.ini").chmod(0o644)
    code, output = stand.cli("status", "--json")
    report = json.loads(output)
    check(code == 1 and report["state"] == "problem" and report["problems"] == 1, output)
    return "Источник `extra` скопирован; статус `ok`/0, после ошибки `problem`/1"


@case("TC-10", "regression", "Параллельный запуск и прерывание копирования",
      "NFR-03, ТЗ 4.2.1, 4.2.4", "Источник из 40 файлов по 1 МиБ случайных данных",
      "Запустить `run`, во время записи — второй `run`; первый прервать `kill -9`; `run` снова",
      "Второй запуск отклонён; нет архива с рабочим именем от прерванного запуска; "
      "временный файл удаляется следующим запуском")
def interrupted_run(stand: Stand) -> str:
    big = stand.dir / "big"
    big.mkdir()
    for index in range(40):
        (big / f"data{index:02}.conf").write_bytes(os.urandom(1048576))
    stand.config.update(sources=[{"name": "big", "path": "big"}])
    stand.save()
    first = subprocess.Popen(
        [*stand.command, "--config", str(stand.config_path), "run"],
        env=stand.env, cwd=stand.dir, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 30
        while not list((stand.backups / "big").glob("*.part")):
            check(time.monotonic() < deadline and first.poll() is None,
                  "временный файл не появился")
            time.sleep(0.01)
        code, output = stand.cli("run")
        check(code == 1 and "уже выполняется" in output, f"второй запуск: {code}: {output}")
        first.send_signal(signal.SIGKILL)
    finally:
        first.kill()
        first.wait()
    check(not stand.archives("big"), "остался архив от прерванного запуска")
    time.sleep(1.1)  # чтобы имя новой копии отличалось от прерванной
    code, output = stand.cli("run")
    check(code == 0 and len(stand.archives("big")) == 1, output)
    leftovers = [p.name for p in (stand.backups / "big").glob("*.part")]
    check(not leftovers, f"остался временный файл: {leftovers}")
    return ("Второй запуск отклонён; после `kill -9` архива нет; следующий запуск успешен, "
            "временные файлы удалены")


@case("TC-11", "regression", "Веб-интерфейс: доступ и проверка ввода", "FR-10, ТЗ 4.3",
      "Веб запущен с `CONFBACKUP_WEB_PASSWORD`",
      "GET без пароля и с паролем; POST без CSRF; добавить источник `/etc` и с именем `../x`; "
      "добавить верный источник",
      "401 / 200; 403; 400 с объяснением; 303 и источник в конфигурации")
def web_access(stand: Stand) -> str:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = subprocess.Popen(
        [*stand.command, "--config", str(stand.config_path), "web", "--port", str(port)],
        env={**stand.env, "CONFBACKUP_WEB_PASSWORD": "test-password"}, cwd=stand.dir,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    auth = "Basic " + base64.b64encode(b"admin:test-password").decode()

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)

    def http(path: str, data: dict | None = None, authorize: bool = True) -> tuple[int, str]:
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        request = urllib.request.Request(base + path, data=body)
        if authorize:
            request.add_header("Authorization", auth)
        try:
            with opener.open(request, timeout=10) as response:
                return response.status, response.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()

    try:
        deadline = time.monotonic() + 10
        while True:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                check(time.monotonic() < deadline and server.poll() is None, "веб не запустился")
                time.sleep(0.05)
        check(http("/", authorize=False)[0] == 401, "без пароля не 401")
        code, page = http("/")
        check(code == 200, f"с паролем {code}")
        token = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        check(http("/run", {})[0] == 403, "POST без CSRF не отклонён")
        form = {"csrf": token, "name": "etc", "path": "/etc", "enabled": "on"}
        code, page = http("/sources", form)
        check(code == 400 and "вне разрешённых" in page, f"/etc: {code}")
        code, page = http("/sources", {**form, "name": "../x", "path": "services/redis"})
        check(code == 400, f"имя ../x: {code}")
        code, _ = http("/sources", {**form, "name": "redis2", "path": "services/redis"})
        check(code == 303, f"верный источник: {code}")
    finally:
        server.terminate()
        server.wait(timeout=10)
    config = json.loads(stand.config_path.read_text(encoding="utf-8"))
    check([s["name"] for s in config["sources"]][-1] == "redis2", "источник не сохранён")
    return "401 без пароля, 200 с паролем, 403 без CSRF, 400 для `/etc` и `../x`, 303 для верного"


@case("TC-12", "regression", "Время копирования 1000 файлов", "NFR-01",
      "Источник: 1000 файлов по 10 КиБ (≈ 10 МБ)", "`run` с замером времени; `verify`",
      "Копирование не дольше 10 с; проверка успешна")
def performance(stand: Stand) -> str:
    source = stand.dir / "many"
    for index in range(1000):
        directory = source / f"d{index // 100}"
        directory.mkdir(parents=True, exist_ok=True)
        line = f"option_{index} = value_{index}\n".encode()
        (directory / f"f{index}.conf").write_bytes((line * 500)[:10240])
    stand.config.update(sources=[{"name": "many", "path": "many"}])
    stand.save()
    started = time.perf_counter()
    code, output = stand.cli("run")
    elapsed = time.perf_counter() - started
    check(code == 0 and "файлов: 1000" in output, output)
    check(elapsed <= 10, f"{elapsed:.2f} с")
    code, output = stand.cli("verify")
    check(code == 0, output)
    return f"1000 файлов скопированы за {elapsed:.2f} с, проверка успешна".replace(".", ",", 1)


# --- запуск и протокол ----------------------------------------------------------


def run_cases(command: list[str], only: list[str]) -> list[tuple[Case, bool, str]]:
    results = []
    for item in CASES:
        if only and item.case_id not in only:
            continue
        with tempfile.TemporaryDirectory(prefix="confbackup-tc-") as directory:
            try:
                actual, passed = item.run(Stand(Path(directory), command)), True
            except AssertionError as error:
                actual, passed = str(error).strip().replace("\n", " ")[:200], False
        results.append((item, passed, actual))
        print(f"{item.case_id} {'PASS' if passed else 'FAIL'}  {item.title}: {actual}")
    return results


def write_report(path: Path, results: list[tuple[Case, bool, str]], command: list[str]) -> None:
    passed = sum(ok for _, ok, _ in results)
    revision = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True).stdout.strip() or "—"
    lines = [
        "# Тест-кейсы и протокол тестирования",
        "",
        "> Файл формируется командой "
        "`python tests/acceptance/run.py --report docs/09-test-cases.md`.",
        "> Тестирование «чёрным ящиком»: только командная строка и HTTP. "
        "План — в [08-test-plan.md](08-test-plan.md).",
        "",
        "## 1. Окружение прогона",
        "",
        f"* Дата: {datetime.now():%d.%m.%Y %H:%M}; ревизия: `{revision}`.",
        f"* ОС: {platform.freedesktop_os_release().get('PRETTY_NAME', platform.system())}; "
        f"Python {platform.python_version()}.",
        f"* Команда: `{shlex.join(portable(command))}`.",
        "",
        "## 2. Результаты",
        "",
        "| ID | Метка | Тест-кейс | Проверяет | Итог |",
        "|---|---|---|---|---|",
    ]
    for item, ok, _ in results:
        verdict = "✔ пройден" if ok else "✘ не пройден"
        lines.append(
            f"| {item.case_id} | {item.kind} | {item.title} | {item.covers} | {verdict} |"
        )
    lines += ["", f"**Пройдено {passed} из {len(results)}.**", "", "## 3. Тест-кейсы", ""]
    for item, ok, actual in results:
        lines += [
            f"### {item.case_id}. {item.title} ({item.kind})",
            "",
            "| | |",
            "|---|---|",
            f"| Предусловие | {item.precondition} |",
            f"| Шаги | {item.steps} |",
            f"| Ожидаемый результат | {item.expected} |",
            f"| Фактический результат | {actual.replace('|', '/')} |",
            f"| Итог | {'✔ пройден' if ok else '✘ не пройден'} |",
            "",
        ]
    path.write_text("\n".join(lines), encoding="utf-8")


def portable(command: list[str]) -> list[str]:
    """Команда для протокола без пути к интерпретатору на конкретной машине."""
    return ["python", *command[1:]] if command[0] == sys.executable else command


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("only", nargs="*", help="номера тест-кейсов, например TC-04")
    parser.add_argument("--report", type=Path, help="записать протокол в Markdown")
    parser.add_argument("--command", help="как запускать модуль")
    args = parser.parse_args()
    command = shlex.split(args.command) if args.command else [sys.executable, "-m", "confbackup"]
    results = run_cases(command, args.only)
    if args.report:
        write_report(args.report, results, command)
    failed = sum(not ok for _, ok, _ in results)
    print(f"Пройдено {len(results) - failed} из {len(results)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
