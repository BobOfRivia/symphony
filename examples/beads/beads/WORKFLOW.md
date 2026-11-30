---
tracker:
  kind: beads
  required_labels: [symphony]
  active_states: [open, in_progress]
  terminal_states: [closed]
observability:
  dashboard_enabled: false
polling:
  interval_ms: 4000
workspace:
  root: $SYMPHONY_WORKSPACE_ROOT
hooks:
  after_create: |
    cp -R "$FRONTEND_SEED/." . && python3 "$BEADS_HELPER" seed "${PWD##*/}"
  before_run: |
    python3 "$BEADS_HELPER" claim "${PWD##*/}"
agent:
  max_concurrent_agents: 1
  max_turns: 3
codex:
  command: codex app-server
  approval_policy: never
  thread_sandbox: workspace-write
---
你在独立前端工作区承担 Beads 工单 {{ issue.identifier }}：{{ issue.title }}。
{{ issue.description }}

使用本工作区已有的文件。首次执行先把对验收条件和下一步改动的理解写入 CHECKPOINT.md。
恢复执行时读取并沿用这份记录，保留原件。先观察初始页面的具体问题，再实现工单。
交回前按工单的验收条件走通实际用户路径。调用 beads_submit_for_review 并给出能在本页面
重放的 steps，每一步用 action、CSS selector 和字符串 value 表示。可用 fill、click、
select、reload、text（可见文本包含）、value（控件值相等）、count（元素个数相等）。
最后一步必须断言与任务相关的用户可观察结果。工单验收条件中已有 browser-steps 代码块时，
宿主优先执行其中的步骤。宿主使用真实 Chrome 在初始版和候选版执行验收，将截图、录像和
实测结果挂回本单与已关闭的直接前置单。验收失败时查看反馈，修正后再交回。
