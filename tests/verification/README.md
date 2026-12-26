# Báº±ng chá»©ng & Ká»‹ch báº£n Kiá»ƒm thá»­ Há»‡ thá»‘ng NTX

ThÆ° má»¥c nÃ y lÆ°u toÃ n bá»™ ká»‹ch báº£n kiá»ƒm thá»­ xÃ¡c minh Ä‘á»™c láº­p (ngoáº¡i tuyáº¿n & toÃ n trÃ¬nh) cÃ¹ng nháº­t kÃ½ cháº¡y thá»±c táº¿ Ä‘á»‘i chiáº¿u vá»›i **Báº£ng 15** trong bÃ¡o cÃ¡o Ä‘á»“ Ã¡n.

## 1. Ká»‹ch báº£n kiá»ƒm thá»­ cÃ³ thá»ƒ cháº¡y láº¡i
| Tá»‡p ká»‹ch báº£n | Pháº¡m vi | CÃ¡ch cháº¡y |
|---|---|---|
| `test_blite_offline.py` | 12/12 kiá»ƒm tra lÃµi Backend + Frontend ngoáº¡i tuyáº¿n (0 káº¿t ná»‘i DB váº­n hÃ nh) | `python tests/verification/test_blite_offline.py` |
| `verify_crm_crud_offline.mjs` | 2/2 há»£p Ä‘á»“ng ghi CRM (7 luá»“ng CRUD/phÃ¢n cÃ´ng) & RBAC 4 vai trÃ² trÃªn giao diá»‡n | `node tests/verification/verify_crm_crud_offline.mjs` |
| `verify_e2e_api_wo6.py` | 42/42 ká»‹ch báº£n API ná»n táº£ng trÃªn cá»¥m Docker PostgreSQL 16.16 cÃ´ láº­p | `NTX_QA_ACCOUNTS_FILE=... python tests/verification/verify_e2e_api_wo6.py` |
| `verify_e2e_new_features.py` | 19/19 ká»‹ch báº£n API má»Ÿ rá»™ng (7 luá»“ng CRUD CRM tháº­t, KAG Predictor, audit_logs) | `NTX_QA_ACCOUNTS_FILE=... python tests/verification/verify_e2e_new_features.py` |
| `verify_e2e_ui_full.mjs` | Kiá»ƒm thá»­ giao diá»‡n trÃ¬nh duyá»‡t Chromium toÃ n trÃ¬nh trÃªn 4 vai trÃ² (0 lá»—i console/JS/5xx) | `NTX_QA_ACCOUNTS_FILE=... node tests/verification/verify_e2e_ui_full.mjs` |

## 2. Nháº­t kÃ½ cháº¡y thá»±c táº¿ (`evidence/`)
- `evidence/01_offline_backend_frontend_12_tests_log.txt` â€” Nháº­t kÃ½ cháº¡y bá»™ kiá»ƒm thá»­ lÃµi 12/12 ngoáº¡i tuyáº¿n.
- `evidence/02_pg_new_features_19_summary_log.txt` & `evidence/05_pg_new_features_19_e2e_log.txt` â€” Nháº­t kÃ½ cháº¡y 19/19 ká»‹ch báº£n API má»Ÿ rá»™ng trÃªn PostgreSQL 16.16 cÃ´ láº­p.
- `evidence/03_system_and_tests.txt` â€” Nháº­t kÃ½ nguyÃªn vÄƒn cÃ¡c bá»™ kiá»ƒm thá»­ Frontend (`7/7` auth, `6/6` contracts, `6/6` ML gá»“m `4/4` biáº¿n trá»… vÃ  `2/2` khÃ³a so sÃ¡nh/cháº©n Ä‘oÃ¡n, `35/35` quáº£n trá»‹ RBAC mÃ´ phá»ng, `tsc`, `vite build`).
- `evidence/04_pg_wo6_42_e2e_log.txt` â€” Nháº­t kÃ½ cháº¡y 42/42 ká»‹ch báº£n API ná»n táº£ng trÃªn PostgreSQL 16.16 cÃ´ láº­p.
- `evidence/06_chromium_ui_full_e2e_log.txt` â€” Nháº­t kÃ½ cháº¡y kiá»ƒm thá»­ trÃ¬nh duyá»‡t Chromium E2E trÃªn 4 vai trÃ².
