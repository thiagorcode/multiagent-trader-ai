#!/usr/bin/env bash
# Cria os usuários (papéis com login) que a aplicação e o dashboard usam.
# QUEM existe fica aqui (infraestrutura); O QUE cada um pode fazer fica na migração (GRANTs).
#
# Roda sozinho na 1ª inicialização do container (pasta /docker-entrypoint-initdb.d).
# Também pode rodar à mão ou no CI, com PGHOST/PGPASSWORD definidos. É idempotente.
set -euo pipefail

: "${TRADER_APP_PASSWORD:?defina TRADER_APP_PASSWORD}"
: "${TRADER_LEITURA_PASSWORD:?defina TRADER_LEITURA_PASSWORD}"

# As senhas vão como variáveis do psql (:'nome' escapa como literal SQL): nada é
# interpolado pelo shell dentro do SQL.
psql -v ON_ERROR_STOP=1 \
    --username "${POSTGRES_USER}" --dbname "${POSTGRES_DB}" \
    -v app_senha="${TRADER_APP_PASSWORD}" \
    -v leitura_senha="${TRADER_LEITURA_PASSWORD}" <<'SQL'
SELECT 'CREATE ROLE trader_app LOGIN'
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'trader_app') \gexec
SELECT 'CREATE ROLE trader_leitura LOGIN'
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'trader_leitura') \gexec
ALTER ROLE trader_app PASSWORD :'app_senha';
ALTER ROLE trader_leitura PASSWORD :'leitura_senha';
SQL
