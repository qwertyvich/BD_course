"""Экспорт структуры предметных таблиц для воспроизводимой ER-диаграммы.

Запуск: docker compose run --rm -T init python -m scripts.export_schema
Экспортируется только структура: значения строк и секреты не читаются.
"""
import json
from scripts.manage import connect_owner

TABLES = ['customers','services','products','batches','codes','orders','items',
          'reservations','payments','issues','payment_cards','topups','wallet_entries']


def schema(conn):
    result = {name: {'columns': [], 'keys': []} for name in TABLES}
    for row in conn.execute("""
        SELECT table_name,column_name,data_type,numeric_precision,numeric_scale,is_nullable
        FROM information_schema.columns
        WHERE table_schema='public' AND table_name=ANY(%s)
        ORDER BY table_name,ordinal_position
    """, (TABLES,)):
        name = row.pop('table_name')
        if row['data_type'] == 'timestamp with time zone': row['data_type'] = 'timestamptz'
        if row['data_type'] == 'numeric':
            row['data_type'] = f"numeric({row['numeric_precision']},{row['numeric_scale']})"
        row['nullable'] = row.pop('is_nullable') == 'YES'
        row.pop('numeric_precision'); row.pop('numeric_scale')
        result[name]['columns'].append(row)
    rows = conn.execute("""
        SELECT tc.table_name,tc.constraint_name,tc.constraint_type,
               kcu.column_name,kcu.ordinal_position
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          USING(constraint_catalog,constraint_schema,constraint_name,table_catalog,table_schema,table_name)
        WHERE tc.table_schema='public' AND tc.table_name=ANY(%s)
          AND tc.constraint_type IN ('PRIMARY KEY','FOREIGN KEY','UNIQUE')
        ORDER BY tc.table_name,tc.constraint_name,kcu.ordinal_position
    """, (TABLES,)).fetchall()
    keys = {}
    for row in rows:
        key = (row['table_name'],row['constraint_name'])
        keys.setdefault(key,{'name':row['constraint_name'],'type':row['constraint_type'],'columns':[]})['columns'].append(row['column_name'])
    for (name,_),key in keys.items():result[name]['keys'].append(key)
    if any(not value['columns'] for value in result.values()):
        raise RuntimeError('Схема неполна: сначала примените все миграции')
    return result


if __name__ == '__main__':
    with connect_owner() as conn:
        print(json.dumps(schema(conn),ensure_ascii=False,indent=2))
