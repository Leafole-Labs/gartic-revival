#!/bin/bash
cd "$(dirname "$0")" || exit 1

sh ./run.sh "$@"
status=$?
if [ "$status" -ne 0 ]; then
  echo
  read -r -p "Pressione Enter para fechar..." _
fi
exit "$status"
