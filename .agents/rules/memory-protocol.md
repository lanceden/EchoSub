---
trigger: always_on
---
# Memory Protocol

1. 每次開啟新任務或新對話時，優先讀取 `.agents/memory/`
2. 測試完成 merge PR 後，移除分支
3. 完成階段性開發或修改重要架構後，主動更新 `active-context.md`（若有新踩坑經驗則追加至 `lessons-learned.md`）。
