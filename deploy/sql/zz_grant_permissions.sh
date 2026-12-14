#!/usr/bin/env bash
# 动态授予 OpenGauss 业务用户权限（按字典序在 init_opengauss.sql 之后执行）
# 自动适配 .env 中的 OPENGAUSS_DB / OPENGAUSS_USER
(
  set -euo pipefail
  if ! command -v gsql >/dev/null 2>&1 && [ -f /home/omm/.bashrc ]; then
    # shellcheck disable=SC1091
    source /home/omm/.bashrc
  fi
  TARGET_DB="${GS_DB:-oj_db}"
  TARGET_USER="${GS_USERNAME:-gaussdb}"
  gsql -v ON_ERROR_STOP=1 --dbname "$TARGET_DB" --set db="$TARGET_DB" --set user="$TARGET_USER" <<-'EOSQL'
    ALTER DATABASE :"db" SET behavior_compat_options = 'accept_empty_str';
    GRANT ALL PRIVILEGES ON DATABASE :"db" TO :"user";
    GRANT USAGE, CREATE ON SCHEMA public TO :"user";
    GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO :"user";
    GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO :"user";
    ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO :"user";
    ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO :"user";
EOSQL
)
