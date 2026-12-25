#!/usr/bin/env bash
# Only run by the image on an empty data volume. The image creates GS_USERNAME.
(
  set -eo pipefail
  source /home/opengauss/.bash_profile
  target="${OPENGAUSS_DB:-oj_db}"
  gsql -v ON_ERROR_STOP=1 -d postgres --set db="$target" <<'SQL'
CREATE DATABASE :"db" DBCOMPATIBILITY = 'PG';
SQL

  # 5.0.0 rejects accept_empty_str. PG mode already preserves '' in TEXT.
  # Strip any CR from Windows checkouts and skip only that SET.
  tr -d '\r' < /opt/oj/init_opengauss.sql |
    sed "/^SET behavior_compat_options = 'accept_empty_str';$/d" |
    gsql -v ON_ERROR_STOP=1 -d "$target"
)
