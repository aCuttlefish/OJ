#!/usr/bin/env bash
# 动态授予 OpenGauss 业务用户权限（按字典序在 init_opengauss.sql 之后执行）
# 自动适配 .env 中的 OPENGAUSS_DB / OPENGAUSS_USER
(
  set -eo pipefail
  source /home/opengauss/.bash_profile
  TARGET_DB="${OPENGAUSS_DB:-oj_db}"
  TARGET_USER="${GS_USERNAME:?GS_USERNAME is required}"
  gsql -v ON_ERROR_STOP=1 --dbname "$TARGET_DB" --set db="$TARGET_DB" --set user="$TARGET_USER" <<-'EOSQL'
    GRANT ALL PRIVILEGES ON DATABASE :"db" TO :"user";
    GRANT USAGE, CREATE ON SCHEMA public TO :"user";
    GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO :"user";
    GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO :"user";
    ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO :"user";
    ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO :"user";
EOSQL
)
