#!/usr/bin/env bash
# Claude Code CLI를 무인으로 한 번 돌리고, 결과가 성공인지 확인한다.
#
# 세션 출력(JSON)과 오류는 LOG_DIR에 파일로만 남긴다. 공개 로그에는 턴 수와
# 결과 종류만 찍는다. 세션 기록에는 기사와 법인명이 들어 있으므로, 워크플로는
# 이 폴더를 seal.sh로 암호화한 뒤에만 아티팩트로 올린다.
#
# 사용: run_claude.sh <이름> <최대 턴> <제한 시간(분)>
#   PROMPT                   프롬프트
#   CLAUDE_MODEL             모델
#   LOG_DIR                  세션 기록을 남길 폴더
#   CLAUDE_CODE_OAUTH_TOKEN  Claude 구독 토큰
#   RESTORE_PATHS            (선택) 다시 시도하기 전에 실행 전 상태로 되돌릴 경로들(공백 구분)
#   LIMIT_MAX_WAIT           (선택) 사용 한도에 걸렸을 때 기다릴 최대 초 (기본 18000 = 5시간)
#
# Claude 구독의 사용 한도에 걸리면, 세션 결과에 적힌 풀리는 시각까지 기다렸다가
# 한 번 더 돌린다. 기다리기 전에 RESTORE_PATHS를 실행 전 상태로 되돌려, 중간까지
# 고친 파일 위에서 다시 시작하지 않게 한다. 한도가 LIMIT_MAX_WAIT보다 늦게 풀리면
# (주간 한도 등) 기다리지 않고 실패한다.
set -uo pipefail

name="$1"
max_turns="$2"
minutes="$3"
: "${PROMPT:?PROMPT가 필요하다}"
: "${CLAUDE_MODEL:?CLAUDE_MODEL이 필요하다}"
: "${LOG_DIR:?LOG_DIR가 필요하다}"
mkdir -p "$LOG_DIR"

ALLOWED_TOOLS="Read,Write,Edit,Glob,Grep,Bash(python3:*),Bash(python:*),Bash(ls:*),Bash(cat:*),Bash(head:*),Bash(tail:*),Bash(wc:*),Bash(grep:*),Bash(find:*),Bash(jq:*)"

script_dir=$(cd "$(dirname "$0")" && pwd)
usage_limit="$script_dir/../../module2_news_pipeline/llm_review/usage_limit.py"
snapshot="$LOG_DIR/${name}.before.tar"
if [ -n "${RESTORE_PATHS:-}" ]; then
  # shellcheck disable=SC2086 # RESTORE_PATHS는 공백으로 구분한 경로 목록이라 일부러 나눈다.
  tar -cf "$snapshot" --ignore-failed-read $RESTORE_PATHS 2>/dev/null || true
fi

run_once() {
  local log="$1"
  start=$SECONDS
  timeout "${minutes}m" claude -p "$PROMPT" \
    --model "$CLAUDE_MODEL" \
    --max-turns "$max_turns" \
    --allowedTools "$ALLOWED_TOOLS" \
    --output-format json \
    > "$LOG_DIR/${log}.json" 2> "$LOG_DIR/${log}.err"
  code=$?
  took=$((SECONDS - start))

  subtype=$(jq -r '.subtype // "없음"' "$LOG_DIR/${log}.json" 2>/dev/null || echo "없음")
  # `.is_error // true`는 쓰지 않는다. jq의 //는 false도 비었다고 보고 true로 바꿔서
  # 성공한 실행까지 실패로 처리한다.
  is_error=$(jq -r 'if .is_error == false then "false" else "true" end' "$LOG_DIR/${log}.json" 2>/dev/null || echo true)
  turns=$(jq -r '.num_turns // "?"' "$LOG_DIR/${log}.json" 2>/dev/null || echo "?")
  denials=$(jq -r '.permission_denials | length? // 0' "$LOG_DIR/${log}.json" 2>/dev/null || echo "?")

  echo "${log}: ${took}초, 종료 코드 ${code}, 결과 ${subtype}, 턴 ${turns}, 거부된 명령 ${denials}개"
  if [ "$code" -ne 0 ] || [ "$subtype" != "success" ] || [ "$is_error" != "false" ]; then
    [ "$code" -eq 124 ] && echo "제한 시간 ${minutes}분을 넘겼다."
    # 사용 한도 같은 사유는 세션 결과에 있다. 법인명은 mask_corp_names.py가 가린다.
    jq -r '"사유: \(.result // "" | tostring | .[0:300])"' "$LOG_DIR/${log}.json" 2>/dev/null || true
    tail -n 3 "$LOG_DIR/${log}.err" 2>/dev/null || true
    return 1
  fi
  return 0
}

run_once "$name" && exit 0

if wait=$(python3 "$usage_limit" wait-seconds "$LOG_DIR/${name}.json"); then
  if [ "$wait" -le "${LIMIT_MAX_WAIT:-18000}" ]; then
    echo "사용 한도에 걸렸다. $((wait / 60))분 기다렸다가 다시 돌린다($(date -u -d "@$(( $(date +%s) + wait ))" '+%H:%M') UTC)."
    echo "::warning title=사용 한도::${name}: 한도가 풀릴 때까지 $((wait / 60))분 기다린다."
    sleep "$wait"
    if [ -n "${RESTORE_PATHS:-}" ] && [ -f "$snapshot" ]; then
      # shellcheck disable=SC2086 # RESTORE_PATHS는 공백으로 구분한 경로 목록이라 일부러 나눈다.
      rm -rf $RESTORE_PATHS
      tar -xf "$snapshot"
      echo "다시 돌리기 전에 실행 전 상태로 되돌렸다: ${RESTORE_PATHS}"
    fi
    run_once "${name}_retry" && exit 0
  else
    echo "사용 한도가 $((wait / 60))분 뒤에야 풀려 기다리지 않는다(최대 $(( ${LIMIT_MAX_WAIT:-18000} / 60 ))분)."
  fi
fi
echo "::error title=Claude 실행 실패::${name} (${subtype})"
exit 1
