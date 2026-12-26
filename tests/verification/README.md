# Bằng chứng & Kịch bản Kiểm thử Hệ thống NTX

Thư mục này lưu toàn bộ kịch bản kiểm thử xác minh độc lập (ngoại tuyến & toàn trình) cùng nhật ký chạy nguyên văn đối chiếu với **Bảng 15** trong báo cáo đồ án.

## 1. Kịch bản kiểm thử có thể chạy lại

| Tệp kịch bản | Phạm vi | Cách chạy |
|---|---|---|
| `test_blite_offline.py` | 12/12 kiểm tra lõi Backend + Frontend ngoại tuyến (0 kết nối CSDL vận hành) | `python tests/verification/test_blite_offline.py` |
| `verify_crm_crud_offline.mjs` | 2/2 hợp đồng ghi CRM (7 luồng CRUD/phân công) & RBAC 4 vai trò trên giao diện | `node tests/verification/verify_crm_crud_offline.mjs` |
| `verify_e2e_api_wo6.py` | 42/42 kịch bản API nền tảng (5 tài khoản, RBAC, PII 2 tầng, Analytics, ML, DSS) | `NTX_API_BASE_URL=... NTX_QA_ACCOUNTS_FILE=... python tests/verification/verify_e2e_api_wo6.py` |
| `verify_e2e_new_features.py` | 19/19 kịch bản API mở rộng (7 luồng CRUD CRM thật, KAG Predictor, audit logs) | `NTX_API_BASE_URL=... NTX_QA_ACCOUNTS_FILE=... python tests/verification/verify_e2e_new_features.py` |
| `verify_e2e_ui_full.mjs` | 21/21 kiểm thử giao diện trình duyệt Chromium toàn trình trên 4 vai trò (0 lỗi console/JS/5xx) | `NTX_FRONTEND_URL=http://localhost:5173 NTX_QA_ACCOUNTS_FILE=... node tests/verification/verify_e2e_ui_full.mjs` |

## 2. Nhật ký chạy thực tế (`evidence/`)

Mọi tệp nhật ký dưới đây là đầu ra nguyên văn từ lệnh chạy thực tế, không chỉnh sửa nội dung bằng tay:

| Tệp nhật ký | Nội dung thực tế | Môi trường ghi nhận |
|---|---|---|
| `evidence/01_offline_backend_frontend_12_tests_log.txt` | Kết quả **12/12 PASS** (`EXIT=0`) từ `test_blite_offline.py` | Ngoại tuyến (27/12/2026) |
| `evidence/02_crm_crud_offline_2_tests_log.txt` | Kết quả **2/2 PASS** (`EXIT=0`) từ `verify_crm_crud_offline.mjs` | Ngoại tuyến (27/12/2026) |
| `evidence/03_system_and_tests.txt` | Kiểm toán RBAC (4 vai trò / 27 mã quyền) & kết quả 4 bộ test Frontend (`7/7` auth, `6/6` contracts, `6/6` `ac02-ml`, `35/35` quản trị RBAC mô phỏng, `tsc`, `vite build`) | Ngoại tuyến (24/12/2026; bản chạy lại mới nhất xem `docs/evidence/01_frontend_build_and_tests.txt`) |
| `evidence/04_pg_wo6_42_e2e_log.txt` | Kết quả **42/42 PASS** từ `verify_e2e_api_wo6.py` | Docker PostgreSQL 16.16 cô lập (24/12/2026) |
| `evidence/05_pg_new_features_19_e2e_log.txt` | Kết quả **19/19 PASS** từ `verify_e2e_new_features.py` | Docker PostgreSQL 16.16 cô lập (25/12/2026) |
| `evidence/06_chromium_ui_full_e2e_log.txt` | Kết quả **21/21 PASS** (`EXIT=0`, 0 console error, 0 JS exception, 0 HTTP 5xx) từ `verify_e2e_ui_full.mjs` | Chromium Headless + Vite `localhost:5173` + FastAPI `127.0.0.1:8000` trên SQLite demo cô lập `backend/local_demo.db` (27/12/2026; lưu ý nhãn `UI-08` trong script giữ tên gốc nhưng đầu tệp ghi rõ môi trường chạy là SQLite demo cô lập) |

*(Nhật ký chạy lại bổ sung cho frontend build, `pytest` và phân loại 37 tệp kiểm thử được lưu tại [`docs/evidence/`](../../docs/evidence/).)*
