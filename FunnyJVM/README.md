# Компилятор Funny для JVM

Обязательная часть T0/T1/финала без бонусов. Основой служат HW1–HW4; добавлены JVM-бэкенд, неизменяемые массивы, кортежные возвраты, CLI и тесты. Поддерживаются прежняя грамматика лабораторных и формы из памятки сдачи: `uses`, `int[]`, `length`, предикаты и `forall` в аннотациях.

## Сборка из чистого клона

Нужны Python 3.10+ без сторонних пакетов и JDK 11+ с `java`, `javac`, `javap` в PATH. Проверено на Windows, Python 3.13.7 и OpenJDK 25.0.2. Модули имеют class file 49.0, runtime — Java 8 bytecode: готовый результат можно запускать на Java 8+.

После публикации обновлённой версии и фиксации её тегом:

```powershell
git clone https://github.com/disabendera/translation-verification.git
cd translation-verification
git checkout final
cd FunnyJVM
python run_tests.py
python demo.py
```

Ожидается `OK` в конце 23 тестовых групп и демонстрации. CLI компилирует рантайм при отсутствии `.class`; готовые классы не обязательны для сборки. ASM/Jasmin/Z3/NuSMV не нужны. `javac` применяется только к двум Java-классам рантайма; Funny-модуль генерируется напрямую из Python. Команды подготовки опубликованного `final` приведены во внешней инструкции комплекта; сборка сама не меняет теги и не отправляет код в GitHub.

## Сквозной пример для защиты

`examples/defense.funny` содержит итеративный sqrt с инвариантом, reverse с функциональными массивами, вызовы и распаковку кортежа. `python demo.py` выполняет `tokens → ast → tac → cfg → opt → compile → run`, сохраняет дампы в `build/defense-demo/`, сверяет результаты и показывает ожидаемые ошибки.

Стадии по отдельности:

```powershell
python main.py dump examples/defense.funny --kind tokens
python main.py dump examples/defense.funny --kind ast
python main.py dump examples/defense.funny --kind ir
python main.py dump examples/defense.funny --kind cfg
python main.py dump examples/defense.funny --kind ir-opt
python main.py compile examples/defense.funny
python main.py run examples/defense.funny main 16
python main.py run examples/defense.funny bounds 16
python main.py run examples/defense.funny unpack 16
python main.py run examples/defense.funny reverse '[1,2,3,4]' 4
python main.py run examples/defense.funny inspect '[1,2,3,4]' 4
java -Xverify:all -cp build FunnyRunner defense main 16
javap -classpath build -c -s defense
```

Ответы функций: `4`, `[4, 5]`, `45`, `[4, 3, 2, 1]`, `[1, 4]`; Java-запуск также даёт `4`. Последняя пара подтверждает сохранность исходного массива. Funny `main(n:int)` — обычный статический метод с `int`-параметром: запуск производится через `FunnyRunner`, а не `java defense`. Отдельный `funny-runtime.jar` не нужен: рантайм находится в `build/`.

## Исходные примеры памятки

```powershell
python main.py run examples/course/sqrt.funny main 16
python main.py run examples/course/reverse.funny main '[1,2,3,4]' 4
```

Файлы извлечены из памятки без переработки алгоритма. Сама памятка — `docs/submission_memo.docx`, извлечённый текст — рядом. В демонстрационной версии sqrt предусловие уточнено до `0 <= n <= 2147395599`: дальше алгоритм из памятки может переполнять JVM `int`. Контракты не выполняются автоматически; запускать следует на допустимых входах. Это ограничение показанного алгоритма, а не всего типа `int`.

## Ошибки и живая правка

```powershell
python main.py check tests/negative/live_type.funny
python main.py check tests/negative/parameter.funny
python main.py run examples/defense.funny divide 1 0
python main.py run examples/defense.funny at '[1]' -1
```

Первые две команды дают семантическую ошибку с позицией; затем ожидаются `java.lang.ArithmeticException` и `java.lang.ArrayIndexOutOfBoundsException`. Коды: `0` — успех, `1` — ошибка компиляции/раннера/инструмента, `2` — исключение из вызванной функции (или ошибка аргументов CLI argparse). Исполнение через CLI ограничено 30 секундами.

Сценарий защиты на 20–30 минут, карта модулей и упражнение с добавлением сравнения без изменения эталонов — `docs/DEFENSE.md`. Команд `vc`/`verify` нет: контрпример при нарушенном инварианте относится к невыполненному бонусу. Типизация аннотации не является доказательством.

## CLI и семантика

```text
python main.py check FILE
python main.py dump FILE --kind tokens|ast|ir|ir-opt|cfg
python main.py compile FILE [-o DIR] [--class-name NAME] [--opt=LIST]
python main.py run FILE FUNCTION [ARG ...] [-o DIR] [--class-name NAME] [--opt=LIST]
```

Опции лучше ставить после аргументов функции. По умолчанию включены `const,algebraic,dce`; `--opt=` отключает всё. Имя класса — имя файла; для кириллицы/дефиса нужен `--class-name Demo`. Имена `ImmutableIntArray` и `FunnyRunner` зарезервированы. Аргументы — целые или строка вида `'[1,-2,3]'`.

- Данные: знаковый JVM `int` и одномерный массив целых (`array<int>` или `int[]`). Локальные типизируются по первому присваиванию либо `var`; `uses x:int` объявляет типизированную локальную без инициализации. Чтение до гарантированного присваивания запрещено.
- Параметры неизменяемы. `b=a` разделяет неизменяемое значение, `b[i]=v` создаёт новую копию через `ImmutableIntArray.with`. `len(a)` и `length(a)` эквивалентны; сравнение массивов — по содержимому.
- Несколько результатов: `returns (a:int,b:int)` или без скобок, все компоненты — `int`. Возврат — `return x,y;`/`return (x,y);`, распаковка — `x,y=f(...)`, `(x,y)=f(...)` или `var x,y=f(...)`. JVM-представление — `int[]` в порядке объявления.
- Арифметика 32-битная, переполнение по правилам JVM, деление к нулю. Выражения и аргументы вычисляются слева направо, `and/or` имеют короткое замыкание. Есть ветвления, циклы, прямые и взаимно рекурсивные вызовы.
- Допустимы функции без `function`, `requires` перед/после `returns`, блок `uses`. Объявления `p(x:int) => выражение` и `forall(j:int | выражение)` разрешены только в аннотациях. Они типизируются, но не исполняются и не доказываются; предикаты не становятся JVM-методами. Полноценные `bool`-данные и обобщённые массивы не вводились.

Точная грамматика — `grammar.txt`. Исходные тесты и золотые файлы сохранены; проверки памятки добавлены отдельно в `tests/test_submission.py`. Набор преподавательских автотестов отдельно не предоставлялся, поэтому заявляются результаты приложенного корпуса, а не неизвестных внешних тестов.

## Отчёт и материалы

Отчёт по пяти разделам памятки — `docs/report-final.md`; указатель — `REPORT.md`. ABI — `docs/ABI.md`. Реальные логи тестов — `docs/validation.txt`; целостность прежних тестов/эталонов — `docs/test_integrity.json`. Новые дампы и дизассемблирование — `docs/defense/`; старые эталоны не перезаписывались. Бонусы отсутствуют. Все собственные файлы кода оставлены без комментариев.
