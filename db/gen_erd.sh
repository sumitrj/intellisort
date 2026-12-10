#!/usr/bin/env bash
# Generate a Mermaid ERD from the LIVE database catalog (not from schema.sql).
set -euo pipefail
Q() { docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -F "|" -c "$0"' "$1"; }
echo "erDiagram"
# relationships: child }o--|| parent  (nullable FK => }o--o|)
Q "select cl.relname, pl.relname, bool_and(a.attnotnull), string_agg(a.attname,'+')
   from pg_constraint c
   join pg_class cl on cl.oid=c.conrelid join pg_class pl on pl.oid=c.confrelid
   join pg_namespace n on n.oid=cl.relnamespace
   join lateral unnest(c.conkey) k(attnum) on true
   join pg_attribute a on a.attrelid=c.conrelid and a.attnum=k.attnum
   where c.contype='f' and n.nspname='public'
   group by c.oid, cl.relname, pl.relname order by 1,2" |
while IFS='|' read -r child parent notnull col; do
  if [ "$notnull" = t ]; then echo "  $parent ||--o{ $child : \"$col\""; else echo "  $parent |o--o{ $child : \"$col\""; fi
done
# entities
for t in $(Q "select tablename from pg_tables where schemaname='public' order by 1"); do
  echo "  $t {"
  Q "select replace(format_type(a.atttypid,a.atttypmod),' ','_'), a.attname,
            concat_ws(',', case when i.indisprimary then 'PK' end,
                           case when f.attnum is not null then 'FK' end)
     from pg_attribute a
     left join pg_index i on i.indrelid=a.attrelid and i.indisprimary and a.attnum=any(i.indkey)
     left join (select distinct conrelid, unnest(conkey) attnum from pg_constraint where contype='f') f
            on f.conrelid=a.attrelid and f.attnum=a.attnum
     where a.attrelid='public.$t'::regclass and a.attnum>0 and not a.attisdropped order by a.attnum" |
  while IFS='|' read -r typ name keys; do
    typ=$(echo "$typ" | sed 's/[(),]/_/g; s/__*/_/g; s/_$//')
    echo "    $typ $name ${keys:+$keys}"
  done
  echo "  }"
done
