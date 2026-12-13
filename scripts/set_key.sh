#!/bin/sh
# Save an Anthropic API key for the OpenCode runs. Typed text stays hidden; nothing is printed or exported.
set -eu
dir="$HOME/.config/agent-leak-guard"; file="$dir/anthropic-key"
umask 077
mkdir -p "$dir"
printf 'Paste the Anthropic API key, then press Enter (it stays hidden): '
trap 'stty echo' EXIT INT TERM
stty -echo; IFS= read -r key; stty echo
echo
case "$key" in
  sk-ant-*) printf '%s\n' "$key" > "$file"; chmod 600 "$file"; echo "Saved to $file" ;;
  *) echo "That does not look like an Anthropic key (sk-ant-...). Nothing saved."; exit 1 ;;
esac
