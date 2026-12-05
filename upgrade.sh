#!/usr/bin/env bash
# 排課與調代課系統 — Linux / macOS / NAS 升級程式(v1.8.0 起)
#
# 把「備份 → 換 docker-compose.yml → 改 .env 的 IMAGE_TAG → pull → up -d」做成一次執行,
# 升級失敗時可以一鍵退回升級前的版本與資料。手動升級(改 IMAGE_TAG 再 pull、up -d)照樣可以用。
#
# 放在安裝目錄(docker-compose.yml 與 .env 所在的資料夾),在那裡執行:
#   bash upgrade.sh                 查詢最新版本,詢問後升級;也可以選擇退回上一版
#   bash upgrade.sh --version v1.8.1   升級到指定版本
#   bash upgrade.sh --rollback      退回上一次升級前的版本
#
# 選項:
#   --path <目錄>   安裝目錄(預設 = 本程式所在的資料夾)
#   --yes           不詢問,全部照預設回答(自動化測試用)
#
# 只適用「拉取官方映像」的部署;從原始碼建置的請用 git pull。

set -euo pipefail

REPO="begin0808/Course_Scheduling_System"
RELEASE_API="https://api.github.com/repos/${REPO}/releases/latest"
RAW_ROOT="https://raw.githubusercontent.com/${REPO}"
GUIDE_URL="https://github.com/${REPO}/blob/main/docs/deploy/upgrade.md"
VERSION_RE='^v[0-9]+\.[0-9]+\.[0-9]+$'
BACKUP_RE='^backup_[0-9]{8}_[0-9]{6}_[a-z]+\.dump$'
REVISION_RE='^[A-Za-z0-9_]+$'
# v1.4.x 以前要先升 v1.6.1 再升 v1.7.0 以後(見升級指南),不在這支程式的範圍
MIN_VERSION="v1.5.0"
# 只升級到 v1.8.0 以後:退回時是用升級後那一版的程式還原資料庫,v1.8.0 起才會先清空再還原
MIN_TARGET="v1.8.0"
APP_SERVICES="web api worker worker-ops"

# 在容器內執行的固定程式碼;檔名、原因一律以參數傳入,不拼進程式碼
BACKUP_CODE='import sys; from app.services.backup import create_backup; print(create_backup(sys.argv[1]).name)'
RESTORE_CODE='import sys; from app.services.backup import create_backup, restore_backup; from app.core.session_epoch import force_logout_all; print(create_backup(sys.argv[2]).name); restore_backup(sys.argv[1]); force_logout_all()'

TARGET=""
TARGET_GIVEN=0
ROLLBACK=0
ASSUME_YES=0
INSTALL_DIR="$(cd "$(dirname "$0")" && pwd)"

while [ $# -gt 0 ]; do
  case "$1" in
    --version)  TARGET="${2:-}"; TARGET_GIVEN=1; shift 2 ;;
    --rollback) ROLLBACK=1; shift ;;
    --path)     INSTALL_DIR="${2:-}"; shift 2 ;;
    --yes|-y)   ASSUME_YES=1; shift ;;
    -h|--help)  sed -n '2,17p' "$0"; exit 0 ;;
    *) echo "未知的選項:$1(用 --help 看說明)" >&2; exit 1 ;;
  esac
done

# ── 輸出小工具 ────────────────────────────────────────────────
if [ -t 1 ]; then
  C_HEAD=$'\033[36m'; C_OK=$'\033[32m'; C_WARN=$'\033[33m'
  C_ERR=$'\033[31m';  C_DIM=$'\033[90m'; C_OFF=$'\033[0m'
else
  C_HEAD=""; C_OK=""; C_WARN=""; C_ERR=""; C_DIM=""; C_OFF=""
fi
head_()  { printf '\n  %s%s%s\n' "$C_HEAD" "$1" "$C_OFF"; }
step_()  { printf '  → %s\n' "$1"; }
ok_()    { printf '  %s✓ %s%s\n' "$C_OK" "$1" "$C_OFF"; }
note_()  { printf '    %s%s%s\n' "$C_DIM" "$1" "$C_OFF"; }
attn_()  { printf '  %s! %s%s\n' "$C_WARN" "$1" "$C_OFF"; }
die_() {
  printf '\n  %s✗ %s%s\n' "$C_ERR" "$1" "$C_OFF"; shift
  for line in "$@"; do printf '    %s%s%s\n' "$C_WARN" "$line" "$C_OFF"; done
  printf '\n'; exit 1
}
confirm_() {
  [ "$ASSUME_YES" = 1 ] && return 0
  local a
  printf '  %s(Y/n) ' "$1"
  read -r a || a="n"
  case "$a" in ''|[Yy]*) return 0 ;; *) return 1 ;; esac
}

matches_() { [[ "$1" =~ $2 ]]; }   # matches_ <字串> <正規式>

last_line_() { grep -v '^[[:space:]]*$' | tail -n 1 | tr -d '\r' | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'; }

# 版本比較:$1 > $2 回傳 0
version_gt_() {
  local a b i x y
  a="${1#v}"; b="${2#v}"
  for i in 1 2 3; do
    x="$(printf '%s' "$a" | cut -d. -f"$i")"; y="$(printf '%s' "$b" | cut -d. -f"$i")"
    [ "$x" -gt "$y" ] && return 0
    [ "$x" -lt "$y" ] && return 1
  done
  return 1
}

download_() {  # download_ <網址> <存到哪裡>
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL --proto '=https' --max-time 60 -o "$2" "$1"
  elif command -v wget >/dev/null 2>&1; then
    wget -q -T 60 -O "$2" "$1"
  else
    return 1
  fi
}

# ── .env ─────────────────────────────────────────────────────
env_get_() {
  grep -E "^$1=" "$INSTALL_DIR/.env" 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '\r' | sed 's/^"//;s/"$//' || true
}

env_set_() {  # env_set_ <KEY> <VALUE>(VALUE 已先驗證過格式)
  local f="$INSTALL_DIR/.env" tmp="$INSTALL_DIR/.env.upgrade-tmp"
  if grep -qE "^$1=" "$f"; then
    awk -v k="$1" -v v="$2" 'BEGIN{done=0} index($0, k"=")==1 { if(!done){print k"="v; done=1}; next } {print}' "$f" > "$tmp"
  else
    { cat "$f"; [ -n "$(tail -c 1 "$f")" ] && printf '\n'; printf '%s=%s\n' "$1" "$2"; } > "$tmp"
  fi
  # 保留原檔的權限(.env 含密碼,常設為只有自己能讀)
  chmod --reference="$f" "$tmp" 2>/dev/null || chmod 600 "$tmp"
  mv -f "$tmp" "$f"
}

# ── 升級紀錄(安裝目錄的 .upgrade 資料夾)─────────────────────
# next = 進行中的升級;last = 上一次完成的升級(退回用)
slot_dir_() { printf '%s/.upgrade/%s' "$INSTALL_DIR" "$1"; }

S_FROM=""; S_TO=""; S_REVISION=""; S_BACKUP=""; S_AT=""
slot_read_() {  # 逐行讀 key=value,不用 source,避免把檔案內容當程式執行
  local f k v
  f="$(slot_dir_ "$1")/state"
  S_FROM=""; S_TO=""; S_REVISION=""; S_BACKUP=""; S_AT=""
  [ -f "$f" ] || return 1
  while IFS='=' read -r k v; do
    case "$k" in
      from) S_FROM="$v" ;; to) S_TO="$v" ;; revision) S_REVISION="$v" ;;
      backup) S_BACKUP="$v" ;; at) S_AT="$v" ;;
    esac
  done < "$f"
  return 0
}

slot_remove_() { rm -rf "$(slot_dir_ "$1")"; }
next_to_last_() { slot_remove_ last; mv "$(slot_dir_ next)" "$(slot_dir_ last)"; }

# ── 系統狀態 ─────────────────────────────────────────────────
running_version_() { docker compose exec -T api printenv APP_VERSION 2>/dev/null | last_line_ || true; }

# 資料表結構的版本(alembic)。升級前後不同 = 這次升級改了資料表,退回時要還原備份
schema_revision_() {
  local u d rev
  u="$(docker compose exec -T postgres printenv POSTGRES_USER 2>/dev/null | last_line_)" || return 0
  d="$(docker compose exec -T postgres printenv POSTGRES_DB 2>/dev/null | last_line_)" || return 0
  rev="$(docker compose exec -T postgres psql -U "$u" -d "$d" -tAc 'select version_num from alembic_version' 2>/dev/null | last_line_)" || return 0
  matches_ "$rev" "$REVISION_RE" && printf '%s' "$rev"
  return 0
}

latest_version_() {
  local tmp tag
  tmp="$(mktemp)"
  if download_ "$RELEASE_API" "$tmp"; then
    tag="$(grep -m 1 '"tag_name"' "$tmp" | sed -E 's/.*"tag_name"[[:space:]]*:[[:space:]]*"([^"]+)".*/\1/')"
    matches_ "$tag" "$VERSION_RE" && printf '%s' "$tag"
  fi
  rm -f "$tmp"
  return 0
}

show_failure_() {
  printf '\n'
  docker compose ps || true
  printf '\n'
  note_ 'api 最後幾行紀錄:'
  docker compose logs --tail 30 api || true
}

wait_version_() {
  local now
  step_ "啟動 $1(資料表有變更時會稍久,最多等 10 分鐘)…"
  docker compose up -d --wait --wait-timeout 600 || return 1
  now="$(running_version_)"
  if [ "$now" != "$1" ]; then
    attn_ "系統回報的版本是「${now}」,不是 $1。"
    return 1
  fi
  return 0
}

# 升級完成後,把升級程式本身也換成新版(下次升級用新版的程式)
update_self_() {
  local tmp="$INSTALL_DIR/.upgrade/upgrade.sh.new"
  if download_ "$RAW_ROOT/$1/upgrade.sh" "$tmp" 2>/dev/null && grep -q '排課與調代課系統 — Linux / macOS / NAS 升級程式' "$tmp"; then
    chmod +x "$tmp"
    mv -f "$tmp" "$INSTALL_DIR/upgrade.sh"   # 換新檔(不覆寫正在執行的這份內容)
  fi
  rm -f "$tmp"
}

# ══ 退回 ═════════════════════════════════════════════════════
# rollback_ <slot> [after-failure]
rollback_() {
  local slot="$1" after="${2:-}" dir now_rev restore=0 now a out presafe
  dir="$(slot_dir_ "$slot")"
  if ! slot_read_ "$slot" || [ ! -f "$dir/env" ] || [ ! -f "$dir/docker-compose.yml" ]; then
    die_ '找不到上一次升級的紀錄,無法自動退回。' \
      '這台主機可能是手動升級的。請照升級指南的「退回舊版」步驟處理:' "$GUIDE_URL"
  fi
  if ! matches_ "$S_FROM" "$VERSION_RE" || ! matches_ "$S_BACKUP" "$BACKUP_RE"; then
    die_ '升級紀錄的內容不正確,無法自動退回。' "請照升級指南的「退回舊版」步驟處理:$GUIDE_URL"
  fi

  if [ -z "$after" ] && [ "$slot" = last ]; then
    now="$(running_version_)"
    if [ -n "$now" ] && [ "$now" != "$S_TO" ]; then
      die_ "目前執行的是 ${now},不是上一次升級到的 ${S_TO}。" \
        '升級之後又換過版本(可能手動升級過),這份紀錄已經不適用,為了安全不自動退回。' \
        "請照升級指南的「退回舊版」步驟處理:$GUIDE_URL"
    fi
  fi

  now_rev="$(schema_revision_)"
  { [ -z "$now_rev" ] || [ "$now_rev" != "$S_REVISION" ]; } && restore=1

  head_ "退回 $S_FROM"
  if [ "$restore" = 1 ]; then
    attn_ '這次升級改了資料表,退回時要用升級前的備份還原資料庫。'
    note_ "備份:${S_BACKUP}(建立於 ${S_AT})"
    if [ -z "$after" ]; then
      printf '\n'
      attn_ "資料會回到 ${S_AT} 的狀態;這之後登記的請假、調代課等資料都會不見。"
      note_ '還原前會先把目前的資料另外備份一份(在「系統管理 → 資料備份與還原」標示「還原前保護」)。'
      if [ "$ASSUME_YES" != 1 ]; then
        printf '  確定要退回嗎?(輸入「確定」繼續,其他任意鍵取消) '
        read -r a || a=""
        if [ "$a" != "確定" ]; then printf '\n  已取消,系統沒有任何變動。\n'; exit 0; fi
      fi
    fi
  else
    note_ '這次升級沒有改資料表,只換回舊版程式,資料全部保留。'
    if [ -z "$after" ] && ! confirm_ "確定要退回 $S_FROM 嗎?"; then
      printf '  已取消,系統沒有任何變動。\n'; exit 0
    fi
  fi

  step_ '停止系統…'
  # shellcheck disable=SC2086 # 服務名稱要分開傳
  docker compose stop $APP_SERVICES >/dev/null 2>&1 || true

  if [ "$restore" = 1 ]; then
    step_ '還原資料庫(先把目前的資料另外備份一份)…'
    if ! out="$(docker compose run --rm --no-deps -T --entrypoint python worker-ops \
          -c "$RESTORE_CODE" "$S_BACKUP" presafe 2>&1)"; then
      printf '%s\n' "$out"
      die_ '資料庫還原失敗,設定沒有改動。' \
        '系統目前是停止的。要先恢復使用,請在這個資料夾執行:docker compose up -d' \
        "也可以到「系統管理 → 資料備份與還原」選 ${S_BACKUP} 按「還原」," \
        "再照升級指南把 IMAGE_TAG 改回 ${S_FROM}。"
    fi
    presafe="$(printf '%s\n' "$out" | tr -d '\r' | grep -E "$BACKUP_RE" | head -n 1 || true)"
    ok_ '資料庫已還原'
    [ -n "$presafe" ] && note_ "還原前的資料備份為 $presafe"
  fi

  step_ '換回升級前的設定檔…'
  cp -p "$dir/docker-compose.yml" "$INSTALL_DIR/docker-compose.yml"
  cp -p "$dir/env" "$INSTALL_DIR/.env"
  # 釘在明確的版本:原本是 latest 的話,不釘住會又拉到新版
  env_set_ IMAGE_TAG "$S_FROM"

  step_ "下載 $S_FROM 的映像…"
  docker compose pull --quiet || attn_ '映像下載失敗,改用這台主機上已有的映像。'
  if ! wait_version_ "$S_FROM"; then
    show_failure_
    die_ "$S_FROM 沒有正常啟動。" '設定已換回升級前的樣子。請把上面的訊息存下來,到 LINE 社群或 GitHub Issues 詢問。'
  fi
  slot_remove_ "$slot"
  head_ "已退回 $S_FROM"
  note_ ".env 的 IMAGE_TAG 已設為 ${S_FROM}。"
  [ "$restore" = 1 ] && note_ '資料已還原,所有人要重新登入。'
  exit 0
}

# ══ 升級 ═════════════════════════════════════════════════════
upgrade_() {
  local from="$1" target="$2" slot out backup revision tag
  slot="$(slot_dir_ next)"
  slot_remove_ next
  mkdir -p "$slot"
  chmod 700 "$INSTALL_DIR/.upgrade" "$slot" 2>/dev/null || true

  head_ '[1/5] 升級前備份'
  out="$(docker compose exec -T worker-ops python -c "$BACKUP_CODE" preupgrade 2>&1)" || true
  backup="$(printf '%s\n' "$out" | last_line_)"
  if ! matches_ "$backup" "$BACKUP_RE"; then
    slot_remove_ next
    printf '%s\n' "$out"
    die_ '備份失敗,沒有升級。' '常見原因:硬碟空間不足。系統沒有任何變動。'
  fi
  ok_ "已備份:$backup"

  head_ '[2/5] 保存目前的設定'
  cp -p "$INSTALL_DIR/docker-compose.yml" "$slot/docker-compose.yml"
  cp -p "$INSTALL_DIR/.env" "$slot/env"
  revision="$(schema_revision_)"
  tag="$(env_get_ IMAGE_TAG)"
  printf 'from=%s\nto=%s\ntag=%s\nrevision=%s\nbackup=%s\nat=%s\n' \
    "$from" "$target" "$tag" "$revision" "$backup" "$(date '+%Y-%m-%d %H:%M')" > "$slot/state"
  ok_ "已保存在 $slot"

  head_ "[3/5] 下載 $target 的設定檔"
  if ! download_ "$RAW_ROOT/$target/docker-compose.yml" "$slot/docker-compose.yml.new"; then
    slot_remove_ next
    die_ '下載 docker-compose.yml 失敗,沒有升級。' '請確認這台主機能連上 GitHub。系統沒有任何變動。'
  fi
  if ! grep -q 'course_scheduling_system-api' "$slot/docker-compose.yml.new" || ! grep -q '^services:' "$slot/docker-compose.yml.new"; then
    slot_remove_ next
    die_ '下載的 docker-compose.yml 內容不正確,沒有升級。' '系統沒有任何變動。'
  fi
  mv -f "$slot/docker-compose.yml.new" "$INSTALL_DIR/docker-compose.yml"
  env_set_ IMAGE_TAG "$target"
  ok_ "docker-compose.yml 已更新,.env 的 IMAGE_TAG 改為 $target"

  head_ "[4/5] 下載 $target 的映像(視網路速度約需數分鐘)"
  if ! docker compose pull; then
    cp -p "$slot/docker-compose.yml" "$INSTALL_DIR/docker-compose.yml"
    cp -p "$slot/env" "$INSTALL_DIR/.env"
    slot_remove_ next
    die_ '映像下載失敗,設定已改回原樣,系統照舊運作。' '常見原因:網路不通,或學校防火牆擋住 ghcr.io。稍後再試一次即可。'
  fi
  ok_ '映像下載完成'

  head_ "[5/5] 啟動 $target"
  if ! wait_version_ "$target"; then
    show_failure_
    printf '\n'
    attn_ "$target 沒有正常啟動。"
    if confirm_ "要退回原本的 $from 嗎?(建議)"; then
      rollback_ next after-failure
    fi
    next_to_last_
    die_ "沒有退回。系統停在 ${target},可能無法正常使用。" \
      '之後要退回,執行 bash upgrade.sh --rollback 即可。' \
      '請把上面的訊息存下來,到 LINE 社群或 GitHub Issues 詢問。'
  fi

  next_to_last_
  update_self_ "$target"
  head_ "已升級到 $target"
  note_ "升級前的備份:${backup}(在「系統管理 → 資料備份與還原」)"
  note_ "有問題要退回 ${from}:執行 bash upgrade.sh --rollback"
  note_ "改了什麼:https://github.com/${REPO}/releases/tag/${target}"
  exit 0
}

# ══ 主流程 ═══════════════════════════════════════════════════
printf '\n  %s排課與調代課系統 · 升級程式%s\n' "$C_HEAD" "$C_OFF"
printf '  %s─────────────────────────────%s\n' "$C_DIM" "$C_OFF"

if [ ! -f "$INSTALL_DIR/docker-compose.yml" ] || [ ! -f "$INSTALL_DIR/.env" ]; then
  die_ "這個資料夾不是排課系統的安裝目錄:$INSTALL_DIR" \
    '升級程式要放在 docker-compose.yml 與 .env 所在的資料夾(安裝時預設是 ~/scheduling)。' \
    '也可以用 --path 指定,例如:bash upgrade.sh --path /opt/scheduling'
fi
if [ -d "$INSTALL_DIR/backend" ] || [ -e "$INSTALL_DIR/.git" ]; then
  die_ '這是從原始碼建置的部署,升級程式不適用。' \
    '請在這個資料夾執行 git pull,再 docker compose up -d --build(見升級指南的方式 B)。'
fi
command -v docker >/dev/null 2>&1 || die_ '找不到 Docker。'
if ! docker info >/dev/null 2>&1; then
  if docker info 2>&1 | grep -i 'permission denied' >/dev/null; then
    die_ '目前的使用者沒有權限操作 Docker。' '這次請改用:sudo bash upgrade.sh'
  fi
  die_ 'Docker 已安裝,但引擎沒有在執行。' '請先啟動 Docker(例如 sudo systemctl start docker)。'
fi
docker compose version >/dev/null 2>&1 || die_ '這個 Docker 沒有 Compose 外掛(需要 docker compose v2)。'
cd "$INSTALL_DIR"

# 上一次升級中途被打斷(關機、關掉視窗)
if slot_read_ next; then
  attn_ "上一次升級(${S_FROM} → ${S_TO})沒有完成。"
  if [ "$(running_version_)" = "$S_TO" ]; then
    note_ "系統已經是 ${S_TO},當作升級完成。"
    next_to_last_
  elif confirm_ "要退回升級前的 $S_FROM 嗎?(建議)"; then
    rollback_ next after-failure
  else
    exit 1
  fi
fi

[ "$ROLLBACK" = 1 ] && rollback_ last

running="$(docker compose ps --status running --services 2>/dev/null || true)"
for svc in api worker-ops postgres; do
  if ! grep -x "$svc" <<<"$running" >/dev/null; then
    die_ "系統沒有完整在執行(缺少 ${svc}),先不升級。" \
      "請在 $INSTALL_DIR 執行 docker compose up -d,確認系統能正常使用後再升級。"
  fi
done

current="$(running_version_)"
if ! matches_ "$current" "$VERSION_RE"; then
  die_ "讀不到正式的版本號(目前:「${current}」)。" '升級程式只適用官方發布的版本(例如 v1.7.10)。'
fi
if version_gt_ "$MIN_VERSION" "$current"; then
  die_ "目前是 ${current},要先手動升級。" 'v1.4.x 以前要先升到 v1.6.1,再升到新版。請照升級指南操作:' "$GUIDE_URL"
fi

if [ -n "$TARGET" ]; then
  matches_ "$TARGET" "$VERSION_RE" || die_ "版本號格式不對:$TARGET" '請寫成 v1.8.1 這種格式。'
else
  step_ '查詢最新版本…'
  TARGET="$(latest_version_)"
fi

can_rollback=0
if slot_read_ last && [ "$S_TO" = "$current" ]; then can_rollback=1; fi

printf '\n  目前版本:%s\n' "$current"
label='最新版本'; [ "$TARGET_GIVEN" = 1 ] && label='指定版本'
if [ -n "$TARGET" ]; then printf '  %s:%s\n' "$label" "$TARGET"; else attn_ '無法連線到 GitHub 查詢最新版本。'; fi

newer=0
if [ -n "$TARGET" ] && version_gt_ "$TARGET" "$current"; then newer=1; fi
if [ "$newer" = 1 ] && version_gt_ "$MIN_TARGET" "$TARGET"; then
  die_ "升級程式只能升級到 ${MIN_TARGET} 以後的版本。" "要升級到 ${TARGET},請照升級指南手動升級:$GUIDE_URL"
fi
if [ "$newer" = 0 ] && [ "$can_rollback" = 0 ]; then
  [ -n "$TARGET" ] && { printf '\n'; ok_ '已經是最新版本,不需要升級。'; }
  exit 0
fi

printf '\n'
[ "$newer" = 1 ] && printf '  1. 升級到 %s\n' "$TARGET"
[ "$can_rollback" = 1 ] && printf '  2. 退回上一版 %s\n' "$S_FROM"
printf '  0. 離開\n'
if [ "$ASSUME_YES" = 1 ]; then
  if [ "$newer" = 1 ]; then choice=1; else choice=0; fi
else
  printf '  請選擇 '
  read -r choice || choice=0
fi

if [ "$choice" = 1 ] && [ "$newer" = 1 ]; then
  note_ "這個版本改了什麼:https://github.com/${REPO}/releases/tag/${TARGET}"
  note_ '升級時系統會暫停幾分鐘,請先確認沒有人正在排課或匯出。'
  confirm_ "確定要從 $current 升級到 $TARGET 嗎?" || exit 0
  upgrade_ "$current" "$TARGET"
elif [ "$choice" = 2 ] && [ "$can_rollback" = 1 ]; then
  rollback_ last
fi
exit 0
