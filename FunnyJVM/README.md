# Funny — T1: IR, оптимизации и JVM-прототип

Эта версия дополняет T0: добавлены типизированный TAC, CFG, анализ гарантированного присваивания, локальные оптимизации и прототип генерации JVM-байт-кода. Нужны Python 3.10+ и JDK 11+ (`java`, `javac`, `javap` в PATH), сторонние Python-пакеты и jar не нужны.

Команды из этой папки:

```powershell
python main.py check examples/frontend.funny
python main.py dump examples/frontend.funny --kind ast
python main.py dump examples/prototype.funny --kind ir
python main.py dump examples/prototype.funny --kind ir-opt
python main.py dump examples/prototype.funny --kind cfg
python main.py compile examples/prototype.funny
python main.py run examples/prototype.funny loop 10
python main.py run examples/prototype.funny pair 4
python main.py run examples/prototype.funny identity '[7,8]'
python run_tests.py
```

Последние три результата запуска: `55`, `[4, 5]`, `[7, 8]`. Генерация пишет модуль и общие классы рантайма в `build/`. Уже собранный модуль можно запустить без Python:

```powershell
java -Xverify:all -cp build FunnyRunner prototype loop 10
javap -classpath build -c -s prototype
```

## Граница прототипа

Фронтенд и IR понимают весь заявленный синтаксис, включая обновления массивов, вызовы и распаковку. Но **JVM-эмиттер T1 реализует только подмножество**:

- `int`, присваивания, арифметика, сравнения, короткое замыкание, `if`/`while` и возвраты.
- Массив как параметр/одиночный результат `ImmutableIntArray`, чтение элемента и `len`.
- Несколько непосредственных целых результатов как `int[]` в порядке объявления.

Пользовательские вызовы и рекурсия, литералы и обновление массивов, создание/распаковка промежуточного кортежа и передача кортежа вызова ещё не генерируются. Эмиттер явно сообщает `not implemented in T1: OP at строка:столбец`; командой `check` такой корректный исходник всё ещё можно проверить, а командой `dump` — посмотреть его AST/IR. Это реальная граница реализации, не скрытая опция полного бэкенда.

`examples/frontend.funny` сохраняет пример из T0: он пригоден для AST/IR, но пока не компилируется в JVM. Для сквозного запуска используйте `examples/prototype.funny`. Полная кодогенерация добавляется в финале.

## Оптимизации и ошибки

По умолчанию включены `const,algebraic,dce`; `--opt=` отключает всё, `--opt=const,dce` выбирает отдельные проходы. Константы вычисляются как знаковые JVM `int` с переполнением. DCE сохраняет потенциально ошибочные деления, обращения к массивам и вызовы.

```powershell
python main.py run examples/prototype.funny loop 10 --opt=
python main.py run examples/prototype.funny div 1 0
python main.py run examples/prototype.funny at '[1]' -1
python main.py check tests/negative/parameter.funny
```

Последние три команды показывают соответственно `ArithmeticException`, `ArrayIndexOutOfBoundsException` и запрет изменения параметра с позицией. Коды: `0` — успех, `1` — ошибка компилятора/инструмента/аргументов раннера, `2` — исключение из вызванной функции (или неверный синтаксис CLI argparse).

У CLI также есть `-o DIR`, `--class-name NAME`, `dump --kind tokens|ast|ir|ir-opt|cfg`. Полная грамматика — `grammar.txt`. `int` и массив целых — данные; логические выражения используются в условиях/аннотациях. `requires/ensures/invariant/assert/assume` не исполняются и не доказываются. Бонусов нет.

Отчёт, описание ABI и результаты — `REPORT.md`, `docs/ABI.md`, `docs/validation.txt`. Дампы фронтенда из T0 сохраняются; примеры IR/CFG и байт-кода прототипа добавлены в `docs/`.
