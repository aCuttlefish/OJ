#!/bin/bash
export HOME=$WORK
mkdir -p "$WORK/log" "$WORK/mnesia" "$WORK/expanded"
cat >"$RABBITMQ_CONFIG_FILE" <<EOF
listeners.tcp.1 = 127.0.0.1:5672
distribution.listener.interface = 127.0.0.1
management.tcp.ip = 127.0.0.1
management.tcp.port = 15672
default_user = ${RABBITMQ_USER}
default_pass = ${RABBITMQ_PASSWORD}
EOF
echo '[rabbitmq_management].' >"$RABBITMQ_ENABLED_PLUGINS_FILE"
exec rabbitmq-server
