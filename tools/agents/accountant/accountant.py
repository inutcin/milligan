#!/usr/bin/env python3
"""Учёт трат, пополнений и переводов агента accountant.

Хранилище: stores/agents/accountant/
  expenses/ACCOUNTS.md, expenses/YYYY-MM/YYYY-MM-DD.md
  incomes/ACCOUNTS.md,  incomes/YYYY-MM/YYYY-MM-DD.md
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

MONTH_RE = re.compile(r"^\d{4}-\d{2}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
AMOUNT_RE = re.compile(r"^\d+\.\d{2}$")
SEPARATOR_RE = re.compile(r"^:?-{2,}:?$")
EXTERNAL = "внешний"
INCOME_TYPES = ("пополнение", "перевод")

EXPENSE_HEADER = [
    "Дата траты",
    "Тип траты",
    "Счет списания",
    "Счет зачисления",
    "Сумма",
    "Комментарий",
]
INCOME_HEADER = [
    "Дата",
    "Тип операции",
    "Счет списания",
    "Счет зачисления",
    "Сумма",
    "Комментарий",
]


@dataclass
class Account:
    name: str
    code: str
    description: str


@dataclass
class Expense:
    date: str
    kind: str
    source: str
    target: str
    amount: Decimal
    comment: str
    origin: str


@dataclass
class Income:
    date: str
    kind: str
    source: str
    target: str
    amount: Decimal
    comment: str
    origin: str


class Store:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.expenses_dir = root / "expenses"
        self.incomes_dir = root / "incomes"

    def accounts(self, kind: str) -> list[Account]:
        path = (self.expenses_dir if kind == "expenses" else self.incomes_dir) / "ACCOUNTS.md"
        if not path.is_file():
            raise ValueError(f"не найден справочник счетов: {path}")
        accounts: list[Account] = []
        seen_names: set[str] = set()
        seen_codes: set[str] = set()
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = line.strip()
            if not stripped.startswith("|"):
                continue
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if len(cells) < 3:
                continue
            if cells[0] == "Счет" or SEPARATOR_RE.match(cells[0]):
                continue
            name, code, description = cells[0], cells[1], " | ".join(cells[2:])
            if not name or not code:
                raise ValueError(f"{path}:{line_no}: пустое имя или код счета")
            if name in seen_names:
                raise ValueError(f"{path}:{line_no}: повторяется счет «{name}»")
            if code in seen_codes:
                raise ValueError(f"{path}:{line_no}: повторяется код «{code}»")
            seen_names.add(name)
            seen_codes.add(code)
            accounts.append(Account(name=name, code=code, description=description))
        if not accounts:
            raise ValueError(f"справочник счетов пуст: {path}")
        return accounts

    def parse_ledger(self, kind: str) -> tuple[list[Expense] | list[Income], list[str], list[str]]:
        """Вернуть записи, порядок имен резервных счетов и список ошибок."""
        if kind == "expenses":
            accounts_dir = self.expenses_dir
            expense_accounts = {a.name for a in self.accounts("expenses")}
            reserve_accounts = {a.name for a in self.accounts("incomes")}
            expected_header = EXPENSE_HEADER
        else:
            accounts_dir = self.incomes_dir
            expense_accounts = set()
            reserve_accounts = {a.name for a in self.accounts("incomes")}
            expected_header = INCOME_HEADER

        records: list[Expense] | list[Income] = []
        errors: list[str] = []
        if not accounts_dir.is_dir():
            return records, sorted(reserve_accounts), errors

        for month_dir in sorted(accounts_dir.iterdir()):
            if not month_dir.is_dir() or month_dir.name == "__pycache__":
                continue
            if not MONTH_RE.match(month_dir.name):
                errors.append(f"{month_dir}: каталог не соответствует формату ГГГГ-ММ")
                continue
            for path in sorted(month_dir.iterdir()):
                if not path.is_file() or path.suffix != ".md":
                    continue
                rel = path.relative_to(self.root)
                if not DATE_RE.match(path.stem):
                    errors.append(f"{rel}: имя файла не соответствует ГГГГ-ММ-ДД.md")
                    continue
                file_date = path.stem
                try:
                    parsed_date = date.fromisoformat(file_date)
                except ValueError:
                    errors.append(f"{rel}: некорректная дата в имени файла")
                    continue
                if parsed_date.strftime("%Y-%m") != month_dir.name:
                    errors.append(f"{rel}: месяц файла не совпадает с каталогом")
                self._parse_ledger_file(
                    path,
                    rel,
                    kind,
                    file_date,
                    expected_header,
                    expense_accounts,
                    reserve_accounts,
                    records,
                    errors,
                )
        return records, sorted(reserve_accounts), errors

    def _parse_ledger_file(
        self,
        path: Path,
        rel: Path,
        kind: str,
        file_date: str,
        expected_header: list[str],
        expense_accounts: set[str],
        reserve_accounts: set[str],
        records: list[Expense] | list[Income],
        errors: list[str],
    ) -> None:
        lines = path.read_text(encoding="utf-8").splitlines()
        header_seen = False
        for line_no, line in enumerate(lines, start=1):
            where = f"{rel}:{line_no}"
            stripped = line.strip()
            if not stripped.startswith("|"):
                continue
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if not header_seen:
                if cells != expected_header:
                    errors.append(f"{where}: неверная шапка таблицы")
                header_seen = True
                continue
            if all(SEPARATOR_RE.match(c) for c in cells if c) or all(
                not c or SEPARATOR_RE.match(c) for c in cells
            ):
                continue
            if len(cells) != 6:
                errors.append(f"{where}: ожидается 6 колонок, найдено {len(cells)}")
                continue
            row_date, row_kind, source, target, raw_amount, comment = cells
            row_errors: list[str] = []
            if not DATE_RE.match(row_date):
                row_errors.append(f"некорректная дата «{row_date}»")
            else:
                try:
                    date.fromisoformat(row_date)
                except ValueError:
                    row_errors.append(f"некорректная дата «{row_date}»")
            if row_date != file_date:
                row_errors.append(f"дата строки «{row_date}» не совпадает с датой файла «{file_date}»")
            amount = Decimal(0)
            if not AMOUNT_RE.match(raw_amount):
                row_errors.append(
                    f"сумма «{raw_amount}» должна быть в формате 1234.50"
                )
            else:
                try:
                    amount = Decimal(raw_amount)
                except InvalidOperation:
                    row_errors.append(f"некорректная сумма «{raw_amount}»")
            if not row_errors and amount <= 0:
                row_errors.append("сумма должна быть больше нуля")

            if kind == "expenses":
                if not row_kind:
                    row_errors.append("пустой тип траты")
                if source not in reserve_accounts:
                    row_errors.append(f"неизвестный счет списания «{source}»")
                if target not in expense_accounts:
                    row_errors.append(f"неизвестный счет зачисления «{target}»")
            else:
                if row_kind not in INCOME_TYPES:
                    row_errors.append(
                        f"тип операции «{row_kind}» должен быть «пополнение» или «перевод»"
                    )
                if row_kind == "пополнение":
                    if source != EXTERNAL:
                        row_errors.append(
                            f"для пополнения счет списания должен быть «{EXTERNAL}»"
                        )
                    if target not in reserve_accounts:
                        row_errors.append(f"неизвестный счет зачисления «{target}»")
                elif row_kind == "перевод":
                    if source not in reserve_accounts:
                        row_errors.append(f"неизвестный счет списания «{source}»")
                    if target not in reserve_accounts:
                        row_errors.append(f"неизвестный счет зачисления «{target}»")
                    if source == target:
                        row_errors.append("счет списания и зачисления перевода совпадают")

            if row_errors:
                for error in row_errors:
                    errors.append(f"{where}: {error}")
                continue

            if kind == "expenses":
                records.append(
                    Expense(row_date, row_kind, source, target, amount, comment, str(rel))
                )
            else:
                records.append(
                    Income(row_date, row_kind, source, target, amount, comment, str(rel))
                )


def money(value: Decimal) -> str:
    return f"{value:.2f}"


def resolve_store(args: argparse.Namespace) -> Store:
    if args.store:
        return Store(Path(args.store))
    repo_root = Path(__file__).resolve().parents[3]
    return Store(repo_root / "stores" / "agents" / "accountant")


def in_period(record_date: str, month: str | None) -> bool:
    return month is None or record_date.startswith(month + "-")


def validate_store(store: Store) -> tuple[list[Expense], list[Income], list[str], list[Account], list[Account]]:
    errors: list[str] = []
    try:
        expense_accounts = store.accounts("expenses")
        income_accounts = store.accounts("incomes")
    except ValueError as exc:
        return [], [], [str(exc)], [], []
    expenses, _, expense_errors = store.parse_ledger("expenses")
    incomes, _, income_errors = store.parse_ledger("incomes")
    errors.extend(expense_errors)
    errors.extend(income_errors)
    return expenses, incomes, errors, expense_accounts, income_accounts


def load_valid(store: Store) -> tuple[list[Expense], list[Income], list[Account], list[Account]]:
    expenses, incomes, errors, expense_accounts, income_accounts = validate_store(store)
    if errors:
        for error in errors:
            print(f"ОШИБКА: {error}", file=sys.stderr)
        raise SystemExit(2)
    return expenses, incomes, expense_accounts, income_accounts


def cmd_validate(store: Store) -> int:
    expenses, incomes, errors, _, _ = validate_store(store)
    if errors:
        for error in errors:
            print(f"ОШИБКА: {error}", file=sys.stderr)
        print(f"Найдено ошибок: {len(errors)}", file=sys.stderr)
        return 1
    print(f"OK: трат — {len(expenses)}, операций поступлений — {len(incomes)}")
    return 0


def cmd_summary(args: argparse.Namespace) -> int:
    store = resolve_store(args)
    expenses, incomes, expense_accounts, income_accounts = load_valid(store)
    filtered_expenses = [e for e in expenses if in_period(e.date, args.month)]
    filtered_incomes = [i for i in incomes if in_period(i.date, args.month)]

    by_expense_account = {a.name: Decimal(0) for a in expense_accounts}
    by_source_account = {a.name: Decimal(0) for a in income_accounts}
    for expense in filtered_expenses:
        by_expense_account[expense.target] += expense.amount
        by_source_account[expense.source] += expense.amount

    replenishments = sum(
        (i.amount for i in filtered_incomes if i.kind == "пополнение"), Decimal(0)
    )
    transfers = sum(
        (i.amount for i in filtered_incomes if i.kind == "перевод"), Decimal(0)
    )
    total_expenses = sum((e.amount for e in filtered_expenses), Decimal(0))

    if args.format == "json":
        data = {
            "period": args.month or "all",
            "expenses_by_expense_account": {
                name: money(value) for name, value in by_expense_account.items()
            },
            "expenses_by_source_account": {
                name: money(value) for name, value in by_source_account.items()
            },
            "total_expenses": money(total_expenses),
            "replenishments": money(replenishments),
            "transfers": money(transfers),
            "income_operations": len(filtered_incomes),
        }
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    period = args.month or "за всё время"
    print(f"# Сводка за {period}\n")
    print("## Траты по счетам трат\n")
    print("| Счет | Сумма |")
    print("|---|---|")
    for name, value in by_expense_account.items():
        print(f"| {name} | {money(value)} |")
    print(f"| **Итого** | **{money(total_expenses)}** |\n")
    print("## Траты по счетам списания\n")
    print("| Счет | Сумма |")
    print("|---|---|")
    for name, value in by_source_account.items():
        print(f"| {name} | {money(value)} |")
    print(f"| **Итого** | **{money(total_expenses)}** |\n")
    print("## Поступления и переводы\n")
    print(f"- Пополнения: {money(replenishments)}")
    print(f"- Переводы: {money(transfers)}")
    print(f"- Всего операций: {len(filtered_incomes)}")
    return 0


def cmd_balances(args: argparse.Namespace) -> int:
    store = resolve_store(args)
    expenses, incomes, _, income_accounts = load_valid(store)
    as_of = args.as_of
    if as_of is not None:
        try:
            date.fromisoformat(as_of)
        except ValueError:
            print(f"ОШИБКА: некорректная дата --as-of «{as_of}»", file=sys.stderr)
            return 2

    def within(record_date: str) -> bool:
        return as_of is None or record_date <= as_of

    rows = {}
    for account in income_accounts:
        rows[account.name] = {
            "replenishments": Decimal(0),
            "transfer_net": Decimal(0),
            "expenses": Decimal(0),
        }

    for income in incomes:
        if not within(income.date):
            continue
        if income.kind == "пополнение":
            rows[income.target]["replenishments"] += income.amount
        elif income.kind == "перевод":
            rows[income.source]["transfer_net"] -= income.amount
            rows[income.target]["transfer_net"] += income.amount
    for expense in expenses:
        if not within(expense.date):
            continue
        rows[expense.source]["expenses"] += expense.amount

    balances = {
        name: {
            key: value
            for key, value in {
                **data,
                "balance": data["replenishments"]
                + data["transfer_net"]
                - data["expenses"],
            }.items()
        }
        for name, data in rows.items()
    }

    if args.format == "json":
        data = {
            "as_of": as_of or "all",
            "balances": {
                name: {key: money(value) for key, value in values.items()}
                for name, values in balances.items()
            },
        }
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    title = f"на {as_of}" if as_of else "за всё время"
    print(f"# Остатки резервов ({title})\n")
    print("| Счет | Пополнения | Переводы (сальдо) | Траты | Остаток |")
    print("|---|---|---|---|---|")
    totals = {
        "replenishments": Decimal(0),
        "transfer_net": Decimal(0),
        "expenses": Decimal(0),
        "balance": Decimal(0),
    }
    for name, values in balances.items():
        for key in totals:
            totals[key] += values[key]
        print(
            f"| {name} | {money(values['replenishments'])} | "
            f"{money(values['transfer_net'])} | {money(values['expenses'])} | "
            f"{money(values['balance'])} |"
        )
    print(
        f"| **Итого** | **{money(totals['replenishments'])}** | "
        f"**{money(totals['transfer_net'])}** | **{money(totals['expenses'])}** | "
        f"**{money(totals['balance'])}** |"
    )
    return 0


def cmd_expenses(args: argparse.Namespace) -> int:
    store = resolve_store(args)
    expenses, _, _, _ = load_valid(store)
    selected = [e for e in expenses if in_period(e.date, args.month)]
    if args.format == "json":
        print(
            json.dumps(
                [
                    {
                        "date": e.date,
                        "type": e.kind,
                        "source": e.source,
                        "target": e.target,
                        "amount": money(e.amount),
                        "comment": e.comment,
                        "origin": e.origin,
                    }
                    for e in selected
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    period = args.month or "за всё время"
    print(f"# Траты ({period})\n")
    print("| Дата траты | Тип траты | Счет списания | Счет зачисления | Сумма | Комментарий |")
    print("|---|---|---|---|---|---|")
    for e in selected:
        print(
            f"| {e.date} | {e.kind} | {e.source} | {e.target} | "
            f"{money(e.amount)} | {e.comment} |"
        )
    total = sum((e.amount for e in selected), Decimal(0))
    print(f"\nИтого: {money(total)} ({len(selected)} записей)")
    return 0


def cmd_incomes(args: argparse.Namespace) -> int:
    store = resolve_store(args)
    _, incomes, _, _ = load_valid(store)
    selected = [i for i in incomes if in_period(i.date, args.month)]
    if args.format == "json":
        print(
            json.dumps(
                [
                    {
                        "date": i.date,
                        "type": i.kind,
                        "source": i.source,
                        "target": i.target,
                        "amount": money(i.amount),
                        "comment": i.comment,
                        "origin": i.origin,
                    }
                    for i in selected
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    period = args.month or "за всё время"
    print(f"# Поступления и переводы ({period})\n")
    print("| Дата | Тип операции | Счет списания | Счет зачисления | Сумма | Комментарий |")
    print("|---|---|---|---|---|---|")
    for i in selected:
        print(
            f"| {i.date} | {i.kind} | {i.source} | {i.target} | "
            f"{money(i.amount)} | {i.comment} |"
        )
    replenishments = sum(
        (i.amount for i in selected if i.kind == "пополнение"), Decimal(0)
    )
    transfers = sum((i.amount for i in selected if i.kind == "перевод"), Decimal(0))
    print(
        f"\nПополнения: {money(replenishments)}, переводы: {money(transfers)} "
        f"({len(selected)} записей)"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Учёт трат, пополнений и переводов")
    parser.add_argument(
        "--store",
        help="путь к хранилищу (по умолчанию stores/agents/accountant)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate", help="проверить справочники и журналы")
    validate.set_defaults(func=cmd_validate)

    summary = subparsers.add_parser("summary", help="итоги за месяц или за всё время")
    summary.add_argument("--month", help="месяц в формате ГГГГ-ММ")
    summary.add_argument("--format", choices=("markdown", "json"), default="markdown")
    summary.set_defaults(func=cmd_summary)

    balances = subparsers.add_parser("balances", help="остатки резервных счетов")
    balances.add_argument("--as-of", help="дата на конец дня в формате ГГГГ-ММ-ДД")
    balances.add_argument("--format", choices=("markdown", "json"), default="markdown")
    balances.set_defaults(func=cmd_balances)

    expenses = subparsers.add_parser("expenses", help="детализация трат")
    expenses.add_argument("--month", help="месяц в формате ГГГГ-ММ")
    expenses.add_argument("--format", choices=("markdown", "json"), default="markdown")
    expenses.set_defaults(func=cmd_expenses)

    incomes = subparsers.add_parser("incomes", help="детализация поступлений и переводов")
    incomes.add_argument("--month", help="месяц в формате ГГГГ-ММ")
    incomes.add_argument("--format", choices=("markdown", "json"), default="markdown")
    incomes.set_defaults(func=cmd_incomes)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "validate":
        store = resolve_store(args)
        return cmd_validate(store)

    month = getattr(args, "month", None)
    if month is not None and not MONTH_RE.match(month):
        print("ОШИБКА: --month должен быть в формате ГГГГ-ММ", file=sys.stderr)
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
