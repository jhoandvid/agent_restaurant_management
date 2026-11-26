#!/bin/sh
# Crea una base de datos separada para la app (Evolution usa POSTGRES_DB).
set -e
if [ -n "$APP_DB" ] && [ "$APP_DB" != "$POSTGRES_DB" ]; then
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-SQL
    SELECT 'CREATE DATABASE "$APP_DB"'
    WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '$APP_DB')\gexec
SQL
fi
