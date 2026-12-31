# Bằng chứng & Kịch bản Kiểm thử Hệ thống NTX

Thư mục này lưu toàn bộ kịch bản kiểm thử xác minh độc lập (ngoại tuyến & toàn trình) cùng 5 tệp nhật ký chạy nguyên văn đối chiếu với **Bảng 4.9** trong báo cáo đồ án.

## 1. Kịch bản kiểm thử có thể chạy lại

| Tệp kịch bản | Phạm vi | Cách chạy |
|---|---|---|
| `test_blite_offline.py` | 10/10 kiểm tra lõi Backend + Frontend ngoại tuyến (chấm điểm Lead & SLA, mô phỏng What-If, tư vấn quyết định, toàn vẹn SHA-256 CSV gốc, `tsc`, `vite build`, 4 bộ test FE) | `python tests/verification/test_blite_offline.py` |
| `verify_crm_crud_offline.mjs` | 2/2 hợp đồng ghi CRM (7 luồng CRUD/phân công) & RBAC 4 vai trò trên giao diện | `node tests/verification/verify_crm_crud_offline.mjs` |
| `verify_e2e_api_wo6.py` | 40/40 kịch bản API nền tảng (5 tài khoản, RBAC, che PII 2 tầng, Analytics, ML, DSS, khóa 503) | `NTX_API_BASE_URL=http://127.0.0.1:8001/api/v1 NTX_QA_ACCOUNTS_FILE=<path> python tests/verification/verify_e2e_api_wo6.py` |
| `verify_e2e_new_features.py` | 14/14 kịch bản API mở rộng (7 luồng CRUD/phân công CRM thật, điểm ưu tiên Lead & SLA, chặn phân quyền 403, khóa 503 `/ml/benchmarks`, nhật ký kiểm toán) | `NTX_API_BASE_URL=http://127.0.0.1:8001/api/v1 NTX_QA_ACCOUNTS_FILE=<path> python tests/verification/verify_e2e_new_features.py` |

*(Với 2 kịch bản API toàn trình, tệp JSON trỏ bởi `NTX_QA_ACCOUNTS_FILE` có định dạng `{"password": "Mip@2026"}` và máy chủ FastAPI cần được khởi tạo trên CSDL SQLite cô lập bằng `prepare_demo_database.py`.)*

## 2. Nhật ký chạy thực tế (`evidence/`)

Mọi tệp nhật ký dưới đây đều ghi dòng tiêu đề `RUN_AT | BRANCH | COMMIT | SUITE` cùng đầu ra nguyên văn từ lệnh chạy thực tế trên nhánh nộp bài `final-submission`:

| Tệp nhật ký | Nội dung thực tế | Môi trường ghi nhận |
|---|---|---|
| `evidence/01_offline_backend_frontend_10_tests_log.txt` | Kết quả **10/10 PASS** (`EXIT=0`) từ `test_blite_offline.py` | Ngoại tuyến, nhánh `final-submission` (31/12/2026) |
| `evidence/02_crm_crud_offline_2_tests_log.txt` | Kết quả **2/2 PASS** (`EXIT=0`) từ `verify_crm_crud_offline.mjs` | Ngoại tuyến, nhánh `final-submission` (31/12/2026) |
| `evidence/03_system_and_tests.txt` | Kiểm toán RBAC (4 vai trò / 27 mã quyền), **105 điểm cuối FastAPI**, và kết quả `tsc` / `vite build` / 4 bộ test Frontend (`7/7` auth, `6/6` contracts, `6/6` `ac02-ml`, `35/35` quản trị RBAC mô phỏng) | Ngoại tuyến, nhánh `final-submission` (31/12/2026) |
| `evidence/04_api_wo6_40_e2e_log.txt` | Kết quả **40/40 PASS** (`EXIT=0`) từ `verify_e2e_api_wo6.py` | FastAPI + SQLite cô lập (cùng lược đồ 33 bảng Alembic `0001`–`0005` của PostgreSQL 16), nhánh `final-submission` (31/12/2026) |
| `evidence/05_api_crm_rbac_14_e2e_log.txt` | Kết quả **14/14 PASS** (`EXIT=0`) từ `verify_e2e_new_features.py` | FastAPI + SQLite cô lập (cùng lược đồ 33 bảng Alembic `0001`–`0005` của PostgreSQL 16), nhánh `final-submission` (31/12/2026) |
