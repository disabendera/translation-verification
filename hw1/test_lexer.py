"""Тестовый корпус и проверки алгоритмов; только стандартная библиотека."""

from itertools import product
from pathlib import Path

from funny_lexer import (
    ASCII, KEYWORDS, OPERATORS, LexerError, alt, build_funny, cat, char,
    char_class, combine, epsilon_closure, equivalent, funny_rules, literal,
    match_token, minimize, move, opt, plus, run_dfa, star,
    step, subset_construction, tokenize,
)


def corpus():
    # (вход, полный ожидаемый список с WS/COMMENT либо позиция ошибки,
    #  отрицательный тест, пояснение)
    cases = [
        ("", [], False, "пустая строка"),
        (" \t\r\n", [("WS", " \t\r\n")], False, "все пробельные символы"),
        ("  ", [("WS", "  ")], False, "несколько пробелов"),
        ("// hi", [("COMMENT", "// hi")], False, "комментарий"),
        ("//", [("COMMENT", "//")], False, "пустой комментарий"),
        ("// @#\x00", [("COMMENT", "// @#\x00")], False, "любой ASCII, кроме LF, внутри комментария"),
        ("// hi\nfoo", [("COMMENT", "// hi"), ("WS", "\n"), ("IDENT", "foo")], False, "LF завершает комментарий"),
        ("// hi\r\n", [("COMMENT", "// hi\r"), ("WS", "\n")], False, "CR входит в комментарий по спецификации"),
    ]
    for value in ("0", "7", "42", "100"):
        cases.append((value, [("INT", value)], False, "целое число"))
    for value in ("00", "01"):
        cases.append((value, [("INT", value[0]), ("INT", value[1])], True, "не один INT: ведущий ноль"))
    for value in ("foo", "_x", "foo_bar", "_1", "functio", "iff"):
        cases.append((value, [("IDENT", value)], value in ("functio", "iff"), "идентификатор, не ключевое слово"))
    for word in KEYWORDS:
        name = word.upper()
        cases.extend([
            (word, [(name, word)], False, "ключевое слово"),
            (word + ";", [(name, word), ("OP", ";")], False, "ключевое слово перед разделителем"),
            (word + "x", [("IDENT", word + "x")], True, "более длинный IDENT побеждает keyword"),
        ])
    for op in OPERATORS:
        cases.append((op, [("OP", op)], False, "оператор из спецификации"))
    cases.extend([
        ("===", [("OP", "=="), ("OP", "=")], False, "maximal munch"),
        ("/ /", [("OP", "/"), ("WS", " "), ("OP", "/")], True, "два деления, не комментарий"),
        ("123abc", [("INT", "123"), ("IDENT", "abc")], True, "не один IDENT"),
        ("1π", 1, True, "INT, затем ошибка non-ASCII"),
        ("foo@", 3, True, "ошибка после корректного токена"),
        ("//π", 2, True, "алфавит комментария тоже ASCII"),
        ("function f(x) returns 42; // ok\n",
         [("FUNCTION", "function"), ("WS", " "), ("IDENT", "f"),
          ("OP", "("), ("IDENT", "x"), ("OP", ")"), ("WS", " "),
          ("RETURNS", "returns"), ("WS", " "), ("INT", "42"),
          ("OP", ";"), ("WS", " "), ("COMMENT", "// ok"), ("WS", "\n")],
         False, "совместная работа правил"),
    ])
    for value in ("π", "ж", "😀", "@", "#", "\x80", "\x00", "\x0b", "\x0c", "\x7f", "!", "&", "|", "'", '"', "\\"):
        cases.append((value, 0, True, "недопустимый символ / не токен"))
    return cases


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def outcome(dfa, text, include_skip=True):
    try:
        return tokenize(dfa, text, include_skip)
    except LexerError as error:
        return error.position


def nfa_label(nfa, rules, text):
    states = epsilon_closure(nfa, {nfa.start})
    for symbol in text:
        states = epsilon_closure(nfa, move(nfa, states, symbol))
    winners = [nfa.accept[s] for s in states if s in nfa.accept]
    return rules[min(winners)][:2] if winners else None


def validate_structure(dfa):
    size = len(dfa.trans)
    check(dfa.trap not in dfa.accept, "Ловушка принимающая")
    check(dfa.trans[dfa.trap] == [dfa.trap] * 128, "Ловушка не замкнута")
    check(sum(i not in dfa.accept and row == [i] * 128
              for i, row in enumerate(dfa.trans)) == 1, "Ловушка не единственная")
    reachable, stack = {dfa.start}, [dfa.start]
    while stack:
        source = stack.pop()
        check(len(dfa.trans[source]) == 128, "Неполная таблица ASCII")
        for target in dfa.trans[source]:
            check(0 <= target < size, "Несуществующая цель перехода")
            if target not in reachable:
                reachable.add(target)
                stack.append(target)
    check(len(reachable) == size, "Есть недостижимые состояния")


def check_minimal(dfa):
    # Независимый от Хопкрофта метод: таблица различимых пар.
    pairs = {(a, b) for a in range(len(dfa.trans)) for b in range(a)
             if dfa.accept.get(a) != dfa.accept.get(b)}
    changed = True
    while changed:
        changed = False
        for a in range(len(dfa.trans)):
            for b in range(a):
                if (a, b) in pairs:
                    continue
                for x, y in zip(dfa.trans[a], dfa.trans[b]):
                    if (max(x, y), min(x, y)) in pairs:
                        pairs.add((a, b))
                        changed = True
                        break
    n = len(dfa.trans)
    check(len(pairs) == n * (n - 1) // 2, "Остались эквивалентные состояния")


def algorithm_tests(nfa, dfa, minimal):
    validate_structure(dfa)
    validate_structure(minimal)
    check(equivalent(dfa, minimal), "Минимизация изменила язык или метки")
    check_minimal(minimal)
    rules = funny_rules()
    for text, _, _, _ in corpus():
        check(nfa_label(nfa, rules, text) == run_dfa(dfa, text), f"НКА != ДКА: {text!r}")
    # Короткие строки перебираются полностью, чтобы проверить ε и циклы AST.
    examples = [
        (char("a"), lambda s: s == "a"),
        (char_class("ab"), lambda s: s in ("a", "b")),
        (cat(), lambda s: s == ""),
        (alt(), lambda s: False),
        (cat(char("a"), alt(char("a"), char("b"))), lambda s: s in ("aa", "ab")),
        (star(char("a")), lambda s: all(c == "a" for c in s)),
        (plus(char("a")), lambda s: bool(s) and all(c == "a" for c in s)),
        (opt(char("a")), lambda s: s in ("", "a")),
        (star(opt(char("a"))), lambda s: all(c == "a" for c in s)),
    ]
    for node, predicate in examples:
        test_rules = [("TEST", False, node)]
        test_nfa = combine(test_rules)
        test_dfa = subset_construction(test_nfa, test_rules)
        test_min = minimize(test_dfa)
        check(equivalent(test_dfa, test_min), "Ошибка минимизации AST")
        for size in range(5):
            for chars in product("ab", repeat=size):
                text = "".join(chars)
                expected = ("TEST", False) if predicate(text) else None
                check(nfa_label(test_nfa, test_rules, text) == expected, "Ошибка Томпсона")
                check(run_dfa(test_dfa, text) == expected, "Ошибка subset")
                check(run_dfa(test_min, text) == expected, "Ошибка Хопкрофта")
    # Одинаковая длина -> первое правило; более длинное -> второе.
    priorities = [("FIRST", True, literal("a")), ("SECOND", False, plus(char("a")))]
    priority_dfa = minimize(subset_construction(combine(priorities), priorities))
    check(match_token(priority_dfa, "a") == ("FIRST", "a", True), "Ошибка first rule")
    check(match_token(priority_dfa, "aa") == ("SECOND", "aa", False), "Ошибка maximal munch")
    check(run_dfa(minimal, "00") is None, "00 нельзя принимать целиком")
    check(match_token(minimal, "1π") == ("INT", "1", False), "Не сохранён последний приём")
    check(match_token(minimal, "") is None, "Пустая строка не токен")
    # Неполный оператор после последнего приёма: надо вернуться к позиции 1.
    check(outcome(minimal, "=!") == 1, "Ошибка отката к последнему приёму")
    for symbol in ASCII:
        check(nfa_label(nfa, rules, symbol) == run_dfa(minimal, symbol), "Ошибка ASCII")
    for state in range(len(minimal.trans)):
        check(step(minimal, state, "π") == minimal.trap, "Non-ASCII не ведёт в ловушку")


def md(value):
    return "`" + repr(value).replace("|", "&#124;").replace("`", "&#96;") + "`"


def run_tests(nfa, dfa, minimal, report):
    algorithm_tests(nfa, dfa, minimal)
    cases = corpus()
    lines = ["# Отчёт о тестах HW1", "",
             "Проверяется весь список токенов, включая WS/COMMENT. Целое число в expected/actual означает позицию лексической ошибки (с нуля).", "",
             "| input | expected | actual | ok | note |",
             "| --- | --- | --- | --- | --- |"]
    failures = 0
    for text, expected, negative, note in cases:
        actual = outcome(minimal, text)
        ok = actual == expected and outcome(dfa, text) == expected
        if isinstance(expected, list):
            skipped = [(name, value) for name, value in expected if name not in ("WS", "COMMENT")]
            ok = ok and outcome(minimal, text, False) == skipped
        failures += not ok
        lines.append(f"| {md(text)} | {md(expected)} | {md(actual)} | {'PASS' if ok else 'FAIL'} | {'Отрицательный: ' if negative else ''}{note} |")
    negative_count = sum(case[2] for case in cases)
    lines.extend(["", f"Строк: {len(cases)}; отрицательных: {negative_count}; ошибок: {failures}.", "",
                  "Дополнительно пройдены: все узлы AST, ε-циклы, все 128 ASCII-символов, приоритет правил и skip, полнота и достижимость таблиц, единственность ловушки, точная эквивалентность ДКА на произведении состояний и независимая проверка минимальности методом различимых пар.", "",
                  "ALL PASS" if not failures else "FAIL"])
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    check(not failures, f"Ошибок: {failures}; см. {report}")
    print(f"ALL PASS: {len(cases)} inputs, {negative_count} negative; algorithms verified")


if __name__ == "__main__":
    run_tests(*build_funny(), Path(__file__).with_name("tests.md"))
