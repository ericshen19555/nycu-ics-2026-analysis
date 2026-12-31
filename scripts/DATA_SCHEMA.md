# Local Raw Data Schema (Not Included in Public Release)

> Generated at: `2026-12-31 23:33:11 UTC+8`

為了遵守個資與著作權邊界，本公開包**不包含任何原始成績單、Judge 提交檔、E3 課程備份、學生報告 PDF 或其他同學的程式碼**。
若想在自己的課程資料上重跑 `scripts/`，請自行建立 `raw_data/` 並放入對應格式檔案：

- `raw_data/TA_Gradebook_*/`：期中公開版 HTML 匯出資料夾
- `raw_data/Gradebook_Total_Score.xlsx`：期末總成績試算表（含 `HW`, `Exercises`, `期中考  Midterm`, `期末考  Final Exam`, `總成績  Total Score`）
- `raw_data/formosa_group69_raw_*.json`：Formosa OJ 提交紀錄 JSON
- `raw_data/repos/`：各學生專題 Git Repo（腳本僅讀取 `HEAD` 追蹤檔案）
