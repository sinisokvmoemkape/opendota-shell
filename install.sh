#!/bin/sh
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
bin_dir="${HOME}/.local/bin"
mkdir -p "$bin_dir"
cat > "$bin_dir/opendotashell" <<EOF
#!/bin/sh
exec python3 "$project_dir/opendota.py" "\$@"
EOF
chmod +x "$bin_dir/opendotashell"
printf 'Установлено: %s/opendotashell\n' "$bin_dir"
case ":${PATH}:" in
  *":$bin_dir:"*) ;;
  *) printf 'Добавьте в PATH: export PATH="$bin_dir:\$PATH"\n' ;;
esac
