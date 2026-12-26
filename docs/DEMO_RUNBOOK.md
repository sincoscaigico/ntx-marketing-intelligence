# NTX — Marketing Intelligence Platform: Demo & Verification Runbook

Tài liệu hướng dẫn khởi chạy toàn bộ hệ thống (Backend FastAPI + Frontend React/Vite), thực hiện kịch bản trình diễn 5 bước trọng tâm và chạy các bộ kiểm thử tự động trong kho mã nguồn hiện hành (nhánh `main`).

---

## 1. Yêu cầu môi trường & Đường dẫn chung

Mọi lệnh bên dưới chạy từ thư mục gốc repository (`<REPO_ROOT>`):

- **Python:** `3.11+` trong môi trường ảo `.venv` (`pip install -r backend/requirements.txt`)
- **Node.js:** `20+` & `npm` (cho `frontend/`)
- **Cơ sở dữ liệu:**
  - *Chế độ nhanh (SQLite demo cô lập):* tạo mới `backend/local_demo.db` qua `backend/scripts/prepare_demo_database.py --database backend/local_demo.db` (không đụng tới tệp bảo vệ `backend/platform.db` hay `backend/demo_platform.db`)
  - *Chế độ đầy đủ (Docker PostgreSQL 16):* dùng `docker-compose.yml` và `.env.docker.example` (xem [operations/containerization_guide.md](operations/containerization_guide.md))

---

## 2. Khởi chạy hệ thống cục bộ

### Bước 1 — Khởi tạo dữ liệu demo cô lập (SQLite hoặc PostgreSQL)

**Cách 1 (Nhanh trên SQLite demo cô lập):**
```powershell
# PowerShell (Windows) — hoặc dùng .venv/bin/python trên Linux/macOS
$env:DATABASE_URL="sqlite:///./backend/local_demo.db"
$env:MIP_APP_ENV="development"
$env:MIP_REQUIRE_POSTGRESQL="0"
$env:MIP_JWT_SECRET_KEY="demo-local-session-secret-change-in-production-32chars"
.\.venv\Scripts\python.exe backend/scripts/prepare_demo_database.py --database backend/local_demo.db
```

**Cách 2 (PostgreSQL 16 qua Docker Compose):**
```powershell
Copy-Item .env.docker.example .env.docker
docker compose --env-file .env.docker up -d postgres
docker compose --env-file .env.docker --profile migrate run --rm mip-migrate
docker compose --env-file .env.docker up -d mip-backend
```

### Bước 2 — Khởi động Backend FastAPI (cổng `8000`)
```powershell
$env:DATABASE_URL="sqlite:///./backend/local_demo.db"
$env:MIP_JWT_SECRET_KEY="demo-local-session-secret-change-in-production-32chars"
$env:MIP_APP_ENV="development"
$env:MIP_REQUIRE_POSTGRESQL="0"
# Tùy chọn: không khai báo GEMINI_API_KEY để dùng chế độ Gợi ý & diễn giải tất định
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```
- Health check: `http://127.0.0.1:8000/health`
- OpenAPI Swagger UI: `http://127.0.0.1:8000/docs`

> **Lưu ý về `GET /api/v1/ml/benchmarks`:** Endpoint so sánh mở rộng giữa các mô hình thử nghiệm được **khóa chủ động (`HTTP 503`)** ở runtime nhằm giữ cố định mô hình sản xuất `Ridge v2.0.0` đã xác thực SHA-256. Không gọi endpoint này trong kịch bản trình diễn; số liệu đối chiếu mở rộng đã được lưu cache đọc-chỉ tại `backend/artifacts/ml/experiments/m5_3_experiment_metadata.json`.

### Bước 3 — Khởi động Frontend React + Vite (cổng `5173`)
Mở terminal thứ hai:
```powershell
cd frontend
npm install
$env:VITE_API_BASE_URL="http://127.0.0.1:8000/api/v1"
npm run dev -- --host localhost --port 5173
```
- Truy cập giao diện web: `http://localhost:5173`
- Đăng nhập nội bộ: `http://localhost:5173/internal/login`

---

## 3. Vai trò RBAC & Phạm vi truy cập

Hệ thống sử dụng phân quyền phẳng gồm `4` vai trò nội bộ (`27` mã quyền) và `GUEST`:

| Vai trò | Phạm vi chức năng chính |
|---|---|
| `GUEST` | Website công khai (`/`), danh mục dịch vụ, dự án, biểu mẫu liên hệ chung & tư vấn B2B (`/lien-he`). |
| `SALES_STAFF` | CRM (chỉ xem/sửa hồ sơ được phân công; danh bạ dùng chung che thông tin 2 tầng). Bị chặn khỏi Analytics/ML (`403`). |
| `SALES_MANAGER` | Toàn bộ CRM (tạo/sửa/phân công Doanh nghiệp, Liên hệ, Lead 8 bước, chấm điểm ưu tiên & cảnh báo SLA) + đọc Analytics/ML/DSS + Nhật ký CRM. |
| `MARKETING_ANALYST` | Phân tích chiến dịch (KPI, EDA, phễu ẩn danh, tab mở rộng KAG), nhập CSV, Dự báo & Giải thích (ML/XAI), Hỗ trợ ra quyết định (What-If/Advisor). Bị chặn khỏi PII của CRM (`403`). |
| `ADMIN` | Giám sát toàn hệ thống, nhật ký kiểm toán toàn cục và mô phỏng quản trị IAM/RBAC trên giao diện. |

*(Tài khoản demo được khởi tạo tường minh qua CLI seed trong môi trường cục bộ; không lưu mật khẩu cố định trong tài liệu.)*

---

## 4. Kịch bản trình diễn 5 bước trọng tâm (Bảo vệ đồ án)

Đăng nhập bằng tài khoản **`MARKETING_ANALYST`** (hoặc **`SALES_MANAGER`**) tại `http://localhost:5173/internal/login`:

1. **Bước 1 — Phân tích chiến dịch (`/internal/analytics`):**
   - Trình bày 6 thẻ KPI toàn danh mục (`1.872` quan sát, `36` cấu hình × `52` tuần, ROAS gộp `2,42x`, `2.237` chuyển đổi, chi tiêu quan sát `$433.804,48`) và xu hướng theo `Creative`, `Retargeting`, `Funnel`.
   - *(Mở rộng tùy chọn)* Chuyển sang tab **Đối chứng Facebook Ads (KAG)** để xem phễu có `Impressions`/`Clicks` và công cụ gợi ý 3 phân khúc thử nghiệm (nêu rõ `Spent` là chi tiêu thực tế sau chạy, tương quan `r = 0,993` với `Clicks`).
2. **Bước 2 — Dự báo hiệu suất một cấu hình (`/internal/ml/predictions`):**
   - Chọn chế độ **Ước lượng cấu hình (`Config Estimation`)**, chọn cấu hình (ví dụ `MOFU / Dynamic / Custom / Creative High`, ngân sách `$300/tuần`) và bấm **Chạy dự báo**.
   - Chỉ ra dự báo điểm `Conversions` và `ROAS` của **Ridge `v2.0.0`** và xác nhận khoảng dự đoán Split Conformal đang tắt chủ động ở runtime do hụt độ phủ nhóm `Dynamic`.
3. **Bước 3 — Giải thích vì sao ra kết quả đó (`/internal/ml/predictions` & `/internal/ml/explainability`):**
   - Chỉ ra bảng **Quy gán hệ số tuyến tính** cục bộ cho từng biến của cấu hình vừa chạy và bảng **Permutation Importance** toàn cục (`Creative` dẫn dắt `Conversions`, `Retargeting` dẫn dắt `ROAS`, `Spend` có độ nhạy rất nhỏ).
4. **Bước 4 — So sánh hai kịch bản (`/internal/decision-support/compare` & `/internal/decision-support/what-if`):**
   - Chạy mô phỏng What-If (xem 3 lớp số liệu tách biệt và 2 phương án gợi ý thay thế) hoặc so sánh song song hai cấu hình (ví dụ `Standard × Low` so với `Dynamic × High`).
   - Tại **Gợi ý & diễn giải (`/internal/decision-support/explain`)**, nhập câu hỏi có biên lợi nhuận gộp (`"Với biên lợi nhuận gộp 45%, chiến dịch này có đạt ngưỡng ROAS hòa vốn không?"`) để xem hệ thống trích xuất tất định ngưỡng hòa vốn `2,22x`.
5. **Bước 5 — Chỉ ra cảnh báo vượt phạm vi dữ liệu *(trọng tâm kiểm soát giới hạn)*:**
   - Nhập mức ngân sách `$550/tuần` (vượt biên lịch sử `$81,64 – $446,18/tuần`) trong **Mô phỏng kịch bản What-If**.
   - Trình bày cảnh báo **Ngoại suy ngân sách (`OUT_OF_HISTORICAL_RANGE`)** và giải thích rõ mô hình hồi quy Ridge ít nhạy với `Spend` nên What-If là mô phỏng có điều kiện, không phải công cụ tối ưu hóa ngân sách nhân quả.

*(Tùy chọn mở rộng CRM)* Đăng nhập **`SALES_MANAGER`** mở `/internal/crm/leads` để trình diễn quy trình bán hàng 8 bước, nút Tạo/Sửa Lead, cột **Ưu tiên (0–100)** theo quy tắc nghiệp vụ và cảnh báo quá hạn **SLA**, sau đó đăng nhập **`SALES_STAFF`** kiểm chứng cơ chế che thông tin 2 tầng.

---

## 5. Cách chạy kiểm thử tự động & Bằng chứng kiểm thử

### 5.1. Kiểm thử Frontend ngoại tuyến & Biên dịch (không cần CSDL)
```powershell
cd frontend
node tests/ac02-u1-auth-offline.test.mjs      # 7/7 xác thực & phiên
node tests/ac02-u4-contracts-offline.test.mjs # 6/6 hợp đồng dữ liệu API
node tests/ac02-ml-offline.test.mjs           # 6/6 biến trễ ML (4/4) & khóa so sánh/chẩn đoán (2/2)
node tests/verify_phase3g3d.mjs               # 35/35 mô phỏng quản trị RBAC
npm run build                                 # Kiểm tra tsc & Vite production build
```

### 5.2. Kiểm thử Backend ngoại tuyến (không cần PostgreSQL)
```powershell
# Bộ kiểm thử bảo mật tiền kết nối & lớp phòng thủ (yêu cầu cài gói psycopg, không cần máy chủ PostgreSQL)
.\.venv\Scripts\python.exe tests/run_b3a_offline.py
.\.venv\Scripts\python.exe tests/run_b3a3_offline.py

# Bộ kiểm thử xác minh tổng hợp (KAG, Lead Scoring/SLA, What-If, Advisor, SHA-256 CSV + 6 kiểm tra FE)
.\.venv\Scripts\python.exe tests/verification/test_blite_offline.py
node tests/verification/verify_crm_crud_offline.mjs

# Kiểm tra tĩnh cấu hình Docker Compose & tài liệu container hóa
.\.venv\Scripts\python.exe -m pytest --noconftest -q tests/test_m6_3e_3c_compose_readiness.py
```

### 5.3. Phân loại bộ `pytest` đầy đủ (`tests/test_*.py`)
Toàn bộ thư mục `tests/` gồm cả kiểm thử đơn vị ngoại tuyến lẫn kiểm thử tích hợp sâu trên **PostgreSQL 16** (yêu cầu cài `psycopg[binary]` và cấu hình `MIP_TEST_DATABASE_URL` trỏ tới cụm PostgreSQL sandbox cô lập). Nếu chạy `pytest` không có gói `psycopg` hoặc không có máy chủ PostgreSQL, `tests/conftest.py` và các bộ kiểm thử phụ thuộc PostgreSQL sẽ báo lỗi môi trường (`ERROR`/`FAIL`) theo cơ chế chặn an toàn (`fail-closed`). Các tệp kiểm thử đơn vị thuần ngoại tuyến (như `test_m6_3e_3c_compose_readiness.py`, `test_migrations_and_seed_validation.py`, `test_e2e_workflows.py`) có thể chạy độc lập bằng `pytest --noconftest` với `PYTHONPATH=backend` và `MIP_REQUIRE_POSTGRESQL=0`.

### 5.4. Kho kịch bản & Nhật ký kiểm thử lưu kèm
- Nhật ký kiểm thử biên dịch/ngoại tuyến và phân loại `pytest` mới nhất: [`docs/evidence/`](evidence/).
- Kịch bản kiểm thử toàn trình (PostgreSQL 16.16 `61/61` kịch bản API, Chromium E2E 4 vai trò) và nhật ký lưu trữ: [`tests/verification/`](../tests/verification/).
