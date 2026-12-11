# Компилятор Funny для JVM

Обязательная часть проекта T0/T1/финал по `docs/project_spec.md`, без бонусов. Основа — лабораторные HW1–HW4; их исходные папки сохранены. HW5 и HW6 не требуются для сборки компилятора.

Это финальный снимок последовательности T0 → T1 → Final. После T1 добавлена кодогенерация пользовательских вызовов и рекурсии, литералов/обновлений массивов, промежуточных кортежей и распаковки. Пример `examples/frontend.funny` из T0 теперь можно компилировать и запускать; `examples/prototype.funny` из T1 также сохранён. Общий фронтенд вынесен в `frontend.py`. Текущая версия проходит 16 тестовых групп; подробный протокол — `docs/validation.txt`.

## Требования

- Python 3.10+ без сторонних пакетов.
- JDK 11+; команды `java`, `javac`, `javap` должны быть в PATH.
- Windows, Linux или macOS. Команды ниже выполняются из папки `FunnyJVM`.

На машине разработки проверены Python 3.13 и OpenJDK 25.0.2. Устанавливать ASM, Jasmin, Z3 или NuSMV не нужно. Python генерирует байт-код Funny напрямую; `javac` компилирует только два файла рантайма. Формат модулей — class file 49.0; рантайм собирается с `--release 8`.

## Быстрый запуск

```powershell
python main.py check examples/demo.funny
python main.py compile examples/demo.funny
python main.py run examples/demo.funny factorial 5
python main.py run examples/demo.funny sum '[1,2,3]'
python main.py run examples/demo.funny update '[7,8]'
python main.py run examples/demo.funny unpack 4
python main.py run examples/demo.funny literal
python run_tests.py
```

Ожидаемые результаты: `OK`, путь к `build/demo.class`, затем `120`, `6`, `[7, 99]`, `45`, `15`; тесты заканчиваются `OK`. Упакованный проект содержит готовые `build/demo.class`, `build/ImmutableIntArray.class` и `build/FunnyRunner.class`.

Запуск уже собранного класса без Python:

```powershell
java -Xverify:all -cp build FunnyRunner demo factorial 5
java -Xverify:all -cp build FunnyRunner demo update '[7,8]'
javap -classpath build -c -s demo
```

Для пересборки из исходников нужен JDK. Переносимость на другие ОС предусмотрена командами без привязки к абсолютным путям, но проверка выполнена на Windows.

## CLI

```text
python main.py compile FILE [-o DIR] [--class-name NAME] [--opt=LIST]
python main.py run FILE FUNCTION [ARG ...] [-o DIR] [--class-name NAME] [--opt=LIST]
python main.py check FILE
python main.py dump FILE --kind tokens|ast|ir|ir-opt|cfg [--opt=LIST]
```

Имя класса по умолчанию совпадает с именем файла без расширения. Для имени файла с дефисом или кириллицей задайте `--class-name Demo`. Имена `ImmutableIntArray` и `FunnyRunner` заняты рантаймом. Аргументы запуска — десятичные `int` либо заключённые в кавычки списки, например `'[1,-2,3]'`. Результат — число или список, совместимый с JSON.

По умолчанию включены `const,algebraic,dce`. `--opt=` отключает всё; `--opt=const,dce` выбирает отдельные проходы. При разборе CLI опции лучше ставить после всех аргументов функции, как в примерах.

```powershell
python main.py run examples/demo.funny factorial 5 --opt=
python main.py compile examples/demo.funny --class-name Demo -o build
python main.py dump examples/arrays.funny --kind ast
python main.py dump examples/arrays.funny --kind ir-opt
python main.py dump examples/demo.funny --kind cfg
```

Коды завершения: `0` — успех; `1` — ошибка компиляции, инструмента или аргументов раннера; `2` — исключение из вызванной Funny-функции. Ошибки синтаксиса CLI также дают стандартный для argparse код `2`. Исполнение через CLI ограничено 30 секундами; это ограничение запускающего скрипта, а не сгенерированного класса.

## Язык

Точная грамматика — `grammar.txt`. Базовые типы данных — `int` и массив целых `array<int>`. Запись `array<int>` унаследована от HW3; обобщённых массивов и других типов элементов нет. Логические значения используются в условиях и аннотациях, но `bool` как тип локальных, параметров и результатов не поддерживается.

```text
function next(x: int) returns (a: int, b: int) {
    a = x;
    b = x + 1;
}

function demo(a: array<int>) returns r: int {
    b = a;
    b[0] = 9;
    x, y = next(a[0]);
    return x + y + b[0];
}
```

Параметры и результаты имеют явные типы. Для локальных допустимы `x = expr;`, `var x = expr;`, `var x: int = expr;`. Первое присваивание неизвестному имени объявляет локальную переменную в текущем блоке. `var` явно объявляет новое имя и допускает перекрытие имени из внешнего блока. Чтение до гарантированного присваивания запрещено.

Несколько результатов объявляются как `returns (a: int, b: int)` либо `returns a: int, b: int`. Все элементы многозначного результата должны быть `int`, поскольку обязательный ABI использует `int[]`. Допустимы присваивания именованным результатам, `return x, y;`, `return (x, y);` и передача результата вызова через `return pair(x);`. Распаковка: `x, y = pair(x);`, `(x, y) = pair(x);` или `var x, y = pair(x);`. Сначала вычисляется правая часть целиком, затем выполняются записи; `(x, y) = (y, x);` корректно меняет значения местами.

Массивы создаются литералами `[1, 2, 3]`, `[]` либо передаются аргументами. `len(a)` возвращает длину. Доступ — `a[i]`; обновление локального массива — `b[i] = v`. Запись непосредственно в параметр или его элемент запрещена. `b = a` разделяет неизменяемый объект; последующее обновление создаёт новую копию для `b`. Длина при этом сохраняется. Сравнение массивов `==`/`!=` выполняется по содержимому.

`int` — знаковое 32-битное число с переполнением по правилам JVM. Деление усекается к нулю; `-2147483648 / -1` даёт `-2147483648`. Вычисления и аргументы идут слева направо, `and` и `or` используют короткое замыкание. Есть `if`/`else`, `while`, вложенные блоки, прямые и взаимно рекурсивные вызовы.

`requires`, `ensures`, `invariant`, `assert`, `assume` разбираются и проверяются по именам и типам. Они не исполняются и не доказываются; даже выражения внутри аннотаций не вычисляются. Иначе runtime-контракты стали бы бонусным расширением. Демо содержит аннотации как иллюстрацию синтаксиса, а не доказанных свойств.

## Демонстрация ошибок

```powershell
python main.py check tests/negative/parameter.funny
python main.py check tests/negative/tuple.funny
python main.py check tests/negative/type.funny
python main.py check tests/negative/syntax.funny
python main.py run examples/demo.funny divide 1 0
python main.py run examples/demo.funny at '[1]' 1
```

Первые четыре команды завершаются ошибками с позицией `строка:столбец`. Последние две показывают `java.lang.ArithmeticException` и `java.lang.ArrayIndexOutOfBoundsException` с кодом `2`.

## Состав и сдача

- `main.py` — CLI; `jvm.py` — эмиттер `.class`; `runtime/` — Java-рантайм и запускатель.
- `frontend.py` — общий лексико-синтаксический и семантический конвейер, сохранённый из T0.
- `funny_lexer.py`, `lexer.py`, `parser.py`, `ast_nodes.py` — лексер и AST.
- `semantic.py`, `funny_types.py`, `definite.py` — типы, имена, неизменяемость параметров, гарантированное присваивание.
- `ir.py`, `ir_gen.py`, `analysis.py`, `optimizations.py` — TAC, CFG, живость и оптимизации.
- `interpreter.py` — эталонный исполнитель для тестов, не целевая платформа проекта.
- `tests/`, `examples/` — позитивные и негативные проверки и примеры.
- `REPORT.md` — реализация, ABI, стратегия проверок, соответствие T0/T1/финалу и результаты.
- `docs/` — исходная спецификация, примеры AST/IR/CFG, дизассемблирование и протокол проверки.

Для показа проекта: запустить тесты, показать обессахаренный AST `examples/arrays.funny`, затем IR и `javap`, выполнить факториал и обновление массива, продемонстрировать две ошибки JVM. Подробности и границы реализации описаны в отчёте.
