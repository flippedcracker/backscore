#!/usr/bin/env bash
# Build this working copy on the Docker server and run it next to the real app as a test container.
#
#   ./scripts/test-on-server.sh          build and (re)start the test container
#   ./scripts/test-on-server.sh logs     follow its logs
#   ./scripts/test-on-server.sh stop     remove it
#
# Settings come from scripts/test-server.env (gitignored), for example:
#   TEST_HOST=myserver                    # ssh host
#   TEST_PORT=8197
#   TEST_URL=http://192.168.1.10:8197    # optional: address to open, if the ssh host name is not resolvable
#   MOVIES=/mnt/user/Movies
#   TV=/mnt/user/TV
#   TEST_APPDATA=/mnt/user/appdata/backscore-test   # its own cache and profiles, apart from the real app
#   DEV_LOGIN_USER=tester                 # optional: Sign in without Authelia (LAN test only)
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f scripts/test-server.env ] && . scripts/test-server.env
: "${TEST_HOST:?Set TEST_HOST in scripts/test-server.env}"
TEST_PORT="${TEST_PORT:-8197}"
MOVIES="${MOVIES:-/mnt/user/Movies}"
TV="${TV:-/mnt/user/TV}"
TEST_APPDATA="${TEST_APPDATA:-/mnt/user/appdata/backscore-test}"
NAME=backscore-test
SRC=/tmp/backscore-test-src

case "${1:-up}" in
  logs) exec ssh "$TEST_HOST" "docker logs -f --tail 50 $NAME" ;;
  stop) ssh "$TEST_HOST" "docker rm -f $NAME >/dev/null 2>&1; docker rmi backscore:test >/dev/null 2>&1; rm -rf $SRC"; echo "Stopped."; exit ;;
  up) ;;
  *) echo "usage: $0 [up|logs|stop]" >&2; exit 2 ;;
esac

rsync -a --delete --exclude .git --exclude .venv --exclude .dev --exclude __pycache__ ./ "$TEST_HOST:$SRC/"
ssh "$TEST_HOST" "set -e
  docker build -q -t backscore:test $SRC >/dev/null
  docker rm -f $NAME >/dev/null 2>&1 || true
  mkdir -p $TEST_APPDATA/cache $TEST_APPDATA/data
  docker run -d --name $NAME --restart no -p $TEST_PORT:8080 \
    -e APP_NAME='BackScore (test)' \
    ${DEV_LOGIN_USER:+-e AUTH_MODE=authelia -e DEV_LOGIN_USER=$DEV_LOGIN_USER} \
    -v '$MOVIES':/media:ro -v '$TV':/tv:ro \
    -v $TEST_APPDATA/cache:/cache -v $TEST_APPDATA/data:/data \
    backscore:test >/dev/null
  sleep 4
  docker ps --filter name=$NAME --format '{{.Names}}: {{.Status}}'
  docker logs $NAME 2>&1 | grep -iE 'error|traceback|warning' || true"
echo "Test app: ${TEST_URL:-http://$TEST_HOST:$TEST_PORT}"
