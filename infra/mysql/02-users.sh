#!/bin/bash
set -euo pipefail

# Sync runtime MYSQL_RW_USER/MYSQL_RO_USER passwords from container environment
mysql -uroot -p"${MYSQL_ROOT_PASSWORD}" <<-EOSQL
  CREATE USER IF NOT EXISTS '${MYSQL_RW_USER:-catering_rw}'@'%' IDENTIFIED BY '${MYSQL_RW_PASSWORD}';
  ALTER USER '${MYSQL_RW_USER:-catering_rw}'@'%' IDENTIFIED BY '${MYSQL_RW_PASSWORD}';
  GRANT ALL PRIVILEGES ON \`${MYSQL_DATABASE:-catering_ops}\`.* TO '${MYSQL_RW_USER:-catering_rw}'@'%';

  CREATE USER IF NOT EXISTS '${MYSQL_RO_USER:-catering_ro}'@'%' IDENTIFIED BY '${MYSQL_RO_PASSWORD}';
  ALTER USER '${MYSQL_RO_USER:-catering_ro}'@'%' IDENTIFIED BY '${MYSQL_RO_PASSWORD}';
  REVOKE ALL PRIVILEGES, GRANT OPTION FROM '${MYSQL_RO_USER:-catering_ro}'@'%';
  GRANT SELECT ON \`${MYSQL_DATABASE:-catering_ops}\`.* TO '${MYSQL_RO_USER:-catering_ro}'@'%';

  FLUSH PRIVILEGES;
EOSQL
