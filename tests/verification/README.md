# Bằng chứng & Kịch bản Kiểm thử Hệ thống NTX

Thư mục này lưu toàn bộ kịch bản kiểm thử xác minh độc lập (ngoại tuyến & toàn trình) cùng nhật ký chạy thực tế đối chiếu với **Bảng 15** trong báo cáo đồ án.

## 1. Kịch bản kiểm thử có thể chạy lại
| Tệp kịch bản | Phạm vi | Cách chạy |
|---|---|---|
| `test_blite_offline.py` | 12/12 kiểm tra lõi Backend + Frontend ngoại tuyến (0 kết nối DB vận hành) | `python tests/verification/test_blite_offline.py` |
| `verify_crm_crud_offline.mjs` | 2/2 hợp đồng ghi CRM (7 luồng CRUD/phân công) & RBAC 4 vai trò trên giao diện | `node tests/verification/verify_crm_crud_offline.mjs` |
| `verify_e2e_api_wo6.py` | 42/42 kịch bản API nền tảng trên cụm Docker PostgreSQL 16.16 cô lập | `NTX_QA_ACCOUNTS_FILE=... python tests/verification/verify_e2e_api_wo6.py` |
| `verify_e2e_new_features.py` | 19/19 kịch bản API mở rộng (7 luồng CRUD CRM thật, KAG Predictor, audit_logs) | `NTX_QA_ACCOUNTS_FILE=... python tests/verification/verify_e2e_new_features.py` |
| `verify_e2e_ui_full.mjs` | Kiểm thử giao diện trình duyệt Chromium toàn trình trên 4 vai trò (0 lỗi console/JS/5xx) | `NTX_QA_ACCOUNTS_FILE=... node tests/verification/verify_e2e_ui_full.mjs` |

## 2. Nhật ký chạy thực tế (`logs/`)
- `logs/01_offline_backend_frontend_12_tests_log.txt` — Nhật ký chạy bộ kiểm thử lõi 12/12 ngoại tuyến.
- `logs/02_pg_new_features_19_summary_log.txt` & `logs/05_pg_new_features_19_e2e_log.txt` — Nhật ký chạy 19/19 kịch bản API mở rộng trên PostgreSQL 16.16 cô lập.
- `logs/03_system_and_tests.txt` — Nhật ký nguyên văn các bộ kiểm thử Frontend (`7/7` auth, `6/6` contracts, `6/6` ML gồm `4/4` biến trễ và `2/2` khóa so sánh/chẩn đoán, `35/35` quản trị RBAC mô phỏng, `tsc`, `vite build`).
- `logs/04_pg_wo6_42_e2e_log.txt` — Nhật ký chạy 42/42 kịch bản API nền tảng trên PostgreSQL 16.16 cô lập.
- `logs/06_chromium_ui_full_e2e_log.txt` — Nhật ký chạy kiểm thử trình duyệt Chromium E2E trên 4 vai trò.
