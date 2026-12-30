"""Действия: цепочка шагов с условиями «если … иначе …». Здесь только данные: чтение, описание словами, ответ на условие.

Действие: dict(name, auto, key, steps). Шаг: dict(do=…, …), условие: dict(do='if', mode='all'|'any', conds, then, **{'else': …})."""
import json
import re
import unicodedata
import buttons

WHAT = {'name': ('Имя файла', 'text'), 'folder': ('Папка файла', 'text'), 'rgb': ('RGB', 'yes'), 'spots': ('Пантоны', 'yes'),
        'ink': ('Название краски', 'text'), 'nspots': ('Сколько пантонов', 'num'), 'fonts': ('Невстроенные шрифты', 'yes'),
        'width': ('Ширина листа, мм', 'num'), 'height': ('Высота листа, мм', 'num'), 'pages': ('Сколько страниц', 'num')}
OPS = {'text': [('starts', 'начинается на'), ('has', 'содержит'), ('ends', 'заканчивается на'), ('is', 'равно'),
                ('nstarts', 'не начинается на'), ('nhas', 'не содержит'), ('nis', 'не равно')],
       'num': [('=', 'равно'), ('!=', 'не равно'), ('>', 'больше'), ('<', 'меньше'), ('>=', 'не меньше'), ('<=', 'не больше')],
       'yes': [('yes', 'есть'), ('no', 'нет')]}
STEPS = [('if', 'Если… иначе…'), ('put', 'Поставить шкалу и подписи'), ('unput', 'Убрать шкалу и подписи'), ('size', 'Кнопка размера'),
         ('cmyk', 'Перевести RGB в CMYK'), ('over', 'Чёрный оверпринт'), ('embed', 'Встроить шрифты'), ('subset', 'Subset шрифтов'),
         ('say', 'Предупредить'), ('stop', 'Остановить, файл не менять')]
TITLE = dict(STEPS)


PLAIN = {'rgb': ('есть RGB', 'нет RGB'), 'spots': ('есть пантоны', 'нет пантонов'), 'fonts': ('есть невстроенные шрифты', 'все шрифты встроены')}


def new_cond():
    return dict(what='name', op='starts', value='')


def new_step(do):
    return {'if': dict(do='if', mode='all', conds=[new_cond()], then=[], **{'else': []}), 'put': dict(do='put', marks=None),
            'size': dict(do='size', button=None), 'cmyk': dict(do='cmyk', profile=''), 'over': dict(do='over', least=98),
            'say': dict(do='say', text=''), 'stop': dict(do='stop', text='')}.get(do, dict(do=do))


def examples():
    """Готовые действия, с которых удобно начать."""
    rgb = dict(new_step('if'), conds=[dict(what='rgb', op='yes', value='')], then=[new_step('cmyk')])
    spot = dict(new_step('if'), conds=[dict(what='spots', op='yes', value='')], then=[dict(do='say', text='В файле есть пантоны.')])
    name = dict(new_step('if'), conds=[dict(what='name', op='starts', value='ЗАКАЗ')], then=[new_step('put')], **{'else': [new_step('say')]})
    name['else'][0]['text'] = 'Имя файла начинается не на «ЗАКАЗ», шкала не поставлена.'
    return [('Если RGB, то в CMYK, потом шкала', [rgb, spot, new_step('over'), new_step('put')]), ('Шкала по имени файла', [name])]


# ---------- чтение: испорченное не ломает программу ----------
def good(n):
    if not isinstance(n, dict) or n.get('do') not in TITLE: return False
    do = n['do']
    if do == 'if':
        return n.get('mode') in ('all', 'any') and isinstance(n.get('conds'), list) and all(
            isinstance(c, dict) and c.get('what') in WHAT and c.get('op') in dict(OPS[WHAT[c['what']][1]]) and
            (WHAT[c['what']][1] != 'num' or isinstance(c.get('value'), (int, float))) and
            (WHAT[c['what']][1] != 'text' or isinstance(c.get('value'), str)) for c in n['conds']) and \
            all(isinstance(n.get(k), list) and all(map(good, n[k])) for k in ('then', 'else'))
    if do == 'put':
        return 'marks' in n and (n['marks'] is None or isinstance(n['marks'], list) and
                                 all(isinstance(m, dict) and 'id' in m and 'name' in m for m in n['marks']))
    if do == 'size':
        b = n.get('button', 0)
        return b is None or isinstance(b, dict) and {'group', 'name', 'steps'} <= b.keys()
    if do == 'over': return isinstance(n.get('least'), (int, float))
    return do not in ('say', 'stop') and (do != 'cmyk' or isinstance(n.get('profile'), str)) or isinstance(n.get('text'), str)


def clean(actions):
    return [dict(a, auto=bool(a.get('auto'))) for a in actions if isinstance(a, dict) and isinstance(a.get('name'), str) and isinstance(a.get('steps'), list) and
            all(map(good, a['steps']))] if isinstance(actions, list) else []


# ---------- на что ссылается шаг ----------
def find_button(n, items):
    """Кнопка размера: та же по содержанию (её могли переименовать), иначе с тем же именем (её могли обновить из Quite)."""
    b = n['button']
    if not b: return None
    k = json.dumps(b['steps'], sort_keys=True)
    return next((x for x in items if json.dumps(x['steps'], sort_keys=True) == k), None) or \
        next((x for x in items if (x['group'], x['name']) == (b['group'], b['name'])), None)


def find_marks(n, els):
    """(элементы списка, названия ненайденных)."""
    if n['marks'] is None: return [e for e in els if e['enabled']], []
    got, lost = [], []
    for m in n['marks']:
        e = next((e for e in els if e['id'] == m['id']), None) or next((e for e in els if e['name'] == m['name']), None)
        if e is None: lost.append(m['name'])
        elif e not in got: got.append(e)
    return got, lost


# ---------- словами ----------
def number(v):
    return f'{v:g}'.replace('.', ',')


def say_cond(c):
    name, kind = WHAT[c['what']]
    op = dict(OPS[kind])[c['op']]
    if kind == 'yes': return PLAIN[c['what']][op == 'нет']
    name = name[0].lower() + name[1:]
    if kind == 'num':
        name, _, unit = name.partition(', ')
        return f'{name} {op} {number(c["value"])} {unit}'.strip()
    w = words(c['value'])
    return f'{name} {op} ' + (' или '.join(f'«{x}»' for x in w) if w else '…')


def describe(n, items=(), els=()):
    do = n['do']
    if do == 'if':
        return 'Если ' + ((' и ' if n['mode'] == 'all' else ' или ').join(say_cond(c) for c in n['conds']) or '…')
    if do == 'put':
        if n['marks'] is None: return 'Поставить набор из настроек'
        return 'Поставить: ' + (', '.join(e['name'] for e in find_marks(n, els)[0]) or '…')
    if do == 'size':
        b = find_button(n, items) or n['button']
        return 'Размер: ' + (f'{b["group"]}, {b["name"]}' if b else '…')
    if do == 'cmyk': return TITLE[do] + (f' ({n["profile"]})' if n['profile'] else '')
    if do == 'over': return f'Чёрный оверпринт от {number(n["least"])} %'
    if do in ('say', 'stop'): return {'say': 'Предупредить: ', 'stop': 'Остановить: '}[do] + (' '.join(n['text'].split()) or '…')
    return TITLE[do]


def problem(n, items, els, profiles):
    """Что мешает выполнить шаг. Вложенные шаги проверяются отдельно."""
    do = n['do']
    if do == 'if':
        if not n['conds']: return 'нет ни одного условия'
        return next((f'не заполнено условие «{WHAT[c["what"]][0]}»' for c in n['conds']
                     if WHAT[c['what']][1] == 'text' and not words(c['value'])), None)
    if do == 'put':
        got, lost = find_marks(n, els)
        return f'в списке элементов больше нет «{lost[0]}»' if lost else None if got else 'не выбрано, что поставить'
    if do == 'size':
        if not n['button']: return 'не выбрана кнопка размера'
        b = find_button(n, items)
        return f'нет кнопки размера «{n["button"]["name"]}»' if not b else buttons.problem(b)
    if do == 'cmyk':
        return 'в Windows нет CMYK-профилей' if not profiles else \
            f'нет профиля «{n["profile"]}»' if n['profile'] and n['profile'] not in profiles else None
    return 'не написан текст' if do in ('say', 'stop') and not n['text'].strip() else None


def trouble(nodes, *env):
    """Первая помеха во всей цепочке."""
    for n in nodes:
        w = problem(n, *env)
        if w: return w
        if n['do'] == 'if':
            w = trouble(n['then'], *env) or trouble(n['else'], *env)
            if w: return w


# ---------- ответ на условие ----------
def fold(s):
    return ' '.join(unicodedata.normalize('NFC', str(s)).casefold().split())      # имена с Mac пишут «й» двумя знаками


def words(value):
    return [' '.join(x.split()) for x in re.split(r'[;\n]', value) if x.strip()]


def test(c, facts):
    """facts: функция, по названию признака отдаёт значение (считается, только если понадобилось)."""
    kind, op, v = WHAT[c['what']][1], c['op'], facts(c['what'])
    if kind == 'yes': return bool(v) == (op == 'yes')
    if kind == 'num':
        a, b = float(v), float(c['value'])
        eq = abs(a - b) < .5                          # миллиметры из PDF редко бывают ровными
        return {'=': eq, '!=': not eq, '>': a > b and not eq, '<': a < b and not eq, '>=': a > b or eq, '<=': a < b or eq}[op]
    no = op[0] == 'n'
    how = {'starts': str.startswith, 'has': str.__contains__, 'ends': str.endswith, 'is': str.__eq__}[op[1:] if no else op]
    hit = any(how(fold(x), fold(w)) for x in (v if isinstance(v, list) else [v]) for w in words(c['value']))
    return hit != no


def answer(n, facts):
    r = (test(c, facts) for c in n['conds'])
    return all(r) if n['mode'] == 'all' else any(r)
