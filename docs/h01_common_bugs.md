<!-- PUBLIC DE-IDENTIFIED RELEASE -->
> **版本與資料快照時間戳（Release & Data Snapshots）**
>
> | 項目 | 時間 / 版本 | 說明 |
> |---|---|---|
> | **Public Release 打包時間** | `2026-12-31 23:33:11 UTC+8` | 本公開版由本地 Pipeline 自動產生，已於打包階段完成去識別化 |
> | **期中公開版成績單 (HTML)** | `2026-11-16` | n = 98（未公開原始檔） |
> | **期末考 Formosa OJ Dump** | `2026-12-22 13:21:24 UTC+8` | 1,146 筆提交（含 6 筆考前測試；未公開原始檔） |
> | **E3 期末成績公告 (`151809`)** | `2026-12-30 23:59 UTC+8` | 僅保留結構化摘要與統計結論 |
> | **期末總成績表 (XLSX)** | `2026-12-31` | n = 88（未公開原始檔） |
> | **原創 `H01` 測試套件** | `2026-12-15 21:42:41 UTC+8` | 作者 `115550025 沈宗叡` 原創測資與腳本 |
>
> *去識別化聲明：本公開版僅保留作者本人（`115550025 沈宗叡` / `ericshen19555`），其餘所有學號、姓名、GitHub Handle、Repo 名稱與助教資訊均已於建置階段替換為固定編號（`Student #XX` / `Repo #XX` / `TA #XX`）。*

---

# H01 Single-Test Hack 9 個陣亡 Repo 錯因總整理

> 完整結構化 JSON 證據（含精確檔案／函式／行號）見 `h01_hack_analysis/h01_root_causes.json`；評分倒掛量化見 `h01_hack_analysis/h01_scoring_paradox.json`。

H01 測試共掃描 44 個 repo，**35 個 PASS、9 個 HACKED**。令人驚訝的是，這 9 個 repo 的陣亡原因高度集中在 **3 個教科書級的 C 語言陷阱**（全部都有出現 3 次！）。

> **⚠️ 評分悖論警示（詳見 [FINAL_REPORT.md 第十一章](../README.md)）**
> 單靠 `H01` 這一筆 100% 符合規格書的測資就能直接打穿 9 個 Repo（明顯 hackable），但最終專題成績卻呈現明顯倒掛：
> - **Top 6 裡一半（3/6）都是 H01 HACKED**：`#2` `Repo #24`（**92.00**）、`#4` `Repo #35`（**86.13**）、`#6` `Repo #43`（**75.38**，且報告缺 AI 章節）。
> - **破 70 分比例**：`HACKED` 組 **`3/9 = 33.3%`** 反而是 `PASS` 組 **`4/34 = 11.8%`** 的近 3 倍；兩組中位數完全相同（**`69.75` vs `69.75`**）。
> - 排除唯一 `SIGABRT` 的 `Repo #10`（`42.50`）後，其餘 **8 位 HACKED 均分 `73.72` 高於 34 位 PASS 的 `70.73`（`+2.99`）**。

---

## 一、三大高頻共同踩坑（各佔 3/9 Repo）

### 1. **`char name[32]` + `fgets(name, 32, fp)` 差 1 byte 爆炸**（3 人，含兩位高分大神！）
- **中招名單**：
  - `Repo #24`（FP `92.0`）— `store.c :: cmd_load :: lines 656-671`
  - `Repo #35`（FP `86.13`）— `fileio.c :: process_load :: lines 28-35`
  - `Repo #08` — `file.c :: load_file :: lines 155, 183-185, 200-228`
- **為什麼炸掉**：規格允許商品名稱最長 **31 字元**；在 `SAVE` 存檔檔中，該行包含 `\n` 共 32 字元，**加上 `\0` 其實需要 `33 bytes`（建議至少開 64+）**！結果 3 人都不約而同宣告 `char name[32]` + `fgets(name, 32, fp)`，導致 `S31`（31 個空白的名稱）讀滿後把 `\n` 留在串流裡，後續所有 `fgets` 全部錯位一行：
  - `Repo #24` 與 `Repo #35`：遺失 `S1`、`S31`，`F` 的庫存變 `0`。
  - `Repo #08`：解析失敗跳 `goto bad;`，但 `main.c` 把回傳 `0` 一律當成 `ERR FILE_OPEN`，誤報開檔失敗並保留了舊車 `TempC`。
- *（同源加映：`Repo #10` 也是被同一個 `S31` 名稱一劍穿心，詳見下方。）*

### 2. **`CHECKOUT` 驗證失敗提早 `return`，忘記關閉購物車！**（3 人）
- **中招名單**：
  - `Repo #12` — `store.c :: CHECKOUT :: lines 344-358`
  - `Repo #23` — `store.c :: cmd_checkout :: lines 253-286`
  - `Repo #43` — `src/checkout.c :: checkout :: lines 40-59`
- **為什麼炸掉**：規格規定無論結帳成功或因 `ERR NO_PRICE` / `ERR INSUFFICIENT` 失敗，該購物車都要關閉。這 3 份程式都把關車寫在函式尾端，前面檢查失敗直接 `return;`，導致後續重複 `CHECKOUT K7` 或 `ADD K6 A 1` 未回傳 `ERR NO_CART`；`Repo #23` 甚至把固定 `carts[10]` 槽位塞滿，害後面的 `W1C8`、`W1C9` 開不起來。

### 3. **達贈品門檻但 0 件可送時，`GIFT none` 與 `GIFT_SHORT` 漏印或互斥！**（3 人）
- **中招名單**：
  - `Repo #01` — `store.c :: cmd_checkout :: lines 423-455`（只在 `want_gift == 0` 印 `GIFT none`，`want_gift=2` 但送 0 件時漏印 `GIFT none`）
  - `Repo #39` — `store.c :: cmd_checkout :: lines 351-355`（誤用互斥 `if (gifts_given==0) ... else if (gifts_given<gifts)`，漏印 `GIFT_SHORT 2`）
  - `Repo #12` — `store.c :: CHECKOUT :: lines 417-452`（同 `Repo #01`，雙重踩雷！）

---

## 二、個別獨有踩坑（3 項）

| Repo | 踩坑類型 | 精確位置與成因 |
|---|---|---|
| `Repo #10` | **Stack Smashing (`SIGABRT`)** | `src/product.h:3,18` 把 `MAX_NAME_SIZE` 設為 **20**，遇 31 字元名稱 `S31` 時，`add_batch` 用無邊界 `copy_a_to_b` 直接寫爆堆疊 canary。 |
| `Repo #23` | **檢查順序違反 ASCII 單次遍歷** | `store.c:253-286` 把「依 pid 排序」寫在 line 279，且拆成「先全檢 `price == -1`、再全檢 `stock`」兩輪，導致 K7 先報後方的 `U` (`ERR NO_PRICE`) 而非前方的 `A` (`ERR INSUFFICIENT A`)。 |
| `Repo #35` | **私加未規定上限 + 靜默吞錯** | `store.c :: process_add` 偷塞購物車總量 `<= 1000` 上限，回傳 `-2` 卻未處理，讓後半段 `ADD C2 D 999/1000` 無聲消失。 |

---

## 三、9 個 Repo 速查總表

| Repo | H01 失敗點 | 主要類別 | 備註 |
|---|---|---|---|
| `Repo #01` | `L218: CHECKOUT CA` | `gift_output_formatting` | 漏 `GIFT none` |
| `Repo #39` | `L218: CHECKOUT CA` | `gift_output_formatting` | 漏 `GIFT_SHORT 2` |
| `Repo #12` | `L57: CHECKOUT K7` | `checkout_cart_not_closed_on_error` + `gift` | 雙重踩雷 |
| `Repo #23` | `L56: CHECKOUT K7` | `checkout_validation_order_and_cart_leak` | 雙重踩雷 + 槽位耗盡 |
| `Repo #43` | `L57: CHECKOUT K7` | `checkout_cart_not_closed_on_error` | `removeCart` 只在函式尾端 |
| `Repo #24` | `L28: QUERY S31` | `load_parse_buffer_truncation` | `char name[32]` 少 1 byte |
| `Repo #35` | `L28: QUERY S31` | `load_parse_buffer_truncation` + 隱藏上限 | `char name[32]` + 上限 1000 |
| `Repo #08` | `L26: LOAD state_01.txt` | `load_parse_buffer_truncation` | `char name[32]` 誤報 `ERR FILE_OPEN` |
| `Repo #10` | `SIGABRT` | `memory_crash_ub` | `MAX_NAME_SIZE 20` 爆 stack |
