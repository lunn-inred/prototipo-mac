"""Mesclagem em três vias: nunca escolhe um vencedor pelo relógio do computador."""
import hashlib
import json
from psycopg2 import sql
from . import database_snapshot as db

FORMAT = 'mac-sync-v1'


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def merge(base, local, remote, *, scope):
    """Ausência após a primeira sincronização representa exclusão, não esquecimento."""
    result, conflicts = {}, []
    for key in sorted(set(base) | set(local) | set(remote)):
        old, here, there = base.get(key), local.get(key), remote.get(key)
        if here == there or there == old:
            winner = here
        elif here == old:
            winner = there
        else:
            conflicts.append(key)
            continue
        if winner is not None:
            result[key] = winner
    if conflicts:
        # Somente identificadores: nomes/dados pessoais não devem ir para logs.
        raise ValueError(f'Conflito de sincronização em {scope}: {len(conflicts)} registro(s), '
                         f'identificadores {", ".join(conflicts[:5])}. Nenhum vencedor foi escolhido. '
                         'Revise as duas cópias antes de sincronizar novamente.')
    return result


def capture(cursor):
    db.configure(cursor)
    schema = db.schema(cursor)
    db.ordered_tables(schema)
    cursor.execute("""SELECT c.relname, ARRAY(SELECT a.attname
        FROM unnest(i.indkey) WITH ORDINALITY k(num,ord)
        JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=k.num ORDER BY k.ord)
        FROM pg_index i JOIN pg_class c ON c.oid=i.indrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE i.indisprimary AND n.nspname='public' ORDER BY c.relname""")
    keys = dict(cursor.fetchall())
    if set(keys) != set(schema['tables']):
        raise ValueError('Sincronização exige chave primária em todas as tabelas public. '
                         'Atualize a estrutura por migração antes de continuar.')
    tables = {}
    for table in db.ordered_tables(schema):
        names = db.columns(schema, table)
        # Texto PostgreSQL preserva precisão de numeric, timestamps, arrays e bytea.
        fields = sql.SQL(',').join(sql.SQL('{}::text').format(sql.Identifier(name)) for name in names)
        cursor.execute(sql.SQL('SELECT {} FROM public.{}').format(fields, sql.Identifier(table)))
        rows = {}
        for values in cursor.fetchall():
            row = dict(zip(names, values))
            identity = canonical([row[name] for name in keys[table]])
            rows[identity] = row
        tables[table] = rows
    sequences = {}
    for name, *_ in schema['sequences']:
        cursor.execute(sql.SQL('SELECT last_value,is_called FROM public.{}').format(sql.Identifier(name)))
        sequences[name] = list(cursor.fetchone())
    return dict(schema=schema, schema_version=fingerprint(schema), keys=keys, tables=tables,
                sequence_values=sequences)


def schema_difference(snapshot, reference):
    """Resume contratos divergentes sem expor SQL nem registros privados."""
    incoming, local = snapshot.get('schema', {}), reference['schema']
    labels = dict(tables='tabelas/colunas', views='views', constraints='restrições',
                  indexes='índices', functions='funções', triggers='triggers',
                  foreign_keys='chaves estrangeiras', sequences='sequências', owners='vínculos de sequências')
    differences = [label for key, label in labels.items() if incoming.get(key) != local.get(key)]
    if set(incoming) != set(local):
        differences.append('campos do contrato de estrutura')
    if snapshot.get('keys') != reference['keys']:
        differences.append('chaves primárias')
    if not differences:
        differences.append('identificação da versão da estrutura')
    return ', '.join(differences)


def validate(snapshot, reference):
    if (snapshot.get('schema') != reference['schema'] or snapshot.get('keys') != reference['keys']
            or snapshot.get('schema_version') != reference['schema_version']):
        raise ValueError('Estrutura incompatível entre instalações (tabelas, views ou demais contratos). '
                         'Atualize o aplicativo e aplique as migrações locais antes de sincronizar. '
                         'SQL recebido do Drive nunca é executado. '
                         f'Contratos divergentes: {schema_difference(snapshot, reference)}.')
    if set(snapshot.get('tables', {})) != set(reference['tables']):
        raise ValueError('Índice de tabelas da sincronização inválido.')
    for table, rows in snapshot['tables'].items():
        names = set(db.columns(reference['schema'], table))
        for identity, row in rows.items():
            if (set(row) != names or any(v is not None and not isinstance(v, str) for v in row.values())
                    or identity != canonical([row[k] for k in reference['keys'][table]])):
                raise ValueError('Registro inválido no índice de sincronização.')


def compatible_baseline_schema(base, local, remote):
    """Adapta índices anteriores à migration basal, sem DDL ou perda da base comum."""
    from copy import deepcopy
    table = 'termografia_basal'
    schema = local['schema']
    expected_columns = [dict(name=name, type=kind, required=True, identity='', generated='', default=default)
        for name, kind, default in [('id_atleta', 'integer', None), ('analysis_id', 'uuid', None),
                                   ('updated_at', 'timestamp with time zone', 'CURRENT_TIMESTAMP')]]
    if schema.get('tables', {}).get(table) != expected_columns:
        return base, remote
    constraints = [row for row in schema['constraints'] if row[0] == table]
    indexes = [row for row in schema['indexes'] if row[0] == table]
    foreign_keys = [row for row in schema['foreign_keys'] if row['child'] == table]
    if (constraints != [[table, table + '_id_atleta_fkey', 'FOREIGN KEY (id_atleta) REFERENCES atleta(id_atleta)'],
                        [table, table + '_pkey', 'PRIMARY KEY (id_atleta)']]
            or indexes != [[table, table + '_pkey',
                'CREATE UNIQUE INDEX termografia_basal_pkey ON public.termografia_basal USING btree (id_atleta)']]
            or foreign_keys != [dict(child=table, parent='atleta', columns=['id_atleta'], references=['id_atleta'])]
            or local['keys'].get(table) != ['id_atleta']
            or any(row[0] == table for row in schema['triggers'] + schema['owners'])
            or any(row['parent'] == table for row in schema['foreign_keys'])):
        return base, remote
    old = {**local, 'schema': deepcopy(schema), 'tables': dict(local['tables']), 'keys': dict(local['keys'])}
    old['schema']['tables'].pop(table)
    old['tables'].pop(table)
    old['keys'].pop(table)
    for key in ('constraints', 'indexes'):
        old['schema'][key] = [row for row in old['schema'][key] if row[0] != table]
    old['schema']['foreign_keys'] = [row for row in old['schema']['foreign_keys'] if row['child'] != table]
    old['schema_version'] = fingerprint(old['schema'])

    def upgrade(snapshot):
        if snapshot is None or table in snapshot['schema']['tables']:
            return snapshot
        # A estrutura antiga inteira precisa coincidir, incluindo hash e chaves.
        validate(snapshot, old)
        return {**snapshot, 'schema': schema, 'schema_version': local['schema_version'],
                'keys': local['keys'], 'tables': {**snapshot['tables'], table: {}}}

    if (table not in remote['schema']['tables'] and base
            and table in base['schema']['tables']):
        raise ValueError('O índice compartilhado regrediu para uma estrutura sem basal. Preserve o histórico e revise as instalações.')
    return upgrade(base), upgrade(remote)


def merge_database(base, local, remote):
    validate(remote, local)
    if base:
        validate(base, local)
    result = {**local, 'tables': {}}
    for table in local['tables']:
        result['tables'][table] = merge((base or {}).get('tables', {}).get(table, {}),
            local['tables'][table], remote['tables'][table], scope=f'tabela {table}')
    result['sequence_values'] = {name: max(local['sequence_values'][name], remote['sequence_values'][name])
                                 for name in local['sequence_values']}
    return result


def prefer_thermal_pairs(target, source, pairs):
    """No snapshot alvo, usa as medidas térmicas do snapshot vencedor."""
    if not pairs:
        return target

    def selected(snapshot):
        groups = {row['id_grupo_medida'] for row in snapshot['tables']['grupo_medida'].values()
                  if row['nome'].strip().lower() == 'termografia'}
        measures = {row['id_medida'] for row in snapshot['tables']['medida'].values()
                    if row['id_grupo_medida'] in groups}
        return {identity: row for identity, row in snapshot['tables']['medida_valor'].items()
                if row['id_medida'] in measures and row['id_atleta'] is not None
                and row['data'] is not None and (int(row['id_atleta']), row['data'][:10]) in pairs}

    target_selected, source_selected = selected(target), selected(source)
    retained = {identity: row for identity, row in target['tables']['medida_valor'].items()
                if identity not in target_selected}
    if set(retained) & set(source_selected):
        raise ValueError('IDs de medidas térmicas colidem com outros registros. Revise antes de sincronizar.')
    retained.update(source_selected)
    return {**target, 'tables': {**target['tables'], 'medida_valor': retained}}


def prepare_thermal_merge(base, local, remote, local_pairs, drive_pairs):
    """Equaliza coletas vencedoras sem reutilizar IDs de outras medidas.

    A normalização inclui a base: trocar somente um lado faria a mesclagem
    interpretar a remoção dos IDs antigos como uma edição concorrente.
    Nenhum snapshot de entrada é modificado.
    """
    pairs = local_pairs | drive_pairs
    if not pairs:
        return base, local, remote
    validate(remote, local)
    if base:
        validate(base, local)
    if local['keys']['medida_valor'] != ['id_medida_valor']:
        raise ValueError('Chave de medida_valor incompatível com a resolução térmica.')
    # Não remapear IDs se outro registro depender deles.
    if any(fk['parent'] == 'medida_valor' for fk in local['schema']['foreign_keys']):
        raise ValueError('Medidas térmicas possuem referências externas; revise antes de sincronizar.')

    groups = {r['id_grupo_medida'] for r in local['tables']['grupo_medida'].values()
              if r['nome'].strip().lower() == 'termografia'}
    measures = {r['id_medida'] for r in local['tables']['medida'].values()
                if r['id_grupo_medida'] in groups}

    def pair(row):
        if row['id_medida'] in measures and row['id_atleta'] is not None and row['data'] is not None:
            return int(row['id_atleta']), row['data'][:10]
        return None

    snapshots = [s for s in (base, local, remote) if s is not None]
    retained = [{k: r for k, r in s['tables']['medida_valor'].items() if pair(r) not in pairs}
                for s in snapshots]
    reserved = set().union(*(set(rows) for rows in retained))
    highest = max((int(r['id_medida_valor']) for s in snapshots
                   for r in s['tables']['medida_valor'].values()), default=0)
    winners = {}
    for source, chosen in ((local, local_pairs), (remote, drive_pairs)):
        for identity, row in sorted(source['tables']['medida_valor'].items()):
            if pair(row) not in chosen:
                continue
            if identity in reserved or identity in winners:
                highest += 1
                row = {**row, 'id_medida_valor': str(highest)}
                identity = canonical([str(highest)])
            winners[identity] = row

    normalized = [{**s, 'tables': {**s['tables'], 'medida_valor': {**rows, **winners}}}
                  for s, rows in zip(snapshots, retained)]
    if base is None:
        return None, *normalized
    return tuple(normalized)


def apply(cursor, local, merged):
    """INSERT/UPDATE/DELETE somente dos registros alterados; sem TRUNCATE."""
    state = local['schema']
    order = db.ordered_tables(state)
    for table in order:
        names = db.columns(state, table)
        types = {c['name']: c['type'] for c in state['tables'][table]}
        primary = local['keys'][table]
        for identity, row in merged['tables'][table].items():
            old = local['tables'][table].get(identity)
            if old == row:
                continue
            if old is None:
                # Os tipos vêm exclusivamente do esquema LOCAL já conferido.
                command = sql.SQL('INSERT INTO public.{} ({}) OVERRIDING SYSTEM VALUE VALUES ({})').format(
                    sql.Identifier(table), sql.SQL(',').join(map(sql.Identifier, names)),
                    sql.SQL(',').join(sql.SQL('%s::{}').format(sql.SQL(types[n])) for n in names))
                cursor.execute(command, [row[n] for n in names])
            else:
                columns = [n for n in names if n not in primary]
                if not columns:
                    continue
                command = sql.SQL('UPDATE public.{} SET {} WHERE {}').format(sql.Identifier(table),
                    sql.SQL(',').join(sql.SQL('{}=%s::{}').format(sql.Identifier(n), sql.SQL(types[n])) for n in columns),
                    sql.SQL(' AND ').join(sql.SQL('{}=%s::{}').format(sql.Identifier(n), sql.SQL(types[n])) for n in primary))
                cursor.execute(command, [row[n] for n in columns + primary])
    for table in reversed(order):
        for identity in local['tables'][table].keys() - merged['tables'][table].keys():
            row = local['tables'][table][identity]
            types = {c['name']: c['type'] for c in state['tables'][table]}
            primary = local['keys'][table]
            cursor.execute(sql.SQL('DELETE FROM public.{} WHERE {}').format(sql.Identifier(table),
                sql.SQL(' AND ').join(sql.SQL('{}=%s::{}').format(sql.Identifier(n), sql.SQL(types[n])) for n in primary)),
                [row[n] for n in primary])
    db.reset_sequences(cursor, merged)
    cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
