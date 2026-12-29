# Bằng chứng & Kịch bản Kiểm thử Hệ thống NTX

Thư mục này lưu toàn bộ kịch bản kiểm thử xác minh độc lập (ngoại tuyến & toàn trình) cùng nhật ký chạy nguyên văn đối chiếu với **Bảng 15** trong báo cáo đồ án.

## 1. Kịch bản kiểm thử có thể chạy lại

| Tệp kịch bản | Phạm vi | Cách chạy |
|---|---|---|
| `test_blite_offline.py` | 10/10 kiểm tra lõi Backend + Frontend ngoại tuyến (chấm điểm Lead & SLA, mô phỏng What-If, tư vấn quyết định, toàn vẹn CSV gốc, `tsc`, `vite build`, 4 bộ test FE) | `python tests/verification/test_blite_offline.py` |
| `verify_crm_crud_offline.mjs` | 2/2 hợp đồng ghi CRM (7 luồng CRUD/phân công) & RBAC 4 vai trò trên giao diện | `node tests/verification/verify_crm_crud_offline.mjs` |
| `verify_e2e_api_wo6.py` | 40/40 kịch bản API nền tảng (5 tài khoản, RBAC, PII 2 tầng, Analytics, ML, DSS, khóa 503) | `NTX_API_BASE_URL=... NTX_QA_ACCOUNTS_FILE=... python tests/verification/verify_e2e_api_wo6.py` |
| `verify_e2e_new_features.py` | 14/14 kịch bản API mở rộng (7 luồng CRUD/phân công CRM thật, điểm ưu tiên Lead & SLA, chặn phân quyền 403, khóa 503 `/ml/benchmarks`, nhật ký kiểm toán) | `NTX_API_BASE_URL=... NTX_QA_ACCOUNTS_FILE=... python tests/verification/verify_e2e_new_features.py` |
| `verify_e2e_ui_full.mjs` | Kịch bản kiểm thử giao diện Chromium tự động (chưa vượt qua bước nhập form đăng nhập React 18 kiểm soát trên bản giao diện mới) | `NTX_FRONTEND_URL=http://localhost:5174 NTX_QA_ACCOUNTS_FILE=... node tests/verification/verify_e2e_ui_full.mjs` |

## 2. Nhật ký chạy thực tế (`evidence/`)

Mọi tệp nhật ký dưới đây là đầu ra nguyên văn từ lệnh chạy thực tế, không chỉnh sửa nội dung bằng tay:

| Tệp nhật ký | Nội dung thực tế | Môi trường ghi nhận |
|---|---|---|
| `evidence/01_offline_backend_frontend_10_tests_log.txt` | Kết quả **10/10 PASS** (`EXIT=0`) từ `test_blite_offline.py` | Ngoại tuyến, nhánh `pre-submission` (29/12/2026) |
| `evidence/02_crm_crud_offline_2_tests_log.txt` | Kết quả **2/2 PASS** (`EXIT=0`) từ `verify_crm_crud_offline.mjs` | Ngoại tuyến, nhánh `pre-submission` (29/12/2026) |
| `evidence/03_system_and_tests.txt` | Kiểm toán RBAC (4 vai trò / 27 mã quyền) & kết quả 4 bộ test Frontend (`7/7` auth, `6/6` contracts, `6/6` `ac02-ml`, `35/35` quản trị RBAC mô phỏng, `tsc`, `vite build`) | Ngoại tuyến (24/12/2026; bản chạy lại xem `docs/evidence/01_frontend_build_and_tests.txt`) |
| `evidence/04_api_wo6_40_e2e_log.txt` | Kết quả **40/40 PASS** (`EXIT=0`) từ `verify_e2e_api_wo6.py` | FastAPI + SQLite cô lập (cùng lược đồ 33 bảng Alembic 0001–0005 của PostgreSQL 16), nhánh `pre-submission` (29/12/2026) |
| `evidence/05_api_crm_rbac_14_e2e_log.txt` | Kết quả **14/14 PASS** (`EXIT=0`) từ `verify_e2e_new_features.py` | FastAPI + SQLite cô lập (cùng lược đồ 33 bảng Alembic 0001–0005 của PostgreSQL 16), nhánh `pre-submission` (29/12/2026) |
| `evidence/06_chromium_ui_full_e2e_log.txt` | **EXIT=1** (`UI-01`, `UI-02` PASS; dừng ở bước đăng nhập `UI-03` trên Chromium tự động; không đưa vào Bảng 15 báo cáo) | Chromium + Vite `localhost:5174` + FastAPI cô lập (29/12/2026) |

*(Nhật ký chạy lại bổ sung cho frontend build, `pytest` và phân loại tệp kiểm thử được lưu tại [`docs/evidence/`](../../docs/evidence/).)*
